from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from app.schemas.figures import (
    AfgStatus,
    CreateFigureRequest,
    ExecutePlotScriptRequest,
    FigureSpec,
    FigureUpdateRequest,
    FigureWorkspaceResponse,
    GeneratePlotRequest,
    PreferReferenceRequest,
    QueryGalleryRequest,
    QueryGalleryResponse,
    RunVlmQaRequest,
    SaveStyleGuideRequest,
)
from app.services.figures import service
from app.services.figures.afg_bridge import resolve_afg_preview_path

router = APIRouter(prefix="/api/projects/{project_id}/figures", tags=["figures"])


@router.get("", response_model=FigureWorkspaceResponse)
async def api_get_figures_workspace(project_id: str) -> FigureWorkspaceResponse:
    return service.get_figure_workspace(project_id)


@router.post("", response_model=FigureSpec, status_code=201)
async def api_create_figure(project_id: str, payload: CreateFigureRequest) -> FigureSpec:
    return await service.create_figure(project_id, payload)


@router.put("/{figure_id}", response_model=FigureSpec)
async def api_update_figure(
    project_id: str, figure_id: str, payload: FigureUpdateRequest
) -> FigureSpec:
    return await service.update_figure(project_id, figure_id, payload)


@router.delete("/{figure_id}", response_model=list[FigureSpec])
async def api_delete_figure(project_id: str, figure_id: str) -> list[FigureSpec]:
    return await service.delete_figure(project_id, figure_id)


@router.post("/data/upload", response_model=list[str])
async def api_upload_data_csv(project_id: str, file: Annotated[UploadFile, File(...)]) -> list[str]:
    raw = await file.read()
    return await service.upload_data_file(project_id, file.filename or "data.csv", raw)


# --- AgentFigureGallery Embedded Gallery & Taste Memory ---


@router.post("/gallery/query", response_model=QueryGalleryResponse)
async def api_query_gallery(project_id: str, payload: QueryGalleryRequest) -> QueryGalleryResponse:
    return await service.query_afg(project_id, payload)


@router.post("/gallery/prefer", response_model=AfgStatus)
async def api_prefer_gallery(project_id: str, payload: PreferReferenceRequest) -> AfgStatus:
    return await service.prefer_afg(project_id, payload)


@router.put("/gallery/style-guide", response_model=AfgStatus)
async def api_save_style_guide(project_id: str, payload: SaveStyleGuideRequest) -> AfgStatus:
    return await service.save_afg_style_guide(project_id, payload.markdown)


@router.get("/gallery/preview")
async def api_get_afg_preview(project_id: str, path: Annotated[str, Query(...)]) -> FileResponse:
    resolved = resolve_afg_preview_path(path)
    if resolved is None:
        raise HTTPException(status_code=404, detail="AFG reference preview not found")
    return FileResponse(path=resolved)


# --- Code Generation, Execution, PNG/JPG -> PDF Normalization & VLM Visual QA ---


@router.post("/{figure_id}/generate", response_model=FigureSpec)
async def api_generate_and_render(
    project_id: str, figure_id: str, payload: GeneratePlotRequest
) -> FigureSpec:
    return await service.generate_and_render_figure(project_id, figure_id, payload)


@router.post("/{figure_id}/execute", response_model=FigureSpec)
async def api_execute_script(
    project_id: str, figure_id: str, payload: ExecutePlotScriptRequest
) -> FigureSpec:
    return await service.execute_and_normalize_figure(
        project_id, figure_id, payload.script_code, note_prefix="manual_script"
    )


@router.post("/{figure_id}/upload-image", response_model=FigureSpec)
async def api_upload_and_convert_to_pdf(
    project_id: str, figure_id: str, file: Annotated[UploadFile, File(...)]
) -> FigureSpec:
    raw = await file.read()
    return await service.upload_and_convert_figure_to_pdf(
        project_id, figure_id, file.filename or "figure.png", raw
    )


@router.post("/{figure_id}/qa", response_model=FigureSpec)
async def api_run_vlm_qa(project_id: str, figure_id: str, payload: RunVlmQaRequest) -> FigureSpec:
    return await service.run_figure_qa(project_id, figure_id, payload)


@router.get("/{figure_id}/pdf")
async def api_download_figure_pdf(project_id: str, figure_id: str) -> FileResponse:
    pdf_path = service.get_figure_pdf_path(project_id, figure_id)
    return FileResponse(
        path=pdf_path,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{pdf_path.name}"'},
    )


@router.get("/{figure_id}/preview.png")
async def api_get_figure_preview(project_id: str, figure_id: str) -> FileResponse:
    png_path = service.get_figure_preview_png_path(project_id, figure_id)
    return FileResponse(path=png_path, media_type="image/png")
