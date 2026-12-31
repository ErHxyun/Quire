from __future__ import annotations

from fastapi import APIRouter

from app.schemas.review import (
    ApplyPatchesRequest,
    ApplyPatchesResponse,
    IssueDecisionRequest,
    ReviewRound,
    ReviewWorkspaceResponse,
    RunReviewRequest,
)
from app.services.review import service

router = APIRouter(prefix="/api/projects/{project_id}/review", tags=["review"])


@router.get("", response_model=ReviewWorkspaceResponse)
async def api_get_review_workspace(project_id: str) -> ReviewWorkspaceResponse:
    return service.get_review_workspace(project_id)


@router.post("/run", response_model=ReviewRound)
async def api_run_review(project_id: str, payload: RunReviewRequest) -> ReviewRound:
    return await service.run_review_round(project_id, payload)


@router.patch("/rounds/{round_number}/issues/{issue_id}", response_model=ReviewRound)
async def api_update_issue_decision(
    project_id: str,
    round_number: int,
    issue_id: str,
    payload: IssueDecisionRequest,
) -> ReviewRound:
    return await service.update_issue_decision(project_id, round_number, issue_id, payload)


@router.post("/rounds/{round_number}/apply", response_model=ApplyPatchesResponse)
async def api_apply_round_patches(
    project_id: str,
    round_number: int,
    payload: ApplyPatchesRequest,
) -> ApplyPatchesResponse:
    return await service.apply_round_patches(project_id, round_number, payload)
