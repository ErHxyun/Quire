from __future__ import annotations

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse

from app.schemas.export import (
    BuildExportRequest,
    ExportBuildRecord,
    ExportMetadataConfig,
    ExportWorkspaceResponse,
    LatexCompileRequest,
    LatexCompileResponse,
    LatexStudioResponse,
    StudioFileContent,
    StudioFileWriteRequest,
    StudioSyncRequest,
)
from app.services.export import service, studio

router = APIRouter(prefix="/api/projects/{project_id}/export", tags=["export"])


@router.get("", response_model=ExportWorkspaceResponse)
async def api_get_export_workspace(project_id: str) -> ExportWorkspaceResponse:
    return service.get_export_workspace(project_id)


@router.put("/metadata", response_model=ExportWorkspaceResponse)
async def api_update_export_metadata(
    project_id: str, payload: ExportMetadataConfig
) -> ExportWorkspaceResponse:
    return await service.update_export_metadata(project_id, payload)


@router.post("/build", response_model=ExportBuildRecord)
async def api_build_overleaf_zip(project_id: str, payload: BuildExportRequest) -> ExportBuildRecord:
    return await service.create_overleaf_package(project_id, payload)


@router.get("/download/{zip_filename}")
async def api_download_overleaf_zip(project_id: str, zip_filename: str) -> FileResponse:
    path = service.get_export_zip_path(project_id, zip_filename)
    return FileResponse(
        path=path,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{path.name}"'},
    )


# --- Overleaf-Style Visual LaTeX Studio ---


@router.get("/studio", response_model=LatexStudioResponse)
async def api_get_latex_studio(project_id: str) -> LatexStudioResponse:
    return studio.get_studio_workspace(project_id)


@router.get("/studio/file", response_model=StudioFileContent)
async def api_read_studio_file(
    project_id: str, path: str = Query(..., min_length=1)
) -> StudioFileContent:
    return studio.read_studio_file(project_id, path)


@router.put("/studio/file", response_model=StudioFileContent)
async def api_write_studio_file(
    project_id: str, payload: StudioFileWriteRequest
) -> StudioFileContent:
    return studio.write_studio_file(project_id, payload)


@router.delete("/studio/file", response_model=LatexStudioResponse)
async def api_delete_studio_file(
    project_id: str, path: str = Query(..., min_length=1)
) -> LatexStudioResponse:
    return studio.delete_studio_file(project_id, path)


@router.post("/studio/sync", response_model=LatexStudioResponse)
async def api_sync_studio(
    project_id: str, payload: StudioSyncRequest
) -> LatexStudioResponse:
    return await studio.sync_studio_workspace(project_id, payload)


@router.post("/studio/compile", response_model=LatexCompileResponse)
async def api_compile_studio_pdf(
    project_id: str, payload: LatexCompileRequest
) -> LatexCompileResponse:
    return await studio.compile_studio_pdf(project_id, payload)


@router.get("/studio/pdf")
async def api_get_studio_pdf(
    project_id: str, download: bool = Query(default=False)
) -> FileResponse:
    path = studio.get_studio_pdf_path(project_id)
    disposition = "attachment" if download else "inline"
    return FileResponse(
        path=path,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'{disposition}; filename="{path.name}"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/studio/pack-zip", response_model=ExportBuildRecord)
async def api_pack_studio_zip(project_id: str) -> ExportBuildRecord:
    return await studio.pack_studio_zip(project_id)
