from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import PlainTextResponse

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
)
from app.services.literature import service

router = APIRouter(prefix="/api/projects/{project_id}/literature", tags=["literature"])


@router.get("", response_model=LiteratureManifest)
async def api_get_literature(project_id: str) -> LiteratureManifest:
    return service.load_manifest(project_id)


@router.post("/search", response_model=LiteratureSearchResponse)
async def api_search_literature(
    project_id: str, payload: LiteratureSearchRequest
) -> LiteratureSearchResponse:
    return await service.search_literature(project_id, payload)


@router.post("/triage", response_model=LiteratureTriageResponse)
async def api_triage_literature(
    project_id: str, payload: LiteratureTriageRequest
) -> LiteratureTriageResponse:
    return await service.triage_literature(project_id, payload)


@router.patch("/decisions", response_model=LiteratureManifest)
async def api_apply_decisions(
    project_id: str, payload: PaperDecisionsRequest
) -> LiteratureManifest:
    return await service.apply_decisions(project_id, payload)


@router.post("/download", response_model=LiteratureDownloadResponse)
async def api_download_pdfs(
    project_id: str, payload: LiteratureDownloadRequest
) -> LiteratureDownloadResponse:
    return await service.download_approved_pdfs(project_id, payload)


@router.post("/{citekey}/upload-pdf", response_model=PaperRecord)
async def api_upload_pdf(
    project_id: str, citekey: str, file: Annotated[UploadFile, File(...)]
) -> PaperRecord:
    raw = await file.read()
    return await service.upload_manual_pdf(project_id, citekey, raw)


@router.post("/import-bibtex", response_model=LiteratureSearchResponse)
async def api_import_bibtex(
    project_id: str, payload: BibtexImportRequest
) -> LiteratureSearchResponse:
    return await service.import_bibtex(project_id, payload)


@router.delete("/{citekey}", response_model=LiteratureManifest)
async def api_delete_paper(project_id: str, citekey: str) -> LiteratureManifest:
    return await service.remove_paper(project_id, citekey)


@router.get("/bibtex", response_class=PlainTextResponse)
async def api_export_bibtex(project_id: str) -> PlainTextResponse:
    content = service.read_bibtex_text(project_id)
    return PlainTextResponse(
        content=content,
        media_type="application/x-bibtex",
        headers={"Content-Disposition": 'attachment; filename="references.bib"'},
    )
