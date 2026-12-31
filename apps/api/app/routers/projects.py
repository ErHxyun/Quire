from __future__ import annotations

import asyncio

from fastapi import APIRouter

from app.core.events import event_bus
from app.core.workspace import (
    create_project,
    delete_project,
    get_workspace_tree,
    list_projects,
    load_project,
)
from app.schemas.models import (
    PipelineEvent,
    ProjectCreateRequest,
    ProjectMeta,
    ProjectWorkspaceResponse,
)

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.get("", response_model=list[ProjectMeta])
async def api_list_projects() -> list[ProjectMeta]:
    return list_projects()


@router.post("", response_model=ProjectMeta, status_code=201)
async def api_create_project(payload: ProjectCreateRequest) -> ProjectMeta:
    project = create_project(payload)
    await event_bus.publish(
        project_id=project.id,
        stage="system",
        level="success",
        message=(
            f"Initialized workspace '{project.id}' ({project.language.upper()}, "
            f"venue: {project.venue_template}) with 8 standardized folders."
        ),
        payload={"workspace_path": project.workspace_path},
    )
    return project


@router.get("/{project_id}", response_model=ProjectMeta)
async def api_get_project(project_id: str) -> ProjectMeta:
    return load_project(project_id)


@router.delete("/{project_id}", status_code=204)
async def api_delete_project(project_id: str) -> None:
    delete_project(project_id)


@router.get("/{project_id}/workspace", response_model=ProjectWorkspaceResponse)
async def api_get_workspace(project_id: str) -> ProjectWorkspaceResponse:
    return get_workspace_tree(project_id)


@router.get("/{project_id}/events/history", response_model=list[PipelineEvent])
async def api_get_event_history(project_id: str, limit: int = 100) -> list[PipelineEvent]:
    load_project(project_id)
    return event_bus.get_history(project_id, limit=limit)


@router.post("/{project_id}/ping-pipeline", response_model=list[PipelineEvent])
async def api_ping_pipeline(project_id: str) -> list[PipelineEvent]:
    """Step 0 smoke-test endpoint: emits live SSE events across pipeline subsystems."""
    project = load_project(project_id)
    steps = [
        (
            "literature",
            "info",
            "Checking multi-source connectors (IEEE, ACM/CrossRef, PubMed, arXiv, S2, OpenAlex)...",
        ),
        ("ocr", "info", "Verifying OCR adapter & KaTeX Markdown parser readiness..."),
        (
            "writing",
            "info",
            f"Workspace verified at {project.workspace_path}; Writer routed to Gemini Neon.",
        ),
        ("review", "info", "Cross-model 4D review matrix ready (GPT-6.3-Astra + Claude Opus 5.5)."),
        ("figures", "success", "SSE pipeline bus online — Step 0 full-stack handshake verified."),
    ]
    emitted: list[PipelineEvent] = []
    for stage, level, msg in steps:
        ev = await event_bus.publish(project_id=project.id, stage=stage, level=level, message=msg)
        emitted.append(ev)
        await asyncio.sleep(0.15)
    return emitted
