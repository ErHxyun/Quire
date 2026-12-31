from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from app.core.config import get_setting
from app.core.llm_client import LlmConfigurationError, extract_json_object, generate_text
from app.schemas.knowledge import GlossaryCandidate, PaperCard
from app.schemas.writing import (
    DraftOutline,
    FigureSlotPlan,
    ParagraphItem,
    ParagraphStatus,
    SectionOutline,
    TemplateProfile,
    TerminologyLock,
    TermRule,
)

logger = logging.getLogger(__name__)

OUTLINE_SYSTEM = (
    "You are a senior academic paper architect. Break the manuscript into granular, "
    "paragraph-by-paragraph writing plans so each paragraph can be drafted independently with "
    "strict narrative progression. Cite ONLY citekeys provided in the verified list. Output STRICT JSON only."
)


def render_outline_markdown(outline: DraftOutline, template: TemplateProfile | None) -> str:
    lines = [
        "# Paragraph-Level Outline & Storyline",
        "",
        f"- **Template**: `{template.name if template else 'Not selected'}`",
        f"- **HITL Gate 2 Approved**: `{outline.approved}`",
        "",
        "## Core Storyline",
        outline.storyline_summary or "_Pending._",
        "",
        "## Core Contributions",
        *([f"- {c}" for c in outline.core_contributions] or ["- _Pending._"]),
        "",
        "## Planned Figure Slots (Feed into Stage 6)",
    ]
    for fig in outline.figure_slots:
        lines.append(
            f"- **`{fig.id}`** (`{fig.column_span}`-column, `{fig.section_id}`): {fig.title} — {fig.claim}"
        )

    lines.append("")
    for sec in outline.sections:
        lines.append(f"## {sec.title} (`{sec.id}`, writing order #{sec.writing_order})")
        for p in sec.paragraphs:
            cites = ", ".join(f"`@{ck}`" for ck in p.assigned_citekeys) or "none"
            fig_tag = f" | Fig: `{p.figure_slot}`" if p.figure_slot else ""
            lines.append(
                f"- **`{p.id}`** [{p.status.value}, ~{p.target_words}w, cites: {cites}{fig_tag}]: {p.goal}"
            )
        lines.append("")
    return "\n".join(lines)


def _deterministic_outline(
    project_title: str,
    project_topic: str,
    cards: list[PaperCard],
    template: TemplateProfile,
) -> DraftOutline:
    citekeys = [c.citekey for c in cards]

    def _pick(start: int, count: int) -> list[str]:
        if not citekeys:
            return []
        return [citekeys[(start + i) % len(citekeys)] for i in range(min(count, len(citekeys)))]

    sections = [
        SectionOutline(
            id="00_abstract",
            title="Abstract",
            latex_heading="% Abstract environment",
            writing_order=7,
            paragraphs=[
                ParagraphItem(
                    id="abs_p1",
                    section_id="00_abstract",
                    order=1,
                    goal=(
                        f"Summarize the core motivation, gap in existing work on {project_topic}, "
                        "our proposed approach, headline quantitative improvements, and takeaway impact."
                    ),
                    target_words=180,
                    assigned_citekeys=[],
                )
            ],
        ),
        SectionOutline(
            id="01_introduction",
            title="Introduction",
            latex_heading=r"\section{Introduction}",
            writing_order=3,
            paragraphs=[
                ParagraphItem(
                    id="sec1_p1",
                    section_id="01_introduction",
                    order=1,
                    goal=f"Establish the broad significance and practical context of {project_topic}.",
                    target_words=150,
                    assigned_citekeys=_pick(0, 2),
                ),
                ParagraphItem(
                    id="sec1_p2",
                    section_id="01_introduction",
                    order=2,
                    goal="Articulate the concrete technical gap and failure modes in prior approaches.",
                    target_words=160,
                    assigned_citekeys=_pick(1, 3),
                ),
                ParagraphItem(
                    id="sec1_p3",
                    section_id="01_introduction",
                    order=3,
                    goal=f"Introduce our key insight and overview of '{project_title}', referencing Fig. 1.",
                    target_words=160,
                    assigned_citekeys=_pick(0, 1),
                    figure_slot="fig1_overview",
                ),
                ParagraphItem(
                    id="sec1_p4",
                    section_id="01_introduction",
                    order=4,
                    goal="Enumerate the 3 concrete contributions and summarize main empirical gains.",
                    target_words=140,
                    assigned_citekeys=[],
                ),
            ],
        ),
        SectionOutline(
            id="02_related_work",
            title="Related Work",
            latex_heading=r"\section{Related Work}",
            writing_order=4,
            paragraphs=[
                ParagraphItem(
                    id="sec2_p1",
                    section_id="02_related_work",
                    order=1,
                    goal="Synthesize the first thematic cluster of prior work and compare core methodologies.",
                    target_words=170,
                    assigned_citekeys=_pick(0, 3),
                ),
                ParagraphItem(
                    id="sec2_p2",
                    section_id="02_related_work",
                    order=2,
                    goal="Contrast remaining baselines and explicitly position how our design resolves their limitations.",
                    target_words=170,
                    assigned_citekeys=_pick(2, 3),
                ),
            ],
        ),
        SectionOutline(
            id="03_methodology",
            title="Methodology",
            latex_heading=r"\section{Methodology}",
            writing_order=1,
            paragraphs=[
                ParagraphItem(
                    id="sec3_p1",
                    section_id="03_methodology",
                    order=1,
                    goal="Define the formal problem formulation, mathematical notation, and input-output specification.",
                    target_words=160,
                    assigned_citekeys=[],
                ),
                ParagraphItem(
                    id="sec3_p2",
                    section_id="03_methodology",
                    order=2,
                    goal="Detail the core algorithmic/architectural mechanism and design rationale (Fig. 1).",
                    target_words=180,
                    assigned_citekeys=_pick(0, 2),
                    figure_slot="fig1_overview",
                ),
                ParagraphItem(
                    id="sec3_p3",
                    section_id="03_methodology",
                    order=3,
                    goal="Explain verification/regularization safeguards, implementation workflow, and complexity.",
                    target_words=160,
                    assigned_citekeys=_pick(1, 2),
                ),
            ],
        ),
        SectionOutline(
            id="04_experiments",
            title="Experiments",
            latex_heading=r"\section{Experiments}",
            writing_order=2,
            paragraphs=[
                ParagraphItem(
                    id="sec4_p1",
                    section_id="04_experiments",
                    order=1,
                    goal="Describe datasets, evaluation benchmarks, competing baselines, and metric definitions.",
                    target_words=160,
                    assigned_citekeys=_pick(0, 3),
                ),
                ParagraphItem(
                    id="sec4_p2",
                    section_id="04_experiments",
                    order=2,
                    goal="Report main quantitative comparisons against baselines and highlight key gains (Fig. 2).",
                    target_words=180,
                    assigned_citekeys=_pick(0, 2),
                    figure_slot="fig2_main_results",
                ),
                ParagraphItem(
                    id="sec4_p3",
                    section_id="04_experiments",
                    order=3,
                    goal="Present ablation studies and sensitivity analysis isolating each component's effect.",
                    target_words=160,
                    assigned_citekeys=[],
                    figure_slot="fig3_ablation",
                ),
            ],
        ),
        SectionOutline(
            id="05_discussion",
            title="Discussion & Limitations",
            latex_heading=r"\section{Discussion and Limitations}",
            writing_order=5,
            paragraphs=[
                ParagraphItem(
                    id="sec5_p1",
                    section_id="05_discussion",
                    order=1,
                    goal="Discuss practical implications, edge cases, failure modes, and honest limitations.",
                    target_words=160,
                    assigned_citekeys=_pick(1, 2),
                )
            ],
        ),
        SectionOutline(
            id="06_conclusion",
            title="Conclusion",
            latex_heading=r"\section{Conclusion}",
            writing_order=6,
            paragraphs=[
                ParagraphItem(
                    id="sec6_p1",
                    section_id="06_conclusion",
                    order=1,
                    goal="Concisely recap the verified findings and outline concrete directions for future work.",
                    target_words=120,
                    assigned_citekeys=[],
                )
            ],
        ),
    ]

    figure_slots = [
        FigureSlotPlan(
            id="fig1_overview",
            title="System Architecture Overview",
            claim="End-to-end workflow and data-contract flow across modules.",
            column_span="double" if template.columns == 2 else "single",
            section_id="03_methodology",
        ),
        FigureSlotPlan(
            id="fig2_main_results",
            title="Main Quantitative Benchmark Comparison",
            claim="Performance comparison against strong baselines across primary metrics.",
            column_span="single",
            section_id="04_experiments",
        ),
        FigureSlotPlan(
            id="fig3_ablation",
            title="Component Ablation Analysis",
            claim="Contribution of each module to overall accuracy and consistency.",
            column_span="single",
            section_id="04_experiments",
        ),
    ]

    return DraftOutline(
        storyline_summary=(
            f"This paper addresses key limitations in {project_topic} by introducing '{project_title}', "
            f"formatted for {template.name} ({template.page_limit}-page limit, ~{template.target_word_budget} words)."
        ),
        core_contributions=[
            f"A principled formulation addressing the verified literature gaps in {project_topic}.",
            "A modular, verifiable pipeline design that enforces terminology and citation fidelity.",
            "Comprehensive empirical validation demonstrating consistent gains over prior baselines.",
        ],
        figure_slots=figure_slots,
        sections=sections,
        approved=False,
        updated_at=datetime.now(UTC),
    )


def seed_terminology_from_glossary(
    existing: TerminologyLock,
    glossary: list[GlossaryCandidate],
) -> TerminologyLock:
    updated = existing.model_copy(deep=True)
    known = {t.preferred.lower() for t in updated.canonical_terms}
    for cand in glossary[:8]:
        if cand.term.lower() not in known:
            updated.canonical_terms.append(
                TermRule(
                    concept=f"Domain term (cited in {', '.join(cand.citekeys[:3])})",
                    preferred=cand.term,
                    first_use_expand=cand.term.isupper() and len(cand.term) <= 6,
                    forbidden_variants=[],
                )
            )
            known.add(cand.term.lower())
    return updated


async def generate_paragraph_outline(
    project_title: str,
    project_topic: str,
    template: TemplateProfile,
    writing_prompt_md: str,
    experiment_notes_md: str,
    cards: list[PaperCard],
    use_llm: bool = True,
) -> tuple[DraftOutline, str]:
    """Generate a granular paragraph-by-paragraph outline using Gemini Neon (with offline fallback)."""
    valid_citekeys = {c.citekey for c in cards}

    if use_llm:
        writer_model = f"gemini:{get_setting('WRITER_MODEL') or 'gemini-neon'}"
        compact_cards = [
            {
                "citekey": c.citekey,
                "title": c.title,
                "year": c.year,
                "gap": c.research_gap,
                "innovations": c.core_innovations[:2],
                "findings": c.key_findings[:2],
                "sections": c.relevance_sections,
            }
            for c in cards[:30]
        ]
        prompt = f"""Plan a PARAGRAPH-BY-PARAGRAPH academic paper outline for:
Title: {project_title}
Topic: {project_topic}
Target Venue Template: {template.name} (document_class={template.document_class}, columns={template.columns}, page_limit={template.page_limit}, word_budget={template.target_word_budget}, citation_cmd={template.citation_command}, required_blocks={template.required_blocks})

User's Custom Writing Prompt (writing_prompt.md):
{writing_prompt_md[:6000]}

User's Experiment Notes & Results:
{experiment_notes_md[:4000] or "(Not yet provided)"}

Verified Literature Cards (ONLY use citekeys from this exact list):
{json.dumps(compact_cards, ensure_ascii=False)}

Return ONLY a valid JSON object matching:
{{
  "storyline_summary": "2-3 sentence narrative arc",
  "core_contributions": ["Contribution 1", "Contribution 2", "Contribution 3"],
  "figure_slots": [
    {{"id": "fig1_overview", "title": "...", "claim": "...", "column_span": "double", "section_id": "03_methodology"}}
  ],
  "sections": [
    {{
      "id": "00_abstract",
      "title": "Abstract",
      "latex_heading": "% Abstract environment",
      "writing_order": 7,
      "paragraphs": [
        {{
          "id": "abs_p1",
          "goal": "Exact argument of this single paragraph",
          "target_words": 180,
          "assigned_citekeys": [],
          "figure_slot": null
        }}
      ]
    }}
  ]
}}
Ensure every section has 1 to 5 focused paragraphs (120-200 words each) so the manuscript can be written strictly ONE PARAGRAPH AT A TIME.
"""
        try:
            raw, model_label = await generate_text(
                prompt=prompt,
                system_prompt=OUTLINE_SYSTEM,
                model_spec=writer_model,
                temperature=0.2,
                max_tokens=4096,
            )
            data = extract_json_object(raw)
            outline = _parse_outline_json(data, valid_citekeys)
            if outline.sections:
                return outline, f"llm:{model_label}"
        except (LlmConfigurationError, ValueError, KeyError) as exc:
            logger.info("Outline generator falling back to deterministic planner: %s", exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Outline LLM call failed; falling back to deterministic planner: %s", exc
            )

    return (
        _deterministic_outline(project_title, project_topic, cards, template),
        "deterministic-outline-fallback",
    )


def _parse_outline_json(data: dict[str, Any], valid_citekeys: set[str]) -> DraftOutline:
    sections: list[SectionOutline] = []
    seen_pids: set[str] = set()

    for s_idx, raw_sec in enumerate(data.get("sections") or [], start=1):
        sec_id = str(raw_sec.get("id") or f"0{s_idx}_section").strip()
        title = str(raw_sec.get("title") or f"Section {s_idx}").strip()
        heading = str(raw_sec.get("latex_heading") or rf"\section{{{title}}}").strip()
        writing_order = int(raw_sec.get("writing_order") or s_idx)

        paragraphs: list[ParagraphItem] = []
        for p_idx, raw_p in enumerate(raw_sec.get("paragraphs") or [], start=1):
            pid = str(raw_p.get("id") or f"{sec_id}_p{p_idx}").strip()
            if pid in seen_pids:
                pid = f"{pid}_{p_idx}"
            seen_pids.add(pid)
            raw_cites = raw_p.get("assigned_citekeys") or []
            safe_cites = [str(ck).strip() for ck in raw_cites if str(ck).strip() in valid_citekeys]
            paragraphs.append(
                ParagraphItem(
                    id=pid,
                    section_id=sec_id,
                    order=p_idx,
                    goal=str(raw_p.get("goal") or "Draft focused academic paragraph.").strip(),
                    target_words=max(60, min(500, int(raw_p.get("target_words") or 150))),
                    assigned_citekeys=safe_cites,
                    figure_slot=str(raw_p["figure_slot"]).strip()
                    if raw_p.get("figure_slot")
                    else None,
                    status=ParagraphStatus.PLANNED,
                )
            )
        sections.append(
            SectionOutline(
                id=sec_id,
                title=title,
                latex_heading=heading,
                writing_order=writing_order,
                paragraphs=paragraphs,
            )
        )

    fig_slots = [
        FigureSlotPlan(
            id=str(f.get("id") or f"fig{i}"),
            title=str(f.get("title") or f"Figure {i}"),
            claim=str(f.get("claim") or ""),
            column_span="double" if f.get("column_span") == "double" else "single",
            section_id=str(f.get("section_id") or ""),
        )
        for i, f in enumerate(data.get("figure_slots") or [], start=1)
        if isinstance(f, dict)
    ]

    return DraftOutline(
        storyline_summary=str(data.get("storyline_summary") or "").strip(),
        core_contributions=[
            str(c).strip() for c in (data.get("core_contributions") or []) if str(c).strip()
        ],
        figure_slots=fig_slots,
        sections=sections,
        approved=False,
        updated_at=datetime.now(UTC),
    )
