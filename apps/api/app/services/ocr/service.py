from __future__ import annotations

import logging
import re
from pathlib import Path

from fastapi import HTTPException

from app.core.config import get_setting
from app.core.events import event_bus
from app.core.workspace import load_project, update_stage_status
from app.schemas.literature import PaperRecord
from app.schemas.models import StageId, StageStatus
from app.schemas.ocr import (
    OcrDocumentDetail,
    OcrDocumentSummary,
    OcrEngine,
    OcrQualityReport,
    OcrRunRequest,
    OcrRunResponse,
    OcrStatus,
)
from app.services.literature.service import load_manifest
from app.services.ocr.cleaner import (
    clean_academic_markdown,
    evaluate_ocr_quality,
    rewrite_image_links,
    split_body_and_references,
)
from app.services.ocr.engines import convert_pdf_to_markdown

logger = logging.getLogger(__name__)


def _validate_token(name: str, label: str = "identifier") -> str:
    if not re.fullmatch(r"[a-zA-Z0-9._-]{1,120}", name) or ".." in name:
        raise HTTPException(status_code=400, detail=f"Invalid {label}")
    return name


def _parsed_root(project_id: str) -> Path:
    project = load_project(project_id)
    path = Path(project.workspace_path) / "02_parsed_md"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _paper_pdf_path(project_id: str, paper: PaperRecord) -> Path:
    project = load_project(project_id)
    if paper.pdf_local_path:
        return Path(project.workspace_path) / "01_literature" / paper.pdf_local_path
    return Path(project.workspace_path) / "01_literature" / "raw_pdfs" / f"{paper.citekey}.pdf"


def _doc_dir(project_id: str, citekey: str) -> Path:
    safe_key = _validate_token(citekey, "citekey")
    root = _parsed_root(project_id).resolve()
    target = (root / safe_key).resolve()
    if root not in target.parents:
        raise HTTPException(status_code=400, detail="Invalid citekey path")
    return target


def _load_quality_report(doc_dir: Path) -> OcrQualityReport | None:
    report_file = doc_dir / "quality_report.json"
    if not report_file.exists():
        return None
    try:
        return OcrQualityReport.model_validate_json(report_file.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Corrupt quality report at %s: %s", report_file, exc)
        return None


def _build_summary(project_id: str, paper: PaperRecord) -> OcrDocumentSummary:
    pdf_path = _paper_pdf_path(project_id, paper)
    pdf_exists = pdf_path.is_file()
    pdf_size_kb = max(1, pdf_path.stat().st_size // 1024) if pdf_exists else 0

    doc_dir = _doc_dir(project_id, paper.citekey)
    md_file = doc_dir / "paper.md"
    error_file = doc_dir / "error.txt"
    quality = _load_quality_report(doc_dir)

    if md_file.is_file() and quality is not None:
        status = OcrStatus.COMPLETED
        err_msg = ""
    elif error_file.is_file():
        status = OcrStatus.FAILED
        err_msg = error_file.read_text(encoding="utf-8").strip()
    else:
        status = OcrStatus.PENDING
        err_msg = ""

    return OcrDocumentSummary(
        citekey=paper.citekey,
        title=paper.title,
        year=paper.year,
        venue=paper.venue,
        pdf_exists=pdf_exists,
        pdf_size_kb=pdf_size_kb,
        status=status,
        engine_used=quality.engine_used if quality else None,
        parsed_at=quality.parsed_at if quality else None,
        quality=quality,
        error_message=err_msg,
    )


def _sync_ocr_stage(project_id: str, summaries: list[OcrDocumentSummary]) -> None:
    with_pdf = [s for s in summaries if s.pdf_exists]
    completed = [s for s in with_pdf if s.status == OcrStatus.COMPLETED]
    failed = [s for s in with_pdf if s.status == OcrStatus.FAILED]

    if not with_pdf:
        update_stage_status(
            project_id, StageId.OCR, StageStatus.PENDING, "Waiting for downloaded PDFs from W1"
        )
    elif len(completed) == len(with_pdf):
        update_stage_status(
            project_id,
            StageId.OCR,
            StageStatus.COMPLETED,
            f"{len(completed)}/{len(with_pdf)} PDFs parsed to Markdown",
        )
    elif failed and not completed:
        update_stage_status(
            project_id,
            StageId.OCR,
            StageStatus.FAILED,
            f"{len(failed)} OCR failure(s)",
        )
    else:
        update_stage_status(
            project_id,
            StageId.OCR,
            StageStatus.PENDING,
            f"{len(completed)}/{len(with_pdf)} PDFs parsed",
        )


def list_ocr_documents(project_id: str) -> list[OcrDocumentSummary]:
    manifest = load_manifest(project_id)
    summaries: list[OcrDocumentSummary] = []
    for paper in manifest.papers:
        summary = _build_summary(project_id, paper)
        if summary.pdf_exists or summary.status == OcrStatus.COMPLETED:
            summaries.append(summary)
    return summaries


def get_ocr_document(project_id: str, citekey: str) -> OcrDocumentDetail:
    manifest = load_manifest(project_id)
    paper = next((p for p in manifest.papers if p.citekey == citekey), None)
    if paper is None:
        raise HTTPException(status_code=404, detail=f"Paper '{citekey}' not found in manifest")

    summary = _build_summary(project_id, paper)
    doc_dir = _doc_dir(project_id, citekey)
    md_file = doc_dir / "paper.md"
    body_file = doc_dir / "body.md"
    refs_file = doc_dir / "references_extracted.md"
    images_dir = doc_dir / "images"

    images = (
        sorted(p.name for p in images_dir.iterdir() if p.is_file()) if images_dir.is_dir() else []
    )
    return OcrDocumentDetail(
        **summary.model_dump(),
        markdown=md_file.read_text(encoding="utf-8") if md_file.is_file() else "",
        body_markdown=body_file.read_text(encoding="utf-8") if body_file.is_file() else "",
        references_markdown=refs_file.read_text(encoding="utf-8") if refs_file.is_file() else "",
        images=images,
    )


def get_pdf_file_path(project_id: str, citekey: str) -> Path:
    manifest = load_manifest(project_id)
    paper = next((p for p in manifest.papers if p.citekey == citekey), None)
    if paper is None:
        raise HTTPException(status_code=404, detail=f"Paper '{citekey}' not found")
    pdf_path = _paper_pdf_path(project_id, paper)
    if not pdf_path.is_file():
        raise HTTPException(status_code=404, detail=f"Local PDF not found for '{citekey}'")
    return pdf_path


def get_extracted_image_path(project_id: str, citekey: str, filename: str) -> Path:
    safe_name = _validate_token(filename, "filename")
    images_dir = (_doc_dir(project_id, citekey) / "images").resolve()
    target = (images_dir / safe_name).resolve()
    if images_dir not in target.parents or not target.is_file():
        raise HTTPException(status_code=404, detail=f"Image '{filename}' not found")
    return target


async def run_ocr_batch(project_id: str, req: OcrRunRequest) -> OcrRunResponse:
    project = load_project(project_id)
    manifest = load_manifest(project_id)

    configured_raw = get_setting("OCR_PROVIDER") or OcrEngine.PYMUPDF_LOCAL.value
    try:
        default_engine = OcrEngine(configured_raw)
    except ValueError:
        default_engine = OcrEngine.PYMUPDF_LOCAL
    engine = req.engine or default_engine

    # Select eligible papers that have a verified PDF on disk
    selected_papers: list[PaperRecord] = []
    target_set = set(req.citekeys) if req.citekeys else None
    for paper in manifest.papers:
        if target_set is not None and paper.citekey not in target_set:
            continue
        pdf_path = _paper_pdf_path(project_id, paper)
        if not pdf_path.is_file():
            continue
        doc_dir = _doc_dir(project_id, paper.citekey)
        if not req.force and (doc_dir / "paper.md").is_file():
            continue
        selected_papers.append(paper)

    if not selected_papers:
        docs = list_ocr_documents(project_id)
        return OcrRunResponse(processed_count=0, succeeded_count=0, failed_count=0, documents=docs)

    update_stage_status(
        project_id,
        StageId.OCR,
        StageStatus.RUNNING,
        f"Parsing {len(selected_papers)} PDF(s) via {engine.value}...",
    )
    await event_bus.publish(
        project_id,
        stage="ocr",
        level="info",
        message=f"Starting OCR conversion for {len(selected_papers)} PDF(s) using {engine.value}...",
    )

    succeeded = 0
    failed = 0

    for paper in selected_papers:
        pdf_path = _paper_pdf_path(project_id, paper)
        doc_dir = _doc_dir(project_id, paper.citekey)
        doc_dir.mkdir(parents=True, exist_ok=True)
        images_dir = doc_dir / "images"
        error_file = doc_dir / "error.txt"

        try:
            raw_res = await convert_pdf_to_markdown(
                pdf_path=pdf_path,
                images_dir=images_dir,
                engine=engine,
                language=project.language,
                fallback_to_local=req.fallback_to_local,
            )
            cleaned = clean_academic_markdown(raw_res.markdown)
            cleaned = rewrite_image_links(cleaned, raw_res.images)
            body_md, refs_md, refs_stripped = split_body_and_references(cleaned)

            report = evaluate_ocr_quality(
                markdown=cleaned,
                page_count=raw_res.page_count,
                image_count=len(raw_res.images),
                references_stripped=refs_stripped,
                engine_requested=engine.value,
                engine_used=raw_res.engine_used.value,
                fallback_note=raw_res.fallback_note,
            )

            (doc_dir / "paper.md").write_text(cleaned, encoding="utf-8")
            (doc_dir / "body.md").write_text(body_md, encoding="utf-8")
            if refs_md:
                (doc_dir / "references_extracted.md").write_text(refs_md, encoding="utf-8")
            elif (doc_dir / "references_extracted.md").exists():
                (doc_dir / "references_extracted.md").unlink()
            (doc_dir / "quality_report.json").write_text(
                report.model_dump_json(indent=2), encoding="utf-8"
            )
            if error_file.exists():
                error_file.unlink()

            succeeded += 1
            await event_bus.publish(
                project_id,
                stage="ocr",
                level="success" if report.grade == "A" else "warning",
                message=(
                    f"[{paper.citekey}] Parsed via {report.engine_used} — Grade {report.grade} "
                    f"({report.page_count}p, {report.word_count} words, "
                    f"{report.formula_count} formulas, {report.image_count} images)."
                ),
            )
        except Exception as exc:  # noqa: BLE001
            failed += 1
            err_text = f"{type(exc).__name__}: {exc}"
            error_file.write_text(err_text, encoding="utf-8")
            logger.warning("OCR failed for %s: %s", paper.citekey, err_text)
            await event_bus.publish(
                project_id,
                stage="ocr",
                level="error",
                message=f"[{paper.citekey}] OCR failed: {err_text[:200]}",
            )

    docs = list_ocr_documents(project_id)
    _sync_ocr_stage(project_id, docs)
    return OcrRunResponse(
        processed_count=len(selected_papers),
        succeeded_count=succeeded,
        failed_count=failed,
        documents=docs,
    )


async def save_edited_markdown(project_id: str, citekey: str, markdown: str) -> OcrDocumentDetail:
    detail = get_ocr_document(project_id, citekey)
    doc_dir = _doc_dir(project_id, citekey)
    doc_dir.mkdir(parents=True, exist_ok=True)

    normalized = markdown.replace("\r\n", "\n").strip() + "\n"
    body_md, refs_md, refs_stripped = split_body_and_references(normalized)

    prev = detail.quality
    page_count = prev.page_count if prev else 1
    engine_req = prev.engine_requested if prev else "manual_edit"
    engine_used = prev.engine_used if prev else "manual_edit"

    report = evaluate_ocr_quality(
        markdown=normalized,
        page_count=page_count,
        image_count=len(detail.images),
        references_stripped=refs_stripped,
        engine_requested=engine_req,
        engine_used=engine_used,
    )

    (doc_dir / "paper.md").write_text(normalized, encoding="utf-8")
    (doc_dir / "body.md").write_text(body_md, encoding="utf-8")
    if refs_md:
        (doc_dir / "references_extracted.md").write_text(refs_md, encoding="utf-8")
    (doc_dir / "quality_report.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")

    await event_bus.publish(
        project_id,
        stage="ocr",
        level="info",
        message=f"[{citekey}] Saved manual Markdown edits (Grade {report.grade}, {report.word_count} words).",
    )
    return get_ocr_document(project_id, citekey)
