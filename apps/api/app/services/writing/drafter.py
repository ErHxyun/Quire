from __future__ import annotations

import logging
import re
from datetime import UTC, datetime

import yaml

from app.core.config import get_setting
from app.core.llm_client import LlmConfigurationError, generate_text
from app.schemas.knowledge import PaperCard
from app.schemas.writing import (
    DraftOutline,
    ParagraphItem,
    ParagraphStatus,
    SectionOutline,
    TemplateProfile,
    TerminologyLock,
)

logger = logging.getLogger(__name__)

PARAGRAPH_WRITER_SYSTEM = (
    "You are an expert academic co-author writing publication-ready LaTeX prose for top venues. "
    "Write STRICTLY ONE coherent LaTeX paragraph fulfilling the given paragraph goal. "
    "Do NOT output section headings, markdown fences, bullet checklists, or meta-commentary. "
    "Cite ONLY the provided verified citekeys using the exact venue citation macro. "
    "Strictly enforce all locked canonical terms and NEVER use any forbidden term variants. "
    "Avoid hollow AI clichés (delve, tapestry, pivotal, paramount, underscore, testament, landscape, intricate)."
)


def count_latex_words(text: str) -> int:
    stripped = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?(?:\{[^}]*\})?", " ", text)
    return len(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]+", stripped))


def lint_latex_paragraph(
    latex_text: str,
    valid_citekeys: set[str],
    terminology_lock: TerminologyLock,
) -> list[str]:
    """Deterministic fast pre-lint checking citations, forbidden variants, and LaTeX syntax safety."""
    warnings: list[str] = []
    if not latex_text.strip():
        return warnings

    # 1. Citation key validity check
    cited_keys: list[str] = []
    for grp in re.findall(r"\\cite[a-zA-Z]*\*?(?:\[[^\]]*\])*\{([^}]+)\}", latex_text):
        for ck in grp.split(","):
            cleaned = ck.strip()
            if cleaned:
                cited_keys.append(cleaned)
    unknown = sorted({ck for ck in cited_keys if valid_citekeys and ck not in valid_citekeys})
    if unknown:
        warnings.append(f"Unverified citation key(s) not in references.bib: {', '.join(unknown)}")

    # 2. Terminology Lock forbidden variants check
    lower_text = latex_text.lower()
    for rule in terminology_lock.canonical_terms:
        for bad in rule.forbidden_variants:
            bad_clean = bad.strip()
            if bad_clean and re.search(rf"\b{re.escape(bad_clean.lower())}\b", lower_text):
                warnings.append(
                    f"Forbidden term variant '{bad_clean}' detected — use locked '{rule.preferred}'."
                )

    # 3. Balanced braces check
    if latex_text.count("{") != latex_text.count("}"):
        warnings.append(
            f"Unbalanced LaTeX braces: {latex_text.count('{')} '{{' vs {latex_text.count('}')} '}}'."
        )

    # 4. Unescaped percent sign in prose (outside comments)
    if re.search(r"\d%", latex_text):
        warnings.append(r"Found unescaped '%' after digit — use '\%' in LaTeX.")

    return warnings


def _strip_wrapper_noise(raw: str) -> str:
    text = raw.strip()
    fence = re.match(r"^```(?:latex|tex)?\s*\n([\s\S]*?)\n```$", text)
    if fence:
        text = fence.group(1).strip()
    # Remove accidental leading \section{...} if model emitted one
    text = re.sub(r"^\\(?:sub)*section\*?\{[^}]+\}\s*", "", text).strip()
    # Collapse accidental multi-paragraph splits into clean single paragraph
    parts = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    if len(parts) > 1:
        text = " ".join(parts)
    return text


def _deterministic_fallback_paragraph(
    paragraph: ParagraphItem,
    section: SectionOutline,
    template: TemplateProfile,
    cards_by_key: dict[str, PaperCard],
    terminology_lock: TerminologyLock,
) -> str:
    """Clean compile-ready LaTeX draft used when GEMINI_API_KEY is not yet configured."""
    cite_cmd = template.citation_command or r"\cite"
    preferred_name = (
        terminology_lock.canonical_terms[0].preferred
        if terminology_lock.canonical_terms
        else "our approach"
    )
    cite_clause = ""
    if paragraph.assigned_citekeys:
        keys_csv = ",".join(paragraph.assigned_citekeys)
        first_card = cards_by_key.get(paragraph.assigned_citekeys[0])
        if first_card and first_card.core_innovations:
            snippet = first_card.core_innovations[0].rstrip(".")
            cite_clause = f" Prior work establishes that {snippet} {cite_cmd}{{{keys_csv}}}."
        else:
            cite_clause = f" This builds directly on verified findings in {cite_cmd}{{{keys_csv}}}."

    fig_clause = (
        f" As illustrated in Figure~\\ref{{{paragraph.figure_slot}}}, this structure links "
        "each processing stage under explicit validation constraints."
        if paragraph.figure_slot
        else ""
    )
    steering = f" ({paragraph.user_notes.strip()})" if paragraph.user_notes.strip() else ""
    return (
        f"In {section.title}, {preferred_name} addresses the following objective: "
        f"{paragraph.goal.rstrip('.')}.{cite_clause}{fig_clause}{steering} "
        "% [Offline fallback draft — configure GEMINI_API_KEY in Settings to draft with Gemini Neon]"
    )


async def draft_single_paragraph(
    project_title: str,
    project_topic: str,
    language: str,
    template: TemplateProfile,
    writing_prompt_md: str,
    experiment_notes_md: str,
    terminology_lock: TerminologyLock,
    outline: DraftOutline,
    section: SectionOutline,
    paragraph: ParagraphItem,
    cards_by_key: dict[str, PaperCard],
    valid_citekeys: set[str],
    steering_note: str | None = None,
    use_llm: bool = True,
) -> ParagraphItem:
    """
    Draft STRICTLY ONE paragraph with sliding-window previous-paragraph context,
    locked terminology, and ONLY this paragraph's assigned reading cards.
    """
    # Collect verbatim text of up to 2 preceding drafted paragraphs in this section
    prev_paragraphs = [
        p
        for p in sorted(section.paragraphs, key=lambda x: x.order)
        if p.order < paragraph.order and p.latex_text.strip()
    ][-2:]
    prev_context = (
        "\n\n".join(f"[Previous {p.id}]: {p.latex_text.strip()}" for p in prev_paragraphs)
        if prev_paragraphs
        else "(This is the opening paragraph of the section.)"
    )

    # Inject ONLY assigned reading cards + verified verbatim quotes
    assigned_cards_blocks: list[str] = []
    for ck in paragraph.assigned_citekeys:
        c = cards_by_key.get(ck)
        if c is None:
            continue
        ev_lines = "\n".join(
            f'  - Evidence: {ev.claim} | Quote: "{ev.verbatim_quote}"' for ev in c.evidence[:3]
        )
        assigned_cards_blocks.append(
            f"[@{c.citekey}] {c.title} ({c.year}, {c.venue})\n"
            f"  - Gap: {c.research_gap}\n"
            f"  - Innovations: {'; '.join(c.core_innovations[:3])}\n"
            f"  - Quantitative Findings: {'; '.join(c.key_findings[:3])}\n"
            f"  - Limitations: {'; '.join(c.limitations[:2])}\n"
            f"{ev_lines}"
        )

    effective_notes = (
        steering_note.strip()
        if steering_note is not None and steering_note.strip()
        else paragraph.user_notes.strip()
    )
    term_yaml = yaml.safe_dump(terminology_lock.model_dump(), sort_keys=False, allow_unicode=True)

    fig_instruction = (
        f"Reference Figure~\\ref{{{paragraph.figure_slot}}} naturally inside this paragraph."
        if paragraph.figure_slot
        else "No figure reference required in this paragraph."
    )

    prompt = f"""Write STRICTLY ONE publication-grade LaTeX paragraph for this manuscript.

## Manuscript Context
- Title: {project_title}
- Topic: {project_topic}
- Language: {language.upper()} (write rigorous academic English unless language is ZH)
- Venue Template: {template.name} (`{template.document_class}[{template.class_options}]`, {template.columns}-column)
- Required Citation Command: `{template.citation_command}{{citekey}}` (use ONLY citekeys listed below)
- Storyline: {outline.storyline_summary}

## User Structural Writing Prompt (`writing_prompt.md`)
{writing_prompt_md[:4500]}

## Locked Terminology & Symbol Registry (`terminology_lock.yaml` — STRICTLY ENFORCE)
```yaml
{term_yaml}
```

## Current Section & Single-Paragraph Assignment
- Section: {section.title} (`{section.id}`)
- Paragraph ID: `{paragraph.id}` (Paragraph #{paragraph.order} of {len(section.paragraphs)} in this section)
- Paragraph Goal: {paragraph.goal}
- Target Length: ~{paragraph.target_words} words (single cohesive paragraph)
- Figure Slot: {fig_instruction}
- Extra Author Steering: {effective_notes or "None"}

## Immediately Preceding Paragraph(s) (Ensure Smooth Natural Transition)
{prev_context}

## Grounded Literature Cards Assigned ONLY to This Paragraph
{chr(10).join(assigned_cards_blocks) if assigned_cards_blocks else "(No citations assigned to this paragraph — do not invent citations.)"}

## Experiment Notes & Verified Data (Use exact numbers if relevant to this paragraph)
{experiment_notes_md[:3500] or "(None provided yet)"}

Output ONLY the single LaTeX paragraph text. Escape `%` as `\\%`. Do not include markdown fences or section headings.
"""

    drafted_text = ""
    model_used = "local_template_fallback"

    if use_llm:
        writer_spec = get_setting("WRITER_MODEL") or "gemini-4-neon"
        try:
            raw, label = await generate_text(
                prompt=prompt,
                system_prompt=PARAGRAPH_WRITER_SYSTEM,
                model_spec=writer_spec,
                temperature=0.3,
                max_tokens=1200,
            )
            drafted_text = _strip_wrapper_noise(raw)
            model_used = label
        except (LlmConfigurationError, Exception) as exc:  # noqa: BLE001
            logger.info("Paragraph drafter falling back offline for %s: %s", paragraph.id, exc)

    if not drafted_text:
        drafted_text = _deterministic_fallback_paragraph(
            paragraph=paragraph,
            section=section,
            template=template,
            cards_by_key=cards_by_key,
            terminology_lock=terminology_lock,
        )
        model_used = "local_template_fallback"

    updated = paragraph.model_copy(deep=True)
    if steering_note is not None:
        updated.user_notes = steering_note.strip()
    updated.latex_text = drafted_text
    updated.word_count = count_latex_words(drafted_text)
    updated.model_used = model_used
    updated.status = ParagraphStatus.DRAFTED
    updated.lint_warnings = lint_latex_paragraph(drafted_text, valid_citekeys, terminology_lock)
    updated.updated_at = datetime.now(UTC)
    return updated


def assemble_section_tex(section: SectionOutline) -> str:
    lines: list[str] = []
    if section.id == "00_abstract":
        lines.append(r"\begin{abstract}")
    else:
        lines.append(section.latex_heading)
        lines.append(f"\\label{{sec:{section.id}}}")
        lines.append("")

    for p in sorted(section.paragraphs, key=lambda x: x.order):
        if p.latex_text.strip():
            lines.append(f"% [{p.id}] {p.goal[:90]}")
            lines.append(p.latex_text.strip())
            lines.append("")
        else:
            lines.append(f"% TODO [{p.id}]: {p.goal}")
            lines.append("")

    if section.id == "00_abstract":
        lines.append(r"\end{abstract}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def assemble_manuscript_tex(
    project_title: str,
    template: TemplateProfile | None,
    outline: DraftOutline,
) -> str:
    doc_cls = template.document_class if template else "acmart"
    opts = f"[{template.class_options}]" if (template and template.class_options) else ""
    bib_style = template.bib_style if template else "ACM-Reference-Format"
    low_cls = doc_cls.lower()
    is_elsevier = low_cls in ("elsarticle", "cas-sc", "cas-dc")

    lines = [f"\\documentclass{opts}{{{doc_cls}}}"]
    if is_elsevier and template and template.journal_name:
        lines.append(f"\\journal{{{template.journal_name}}}")
    lines.extend([r"\usepackage{booktabs}", r"\usepackage{amsmath}"])
    if is_elsevier:
        lines.append(r"\usepackage{amssymb}")
    else:
        lines.append(r"\usepackage{graphicx}")
    lines.extend(["", r"\begin{document}"])

    if is_elsevier:
        abstract_secs = [s for s in outline.sections if s.id == "00_abstract"]
        body_secs = [s for s in outline.sections if s.id != "00_abstract"]
        lines.extend(
            [
                "",
                r"\begin{frontmatter}",
                f"\\title{{{project_title}}}",
                r"\author{Anonymous Author(s)}",
                "",
            ]
        )
        for sec in abstract_secs:
            lines.append(assemble_section_tex(sec))
        lines.extend([r"\end{frontmatter}", ""])
        for sec in body_secs:
            lines.append(assemble_section_tex(sec))
    else:
        lines.extend(
            [
                f"\\title{{{project_title}}}",
                r"\author{Anonymous Author(s)}",
                r"\maketitle",
                "",
            ]
        )
        for sec in outline.sections:
            lines.append(assemble_section_tex(sec))

    lines.extend(
        [
            f"\\bibliographystyle{{{bib_style}}}",
            r"\bibliography{references}",
            r"\end{document}",
            "",
        ]
    )
    return "\n".join(lines)
