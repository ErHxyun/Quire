from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse

from app.schemas.ocr import (
    OcrDocumentDetail,
    OcrDocumentSummary,
    OcrRunRequest,
    OcrRunResponse,
    OcrSaveMarkdownRequest,
)
from app.services.ocr import service

router = APIRouter(prefix="/api/projects/{project_id}/ocr", tags=["ocr"])


@router.get("", response_model=list[OcrDocumentSummary])
async def api_list_ocr_documents(project_id: str) -> list[OcrDocumentSummary]:
    return service.list_ocr_documents(project_id)


@router.post("/run", response_model=OcrRunResponse)
async def api_run_ocr(project_id: str, payload: OcrRunRequest) -> OcrRunResponse:
    return await service.run_ocr_batch(project_id, payload)


@router.get("/{citekey}", response_model=OcrDocumentDetail)
async def api_get_ocr_document(project_id: str, citekey: str) -> OcrDocumentDetail:
    return service.get_ocr_document(project_id, citekey)


@router.put("/{citekey}/markdown", response_model=OcrDocumentDetail)
async def api_save_markdown(
    project_id: str, citekey: str, payload: OcrSaveMarkdownRequest
) -> OcrDocumentDetail:
    return await service.save_edited_markdown(project_id, citekey, payload.markdown)


@router.get("/{citekey}/pdf")
async def api_get_source_pdf(project_id: str, citekey: str) -> FileResponse:
    pdf_path = service.get_pdf_file_path(project_id, citekey)
    return FileResponse(
        path=pdf_path,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{pdf_path.name}"'},
    )


@router.get("/{citekey}/images/{filename}")
async def api_get_extracted_image(project_id: str, citekey: str, filename: str) -> FileResponse:
    img_path = service.get_extracted_image_path(project_id, citekey, filename)
    return FileResponse(path=img_path)
