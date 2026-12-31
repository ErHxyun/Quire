from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.llm_client import (
    LlmConfigurationError,
    extract_json_object,
    generate_text,
)
from app.schemas.knowledge import EvidenceItem, PaperCard, ReaderEngine
from app.schemas.literature import PaperRecord
from app.services.knowledge.notebooklm_bridge import (
    NotebookLmUnavailableError,
    ensure_notebook_and_source,
    query_notebooklm_isolated,
)

logger = logging.getLogger(__name__)

CARD_EXTRACTION_SYSTEM = (
    "You are an expert scientific research analyst. Analyze ONLY the single provided paper. "
    "Never invent numbers, citations, or claims not present in the paper text. "
    "Every verbatim_quote MUST be copied verbatim from the source paper. Output STRICT JSON only."
)


def _build_extraction_prompt(paper: PaperRecord, project_topic: str, body_md: str) -> str:
    # Keep generous context (up to 65k chars ~ 16k tokens) while preserving start & conclusion
    trimmed = body_md
    if len(body_md) > 65000:
        trimmed = (
            body_md[:48000]
            + "\n\n[...middle section truncated for token budget...]\n\n"
            + body_md[-15000:]
        )

    return f"""Analyze this SINGLE academic paper in depth for our research project on: "{project_topic}".

Paper metadata:
- Citekey: {paper.citekey}
- Title: {paper.title}
- Authors: {", ".join(paper.authors[:8])}
- Year: {paper.year}
- Venue: {paper.venue}

Return ONLY a valid JSON object matching this exact schema:
{{
  "research_gap": "Concise summary of the core problem and gap addressed by this paper",
  "core_innovations": ["Innovation 1", "Innovation 2", "Innovation 3"],
  "methodology": "Clear technical summary of the method/architecture/algorithm",
  "experimental_setup": "Datasets, baselines, metrics, and evaluation protocol",
  "key_findings": ["Quantitative finding 1 with exact numbers", "Quantitative finding 2"],
  "limitations": ["Limitation or failure mode 1", "Limitation 2"],
  "relevance_sections": ["introduction", "related_work", "method", "experiments", "discussion"],
  "takeaways_for_our_paper": "How our paper on '{project_topic}' should cite, build on, or contrast with this work",
  "candidate_terms": ["Canonical domain term or acronym 1", "Term 2"],
  "evidence": [
    {{
      "claim": "Specific technical or empirical claim from this paper",
      "verbatim_quote": "Exact sentence copied verbatim from the paper text below",
      "section_hint": "e.g., Abstract / Section 3 / Experiments"
    }}
  ]
}}

Paper text:
{trimmed}
"""


def _verify_quote_in_source(quote: str, source_text: str) -> bool:
    """Paper-QA style check verifying that a quoted snippet actually exists in the paper."""
    norm_quote = re.sub(r"\s+", " ", quote).strip().lower()
    if len(norm_quote) < 18:
        return False
    norm_source = re.sub(r"\s+", " ", source_text).lower()
    if norm_quote in norm_source:
        return True
    # Allow minor punctuation/hyphenation variance by checking core 6-word anchor window
    words = re.findall(r"[a-z0-9]+", norm_quote)
    if len(words) >= 6:
        anchor = " ".join(words[:6])
        norm_source_words = " ".join(re.findall(r"[a-z0-9]+", norm_source))
        return anchor in norm_source_words
    return False


def _card_from_json(
    data: dict[str, Any],
    paper: PaperRecord,
    source_text: str,
    engine_used: str,
    fallback_note: str = "",
) -> PaperCard:
    raw_evidence = data.get("evidence") or []
    evidence_items: list[EvidenceItem] = []
    for item in raw_evidence:
        if not isinstance(item, dict):
            continue
        claim = str(item.get("claim", "")).strip()
        quote = str(item.get("verbatim_quote", "")).strip()
        if not claim or not quote:
            continue
        evidence_items.append(
            EvidenceItem(
                citekey=paper.citekey,
                claim=claim,
                verbatim_quote=quote,
                section_hint=str(item.get("section_hint", "")).strip(),
                quote_verified_in_source=_verify_quote_in_source(quote, source_text),
            )
        )

    def _str_list(key: str) -> list[str]:
        val = data.get(key) or []
        if isinstance(val, str):
            return [val.strip()] if val.strip() else []
        return [str(x).strip() for x in val if str(x).strip()]

    card = PaperCard(
        citekey=paper.citekey,
        title=paper.title,
        authors=paper.authors,
        year=paper.year,
        venue=paper.venue,
        reader_engine_used=engine_used,
        fallback_note=fallback_note,
        generated_at=datetime.now(UTC),
        research_gap=str(data.get("research_gap", "")).strip(),
        core_innovations=_str_list("core_innovations"),
        methodology=str(data.get("methodology", "")).strip(),
        experimental_setup=str(data.get("experimental_setup", "")).strip(),
        key_findings=_str_list("key_findings"),
        limitations=_str_list("limitations"),
        relevance_sections=_str_list("relevance_sections") or ["related_work"],
        takeaways_for_our_paper=str(data.get("takeaways_for_our_paper", "")).strip(),
        candidate_terms=_str_list("candidate_terms"),
        evidence=evidence_items,
    )
    card.markdown = render_card_markdown(card)
    return card


def _extract_sections(body_md: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {"preamble": []}
    current = "preamble"
    for line in body_md.split("\n"):
        heading = re.match(
            r"^(?:#{1,4}\s+|\*\*)?(?:\d+\.?\s+)?([A-Za-z][A-Za-z0-9 &/\-]{2,50})(?:\*\*)?\s*$",
            line.strip(),
        )
        if heading and len(line.strip()) < 65:
            low = heading.group(1).lower()
            if any(
                k in low
                for k in (
                    "abstract",
                    "introduction",
                    "related",
                    "method",
                    "approach",
                    "framework",
                    "experiment",
                    "result",
                    "evaluation",
                    "discussion",
                    "limitation",
                    "conclusion",
                )
            ):
                current = low
                sections.setdefault(current, [])
                continue
        sections.setdefault(current, []).append(line)
    return {k: re.sub(r"\s+", " ", " ".join(v)).strip() for k, v in sections.items()}


def _split_sentences(text: str) -> list[str]:
    raw = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text).strip())
    return [s.strip() for s in raw if len(s.strip()) >= 35]


def _local_extractive_card(
    paper: PaperRecord,
    project_topic: str,
    body_md: str,
    fallback_note: str = "",
) -> PaperCard:
    """Deterministic zero-key academic section parser for offline operation & tests."""
    sections = _extract_sections(body_md)
    all_sentences = _split_sentences(body_md)

    def _find_sec(*keywords: str) -> str:
        for k, v in sections.items():
            if any(kw in k for kw in keywords) and v:
                return v
        return ""

    intro_text = _find_sec("abstract", "introduction") or sections.get("preamble", "")
    method_text = _find_sec("method", "approach", "framework") or intro_text
    exp_text = _find_sec("experiment", "result", "evaluation")
    lim_text = _find_sec("limitation", "discussion", "conclusion")

    gap_sents = [
        s
        for s in _split_sentences(intro_text)
        if any(
            w in s.lower()
            for w in ("however", "challenge", "suffer", "limit", "gap", "lack", "problem")
        )
    ]
    research_gap = (
        gap_sents[0]
        if gap_sents
        else (all_sentences[0] if all_sentences else "Not explicitly isolated.")
    )

    innov_sents = [
        s
        for s in all_sentences
        if any(
            w in s.lower()
            for w in ("propose", "introduce", "present", "novel", "enforce", "design")
        )
    ]
    innovations = innov_sents[:3] or all_sentences[:2]

    quant_sents = [
        s
        for s in (_split_sentences(exp_text) + all_sentences)
        if re.search(r"\b\d+(?:\.\d+)?\s*%", s)
        or any(w in s.lower() for w in ("achieve", "outperform", "reduce", "gain", "improve"))
    ]
    # Deduplicate preserving order
    key_findings = list(dict.fromkeys(quant_sents))[:3]

    lim_sents = [
        s
        for s in _split_sentences(lim_text + " " + body_md)
        if any(
            w in s.lower()
            for w in ("limitation", "future work", "drawback", "trade-off", "constraint")
        )
    ]
    limitations = list(dict.fromkeys(lim_sents))[:2] or [
        "Verify dataset scale, computational overhead, and domain generalization against our setting."
    ]

    # Extract domain acronyms & capitalized technical phrases as candidate terms
    acronyms = re.findall(r"\b[A-Z]{2,}[A-Za-z0-9\-]{0,8}\b", body_md)
    phrase_terms = re.findall(
        r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2}\b", paper.title + " " + intro_text[:1200]
    )
    stop_acronyms = {"PDF", "URL", "DOI", "ACM", "IEEE", "TABLE", "FIGURE", "SECTION"}
    candidate_terms = list(
        dict.fromkeys(
            [t for t in acronyms if t not in stop_acronyms]
            + [p for p in phrase_terms if len(p) > 5]
        )
    )[:10]

    evidence_items: list[EvidenceItem] = []
    for sent in innovations[:2] + key_findings[:2]:
        evidence_items.append(
            EvidenceItem(
                citekey=paper.citekey,
                claim=sent[:180],
                verbatim_quote=sent,
                section_hint="Extracted from body.md",
                quote_verified_in_source=_verify_quote_in_source(sent, body_md),
            )
        )

    card = PaperCard(
        citekey=paper.citekey,
        title=paper.title,
        authors=paper.authors,
        year=paper.year,
        venue=paper.venue,
        reader_engine_used=ReaderEngine.LOCAL_EXTRACTIVE.value,
        fallback_note=fallback_note,
        generated_at=datetime.now(UTC),
        research_gap=research_gap,
        core_innovations=innovations,
        methodology=" ".join(_split_sentences(method_text)[:3]) or "See parsed body.md.",
        experimental_setup=" ".join(_split_sentences(exp_text)[:2])
        or "See experimental section in body.md.",
        key_findings=key_findings
        or ["No explicit percentage metrics auto-detected; inspect body.md."],
        limitations=limitations,
        relevance_sections=["introduction", "related_work", "method"],
        takeaways_for_our_paper=(
            f"Relevant to '{project_topic}'. Compare its core innovation and metrics directly "
            "in Related Work and Experiments."
        ),
        candidate_terms=candidate_terms,
        evidence=evidence_items,
    )
    card.markdown = render_card_markdown(card)
    return card


def render_card_markdown(card: PaperCard) -> str:
    """Render Obsidian-compatible YAML-frontmatter Markdown Reading Card."""
    authors_str = ", ".join(card.authors[:8])
    sections_yaml = ", ".join(card.relevance_sections)
    terms_yaml = ", ".join(f'"{t.replace(chr(34), "")}"' for t in card.candidate_terms[:12])

    lines = [
        "---",
        f"citekey: {card.citekey}",
        f'title: "{card.title.replace(chr(34), "")}"',
        f"year: {card.year or 'null'}",
        f'venue: "{card.venue.replace(chr(34), "")}"',
        f"reader_engine: {card.reader_engine_used}",
        f"relevance_sections: [{sections_yaml}]",
        f"candidate_terms: [{terms_yaml}]",
        "---",
        "",
        f"# {card.title}",
        "",
        f"- **Citekey**: `@{card.citekey}`",
        f"- **Authors**: {authors_str or 'Unknown'}",
        f"- **Venue / Year**: {card.venue or 'Unknown'} ({card.year or 'n.d.'})",
        f"- **Extracted Via**: `{card.reader_engine_used}`",
        "",
        "## 1. Research Gap & Problem Statement",
        card.research_gap or "_Not specified._",
        "",
        "## 2. Core Innovations & Key Contributions",
        *([f"- {item}" for item in card.core_innovations] or ["- _Not specified._"]),
        "",
        "## 3. Methodology & Technical Details",
        card.methodology or "_Not specified._",
        "",
        "## 4. Experimental Setup",
        card.experimental_setup or "_Not specified._",
        "",
        "## 5. Key Quantitative Findings",
        *([f"- {item}" for item in card.key_findings] or ["- _Not specified._"]),
        "",
        "## 6. Limitations & Open Questions",
        *([f"- {item}" for item in card.limitations] or ["- _Not specified._"]),
        "",
        "## 7. Takeaways for Our Paper",
        card.takeaways_for_our_paper or "_Not specified._",
        "",
        "## 8. Verbatim Source Evidence (Paper-QA Grounded)",
    ]
    if card.evidence:
        for ev in card.evidence:
            badge = "VERIFIED" if ev.quote_verified_in_source else "UNVERIFIED"
            loc = f" ({ev.section_hint})" if ev.section_hint else ""
            lines.append(f"- **Claim**{loc}: {ev.claim}")
            lines.append(f'  > "{ev.verbatim_quote}" `[{badge}]`')
    else:
        lines.append("- _No verbatim excerpts captured._")

    lines.append("")
    return "\n".join(lines)


async def extract_single_paper_card(
    kb_dir: Path,
    project_title: str,
    project_topic: str,
    paper: PaperRecord,
    source_md_path: Path,
    engine: ReaderEngine,
    allow_fallback: bool = True,
) -> PaperCard:
    body_md = source_md_path.read_text(encoding="utf-8")
    prompt = _build_extraction_prompt(paper, project_topic, body_md)
    fallback_notes: list[str] = []

    if engine == ReaderEngine.NOTEBOOKLM_BRIDGE:
        try:
            nb_id, src_id = await ensure_notebook_and_source(
                kb_dir=kb_dir,
                project_title=project_title,
                citekey=paper.citekey,
                source_file=source_md_path,
            )
            # Isolated single-source NotebookLM query prevents cross-paper blending!
            nlm_prompt = (
                "Using ONLY this single source, return a STRICT JSON object with keys: "
                "research_gap, core_innovations (list), methodology, experimental_setup, "
                "key_findings (list with exact numbers), limitations (list), "
                "relevance_sections (list), takeaways_for_our_paper, candidate_terms (list), "
                "and evidence (list of {claim, verbatim_quote, section_hint}). "
                f"Contextualize takeaways for our paper topic: {project_topic}."
            )
            raw = await query_notebooklm_isolated(nb_id, src_id, nlm_prompt)
            parsed = extract_json_object(raw)
            return _card_from_json(
                parsed,
                paper=paper,
                source_text=body_md,
                engine_used="notebooklm_bridge",
            )
        except (NotebookLmUnavailableError, ValueError) as exc:
            if not allow_fallback:
                raise
            fallback_notes.append(f"NotebookLM unavailable ({exc}); tried Cloud Grounded RAG.")
            engine = ReaderEngine.CLOUD_RAG

    if engine == ReaderEngine.CLOUD_RAG:
        try:
            raw_text, model_label = await generate_text(
                prompt=prompt,
                system_prompt=CARD_EXTRACTION_SYSTEM,
                temperature=0.15,
                max_tokens=3000,
            )
            parsed = extract_json_object(raw_text)
            return _card_from_json(
                parsed,
                paper=paper,
                source_text=body_md,
                engine_used=f"cloud_rag:{model_label}",
                fallback_note=" ".join(fallback_notes),
            )
        except (LlmConfigurationError, ValueError, RuntimeError) as exc:
            if not allow_fallback:
                raise
            fallback_notes.append(f"Cloud RAG unavailable ({exc}); used Local Extractive parser.")
        except Exception as exc:
            if not allow_fallback:
                raise
            logger.warning("Cloud RAG failed for %s: %s", paper.citekey, exc)
            fallback_notes.append(
                f"Cloud RAG error ({type(exc).__name__}); used Local Extractive parser."
            )

    return _local_extractive_card(
        paper=paper,
        project_topic=project_topic,
        body_md=body_md,
        fallback_note=" ".join(fallback_notes),
    )
