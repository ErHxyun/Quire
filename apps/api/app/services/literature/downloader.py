from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import httpx

from app.core.config import get_setting
from app.schemas.literature import DownloadItemResult, PaperRecord, PaperStatus
from app.services.literature.connectors import USER_AGENT

logger = logging.getLogger(__name__)

MIN_PDF_BYTES = 1024


def is_valid_pdf_bytes(data: bytes) -> bool:
    """Confirm payload is a genuine PDF file rather than an HTML login/paywall page."""
    return len(data) >= MIN_PDF_BYTES and data[:5] == b"%PDF-"


async def _lookup_unpaywall_pdf(client: httpx.AsyncClient, doi: str) -> str | None:
    email = get_setting("UNPAYWALL_EMAIL") or "research-workflow@example.org"
    try:
        resp = await client.get(
            f"https://api.unpaywall.org/v2/{doi}",
            params={"email": email},
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        best = data.get("best_oa_location") or {}
        if best.get("url_for_pdf"):
            return str(best["url_for_pdf"])
        for loc in data.get("oa_locations", []):
            if loc.get("url_for_pdf"):
                return str(loc["url_for_pdf"])
    except Exception as exc:  # noqa: BLE001
        logger.debug("Unpaywall lookup failed for %s: %s", doi, exc)
    return None


async def _fetch_pdf_bytes(client: httpx.AsyncClient, url: str) -> bytes | None:
    try:
        resp = await client.get(url, follow_redirects=True)
        if resp.status_code != 200:
            return None
        if is_valid_pdf_bytes(resp.content):
            return resp.content
    except Exception as exc:  # noqa: BLE001
        logger.debug("PDF fetch failed for %s: %s", url, exc)
    return None


async def download_paper_pdf(
    client: httpx.AsyncClient,
    paper: PaperRecord,
    raw_pdfs_dir: Path,
) -> DownloadItemResult:
    raw_pdfs_dir.mkdir(parents=True, exist_ok=True)
    dest = raw_pdfs_dir / f"{paper.citekey}.pdf"
    rel_path = f"raw_pdfs/{paper.citekey}.pdf"

    if dest.exists() and is_valid_pdf_bytes(dest.read_bytes()):
        paper.pdf_local_path = rel_path
        paper.status = PaperStatus.DOWNLOADED
        return DownloadItemResult(
            citekey=paper.citekey,
            status=PaperStatus.DOWNLOADED,
            pdf_local_path=rel_path,
            note="Already downloaded and verified on disk",
        )

    candidate_urls: list[str] = []
    if paper.pdf_url:
        candidate_urls.append(paper.pdf_url)
    if paper.arxiv_id:
        arxiv_pdf = f"https://arxiv.org/pdf/{paper.arxiv_id}.pdf"
        if arxiv_pdf not in candidate_urls:
            candidate_urls.append(arxiv_pdf)

    for url in candidate_urls:
        data = await _fetch_pdf_bytes(client, url)
        if data:
            dest.write_bytes(data)
            paper.pdf_url = url
            paper.pdf_local_path = rel_path
            paper.status = PaperStatus.DOWNLOADED
            return DownloadItemResult(
                citekey=paper.citekey,
                status=PaperStatus.DOWNLOADED,
                pdf_local_path=rel_path,
                note=f"Downloaded valid PDF ({len(data) // 1024} KB)",
            )

    # Try Unpaywall legal OA lookup via DOI
    if paper.doi:
        oa_url = await _lookup_unpaywall_pdf(client, paper.doi)
        if oa_url and oa_url not in candidate_urls:
            data = await _fetch_pdf_bytes(client, oa_url)
            if data:
                dest.write_bytes(data)
                paper.pdf_url = oa_url
                paper.pdf_local_path = rel_path
                paper.status = PaperStatus.DOWNLOADED
                return DownloadItemResult(
                    citekey=paper.citekey,
                    status=PaperStatus.DOWNLOADED,
                    pdf_local_path=rel_path,
                    note=f"Downloaded via Unpaywall OA ({len(data) // 1024} KB)",
                )

    paper.status = PaperStatus.MANUAL_PDF_NEEDED
    return DownloadItemResult(
        citekey=paper.citekey,
        status=PaperStatus.MANUAL_PDF_NEEDED,
        pdf_local_path=None,
        note="Paywalled or no direct OA PDF — upload PDF manually in W1.",
    )


async def batch_download_pdfs(
    papers: list[PaperRecord],
    raw_pdfs_dir: Path,
    max_concurrency: int = 4,
) -> list[DownloadItemResult]:
    semaphore = asyncio.Semaphore(max_concurrency)

    async with httpx.AsyncClient(
        timeout=30.0,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    ) as client:

        async def _guarded(paper: PaperRecord) -> DownloadItemResult:
            async with semaphore:
                return await download_paper_pdf(client, paper, raw_pdfs_dir)

        return list(await asyncio.gather(*(_guarded(p) for p in papers)))
