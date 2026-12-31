from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from fastapi import HTTPException

from app.core.events import event_bus
from app.core.workspace import load_project, update_stage_status
from app.schemas.export import (
    AuthorMetadata,
    BuildExportRequest,
    ExportBuildRecord,
    ExportMetadataConfig,
    ExportWorkspaceResponse,
)
from app.schemas.models import StageId, StageStatus
from app.services.export.packager import (
    build_overleaf_zip,
    detect_latex_compiler,
    render_overleaf_main_tex,
    run_preflight_checks,
)
from app.services.figures.service import load_figure_specs
from app.services.literature.service import load_manifest, read_bibtex_text
from app.services.review.service import _load_rounds
from app.services.writing.service import load_outline, load_template_profile

logger = logging.getLogger(__name__)


def _export_dir(project_id: str) -> Path:
    project = load_project(project_id)
    path = Path(project.workspace_path) / "07_export"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_export_metadata(project_id: str) -> ExportMetadataConfig:
    project = load_project(project_id)
    meta_file = _export_dir(project_id) / "export_metadata.json"
    if meta_file.is_file():
        try:
            return ExportMetadataConfig.model_validate_json(meta_file.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Corrupt export_metadata.json: %s", exc)
    return ExportMetadataConfig(
        title=project.title,
        authors=[AuthorMetadata(name="First Author", affiliation="Department / University")],
        keywords=[kw.strip() for kw in project.topic.split(",")[:4] if kw.strip()],
    )


def save_export_metadata(project_id: str, cfg: ExportMetadataConfig) -> ExportMetadataConfig:
    meta_file = _export_dir(project_id) / "export_metadata.json"
    meta_file.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
    return cfg


def _load_builds(project_id: str) -> list[ExportBuildRecord]:
    builds_file = _export_dir(project_id) / "builds.json"
    if not builds_file.is_file():
        return []
    try:
        raw = json.loads(builds_file.read_text(encoding="utf-8"))
        records = [ExportBuildRecord.model_validate(item) for item in raw]
        records.sort(key=lambda r: r.created_at, reverse=True)
        return records
    except Exception as exc:  # noqa: BLE001
        logger.warning("Corrupt builds.json: %s", exc)
        return []


def _save_builds(project_id: str, builds: list[ExportBuildRecord]) -> None:
    (_export_dir(project_id) / "builds.json").write_text(
        json.dumps([b.model_dump(mode="json") for b in builds], indent=2),
        encoding="utf-8",
    )


def get_export_workspace(project_id: str) -> ExportWorkspaceResponse:
    project = load_project(project_id)
    ws_dir = Path(project.workspace_path)
    metadata = load_export_metadata(project_id)
    template = load_template_profile(project_id)
    outline = load_outline(project_id)
    manifest = load_manifest(project_id)
    bib_keys = {p.citekey for p in manifest.papers}
    figures = load_figure_specs(project_id)
    rounds = _load_rounds(project_id)
    latest_review = rounds[-1] if rounds else None

    checks, passed = run_preflight_checks(
        template=template,
        outline=outline,
        bib_keys=bib_keys,
        figures=figures,
        figures_dir=ws_dir / "06_figures",
        latest_review=latest_review,
    )
    main_tex = render_overleaf_main_tex(metadata, template, outline)

    return ExportWorkspaceResponse(
        metadata=metadata,
        preflight_checks=checks,
        preflight_passed=passed,
        main_tex_preview=main_tex,
        builds=_load_builds(project_id),
        latex_compiler_available=detect_latex_compiler(),
    )


async def update_export_metadata(
    project_id: str, cfg: ExportMetadataConfig
) -> ExportWorkspaceResponse:
    save_export_metadata(project_id, cfg)
    await event_bus.publish(
        project_id,
        stage="export",
        level="info",
        message="Saved Overleaf submission metadata (authors, keywords, anonymity).",
    )
    return get_export_workspace(project_id)


async def create_overleaf_package(project_id: str, req: BuildExportRequest) -> ExportBuildRecord:
    project = load_project(project_id)
    ws_dir = Path(project.workspace_path)
    metadata = load_export_metadata(project_id)
    template = load_template_profile(project_id)
    outline = load_outline(project_id)
    manifest = load_manifest(project_id)
    bib_keys = {p.citekey for p in manifest.papers}
    bib_text = read_bibtex_text(project_id)
    figures = load_figure_specs(project_id)
    rounds = _load_rounds(project_id)
    latest_review = rounds[-1] if rounds else None

    _checks, passed = run_preflight_checks(
        template=template,
        outline=outline,
        bib_keys=bib_keys,
        figures=figures,
        figures_dir=ws_dir / "06_figures",
        latest_review=latest_review,
    )

    update_stage_status(project_id, StageId.EXPORT, StageStatus.RUNNING, "Packing Overleaf ZIP...")
    await event_bus.publish(
        project_id,
        stage="export",
        level="info",
        message="Assembling Overleaf-ready LaTeX package (main.tex + sections + PDF figures + references.bib)...",
    )

    record = await build_overleaf_zip(
        workspace_dir=ws_dir,
        metadata=metadata,
        template=template,
        outline=outline,
        figures=figures,
        bib_text=bib_text,
        latest_review=latest_review,
        preflight_passed=passed,
        run_compiler_check=req.run_compiler_check,
    )

    builds = _load_builds(project_id)
    builds.insert(0, record)
    _save_builds(project_id, builds[:20])

    update_stage_status(
        project_id,
        StageId.EXPORT,
        StageStatus.COMPLETED if record.preflight_passed else StageStatus.WAITING_HITL,
        f"Built {record.zip_filename} ({record.section_count} secs, {record.figure_pdf_count} PDFs)",
    )
    await event_bus.publish(
        project_id,
        stage="export",
        level="success" if record.preflight_passed else "warning",
        message=(
            f"Overleaf package ready: {record.zip_filename} ({record.zip_size_kb} KB, "
            f"{len(record.files_in_zip)} files, preflight={'PASSED' if record.preflight_passed else 'WARNINGS'})."
        ),
    )
    return record


def get_export_zip_path(project_id: str, zip_filename: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9._-]{5,120}\.zip", zip_filename) or ".." in zip_filename:
        raise HTTPException(status_code=400, detail="Invalid export filename")
    root = _export_dir(project_id).resolve()
    target = (root / zip_filename).resolve()
    if root not in target.parents or not target.is_file():
        raise HTTPException(status_code=404, detail=f"Export archive '{zip_filename}' not found")
    return target
