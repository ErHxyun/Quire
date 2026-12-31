from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, UploadFile

from app.schemas.writing import (
    AddParagraphRequest,
    DraftOutline,
    DraftParagraphRequest,
    DraftParagraphResponse,
    GenerateOutlineRequest,
    SaveParagraphRequest,
    SavePromptsRequest,
    TemplatePresetRequest,
    TemplateProfile,
    TemplateProfileUpdateRequest,
    TerminologyLock,
    WritingWorkspaceResponse,
)
from app.services.writing import service

router = APIRouter(prefix="/api/projects/{project_id}/writing", tags=["writing"])


@router.get("", response_model=WritingWorkspaceResponse)
async def api_get_writing_workspace(project_id: str) -> WritingWorkspaceResponse:
    return service.get_writing_workspace(project_id)


# --- Stage 4.0: Pre-Writing LaTeX Venue Template Gate ---


@router.post("/template/upload", response_model=TemplateProfile)
async def api_upload_template_zip(
    project_id: str, file: Annotated[UploadFile, File(...)]
) -> TemplateProfile:
    raw = await file.read()
    return await service.upload_template_zip(project_id, raw)


@router.post("/template/preset", response_model=TemplateProfile)
async def api_select_template_preset(
    project_id: str, payload: TemplatePresetRequest
) -> TemplateProfile:
    return await service.select_template_preset(project_id, payload)


@router.put("/template/profile", response_model=TemplateProfile)
async def api_update_template_profile(
    project_id: str, payload: TemplateProfileUpdateRequest
) -> TemplateProfile:
    return await service.update_template_profile(project_id, payload)


# --- Stage 4A: Prompts, Terminology Lock & Paragraph Outline ---


@router.put("/prompt", response_model=WritingWorkspaceResponse)
async def api_save_prompts(
    project_id: str, payload: SavePromptsRequest
) -> WritingWorkspaceResponse:
    return await service.save_prompts(project_id, payload)


@router.put("/terminology", response_model=TerminologyLock)
async def api_update_terminology(project_id: str, payload: TerminologyLock) -> TerminologyLock:
    return await service.update_terminology(project_id, payload)


@router.post("/outline/generate", response_model=WritingWorkspaceResponse)
async def api_generate_outline(
    project_id: str, payload: GenerateOutlineRequest
) -> WritingWorkspaceResponse:
    return await service.create_outline(project_id, payload)


@router.put("/outline", response_model=WritingWorkspaceResponse)
async def api_save_outline(project_id: str, payload: DraftOutline) -> WritingWorkspaceResponse:
    return await service.save_outline(project_id, payload)


@router.post("/paragraphs", response_model=DraftOutline)
async def api_add_paragraph(project_id: str, payload: AddParagraphRequest) -> DraftOutline:
    return await service.add_paragraph(project_id, payload)


# --- Stage 4B: Strict Paragraph-by-Paragraph Drafting ---


@router.post("/paragraphs/draft-next", response_model=DraftParagraphResponse)
async def api_draft_next_paragraph(
    project_id: str, payload: DraftParagraphRequest
) -> DraftParagraphResponse:
    return await service.draft_next_paragraph(project_id, payload)


@router.post("/paragraphs/{paragraph_id}/draft", response_model=DraftParagraphResponse)
async def api_draft_single_paragraph(
    project_id: str, paragraph_id: str, payload: DraftParagraphRequest
) -> DraftParagraphResponse:
    return await service.draft_one_paragraph(project_id, paragraph_id, payload)


@router.put("/paragraphs/{paragraph_id}", response_model=DraftParagraphResponse)
async def api_save_paragraph(
    project_id: str, paragraph_id: str, payload: SaveParagraphRequest
) -> DraftParagraphResponse:
    return await service.save_paragraph_edits(project_id, paragraph_id, payload)
