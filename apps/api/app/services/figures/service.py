from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException

from app.core.events import event_bus
from app.core.workspace import load_project, update_stage_status
from app.schemas.figures import (
    AfgStatus,
    CreateFigureRequest,
    FigureSpec,
    FigureStatus,
    FigureUpdateRequest,
    FigureWorkspaceResponse,
    GeneratePlotRequest,
    PreferReferenceRequest,
    QueryGalleryRequest,
    QueryGalleryResponse,
    RunVlmQaRequest,
)
from app.schemas.models import StageId, StageStatus
from app.services.figures.afg_bridge import (
    get_afg_profile_dir,
    get_afg_status,
    load_style_guide,
    query_gallery_references,
    record_preference,
    save_style_guide,
)
from app.services.figures.pdf_normalizer import normalize_figure_to_pdf
from app.services.figures.plotter import execute_plot_script, generate_plot_script
from app.services.figures.vlm_qa import run_vlm_visual_qa
from app.services.writing.service import (
    load_outline,
    load_template_profile,
    load_terminology_lock,
)

logger = logging.getLogger(__name__)


def _validate_id(raw: str, label: str = "figure_id") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw.strip()).strip("_")
    if not cleaned or len(cleaned) > 64:
        raise HTTPException(status_code=400, detail=f"Invalid {label}")
    return cleaned


def _figures_dir(project_id: str) -> Path:
    project = load_project(project_id)
    base = Path(project.workspace_path) / "06_figures"
    for sub in ("data", "bundles", "scripts", "rendered", "pdf"):
        (base / sub).mkdir(parents=True, exist_ok=True)
    return base


def _specs_file(project_id: str) -> Path:
    return _figures_dir(project_id) / "figure_specs.json"


def _template_widths(project_id: str) -> tuple[float, float]:
    tpl = load_template_profile(project_id)
    if tpl:
        return tpl.single_col_width_in, tpl.double_col_width_in
    return 3.33, 7.0


def load_figure_specs(project_id: str) -> list[FigureSpec]:
    sf = _specs_file(project_id)
    if sf.is_file():
        try:
            raw = json.loads(sf.read_text(encoding="utf-8"))
            return [FigureSpec.model_validate(item) for item in raw]
        except Exception as exc:  # noqa: BLE001
            logger.warning("Corrupt figure_specs.json: %s", exc)

    # Auto-seed from Stage 4 outline figure_slots if available
    outline = load_outline(project_id)
    single_w, double_w = _template_widths(project_id)
    if outline and outline.figure_slots:
        seeded: list[FigureSpec] = []
        for slot in outline.figure_slots:
            w = double_w if slot.column_span == "double" else single_w
            seeded.append(
                FigureSpec(
                    id=_validate_id(slot.id),
                    title=slot.title,
                    claim=slot.claim,
                    plot_type="multi_panel_figure" if slot.column_span == "double" else "bar_chart",
                    column_span=slot.column_span,
                    target_width_in=w,
                    section_id=slot.section_id or "04_experiments",
                    caption=f"{slot.title}. {slot.claim}".strip(),
                    updated_at=datetime.now(UTC),
                )
            )
        save_figure_specs(project_id, seeded)
        return seeded
    return []


def save_figure_specs(project_id: str, specs: list[FigureSpec]) -> None:
    _specs_file(project_id).write_text(
        json.dumps([s.model_dump(mode="json") for s in specs], indent=2),
        encoding="utf-8",
    )
    _sync_figures_stage(project_id, specs)


def _sync_figures_stage(project_id: str, specs: list[FigureSpec]) -> None:
    if not specs:
        update_stage_status(
            project_id, StageId.FIGURES, StageStatus.PENDING, "No figure specs defined yet"
        )
        return
    with_pdf = [s for s in specs if s.pdf_report is not None]
    qa_ok = [s for s in specs if s.status == FigureStatus.QA_PASSED]
    if len(qa_ok) == len(specs):
        update_stage_status(
            project_id,
            StageId.FIGURES,
            StageStatus.COMPLETED,
            f"All {len(qa_ok)}/{len(specs)} PDF figures passed visual QA",
        )
    elif with_pdf:
        update_stage_status(
            project_id,
            StageId.FIGURES,
            StageStatus.WAITING_HITL,
            f"{len(with_pdf)}/{len(specs)} PDFs normalized ({len(qa_ok)} QA passed)",
        )
    else:
        update_stage_status(
            project_id,
            StageId.FIGURES,
            StageStatus.PENDING,
            f"{len(specs)} figure spec(s) planned",
        )


def _find_spec(specs: list[FigureSpec], figure_id: str) -> tuple[int, FigureSpec]:
    for idx, s in enumerate(specs):
        if s.id == figure_id:
            return idx, s
    raise HTTPException(status_code=404, detail=f"Figure '{figure_id}' not found")


def get_figure_workspace(project_id: str) -> FigureWorkspaceResponse:
    load_project(project_id)
    fig_dir = _figures_dir(project_id)
    single_w, double_w = _template_widths(project_id)
    data_files = sorted(p.name for p in (fig_dir / "data").iterdir() if p.is_file())
    specs = load_figure_specs(project_id)
    return FigureWorkspaceResponse(
        afg_status=get_afg_status(),
        template_single_col_in=single_w,
        template_double_col_in=double_w,
        data_files=data_files,
        figures=specs,
    )


async def create_figure(project_id: str, req: CreateFigureRequest) -> FigureSpec:
    specs = load_figure_specs(project_id)
    fid = _validate_id(req.id)
    if any(s.id == fid for s in specs):
        raise HTTPException(status_code=409, detail=f"Figure '{fid}' already exists")
    single_w, double_w = _template_widths(project_id)
    width = double_w if req.column_span == "double" else single_w
    spec = FigureSpec(
        id=fid,
        title=req.title.strip(),
        claim=req.claim.strip(),
        plot_type=req.plot_type.strip() or "bar_chart",
        column_span=req.column_span,
        target_width_in=width,
        section_id=req.section_id.strip() or "04_experiments",
        caption=req.caption.strip() or f"{req.title.strip()}.",
        data_file=req.data_file,
        updated_at=datetime.now(UTC),
    )
    specs.append(spec)
    save_figure_specs(project_id, specs)
    await event_bus.publish(
        project_id,
        stage="figures",
        level="info",
        message=f"Added figure spec [{fid}] ({req.column_span}-col, {width}in).",
    )
    return spec


async def update_figure(project_id: str, figure_id: str, req: FigureUpdateRequest) -> FigureSpec:
    specs = load_figure_specs(project_id)
    idx, spec = _find_spec(specs, figure_id)
    single_w, double_w = _template_widths(project_id)
    if req.title is not None:
        spec.title = req.title.strip()
    if req.claim is not None:
        spec.claim = req.claim.strip()
    if req.plot_type is not None:
        spec.plot_type = req.plot_type.strip()
    if req.column_span is not None:
        spec.column_span = req.column_span
        spec.target_width_in = double_w if req.column_span == "double" else single_w
    if req.caption is not None:
        spec.caption = req.caption.strip()
    if req.data_file is not None:
        spec.data_file = req.data_file or None
    spec.updated_at = datetime.now(UTC)
    specs[idx] = spec
    save_figure_specs(project_id, specs)
    return spec


async def delete_figure(project_id: str, figure_id: str) -> list[FigureSpec]:
    specs = load_figure_specs(project_id)
    remaining = [s for s in specs if s.id != figure_id]
    if len(remaining) == len(specs):
        raise HTTPException(status_code=404, detail=f"Figure '{figure_id}' not found")
    save_figure_specs(project_id, remaining)
    return remaining


async def upload_data_file(project_id: str, filename: str, raw_bytes: bytes) -> list[str]:
    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(filename).name)
    if not safe_name:
        raise HTTPException(status_code=400, detail="Invalid data filename")
    data_dir = _figures_dir(project_id) / "data"
    (data_dir / safe_name).write_bytes(raw_bytes)
    await event_bus.publish(
        project_id,
        stage="figures",
        level="info",
        message=f"Uploaded dataset `06_figures/data/{safe_name}` ({len(raw_bytes)} B).",
    )
    return sorted(p.name for p in data_dir.iterdir() if p.is_file())


async def query_afg(project_id: str, req: QueryGalleryRequest) -> QueryGalleryResponse:
    load_project(project_id)
    res = query_gallery_references(task=req.task, plot_type=req.plot_type, limit=req.limit)
    await event_bus.publish(
        project_id,
        stage="figures",
        level="info",
        message=f"AgentFigureGallery returned {len(res.candidates)} reference(s) ({res.engine}).",
    )
    return res


async def prefer_afg(project_id: str, req: PreferReferenceRequest) -> AfgStatus:
    status = await record_preference(req)
    if req.figure_id and req.action in ("like", "select"):
        specs = load_figure_specs(project_id)
        for idx, s in enumerate(specs):
            if s.id == req.figure_id:
                if req.ref_id not in s.selected_ref_ids:
                    s.selected_ref_ids.append(req.ref_id)
                if s.status == FigureStatus.PLANNED:
                    s.status = FigureStatus.STYLE_SELECTED
                s.afg_session_id = req.session_id or s.afg_session_id
                s.updated_at = datetime.now(UTC)
                specs[idx] = s
                save_figure_specs(project_id, specs)
                break

    await event_bus.publish(
        project_id,
        stage="figures",
        level="success",
        message=f"Recorded AFG preference ({req.action} -> {req.ref_id}) and evolved LIVING_STYLE_GUIDE.md.",
    )
    return status


async def save_afg_style_guide(project_id: str, markdown: str) -> AfgStatus:
    load_project(project_id)
    save_style_guide(get_afg_profile_dir(), markdown)
    await event_bus.publish(
        project_id,
        stage="figures",
        level="info",
        message="Saved manual updates to LIVING_STYLE_GUIDE.md.",
    )
    return get_afg_status()


async def generate_and_render_figure(
    project_id: str, figure_id: str, req: GeneratePlotRequest
) -> FigureSpec:
    specs = load_figure_specs(project_id)
    _idx, spec = _find_spec(specs, figure_id)
    fig_dir = _figures_dir(project_id)

    data_csv = (fig_dir / "data" / spec.data_file) if spec.data_file else None
    style_guide = load_style_guide(get_afg_profile_dir())
    terminology = load_terminology_lock(project_id)

    await event_bus.publish(
        project_id,
        stage="figures",
        level="info",
        message=f"Generating Matplotlib script for [{spec.id}] ({spec.target_width_in}in)...",
    )
    code, engine = await generate_plot_script(
        spec=spec,
        data_csv_path=data_csv,
        style_guide_md=style_guide,
        terminology_lock=terminology,
        extra_instructions=req.extra_instructions,
        use_llm=req.use_llm,
    )
    return await execute_and_normalize_figure(project_id, figure_id, code, note_prefix=engine)


async def execute_and_normalize_figure(
    project_id: str,
    figure_id: str,
    script_code: str,
    note_prefix: str = "custom_script",
) -> FigureSpec:
    specs = load_figure_specs(project_id)
    idx, spec = _find_spec(specs, figure_id)
    fig_dir = _figures_dir(project_id)

    script_path = fig_dir / "scripts" / f"{spec.id}.py"
    script_path.write_text(script_code.replace("\r\n", "\n"), encoding="utf-8")

    raw_pdf = fig_dir / "rendered" / f"{spec.id}_raw.pdf"
    raw_png = fig_dir / "rendered" / f"{spec.id}_raw.png"
    for p in (raw_pdf, raw_png):
        if p.exists():
            p.unlink()

    data_csv = (fig_dir / "data" / spec.data_file) if spec.data_file else None
    try:
        produced_path, _ = await execute_plot_script(
            script_path=script_path,
            output_pdf_path=raw_pdf,
            output_png_path=raw_png,
            target_width_in=spec.target_width_in,
            data_csv_path=data_csv,
        )
        pdf_report = normalize_figure_to_pdf(
            source_path=produced_path,
            figure_id=spec.id,
            figures_dir=fig_dir,
            target_width_in=spec.target_width_in,
        )
    except Exception as exc:
        await event_bus.publish(
            project_id,
            stage="figures",
            level="error",
            message=f"[{spec.id}] Plot execution/normalization failed: {str(exc)[:220]}",
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    spec.script_path = f"scripts/{spec.id}.py"
    spec.script_code = script_code
    spec.pdf_report = pdf_report
    spec.status = FigureStatus.RENDERED
    spec.updated_at = datetime.now(UTC)
    specs[idx] = spec
    save_figure_specs(project_id, specs)

    await event_bus.publish(
        project_id,
        stage="figures",
        level="success",
        message=(
            f"[{spec.id}] Rendered via {note_prefix} -> {pdf_report.pdf_path} "
            f"({pdf_report.width_in}in × {pdf_report.height_in}in, "
            f"{'vector' if pdf_report.is_vector else f'converted from {pdf_report.source_format}'})."
        ),
    )
    return spec


async def upload_and_convert_figure_to_pdf(
    project_id: str,
    figure_id: str,
    filename: str,
    raw_bytes: bytes,
) -> FigureSpec:
    """
    Stage 6D direct upload & conversion gate:
    Accepts .png, .jpg, .jpeg, .webp, .svg, or .pdf (e.g. from AgentFigureGallery or external tool)
    and guarantees a tight-cropped Overleaf-ready `06_figures/pdf/{figure_id}.pdf`.
    """
    specs = load_figure_specs(project_id)
    idx, spec = _find_spec(specs, figure_id)
    fig_dir = _figures_dir(project_id)

    ext = Path(filename).suffix.lower()
    if ext not in {".pdf", ".svg", ".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported format '{ext}'. Upload .png, .jpg, .webp, .svg, or .pdf.",
        )

    raw_src = fig_dir / "rendered" / f"{spec.id}_uploaded{ext}"
    raw_src.write_bytes(raw_bytes)
    try:
        pdf_report = normalize_figure_to_pdf(
            source_path=raw_src,
            figure_id=spec.id,
            figures_dir=fig_dir,
            target_width_in=spec.target_width_in,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    spec.pdf_report = pdf_report
    spec.status = FigureStatus.RENDERED
    spec.updated_at = datetime.now(UTC)
    specs[idx] = spec
    save_figure_specs(project_id, specs)

    conv_note = (
        f"converted {pdf_report.source_format.upper()} -> PDF ({pdf_report.effective_dpi} DPI)"
        if pdf_report.converted_from_raster
        else f"validated vector {pdf_report.source_format.upper()} -> PDF"
    )
    await event_bus.publish(
        project_id,
        stage="figures",
        level="warning" if pdf_report.warnings else "success",
        message=f"[{spec.id}] Figure PDF Normalizer: {conv_note} -> {pdf_report.pdf_path}.",
    )
    return spec


async def run_figure_qa(project_id: str, figure_id: str, req: RunVlmQaRequest) -> FigureSpec:
    specs = load_figure_specs(project_id)
    idx, spec = _find_spec(specs, figure_id)
    if not spec.pdf_report:
        raise HTTPException(
            status_code=400,
            detail="Render or upload this figure first before running VLM visual QA.",
        )

    fig_dir = _figures_dir(project_id)
    preview_png = fig_dir / spec.pdf_report.preview_png_path
    terminology = load_terminology_lock(project_id)
    style_guide = load_style_guide(get_afg_profile_dir())

    report = await run_vlm_visual_qa(
        spec=spec,
        preview_png=preview_png,
        pdf_report=spec.pdf_report,
        terminology_lock=terminology,
        style_guide_md=style_guide,
        use_llm=req.use_llm,
    )
    spec.qa_report = report
    spec.status = FigureStatus.QA_PASSED if report.passed else FigureStatus.QA_NEEDS_FIX
    spec.updated_at = datetime.now(UTC)
    specs[idx] = spec
    save_figure_specs(project_id, specs)

    await event_bus.publish(
        project_id,
        stage="figures",
        level="success" if report.passed else "warning",
        message=(
            f"[{spec.id}] Visual QA ({report.model_used}): "
            f"{'PASSED' if report.passed else 'NEEDS FIX'} (score {report.score}/10)."
        ),
    )
    return spec


def get_figure_pdf_path(project_id: str, figure_id: str) -> Path:
    fid = _validate_id(figure_id)
    path = _figures_dir(project_id) / "pdf" / f"{fid}.pdf"
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"PDF not rendered yet for '{fid}'")
    return path


def get_figure_preview_png_path(project_id: str, figure_id: str) -> Path:
    fid = _validate_id(figure_id)
    path = _figures_dir(project_id) / "rendered" / f"{fid}_preview.png"
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"Preview PNG not found for '{fid}'")
    return path
