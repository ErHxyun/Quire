from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse

from app.schemas.export import (
    BuildExportRequest,
    ExportBuildRecord,
    ExportMetadataConfig,
    ExportWorkspaceResponse,
)
from app.services.export import service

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
