from __future__ import annotations

import asyncio
import base64
import io
import logging
import zipfile
from dataclasses import dataclass
from pathlib import Path

import httpx
import pymupdf
import pymupdf4llm

from app.core.config import get_setting
from app.schemas.ocr import OcrEngine

logger = logging.getLogger(__name__)


@dataclass
class OcrRawResult:
    markdown: str
    page_count: int
    images: list[str]
    engine_used: OcrEngine
    fallback_note: str = ""


def _count_pdf_pages(pdf_path: Path) -> int:
    with pymupdf.open(pdf_path) as doc:
        return len(doc)


def _run_pymupdf_sync(pdf_path: Path, images_dir: Path) -> OcrRawResult:
    images_dir.mkdir(parents=True, exist_ok=True)
    # Clear stale extracted images before fresh run
    for old in images_dir.iterdir():
        if old.is_file():
            old.unlink()

    page_count = _count_pdf_pages(pdf_path)
    md_text = pymupdf4llm.to_markdown(
        str(pdf_path),
        write_images=True,
        image_path=str(images_dir),
        image_format="png",
        dpi=150,
    )
    if not isinstance(md_text, str):
        md_text = str(md_text)

    images = sorted(p.name for p in images_dir.iterdir() if p.is_file())
    return OcrRawResult(
        markdown=md_text,
        page_count=page_count,
        images=images,
        engine_used=OcrEngine.PYMUPDF_LOCAL,
    )


async def _run_mineru_api(
    pdf_path: Path, images_dir: Path, api_token: str, language: str = "en"
) -> OcrRawResult:
    """
    Official MinerU Cloud API v4 batch presigned-URL flow:
      1. POST /api/v4/file-urls/batch -> batch_id + presigned PUT URL
      2. PUT binary PDF to presigned URL (without Authorization header)
      3. Poll GET /api/v4/extract-results/batch/{batch_id} until state == 'done'
      4. Download full_zip_url and extract markdown + images/
    """
    page_count = _count_pdf_pages(pdf_path)
    auth_headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_token}",
    }
    mineru_lang = "ch" if language == "zh" else "en"

    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        step1 = await client.post(
            "https://mineru.net/api/v4/file-urls/batch",
            headers=auth_headers,
            json={
                "model_version": "vlm",
                "files": [
                    {
                        "name": pdf_path.name,
                        "data_id": pdf_path.stem,
                        "is_ocr": False,
                        "enable_formula": True,
                        "enable_table": True,
                        "language": mineru_lang,
                    }
                ],
            },
        )
        step1.raise_for_status()
        body1 = step1.json()
        if body1.get("code") != 0:
            raise RuntimeError(f"MinerU API step 1 failed: {body1}")

        batch_id = body1["data"]["batch_id"]
        upload_url = body1["data"]["file_urls"][0]

        # Step 2: PUT file bytes without custom auth header (signed URL carries auth)
        put_resp = await client.put(upload_url, content=pdf_path.read_bytes())
        put_resp.raise_for_status()

        # Step 3: Poll up to ~5 minutes
        poll_url = f"https://mineru.net/api/v4/extract-results/batch/{batch_id}"
        zip_url: str | None = None
        for _ in range(75):
            await asyncio.sleep(4)
            poll = await client.get(poll_url, headers=auth_headers)
            poll.raise_for_status()
            poll_data = poll.json()
            if poll_data.get("code") != 0:
                raise RuntimeError(f"MinerU API poll error: {poll_data}")
            extract_list = poll_data.get("data", {}).get("extract_result", [])
            if not extract_list:
                continue
            item = extract_list[0]
            state = item.get("state")
            if state == "done":
                zip_url = item.get("full_zip_url")
                break
            if state == "failed":
                raise RuntimeError(f"MinerU extraction failed: {item.get('err_msg', 'unknown')}")

        if not zip_url:
            raise TimeoutError("MinerU batch extraction timed out.")

        # Step 4: Download & unpack ZIP safely
        zip_resp = await client.get(zip_url)
        zip_resp.raise_for_status()

    images_dir.mkdir(parents=True, exist_ok=True)
    for old in images_dir.iterdir():
        if old.is_file():
            old.unlink()

    markdown_text = ""
    saved_images: list[str] = []
    with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
        for member in zf.namelist():
            if member.endswith("/") or ".." in member:
                continue
            lower = member.lower()
            if lower.endswith(".md") and not markdown_text:
                markdown_text = zf.read(member).decode("utf-8", errors="replace")
            elif "/images/" in lower or lower.startswith("images/"):
                fname = Path(member).name
                if fname:
                    (images_dir / fname).write_bytes(zf.read(member))
                    saved_images.append(fname)

    return OcrRawResult(
        markdown=markdown_text,
        page_count=page_count,
        images=sorted(saved_images),
        engine_used=OcrEngine.MINERU_API,
    )


async def _run_mistral_ocr(pdf_path: Path, images_dir: Path, api_key: str) -> OcrRawResult:
    """Official Mistral OCR REST endpoint (`https://api.mistral.ai/v1/ocr`)."""
    page_count = _count_pdf_pages(pdf_path)
    encoded = base64.b64encode(pdf_path.read_bytes()).decode("ascii")
    payload = {
        "model": "mistral-ocr-latest",
        "document": {
            "type": "document_url",
            "document_url": f"data:application/pdf;base64,{encoded}",
        },
        "include_image_base64": True,
    }

    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(
            "https://api.mistral.ai/v1/ocr",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()

    images_dir.mkdir(parents=True, exist_ok=True)
    for old in images_dir.iterdir():
        if old.is_file():
            old.unlink()

    page_markdowns: list[str] = []
    saved_images: list[str] = []
    for page in data.get("pages", []):
        md = str(page.get("markdown", ""))
        for img in page.get("images", []):
            img_id = Path(str(img.get("id", ""))).name
            img_b64 = img.get("image_base64")
            if img_id and isinstance(img_b64, str):
                raw_b64 = img_b64.split(",", 1)[-1]
                (images_dir / img_id).write_bytes(base64.b64decode(raw_b64))
                saved_images.append(img_id)
        page_markdowns.append(md)

    return OcrRawResult(
        markdown="\n\n".join(page_markdowns),
        page_count=page_count,
        images=sorted(set(saved_images)),
        engine_used=OcrEngine.MISTRAL_OCR,
    )


def _run_docling_sync(pdf_path: Path, images_dir: Path) -> OcrRawResult:
    try:
        from docling.document_converter import DocumentConverter  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Optional package 'docling' is not installed. Run `uv pip install docling` in apps/api, "
            "or switch to PyMuPDF Local / MinerU API / Mistral OCR."
        ) from exc

    page_count = _count_pdf_pages(pdf_path)
    converter = DocumentConverter()
    conv_result = converter.convert(str(pdf_path))
    md_text = conv_result.document.export_to_markdown()
    images_dir.mkdir(parents=True, exist_ok=True)
    return OcrRawResult(
        markdown=md_text,
        page_count=page_count,
        images=[],
        engine_used=OcrEngine.DOCLING_CPU,
    )


async def convert_pdf_to_markdown(
    pdf_path: Path,
    images_dir: Path,
    engine: OcrEngine,
    language: str = "en",
    fallback_to_local: bool = True,
) -> OcrRawResult:
    """Dispatch PDF OCR to the selected engine with transparent fallback when keys are missing."""
    if engine == OcrEngine.MINERU_API:
        token = get_setting("MINERU_API_KEY")
        if token:
            return await _run_mineru_api(pdf_path, images_dir, token, language=language)
        if not fallback_to_local:
            raise RuntimeError("MINERU_API_KEY is not configured in Settings.")
        res = await asyncio.to_thread(_run_pymupdf_sync, pdf_path, images_dir)
        res.fallback_note = (
            "MINERU_API_KEY not set — fell back to PyMuPDF Local CPU. "
            "Add MINERU_API_KEY in Settings for cloud VLM formula/table OCR."
        )
        return res

    if engine == OcrEngine.MISTRAL_OCR:
        api_key = get_setting("MISTRAL_API_KEY")
        if api_key:
            return await _run_mistral_ocr(pdf_path, images_dir, api_key)
        if not fallback_to_local:
            raise RuntimeError("MISTRAL_API_KEY is not configured in Settings.")
        res = await asyncio.to_thread(_run_pymupdf_sync, pdf_path, images_dir)
        res.fallback_note = (
            "MISTRAL_API_KEY not set — fell back to PyMuPDF Local CPU. "
            "Add MISTRAL_API_KEY in Settings for Mistral OCR."
        )
        return res

    if engine == OcrEngine.DOCLING_CPU:
        try:
            return await asyncio.to_thread(_run_docling_sync, pdf_path, images_dir)
        except RuntimeError as exc:
            if not fallback_to_local:
                raise
            res = await asyncio.to_thread(_run_pymupdf_sync, pdf_path, images_dir)
            res.fallback_note = f"{exc} Fell back to PyMuPDF Local CPU."
            return res

    return await asyncio.to_thread(_run_pymupdf_sync, pdf_path, images_dir)
