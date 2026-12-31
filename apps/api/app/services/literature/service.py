from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException

from app.core.events import event_bus
from app.core.workspace import load_project, update_stage_status
from app.schemas.literature import (
    BibtexImportRequest,
    LiteratureDownloadRequest,
    LiteratureDownloadResponse,
    LiteratureManifest,
    LiteratureSearchRequest,
    LiteratureSearchResponse,
    LiteratureTriageRequest,
    LiteratureTriageResponse,
    PaperDecisionsRequest,
    PaperRecord,
    PaperStatus,
)
from app.schemas.models import StageId, StageStatus
from app.services.literature.connectors import run_multi_source_search
from app.services.literature.downloader import batch_download_pdfs, is_valid_pdf_bytes
from app.services.literature.triage import run_triage_scoring
from app.services.literature.verifier import (
    deduplicate_and_verify,
    format_bibtex,
    parse_bibtex_entries,
)


def _lit_dir(project_id: str) -> Path:
    project = load_project(project_id)
    path = Path(project.workspace_path) / "01_literature"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_manifest(project_id: str) -> LiteratureManifest:
    manifest_file = _lit_dir(project_id) / "manifest.json"
    if not manifest_file.exists():
        return LiteratureManifest(project_id=project_id, papers=[])
    return LiteratureManifest.model_validate_json(manifest_file.read_text(encoding="utf-8"))


def save_manifest_and_bibtex(project_id: str, papers: list[PaperRecord]) -> LiteratureManifest:
    lit_dir = _lit_dir(project_id)
    manifest = LiteratureManifest(
        project_id=project_id,
        updated_at=datetime.now(UTC),
        papers=papers,
    )
    (lit_dir / "manifest.json").write_text(
        manifest.model_dump_json(indent=2),
        encoding="utf-8",
    )

    # Write verified non-rejected entries into clean references.bib
    active_entries: list[str] = [
        "% Auto-generated verified BibTeX bibliography — Research Workflow Studio",
        f"% Project: {project_id}",
        "",
    ]
    for p in papers:
        if p.status == PaperStatus.REJECTED:
            continue
        bib = p.bibtex.strip() or format_bibtex(p)
        active_entries.append(bib)
        active_entries.append("")

    (lit_dir / "references.bib").write_text("\n".join(active_entries), encoding="utf-8")
    _sync_stage_status(project_id, papers)
    return manifest


def _sync_stage_status(project_id: str, papers: list[PaperRecord]) -> None:
    if not papers:
        update_stage_status(project_id, StageId.LITERATURE, StageStatus.PENDING, "No papers yet")
        return
    approved = [p for p in papers if p.status == PaperStatus.APPROVED]
    downloaded = [p for p in papers if p.status == PaperStatus.DOWNLOADED]
    manual = [p for p in papers if p.status == PaperStatus.MANUAL_PDF_NEEDED]
    if downloaded and not approved and not manual:
        update_stage_status(
            project_id,
            StageId.LITERATURE,
            StageStatus.COMPLETED,
            f"{len(downloaded)} PDFs ready for Stage 2 OCR",
        )
    else:
        update_stage_status(
            project_id,
            StageId.LITERATURE,
            StageStatus.WAITING_HITL,
            f"{len(papers)} papers ({len(downloaded)} PDFs, {len(approved)} approved, {len(manual)} need PDF)",
        )


async def search_literature(
    project_id: str, req: LiteratureSearchRequest
) -> LiteratureSearchResponse:
    load_project(project_id)
    update_stage_status(project_id, StageId.LITERATURE, StageStatus.RUNNING, "Searching sources...")
    source_names = ", ".join(s.value for s in req.sources)
    await event_bus.publish(
        project_id,
        stage="literature",
        level="info",
        message=f"Starting concurrent search for '{req.query}' across [{source_names}]...",
    )

    candidates, reports = await run_multi_source_search(
        query=req.query,
        sources=req.sources,
        max_per_source=req.max_per_source,
        year_from=req.year_from,
        year_to=req.year_to,
    )

    for rep in reports:
        lvl = (
            "info"
            if rep.status == "ok"
            else ("warning" if rep.status in ("fallback", "skipped") else "error")
        )
        note = f" — {rep.note}" if rep.note else ""
        await event_bus.publish(
            project_id,
            stage="literature",
            level=lvl,
            message=f"[{rep.source}] {rep.count} results ({rep.latency_ms}ms){note}",
        )

    manifest = load_manifest(project_id)
    papers, added, merged, filtered = await deduplicate_and_verify(
        existing_papers=manifest.papers,
        candidates=candidates,
        year_from=req.year_from,
        year_to=req.year_to,
        verify_citations=req.verify_citations,
        min_title_similarity=req.min_title_similarity,
    )
    saved = save_manifest_and_bibtex(project_id, papers)

    await event_bus.publish(
        project_id,
        stage="literature",
        level="success",
        message=(
            f"2-stage verification complete: +{added} new papers, {merged} merged duplicates, "
            f"{filtered} filtered. Total manifest: {len(saved.papers)} papers (awaiting HITL Gate 1)."
        ),
    )

    return LiteratureSearchResponse(
        added_count=added,
        merged_count=merged,
        filtered_count=filtered,
        source_reports=reports,
        papers=saved.papers,
    )


async def triage_literature(
    project_id: str, req: LiteratureTriageRequest
) -> LiteratureTriageResponse:
    project = load_project(project_id)
    manifest = load_manifest(project_id)
    topic = (req.research_topic or project.topic).strip()

    await event_bus.publish(
        project_id,
        stage="literature",
        level="info",
        message=f"Running Literature Triage Matrix on {len(manifest.papers)} papers...",
    )
    scored, engine = await run_triage_scoring(manifest.papers, topic=topic, use_llm=req.use_llm)
    saved = save_manifest_and_bibtex(project_id, scored)

    p0 = sum(1 for p in saved.papers if p.priority == "P0")
    p1 = sum(1 for p in saved.papers if p.priority == "P1")
    await event_bus.publish(
        project_id,
        stage="literature",
        level="success",
        message=f"Triage complete via {engine}: {p0} P0 core, {p1} P1 supporting papers.",
    )
    return LiteratureTriageResponse(
        scored_count=len(saved.papers),
        engine=engine,
        papers=saved.papers,
    )


async def apply_decisions(project_id: str, req: PaperDecisionsRequest) -> LiteratureManifest:
    manifest = load_manifest(project_id)
    changed = 0
    for paper in manifest.papers:
        if paper.citekey in req.decisions:
            target = PaperStatus(req.decisions[paper.citekey])
            # Preserve downloaded status if PDF already on disk and user approves
            if target == PaperStatus.APPROVED and paper.pdf_local_path:
                paper.status = PaperStatus.DOWNLOADED
            else:
                paper.status = target
            changed += 1

    saved = save_manifest_and_bibtex(project_id, manifest.papers)
    await event_bus.publish(
        project_id,
        stage="literature",
        level="info",
        message=f"HITL Gate 1 updated {changed} paper decision(s) and refreshed references.bib.",
    )
    return saved


async def download_approved_pdfs(
    project_id: str, req: LiteratureDownloadRequest
) -> LiteratureDownloadResponse:
    manifest = load_manifest(project_id)
    lit_dir = _lit_dir(project_id)
    raw_pdfs_dir = lit_dir / "raw_pdfs"

    if req.citekeys:
        target_set = set(req.citekeys)
        targets = [p for p in manifest.papers if p.citekey in target_set]
    else:
        targets = [
            p
            for p in manifest.papers
            if p.status in (PaperStatus.APPROVED, PaperStatus.MANUAL_PDF_NEEDED)
        ]

    if not targets:
        return LiteratureDownloadResponse(
            downloaded_count=0,
            manual_needed_count=0,
            results=[],
            papers=manifest.papers,
        )

    update_stage_status(
        project_id, StageId.LITERATURE, StageStatus.RUNNING, f"Downloading {len(targets)} PDFs..."
    )
    await event_bus.publish(
        project_id,
        stage="literature",
        level="info",
        message=f"Downloading legal OA PDFs for {len(targets)} selected paper(s)...",
    )

    results = await batch_download_pdfs(targets, raw_pdfs_dir)
    saved = save_manifest_and_bibtex(project_id, manifest.papers)

    ok_cnt = sum(1 for r in results if r.status == PaperStatus.DOWNLOADED)
    manual_cnt = sum(1 for r in results if r.status == PaperStatus.MANUAL_PDF_NEEDED)

    await event_bus.publish(
        project_id,
        stage="literature",
        level="success" if ok_cnt > 0 else "warning",
        message=f"PDF acquisition finished: {ok_cnt} verified PDFs saved, {manual_cnt} require manual upload.",
    )

    return LiteratureDownloadResponse(
        downloaded_count=ok_cnt,
        manual_needed_count=manual_cnt,
        results=results,
        papers=saved.papers,
    )


async def upload_manual_pdf(project_id: str, citekey: str, raw_bytes: bytes) -> PaperRecord:
    if not is_valid_pdf_bytes(raw_bytes):
        raise HTTPException(
            status_code=400,
            detail="Uploaded file is not a valid PDF (missing %PDF- header or too small).",
        )
    manifest = load_manifest(project_id)
    paper = next((p for p in manifest.papers if p.citekey == citekey), None)
    if paper is None:
        raise HTTPException(status_code=404, detail=f"Paper '{citekey}' not found in manifest")

    raw_pdfs_dir = _lit_dir(project_id) / "raw_pdfs"
    raw_pdfs_dir.mkdir(parents=True, exist_ok=True)
    dest = raw_pdfs_dir / f"{citekey}.pdf"
    dest.write_bytes(raw_bytes)

    paper.pdf_local_path = f"raw_pdfs/{citekey}.pdf"
    paper.status = PaperStatus.DOWNLOADED
    save_manifest_and_bibtex(project_id, manifest.papers)

    await event_bus.publish(
        project_id,
        stage="literature",
        level="success",
        message=f"Uploaded verified PDF for [{citekey}] ({len(raw_bytes) // 1024} KB).",
    )
    return paper


async def import_bibtex(project_id: str, req: BibtexImportRequest) -> LiteratureSearchResponse:
    candidates = parse_bibtex_entries(req.bibtex_content)
    if not candidates:
        raise HTTPException(status_code=400, detail="No valid BibTeX entries found in input.")

    manifest = load_manifest(project_id)
    papers, added, merged, filtered = await deduplicate_and_verify(
        existing_papers=manifest.papers,
        candidates=candidates,
        verify_citations=req.verify_citations,
    )
    saved = save_manifest_and_bibtex(project_id, papers)

    await event_bus.publish(
        project_id,
        stage="literature",
        level="success",
        message=(
            f"Imported BibTeX: +{added} added, {merged} merged, {filtered} filtered "
            f"(from {len(candidates)} parsed entries)."
        ),
    )
    return LiteratureSearchResponse(
        added_count=added,
        merged_count=merged,
        filtered_count=filtered,
        source_reports=[],
        papers=saved.papers,
    )


async def remove_paper(project_id: str, citekey: str) -> LiteratureManifest:
    manifest = load_manifest(project_id)
    before = len(manifest.papers)
    remaining = [p for p in manifest.papers if p.citekey != citekey]
    if len(remaining) == before:
        raise HTTPException(status_code=404, detail=f"Paper '{citekey}' not found")

    pdf_file = _lit_dir(project_id) / "raw_pdfs" / f"{citekey}.pdf"
    if pdf_file.exists():
        pdf_file.unlink()

    saved = save_manifest_and_bibtex(project_id, remaining)
    await event_bus.publish(
        project_id,
        stage="literature",
        level="info",
        message=f"Removed paper [{citekey}] from manifest and references.bib.",
    )
    return saved


def read_bibtex_text(project_id: str) -> str:
    bib_file = _lit_dir(project_id) / "references.bib"
    if not bib_file.exists():
        return "% Empty bibliography\n"
    return bib_file.read_text(encoding="utf-8")
