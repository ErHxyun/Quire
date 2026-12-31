from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import yaml

from app.core.llm_client import LlmConfigurationError, generate_text
from app.schemas.knowledge import (
    EvidenceItem,
    GlossaryCandidate,
    PaperCard,
    QueryKbResponse,
    SynthesisOverview,
)
from app.services.knowledge.notebooklm_bridge import (
    NotebookLmUnavailableError,
    load_nlm_state,
    query_notebooklm_isolated,
)

logger = logging.getLogger(__name__)


def _escape_cell(text: str, max_len: int = 160) -> str:
    cleaned = re.sub(r"\s+", " ", text or "").replace("|", "/").strip()
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1] + "…"
    return cleaned or "—"


def build_comparison_matrix_md(cards: list[PaperCard]) -> str:
    lines = [
        "# Cross-Paper Comparison Matrix",
        "",
        f"_Synthesized from {len(cards)} structured reading card(s) on {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}._",
        "",
        "| Citekey | Year & Venue | Core Innovation | Methodology | Key Quantitative Findings | Limitations | Target Sections |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for c in cards:
        innov = _escape_cell("; ".join(c.core_innovations[:2]), 140)
        method = _escape_cell(c.methodology, 140)
        findings = _escape_cell("; ".join(c.key_findings[:2]), 140)
        lims = _escape_cell("; ".join(c.limitations[:2]), 120)
        secs = ", ".join(c.relevance_sections[:3]) or "related_work"
        yv = f"{c.year or 'n.d.'} · {_escape_cell(c.venue, 32)}"
        lines.append(
            f"| `@{c.citekey}` | {yv} | {innov} | {method} | {findings} | {lims} | `{secs}` |"
        )
    lines.append("")
    return "\n".join(lines)


def build_glossary_candidates(cards: list[PaperCard]) -> list[GlossaryCandidate]:
    term_map: dict[str, set[str]] = defaultdict(set)
    canonical_display: dict[str, str] = {}

    for c in cards:
        for raw_term in c.candidate_terms:
            term = re.sub(r"\s+", " ", raw_term).strip()
            if len(term) < 2:
                continue
            key = term.lower()
            term_map[key].add(c.citekey)
            if key not in canonical_display or (
                term.isupper() and not canonical_display[key].isupper()
            ):
                canonical_display[key] = term

    candidates = [
        GlossaryCandidate(
            term=canonical_display[key],
            frequency=len(citekeys),
            citekeys=sorted(citekeys),
        )
        for key, citekeys in term_map.items()
    ]
    candidates.sort(key=lambda item: (-item.frequency, item.term.lower()))
    return candidates


def build_claim_evidence_map(cards: list[PaperCard]) -> list[EvidenceItem]:
    items: list[EvidenceItem] = []
    for c in cards:
        items.extend(c.evidence)
    return items


def _deterministic_research_gaps_md(project_topic: str, cards: list[PaperCard]) -> str:
    lines = [
        "# Cross-Paper Research Gaps & Positioning",
        "",
        f"**Target Topic**: {project_topic}",
        f"**Corpus Size**: {len(cards)} analyzed paper(s)",
        "",
        "## Recurring Problem Patterns",
    ]
    for c in cards:
        if c.research_gap:
            lines.append(f"- **`@{c.citekey}`**: {c.research_gap}")

    lines.extend(["", "## Shared Limitations & Opportunity Windows"])
    for c in cards:
        for lim in c.limitations[:2]:
            lines.append(f"- **`@{c.citekey}`**: {lim}")

    lines.extend(["", "## Actionable Takeaways for Our Manuscript"])
    for c in cards:
        if c.takeaways_for_our_paper:
            lines.append(
                f"- **`@{c.citekey}`** (`{', '.join(c.relevance_sections)}`): {c.takeaways_for_our_paper}"
            )
    lines.append("")
    return "\n".join(lines)


async def synthesize_knowledge_base(
    kb_dir: Path,
    project_topic: str,
    cards: list[PaperCard],
    use_llm: bool = True,
) -> tuple[SynthesisOverview, str]:
    synth_dir = kb_dir / "synthesis"
    synth_dir.mkdir(parents=True, exist_ok=True)

    matrix_md = build_comparison_matrix_md(cards)
    glossary = build_glossary_candidates(cards)
    evidence_map = build_claim_evidence_map(cards)

    engine_used = "deterministic-synthesis"
    gaps_md = _deterministic_research_gaps_md(project_topic, cards)

    if use_llm and cards:
        compact_cards = [
            {
                "citekey": c.citekey,
                "title": c.title,
                "year": c.year,
                "research_gap": c.research_gap,
                "core_innovations": c.core_innovations,
                "limitations": c.limitations,
                "takeaways": c.takeaways_for_our_paper,
            }
            for c in cards
        ]
        prompt = (
            f"Our research paper topic: {project_topic}\n\n"
            "Synthesize the following per-paper reading cards into a concise, rigorous Markdown document "
            "titled `# Cross-Paper Research Gaps & Positioning` with 3 sections:\n"
            "1. `## Thematic Clusters` (group papers cleanly with inline `[@citekey]`)\n"
            "2. `## Unresolved Gaps & Methodological Trade-offs` (cite exact `[@citekey]`)\n"
            "3. `## Strategic Positioning for Our Paper` (how our work differentiates)\n\n"
            f"Cards:\n{json.dumps(compact_cards, ensure_ascii=False)}"
        )
        try:
            llm_md, model_label = await generate_text(
                prompt=prompt,
                system_prompt="You are a senior academic research strategist. Cite ONLY provided citekeys as [@citekey].",
                temperature=0.2,
                max_tokens=2400,
            )
            if llm_md.strip():
                gaps_md = llm_md.strip() + "\n"
                engine_used = f"llm:{model_label}"
        except (LlmConfigurationError, Exception) as exc:  # noqa: BLE001
            logger.info("Using deterministic gap synthesis (%s)", exc)

    # Persist Layer B artifacts to disk
    (synth_dir / "comparison_matrix.md").write_text(matrix_md, encoding="utf-8")
    (synth_dir / "research_gaps.md").write_text(gaps_md, encoding="utf-8")
    (synth_dir / "claim_evidence_map.json").write_text(
        json.dumps([e.model_dump() for e in evidence_map], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    (kb_dir / "glossary_candidates.yaml").write_text(
        yaml.safe_dump(
            {"candidates": [g.model_dump() for g in glossary]},
            sort_keys=False,
            allow_unicode=True,
        ),
        encoding="utf-8",
    )

    # Append milestone summary to persistent Research Wiki without clobbering user notes
    wiki_file = kb_dir / "research_wiki.md"
    existing_wiki = (
        wiki_file.read_text(encoding="utf-8") if wiki_file.exists() else "# Research Wiki\n"
    )
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    top_terms = ", ".join(g.term for g in glossary[:8]) or "none yet"
    milestone = (
        f"\n## Synthesis Snapshot ({stamp})\n"
        f"- Analyzed **{len(cards)}** paper card(s) via `{engine_used}`.\n"
        f"- Verified verbatim evidence links: **{sum(1 for e in evidence_map if e.quote_verified_in_source)}/{len(evidence_map)}**.\n"
        f"- Top terminology candidates for Stage 4 lock: {top_terms}.\n"
    )
    if "## Synthesis Snapshot" in existing_wiki:
        # Replace only the auto-generated snapshot block while preserving all manual notes above it
        base_wiki = existing_wiki.split("\n## Synthesis Snapshot", 1)[0].rstrip()
        updated_wiki = base_wiki + "\n" + milestone
    else:
        updated_wiki = existing_wiki.rstrip() + "\n" + milestone
    wiki_file.write_text(updated_wiki, encoding="utf-8")

    return (
        SynthesisOverview(
            comparison_matrix_md=matrix_md,
            research_gaps_md=gaps_md,
            claim_evidence_map=evidence_map,
            glossary_candidates=glossary,
            research_wiki_md=updated_wiki,
            updated_at=datetime.now(UTC),
        ),
        engine_used,
    )


async def query_knowledge_base(
    kb_dir: Path,
    question: str,
    cards: list[PaperCard],
    use_notebooklm: bool = False,
) -> QueryKbResponse:
    if not cards:
        return QueryKbResponse(
            answer="No reading cards extracted yet. Extract at least one paper card first.",
            engine_used="none",
        )

    # Optional direct NotebookLM cross-source query if synced
    if use_notebooklm:
        state = load_nlm_state(kb_dir)
        nb_id = state.get("notebook_id")
        if nb_id:
            try:
                ans = await query_notebooklm_isolated(nb_id, None, question)
                cited = [c.citekey for c in cards if c.citekey in ans]
                return QueryKbResponse(
                    answer=ans,
                    engine_used="notebooklm_bridge",
                    cited_citekeys=cited,
                )
            except NotebookLmUnavailableError:
                pass

    # Gather supporting verbatim evidence matching query keywords
    q_tokens = set(re.findall(r"[a-z0-9]{3,}", question.lower()))
    scored_ev: list[tuple[int, EvidenceItem]] = []
    for c in cards:
        for ev in c.evidence:
            ev_tokens = set(
                re.findall(r"[a-z0-9]{3,}", (ev.claim + " " + ev.verbatim_quote).lower())
            )
            overlap = len(q_tokens & ev_tokens)
            scored_ev.append((overlap, ev))
    scored_ev.sort(key=lambda pair: -pair[0])
    top_evidence = [ev for _, ev in scored_ev[:6]]

    # Try Cloud LLM grounded over structured cards
    context_blocks = [
        f"### [@{c.citekey}] {c.title} ({c.year})\n"
        f"- Gap: {c.research_gap}\n"
        f"- Innovations: {'; '.join(c.core_innovations)}\n"
        f"- Findings: {'; '.join(c.key_findings)}\n"
        f"- Limitations: {'; '.join(c.limitations)}\n"
        for c in cards
    ]
    prompt = (
        f"Question: {question}\n\n"
        "Answer strictly using ONLY the structured reading cards below. "
        "Cite every claim inline as [@citekey]. If the cards do not cover part of the question, state that clearly.\n\n"
        + "\n".join(context_blocks)
    )
    try:
        answer, model_label = await generate_text(
            prompt=prompt,
            system_prompt="You are a zero-hallucination scientific research synthesizer.",
            temperature=0.15,
            max_tokens=1800,
        )
        cited = sorted({c.citekey for c in cards if c.citekey in answer})
        return QueryKbResponse(
            answer=answer,
            engine_used=f"cloud_rag:{model_label}",
            cited_citekeys=cited,
            supporting_evidence=top_evidence,
        )
    except Exception as exc:  # noqa: BLE001
        logger.info("KB query falling back to deterministic extractive answer: %s", exc)

    # Deterministic offline retrieval summary
    matched_lines: list[str] = [
        f"**Grounded Extractive Summary** (no LLM API key active — showing matching card evidence for: *{question}*):",
        "",
    ]
    cited_set: set[str] = set()
    for ev in top_evidence[:4]:
        cited_set.add(ev.citekey)
        matched_lines.append(f'- **[@{ev.citekey}]**: {ev.claim}\n  > "{ev.verbatim_quote}"')
    if not top_evidence:
        for c in cards[:3]:
            cited_set.add(c.citekey)
            matched_lines.append(f"- **[@{c.citekey}]** ({c.title}): {c.research_gap}")

    return QueryKbResponse(
        answer="\n".join(matched_lines),
        engine_used="local_extractive",
        cited_citekeys=sorted(cited_set),
        supporting_evidence=top_evidence,
    )
