from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path

import yaml
from fastapi import HTTPException

from app.core.config import get_setting
from app.core.events import event_bus
from app.core.workspace import load_project, update_stage_status
from app.schemas.knowledge import (
    EvidenceItem,
    ExtractCardsRequest,
    ExtractCardsResponse,
    GlossaryCandidate,
    KnowledgePaperStatus,
    KnowledgeWorkspaceResponse,
    PaperCard,
    QueryKbRequest,
    QueryKbResponse,
    ReaderEngine,
    SynthesisOverview,
    SynthesizeKbRequest,
)
from app.schemas.models import StageId, StageStatus
from app.services.knowledge.extractor import extract_single_paper_card
from app.services.knowledge.notebooklm_bridge import get_notebooklm_status, load_nlm_state
from app.services.knowledge.synthesizer import query_knowledge_base, synthesize_knowledge_base
from app.services.literature.service import load_manifest

logger = logging.getLogger(__name__)


def _kb_dir(project_id: str) -> Path:
    project = load_project(project_id)
    path = Path(project.workspace_path) / "03_knowledge_base"
    (path / "cards").mkdir(parents=True, exist_ok=True)
    (path / "synthesis").mkdir(parents=True, exist_ok=True)
    return path


def _parsed_md_path(project_id: str, citekey: str) -> Path | None:
    project = load_project(project_id)
    base = Path(project.workspace_path) / "02_parsed_md" / citekey
    # Prefer clean references-stripped body.md over full paper.md
    if (base / "body.md").is_file():
        return base / "body.md"
    if (base / "paper.md").is_file():
        return base / "paper.md"
    return None


def _validate_citekey(citekey: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9._-]{1,120}", citekey) or ".." in citekey:
        raise HTTPException(status_code=400, detail="Invalid citekey")
    return citekey


def _load_card(kb_dir: Path, citekey: str) -> PaperCard | None:
    json_path = kb_dir / "cards" / f"{citekey}.json"
    if not json_path.is_file():
        return None
    try:
        card = PaperCard.model_validate_json(json_path.read_text(encoding="utf-8"))
        md_path = kb_dir / "cards" / f"{citekey}.md"
        if md_path.is_file():
            card.markdown = md_path.read_text(encoding="utf-8")
        return card
    except Exception as exc:  # noqa: BLE001
        logger.warning("Corrupt paper card %s: %s", json_path, exc)
        return None


def _save_card(kb_dir: Path, card: PaperCard) -> None:
    cards_dir = kb_dir / "cards"
    cards_dir.mkdir(parents=True, exist_ok=True)
    (cards_dir / f"{card.citekey}.md").write_text(card.markdown, encoding="utf-8")
    (cards_dir / f"{card.citekey}.json").write_text(
        card.model_dump_json(indent=2), encoding="utf-8"
    )


def _load_all_cards(kb_dir: Path) -> list[PaperCard]:
    cards_dir = kb_dir / "cards"
    if not cards_dir.is_dir():
        return []
    cards: list[PaperCard] = []
    for json_file in sorted(cards_dir.glob("*.json")):
        c = _load_card(kb_dir, json_file.stem)
        if c is not None:
            cards.append(c)
    cards.sort(key=lambda c: (-(c.year or 0), c.citekey))
    return cards


def _load_synthesis(kb_dir: Path) -> SynthesisOverview:
    synth_dir = kb_dir / "synthesis"
    matrix_file = synth_dir / "comparison_matrix.md"
    gaps_file = synth_dir / "research_gaps.md"
    ev_file = synth_dir / "claim_evidence_map.json"
    gloss_file = kb_dir / "glossary_candidates.yaml"
    wiki_file = kb_dir / "research_wiki.md"

    evidence_items: list[EvidenceItem] = []
    if ev_file.is_file():
        try:
            raw = json.loads(ev_file.read_text(encoding="utf-8"))
            evidence_items = [EvidenceItem.model_validate(item) for item in raw]
        except Exception as exc:  # noqa: BLE001
            logger.warning("Skipping corrupt evidence map %s: %s", ev_file, exc)

    glossary: list[GlossaryCandidate] = []
    if gloss_file.is_file():
        try:
            raw_y = yaml.safe_load(gloss_file.read_text(encoding="utf-8")) or {}
            glossary = [GlossaryCandidate.model_validate(g) for g in raw_y.get("candidates", [])]
        except Exception as exc:  # noqa: BLE001
            logger.warning("Skipping corrupt glossary file %s: %s", gloss_file, exc)

    updated_at: datetime | None = None
    if matrix_file.is_file():
        updated_at = datetime.fromtimestamp(matrix_file.stat().st_mtime, tz=UTC)

    return SynthesisOverview(
        comparison_matrix_md=matrix_file.read_text(encoding="utf-8")
        if matrix_file.is_file()
        else "",
        research_gaps_md=gaps_file.read_text(encoding="utf-8") if gaps_file.is_file() else "",
        claim_evidence_map=evidence_items,
        glossary_candidates=glossary,
        research_wiki_md=wiki_file.read_text(encoding="utf-8") if wiki_file.is_file() else "",
        updated_at=updated_at,
    )


def _sync_kb_stage(project_id: str, total_parsed: int, card_count: int, has_matrix: bool) -> None:
    if total_parsed == 0:
        update_stage_status(
            project_id,
            StageId.KNOWLEDGE,
            StageStatus.PENDING,
            "Waiting for OCR Markdown files from W2",
        )
    elif card_count >= total_parsed and has_matrix:
        update_stage_status(
            project_id,
            StageId.KNOWLEDGE,
            StageStatus.COMPLETED,
            f"{card_count} reading cards + cross-paper synthesis ready",
        )
    else:
        update_stage_status(
            project_id,
            StageId.KNOWLEDGE,
            StageStatus.PENDING,
            f"{card_count}/{total_parsed} cards extracted",
        )


async def get_knowledge_workspace(project_id: str) -> KnowledgeWorkspaceResponse:
    kb_dir = _kb_dir(project_id)
    manifest = load_manifest(project_id)
    nlm_status = await get_notebooklm_status(kb_dir)
    nlm_state = load_nlm_state(kb_dir)
    synced_sources = nlm_state.get("synced_sources") or {}

    cards = _load_all_cards(kb_dir)
    card_map = {c.citekey: c for c in cards}

    paper_statuses: list[KnowledgePaperStatus] = []
    for paper in manifest.papers:
        md_path = _parsed_md_path(project_id, paper.citekey)
        card = card_map.get(paper.citekey)
        if md_path is None and card is None:
            continue
        paper_statuses.append(
            KnowledgePaperStatus(
                citekey=paper.citekey,
                title=paper.title,
                year=paper.year,
                venue=paper.venue,
                has_parsed_md=md_path is not None,
                has_card=card is not None,
                reader_engine_used=card.reader_engine_used if card else None,
                innovation_count=len(card.core_innovations) if card else 0,
                evidence_count=len(card.evidence) if card else 0,
                synced_to_notebooklm=paper.citekey in synced_sources,
            )
        )

    synthesis = _load_synthesis(kb_dir)
    return KnowledgeWorkspaceResponse(
        notebooklm_status=nlm_status,
        papers=paper_statuses,
        cards=cards,
        synthesis=synthesis,
    )


async def extract_cards_batch(project_id: str, req: ExtractCardsRequest) -> ExtractCardsResponse:
    project = load_project(project_id)
    manifest = load_manifest(project_id)
    kb_dir = _kb_dir(project_id)

    configured_raw = get_setting("READER_ENGINE") or ReaderEngine.NOTEBOOKLM_BRIDGE.value
    try:
        default_engine = ReaderEngine(configured_raw)
    except ValueError:
        default_engine = ReaderEngine.NOTEBOOKLM_BRIDGE
    engine = req.engine or default_engine

    target_set = set(req.citekeys) if req.citekeys else None
    queue = []
    for paper in manifest.papers:
        if target_set is not None and paper.citekey not in target_set:
            continue
        md_path = _parsed_md_path(project_id, paper.citekey)
        if md_path is None:
            continue
        if not req.force and _load_card(kb_dir, paper.citekey) is not None:
            continue
        queue.append((paper, md_path))

    if not queue:
        return ExtractCardsResponse(
            processed_count=0,
            succeeded_count=0,
            failed_count=0,
            cards=_load_all_cards(kb_dir),
        )

    update_stage_status(
        project_id,
        StageId.KNOWLEDGE,
        StageStatus.RUNNING,
        f"Extracting {len(queue)} isolated paper card(s) via {engine.value}...",
    )
    await event_bus.publish(
        project_id,
        stage="knowledge",
        level="info",
        message=f"Starting isolated per-paper synthesis for {len(queue)} paper(s) via {engine.value}...",
    )

    succeeded = 0
    failed = 0
    for paper, md_path in queue:
        try:
            card = await extract_single_paper_card(
                kb_dir=kb_dir,
                project_title=project.title,
                project_topic=project.topic,
                paper=paper,
                source_md_path=md_path,
                engine=engine,
                allow_fallback=req.allow_fallback,
            )
            _save_card(kb_dir, card)
            succeeded += 1
            verified_ev = sum(1 for e in card.evidence if e.quote_verified_in_source)
            await event_bus.publish(
                project_id,
                stage="knowledge",
                level="success",
                message=(
                    f"[@{paper.citekey}] Card saved ({card.reader_engine_used}): "
                    f"{len(card.core_innovations)} innovations, {verified_ev}/{len(card.evidence)} verified quotes."
                ),
            )
        except Exception as exc:  # noqa: BLE001
            failed += 1
            logger.warning("Card extraction failed for %s: %s", paper.citekey, exc)
            await event_bus.publish(
                project_id,
                stage="knowledge",
                level="error",
                message=f"[@{paper.citekey}] Card extraction failed: {str(exc)[:180]}",
            )

    all_cards = _load_all_cards(kb_dir)
    total_parsed = sum(
        1 for p in manifest.papers if _parsed_md_path(project_id, p.citekey) is not None
    )
    has_matrix = (kb_dir / "synthesis" / "comparison_matrix.md").is_file()
    _sync_kb_stage(project_id, total_parsed, len(all_cards), has_matrix)

    return ExtractCardsResponse(
        processed_count=len(queue),
        succeeded_count=succeeded,
        failed_count=failed,
        cards=all_cards,
    )


async def save_card_markdown(project_id: str, citekey: str, markdown: str) -> PaperCard:
    safe_key = _validate_citekey(citekey)
    kb_dir = _kb_dir(project_id)
    card = _load_card(kb_dir, safe_key)
    if card is None:
        raise HTTPException(status_code=404, detail=f"Reading card '{safe_key}' not found")
    card.markdown = markdown.replace("\r\n", "\n").strip() + "\n"
    _save_card(kb_dir, card)
    await event_bus.publish(
        project_id,
        stage="knowledge",
        level="info",
        message=f"Saved manual edits to 03_knowledge_base/cards/{safe_key}.md.",
    )
    return card


async def run_synthesis(project_id: str, req: SynthesizeKbRequest) -> SynthesisOverview:
    project = load_project(project_id)
    manifest = load_manifest(project_id)
    kb_dir = _kb_dir(project_id)
    cards = _load_all_cards(kb_dir)
    if not cards:
        raise HTTPException(
            status_code=400,
            detail="Extract at least one per-paper reading card before synthesizing.",
        )

    await event_bus.publish(
        project_id,
        stage="knowledge",
        level="info",
        message=f"Building Layer B synthesis (matrix, gaps, evidence map, glossary) from {len(cards)} card(s)...",
    )
    overview, engine_used = await synthesize_knowledge_base(
        kb_dir=kb_dir,
        project_topic=project.topic,
        cards=cards,
        use_llm=req.use_llm,
    )

    total_parsed = sum(
        1 for p in manifest.papers if _parsed_md_path(project_id, p.citekey) is not None
    )
    _sync_kb_stage(project_id, total_parsed, len(cards), True)

    await event_bus.publish(
        project_id,
        stage="knowledge",
        level="success",
        message=(
            f"Layer B Knowledge Base synthesized ({engine_used}): "
            f"{len(overview.claim_evidence_map)} evidence quotes, "
            f"{len(overview.glossary_candidates)} glossary candidates."
        ),
    )
    return overview


async def save_research_wiki(project_id: str, markdown: str) -> SynthesisOverview:
    kb_dir = _kb_dir(project_id)
    wiki_file = kb_dir / "research_wiki.md"
    wiki_file.write_text(markdown.replace("\r\n", "\n").strip() + "\n", encoding="utf-8")
    await event_bus.publish(
        project_id,
        stage="knowledge",
        level="info",
        message="Saved updates to persistent 03_knowledge_base/research_wiki.md.",
    )
    return _load_synthesis(kb_dir)


async def run_kb_query(project_id: str, req: QueryKbRequest) -> QueryKbResponse:
    kb_dir = _kb_dir(project_id)
    cards = _load_all_cards(kb_dir)
    if req.citekeys:
        wanted = set(req.citekeys)
        cards = [c for c in cards if c.citekey in wanted]
    return await query_knowledge_base(
        kb_dir=kb_dir,
        question=req.question,
        cards=cards,
        use_notebooklm=req.use_notebooklm,
    )
