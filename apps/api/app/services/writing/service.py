from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

import yaml
from fastapi import HTTPException

from app.core.events import event_bus
from app.core.workspace import load_project, update_stage_status
from app.schemas.models import StageId, StageStatus
from app.schemas.writing import (
    AddParagraphRequest,
    CardReferenceBrief,
    DraftOutline,
    DraftParagraphRequest,
    DraftParagraphResponse,
    GenerateOutlineRequest,
    ParagraphItem,
    ParagraphStatus,
    SaveParagraphRequest,
    SavePromptsRequest,
    SectionOutline,
    TemplatePresetRequest,
    TemplateProfile,
    TemplateProfileUpdateRequest,
    TerminologyLock,
    WritingWorkspaceResponse,
)
from app.services.knowledge.service import _kb_dir, _load_all_cards, _load_synthesis
from app.services.literature.service import load_manifest
from app.services.writing.drafter import (
    assemble_manuscript_tex,
    assemble_section_tex,
    count_latex_words,
    draft_single_paragraph,
    lint_latex_paragraph,
)
from app.services.writing.planner import (
    generate_paragraph_outline,
    render_outline_markdown,
    seed_terminology_from_glossary,
)
from app.services.writing.template_parser import (
    build_preset_profile,
    extract_and_parse_template_zip,
    list_template_presets,
)

logger = logging.getLogger(__name__)


def _template_dir(project_id: str) -> Path:
    project = load_project(project_id)
    path = Path(project.workspace_path) / "00_template"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _draft_dir(project_id: str) -> Path:
    project = load_project(project_id)
    path = Path(project.workspace_path) / "04_draft"
    (path / "sections").mkdir(parents=True, exist_ok=True)
    return path


def load_template_profile(project_id: str) -> TemplateProfile | None:
    prof_file = _template_dir(project_id) / "template_profile.json"
    if not prof_file.is_file():
        return None
    try:
        return TemplateProfile.model_validate_json(prof_file.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Corrupt template_profile.json: %s", exc)
        return None


def _save_template_profile(project_id: str, profile: TemplateProfile) -> TemplateProfile:
    prof_file = _template_dir(project_id) / "template_profile.json"
    prof_file.write_text(profile.model_dump_json(indent=2), encoding="utf-8")
    update_stage_status(
        project_id,
        StageId.TEMPLATE,
        StageStatus.COMPLETED if profile.confirmed else StageStatus.WAITING_HITL,
        f"{profile.name} ({profile.columns}-col, {profile.single_col_width_in}in, {profile.citation_command})",
    )
    return profile


def load_terminology_lock(project_id: str) -> TerminologyLock:
    lock_file = _draft_dir(project_id) / "terminology_lock.yaml"
    if not lock_file.is_file():
        return TerminologyLock()
    try:
        raw = yaml.safe_load(lock_file.read_text(encoding="utf-8")) or {}
        return TerminologyLock.model_validate(raw)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not parse terminology_lock.yaml: %s", exc)
        return TerminologyLock()


def save_terminology_lock(project_id: str, lock: TerminologyLock) -> TerminologyLock:
    lock_file = _draft_dir(project_id) / "terminology_lock.yaml"
    lock_file.write_text(
        yaml.safe_dump(lock.model_dump(), sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return lock


def load_outline(project_id: str) -> DraftOutline | None:
    outline_file = _draft_dir(project_id) / "outline.json"
    if not outline_file.is_file():
        return None
    try:
        return DraftOutline.model_validate_json(outline_file.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Corrupt outline.json: %s", exc)
        return None


def _persist_outline_and_tex(
    project_id: str,
    outline: DraftOutline,
) -> str:
    project = load_project(project_id)
    draft_dir = _draft_dir(project_id)
    template = load_template_profile(project_id)

    outline.updated_at = datetime.now(UTC)
    (draft_dir / "outline.json").write_text(outline.model_dump_json(indent=2), encoding="utf-8")
    (draft_dir / "outline_and_storyline.md").write_text(
        render_outline_markdown(outline, template),
        encoding="utf-8",
    )

    sections_dir = draft_dir / "sections"
    sections_dir.mkdir(parents=True, exist_ok=True)
    for sec in outline.sections:
        (sections_dir / f"{sec.id}.tex").write_text(
            assemble_section_tex(sec),
            encoding="utf-8",
        )

    manuscript_tex = assemble_manuscript_tex(project.title, template, outline)
    (draft_dir / "manuscript_v1.tex").write_text(manuscript_tex, encoding="utf-8")

    total_p = sum(len(s.paragraphs) for s in outline.sections)
    drafted_p = sum(1 for s in outline.sections for p in s.paragraphs if p.latex_text.strip())
    if not outline.approved:
        update_stage_status(
            project_id,
            StageId.WRITING,
            StageStatus.WAITING_HITL,
            f"Outline ready ({total_p} paragraphs) — awaiting HITL Gate 2 approval",
        )
    elif drafted_p >= total_p > 0:
        update_stage_status(
            project_id,
            StageId.WRITING,
            StageStatus.COMPLETED,
            f"All {drafted_p}/{total_p} paragraphs drafted into LaTeX",
        )
    else:
        update_stage_status(
            project_id,
            StageId.WRITING,
            StageStatus.RUNNING if drafted_p > 0 else StageStatus.PENDING,
            f"{drafted_p}/{total_p} paragraphs drafted",
        )
    return manuscript_tex


def _find_paragraph(
    outline: DraftOutline, paragraph_id: str
) -> tuple[SectionOutline, ParagraphItem]:
    for sec in outline.sections:
        for p in sec.paragraphs:
            if p.id == paragraph_id:
                return sec, p
    raise HTTPException(status_code=404, detail=f"Paragraph '{paragraph_id}' not found in outline")


def get_writing_workspace(project_id: str) -> WritingWorkspaceResponse:
    load_project(project_id)
    draft_dir = _draft_dir(project_id)
    kb_dir = _kb_dir(project_id)

    prompt_file = draft_dir / "writing_prompt.md"
    exp_file = draft_dir / "experiment_notes.md"
    manuscript_file = draft_dir / "manuscript_v1.tex"

    cards = _load_all_cards(kb_dir)
    synthesis = _load_synthesis(kb_dir)

    briefs = [
        CardReferenceBrief(
            citekey=c.citekey,
            title=c.title,
            year=c.year,
            venue=c.venue,
            core_innovations=c.core_innovations[:3],
            key_findings=c.key_findings[:3],
            relevance_sections=c.relevance_sections,
        )
        for c in cards
    ]

    return WritingWorkspaceResponse(
        template_profile=load_template_profile(project_id),
        template_presets=list_template_presets(),
        writing_prompt_md=prompt_file.read_text(encoding="utf-8") if prompt_file.is_file() else "",
        experiment_notes_md=exp_file.read_text(encoding="utf-8") if exp_file.is_file() else "",
        terminology_lock=load_terminology_lock(project_id),
        outline=load_outline(project_id),
        glossary_candidates=[g.model_dump() for g in synthesis.glossary_candidates],
        available_cards=briefs,
        manuscript_tex=manuscript_file.read_text(encoding="utf-8")
        if manuscript_file.is_file()
        else "",
    )


async def upload_template_zip(project_id: str, raw_bytes: bytes) -> TemplateProfile:
    load_project(project_id)
    profile = extract_and_parse_template_zip(_template_dir(project_id), raw_bytes)
    saved = _save_template_profile(project_id, profile)
    await event_bus.publish(
        project_id,
        stage="template",
        level="success",
        message=(
            f"Parsed uploaded Overleaf template '{saved.name}': class={saved.document_class}, "
            f"{saved.columns}-col ({saved.single_col_width_in}in / {saved.double_col_width_in}in), "
            f"cite={saved.citation_command}, {len(saved.uploaded_files)} file(s)."
        ),
    )
    return saved


async def select_template_preset(project_id: str, req: TemplatePresetRequest) -> TemplateProfile:
    load_project(project_id)
    profile = build_preset_profile(req.preset_id)
    saved = _save_template_profile(project_id, profile)
    await event_bus.publish(
        project_id,
        stage="template",
        level="success",
        message=(
            f"Applied venue preset '{saved.name}': {saved.columns}-col "
            f"({saved.single_col_width_in}in / {saved.double_col_width_in}in), cite={saved.citation_command}."
        ),
    )
    return saved


async def update_template_profile(
    project_id: str, req: TemplateProfileUpdateRequest
) -> TemplateProfile:
    current = load_template_profile(project_id)
    if current is None:
        raise HTTPException(
            status_code=400,
            detail="No template profile initialized yet — upload a ZIP or pick a venue preset first.",
        )
    data = req.model_dump(exclude_none=True)
    updated = current.model_copy(update={**data, "updated_at": datetime.now(UTC)})
    saved = _save_template_profile(project_id, updated)
    await event_bus.publish(
        project_id,
        stage="template",
        level="info",
        message=f"Updated template_profile.json ({saved.name}).",
    )
    return saved


async def save_prompts(project_id: str, req: SavePromptsRequest) -> WritingWorkspaceResponse:
    draft_dir = _draft_dir(project_id)
    (draft_dir / "writing_prompt.md").write_text(
        req.writing_prompt_md.replace("\r\n", "\n"), encoding="utf-8"
    )
    (draft_dir / "experiment_notes.md").write_text(
        req.experiment_notes_md.replace("\r\n", "\n"), encoding="utf-8"
    )
    await event_bus.publish(
        project_id,
        stage="writing",
        level="info",
        message="Saved writing_prompt.md and experiment_notes.md.",
    )
    return get_writing_workspace(project_id)


async def update_terminology(project_id: str, lock: TerminologyLock) -> TerminologyLock:
    saved = save_terminology_lock(project_id, lock)
    await event_bus.publish(
        project_id,
        stage="writing",
        level="info",
        message=(
            f"Updated terminology_lock.yaml ({len(saved.canonical_terms)} locked terms, "
            f"{len(saved.symbols)} symbols)."
        ),
    )
    return saved


async def create_outline(project_id: str, req: GenerateOutlineRequest) -> WritingWorkspaceResponse:
    project = load_project(project_id)
    template = load_template_profile(project_id)
    if template is None:
        raise HTTPException(
            status_code=400,
            detail="Pre-Writing Gate: Upload or select a LaTeX conference template in W4.0 before outlining.",
        )

    draft_dir = _draft_dir(project_id)
    kb_dir = _kb_dir(project_id)
    prompt_md = (
        (draft_dir / "writing_prompt.md").read_text(encoding="utf-8")
        if (draft_dir / "writing_prompt.md").is_file()
        else ""
    )
    exp_md = (
        (draft_dir / "experiment_notes.md").read_text(encoding="utf-8")
        if (draft_dir / "experiment_notes.md").is_file()
        else ""
    )
    cards = _load_all_cards(kb_dir)
    synthesis = _load_synthesis(kb_dir)

    await event_bus.publish(
        project_id,
        stage="writing",
        level="info",
        message=(
            f"Generating paragraph-by-paragraph outline for '{template.name}' "
            f"using {len(cards)} KB card(s)..."
        ),
    )

    outline, engine_used = await generate_paragraph_outline(
        project_title=project.title,
        project_topic=project.topic,
        template=template,
        writing_prompt_md=prompt_md,
        experiment_notes_md=exp_md,
        cards=cards,
        use_llm=req.use_llm,
    )

    # Seed terminology lock from Stage 3 glossary candidates without overwriting existing entries
    seeded_lock = seed_terminology_from_glossary(
        load_terminology_lock(project_id),
        synthesis.glossary_candidates,
    )
    save_terminology_lock(project_id, seeded_lock)
    _persist_outline_and_tex(project_id, outline)

    total_p = sum(len(s.paragraphs) for s in outline.sections)
    await event_bus.publish(
        project_id,
        stage="writing",
        level="success",
        message=(
            f"Paragraph outline generated via {engine_used}: {len(outline.sections)} sections, "
            f"{total_p} individual paragraphs, {len(outline.figure_slots)} figure slots. "
            "Review & approve HITL Gate 2 before paragraph-by-paragraph drafting."
        ),
    )
    return get_writing_workspace(project_id)


async def save_outline(project_id: str, outline: DraftOutline) -> WritingWorkspaceResponse:
    _persist_outline_and_tex(project_id, outline)
    await event_bus.publish(
        project_id,
        stage="writing",
        level="success" if outline.approved else "info",
        message=(
            "HITL Gate 2 approved — ready for paragraph-by-paragraph drafting."
            if outline.approved
            else "Saved outline & paragraph plan updates."
        ),
    )
    return get_writing_workspace(project_id)


async def add_paragraph(project_id: str, req: AddParagraphRequest) -> DraftOutline:
    outline = load_outline(project_id)
    if outline is None:
        raise HTTPException(status_code=400, detail="Generate an outline first.")
    section = next((s for s in outline.sections if s.id == req.section_id), None)
    if section is None:
        raise HTTPException(status_code=404, detail=f"Section '{req.section_id}' not found.")

    next_order = max((p.order for p in section.paragraphs), default=0) + 1
    pid = f"{section.id}_p{next_order}_{uuid.uuid4().hex[:4]}"
    section.paragraphs.append(
        ParagraphItem(
            id=pid,
            section_id=section.id,
            order=next_order,
            goal=req.goal.strip(),
            target_words=req.target_words,
            assigned_citekeys=req.assigned_citekeys,
            figure_slot=req.figure_slot,
            user_notes=req.user_notes.strip(),
            status=ParagraphStatus.PLANNED,
        )
    )
    _persist_outline_and_tex(project_id, outline)
    return outline


async def draft_one_paragraph(
    project_id: str,
    paragraph_id: str,
    req: DraftParagraphRequest,
) -> DraftParagraphResponse:
    project = load_project(project_id)
    template = load_template_profile(project_id)
    if template is None:
        raise HTTPException(
            status_code=400,
            detail="Pre-Writing Gate: Upload or select a LaTeX template in W4.0 before drafting.",
        )

    outline = load_outline(project_id)
    if outline is None:
        raise HTTPException(status_code=400, detail="Generate a paragraph outline first.")
    if not outline.approved and not req.allow_unapproved_outline:
        raise HTTPException(
            status_code=400,
            detail="HITL Gate 2: Approve the outline & terminology lock first (or pass allow_unapproved_outline=true).",
        )

    section, paragraph = _find_paragraph(outline, paragraph_id)
    draft_dir = _draft_dir(project_id)
    prompt_md = (
        (draft_dir / "writing_prompt.md").read_text(encoding="utf-8")
        if (draft_dir / "writing_prompt.md").is_file()
        else ""
    )
    exp_md = (
        (draft_dir / "experiment_notes.md").read_text(encoding="utf-8")
        if (draft_dir / "experiment_notes.md").is_file()
        else ""
    )
    terminology = load_terminology_lock(project_id)
    cards = _load_all_cards(_kb_dir(project_id))
    cards_by_key = {c.citekey: c for c in cards}
    manifest = load_manifest(project_id)
    valid_citekeys = {p.citekey for p in manifest.papers}

    await event_bus.publish(
        project_id,
        stage="writing",
        level="info",
        message=f"Drafting single paragraph [{paragraph.id}] ({section.title})...",
    )

    updated_p = await draft_single_paragraph(
        project_title=project.title,
        project_topic=project.topic,
        language=project.language,
        template=template,
        writing_prompt_md=prompt_md,
        experiment_notes_md=exp_md,
        terminology_lock=terminology,
        outline=outline,
        section=section,
        paragraph=paragraph,
        cards_by_key=cards_by_key,
        valid_citekeys=valid_citekeys,
        steering_note=req.steering_note,
        use_llm=req.use_llm,
    )

    # Replace in outline
    for i, item in enumerate(section.paragraphs):
        if item.id == paragraph_id:
            section.paragraphs[i] = updated_p
            break

    manuscript_tex = _persist_outline_and_tex(project_id, outline)
    section_tex = assemble_section_tex(section)

    warn_note = (
        f" ({len(updated_p.lint_warnings)} pre-lint warning(s))"
        if updated_p.lint_warnings
        else " (clean)"
    )
    await event_bus.publish(
        project_id,
        stage="writing",
        level="warning" if updated_p.lint_warnings else "success",
        message=(
            f"[{updated_p.id}] Drafted {updated_p.word_count} words via "
            f"{updated_p.model_used}{warn_note}."
        ),
    )

    return DraftParagraphResponse(
        paragraph=updated_p,
        section_tex=section_tex,
        manuscript_tex=manuscript_tex,
    )


async def draft_next_paragraph(
    project_id: str, req: DraftParagraphRequest
) -> DraftParagraphResponse:
    """Find and draft strictly ONE next un-drafted paragraph following recommended academic order."""
    outline = load_outline(project_id)
    if outline is None:
        raise HTTPException(status_code=400, detail="Generate a paragraph outline first.")

    ordered_sections = sorted(outline.sections, key=lambda s: s.writing_order)
    for sec in ordered_sections:
        for p in sorted(sec.paragraphs, key=lambda x: x.order):
            if not p.latex_text.strip():
                return await draft_one_paragraph(project_id, p.id, req)

    raise HTTPException(
        status_code=400, detail="All paragraphs in the outline are already drafted."
    )


async def save_paragraph_edits(
    project_id: str, paragraph_id: str, req: SaveParagraphRequest
) -> DraftParagraphResponse:
    outline = load_outline(project_id)
    if outline is None:
        raise HTTPException(status_code=404, detail="Outline not found.")

    section, paragraph = _find_paragraph(outline, paragraph_id)
    terminology = load_terminology_lock(project_id)
    manifest = load_manifest(project_id)
    valid_citekeys = {p.citekey for p in manifest.papers}

    if req.goal is not None:
        paragraph.goal = req.goal.strip()
    if req.target_words is not None:
        paragraph.target_words = req.target_words
    if req.assigned_citekeys is not None:
        paragraph.assigned_citekeys = req.assigned_citekeys
    if req.figure_slot is not None:
        paragraph.figure_slot = req.figure_slot or None
    if req.user_notes is not None:
        paragraph.user_notes = req.user_notes.strip()
    if req.latex_text is not None:
        paragraph.latex_text = req.latex_text.replace("\r\n", "\n").strip()
        paragraph.word_count = count_latex_words(paragraph.latex_text)
        paragraph.lint_warnings = lint_latex_paragraph(
            paragraph.latex_text, valid_citekeys, terminology
        )
        paragraph.status = req.status or ParagraphStatus.EDITED
    elif req.status is not None:
        paragraph.status = req.status
    paragraph.updated_at = datetime.now(UTC)

    manuscript_tex = _persist_outline_and_tex(project_id, outline)
    section_tex = assemble_section_tex(section)

    await event_bus.publish(
        project_id,
        stage="writing",
        level="info",
        message=f"[{paragraph.id}] Saved paragraph update ({paragraph.word_count} words, status={paragraph.status.value}).",
    )
    return DraftParagraphResponse(
        paragraph=paragraph,
        section_tex=section_tex,
        manuscript_tex=manuscript_tex,
    )
