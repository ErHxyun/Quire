from __future__ import annotations

from fastapi import APIRouter

from app.schemas.knowledge import (
    ExtractCardsRequest,
    ExtractCardsResponse,
    KnowledgeWorkspaceResponse,
    PaperCard,
    QueryKbRequest,
    QueryKbResponse,
    SaveMarkdownPayload,
    SynthesisOverview,
    SynthesizeKbRequest,
)
from app.services.knowledge import service

router = APIRouter(prefix="/api/projects/{project_id}/knowledge", tags=["knowledge"])


@router.get("", response_model=KnowledgeWorkspaceResponse)
async def api_get_knowledge(project_id: str) -> KnowledgeWorkspaceResponse:
    return await service.get_knowledge_workspace(project_id)


@router.post("/extract", response_model=ExtractCardsResponse)
async def api_extract_cards(project_id: str, payload: ExtractCardsRequest) -> ExtractCardsResponse:
    return await service.extract_cards_batch(project_id, payload)


@router.put("/cards/{citekey}", response_model=PaperCard)
async def api_save_card(project_id: str, citekey: str, payload: SaveMarkdownPayload) -> PaperCard:
    return await service.save_card_markdown(project_id, citekey, payload.markdown)


@router.post("/synthesize", response_model=SynthesisOverview)
async def api_synthesize_kb(project_id: str, payload: SynthesizeKbRequest) -> SynthesisOverview:
    return await service.run_synthesis(project_id, payload)


@router.put("/wiki", response_model=SynthesisOverview)
async def api_save_wiki(project_id: str, payload: SaveMarkdownPayload) -> SynthesisOverview:
    return await service.save_research_wiki(project_id, payload.markdown)


@router.post("/query", response_model=QueryKbResponse)
async def api_query_kb(project_id: str, payload: QueryKbRequest) -> QueryKbResponse:
    return await service.run_kb_query(project_id, payload)
