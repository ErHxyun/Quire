from __future__ import annotations

import re
import uuid
from collections import Counter

from app.schemas.review import (
    AiClicheHit,
    IssueSeverity,
    ReviewDimension,
    ReviewIssue,
    ReviewMetrics,
)
from app.schemas.writing import ParagraphItem, TerminologyLock
from app.services.writing.drafter import count_latex_words

# Curated Wikipedia "Signs of AI Writing" + academic-humanizer English & Chinese cliché catalog
AI_CLICHE_PHRASES: tuple[str, ...] = (
    # High-frequency English LLM vocabulary clichés
    "delve",
    "delves",
    "delving",
    "tapestry",
    "pivotal",
    "paramount",
    "underscore",
    "underscores",
    "underscoring",
    "testament",
    "intricate",
    "realm",
    "beacon",
    "groundbreaking",
    "unprecedented",
    "seamlessly",
    "holistic",
    "nuanced",
    "foster",
    "fostering",
    "ever-evolving",
    "cutting-edge",
    "game-changer",
    # Formulaic English AI framing phrases
    "it is worth noting that",
    "it is important to note that",
    "plays a pivotal role",
    "plays a crucial role",
    "paving the way for",
    "sheds light on",
    "a testament to",
    "in the realm of",
    "at its core",
    "intricate landscape",
    "evolving landscape",
    # High-frequency Chinese AI clichés (for bilingual/zh drafts)
    "值得注意的是",
    "扮演着至关重要的角色",
    "深刻揭示",
    "综上所述",
    "赋能",
    "抓手",
)

MECHANICAL_TRANSITION_OPENERS: tuple[str, ...] = (
    "furthermore",
    "moreover",
    "additionally",
    "in addition",
    "consequently",
    "nevertheless",
    "nonetheless",
    "however",
    "in conclusion",
    "to summarize",
    "importantly",
    "crucially",
    "notably",
)

STRONG_CLAIM_VERBS: tuple[str, ...] = (
    "outperforms",
    "surpasses",
    "achieves state-of-the-art",
    "proves that",
    "guarantees",
)


def _new_issue_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def _extract_protected_tokens(text: str) -> dict[str, list[str]]:
    """Extract LaTeX citations, refs, labels, math blocks, and quantitative figures."""
    cites = sorted(
        ck.strip()
        for grp in re.findall(r"\\cite[a-zA-Z]*\*?(?:\[[^\]]*\])*\{([^}]+)\}", text)
        for ck in grp.split(",")
        if ck.strip()
    )
    refs = sorted(re.findall(r"\\(?:ref|eqref|autoref|label)\{[^}]+\}", text))
    block_math = re.findall(r"\$\$[\s\S]+?\$\$", text)
    no_block = re.sub(r"\$\$[\s\S]+?\$\$", "", text)
    inline_math = re.findall(r"(?<!\\)\$[^$\n]+?(?<!\\)\$", no_block)
    numbers = sorted(re.findall(r"\b\d+(?:\.\d+)?(?:\\?%)?", text))
    return {
        "citations": cites,
        "refs": refs,
        "math": sorted(block_math + inline_math),
        "numbers": numbers,
    }


def check_protected_tokens(
    original_quote: str,
    suggested_fix: str,
    dimension: ReviewDimension,
) -> list[str]:
    """
    TeX-Safe Protected Tokens guardrail (absorbed from polish_skill):
    R3 (cohesion) and R4 (de_ai) MUST NEVER alter citations, refs, math, or numbers.
    """
    if not suggested_fix.strip() or not original_quote.strip():
        return []
    orig = _extract_protected_tokens(original_quote)
    fixed = _extract_protected_tokens(suggested_fix)
    warnings: list[str] = []

    if dimension in (ReviewDimension.COHESION, ReviewDimension.DE_AI):
        if orig["citations"] != fixed["citations"]:
            warnings.append(
                f"Protected citations changed: {orig['citations']} -> {fixed['citations']}"
            )
        if orig["refs"] != fixed["refs"]:
            warnings.append(
                f"Protected LaTeX refs/labels changed: {orig['refs']} -> {fixed['refs']}"
            )
        if orig["math"] != fixed["math"]:
            warnings.append("Protected math expression altered during stylistic edit.")
        if orig["numbers"] != fixed["numbers"]:
            warnings.append(
                f"Protected numeric value(s) changed: {orig['numbers']} -> {fixed['numbers']}"
            )

    if suggested_fix.count("{") != suggested_fix.count("}"):
        warnings.append("Suggested fix has unbalanced LaTeX braces '{' vs '}'.")

    return warnings


def _split_sentences(text: str) -> list[str]:
    cleaned = re.sub(r"%[^\n]*", "", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return []
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\\])", cleaned) if s.strip()]


def run_deterministic_scanners(
    paragraphs: list[ParagraphItem],
    terminology_lock: TerminologyLock,
    valid_citekeys: set[str],
    figure_slot_ids: set[str],
    dimensions: list[ReviewDimension],
) -> tuple[list[ReviewIssue], ReviewMetrics]:
    """Run fast, zero-token deterministic checks across all selected dimensions."""
    issues: list[ReviewIssue] = []
    dim_set = set(dimensions)

    total_words = 0
    cliche_counter: Counter[str] = Counter()
    mech_transitions_total = 0

    # Track acronyms & first expansion across full manuscript
    seen_acronyms: set[str] = set()
    # Track spelling/hyphenation consistency across paragraphs (e.g. "fine-tuning" vs "finetuning")
    hyphen_variants: dict[str, set[str]] = {}

    for p in paragraphs:
        text = p.latex_text.strip()
        if not text:
            continue
        total_words += count_latex_words(text)
        text_no_comments = re.sub(r"(?<!\\)%[^\n]*", "", text)
        lower_text = text_no_comments.lower()

        # --- R1: Terminology & Cross-Context Alignment ---
        if ReviewDimension.TERMINOLOGY in dim_set:
            # 1a. Forbidden terminology variants from terminology_lock.yaml
            for rule in terminology_lock.canonical_terms:
                for bad in rule.forbidden_variants:
                    bad_clean = bad.strip()
                    if not bad_clean:
                        continue
                    match = re.search(
                        rf"\b{re.escape(bad_clean)}\b", text_no_comments, re.IGNORECASE
                    )
                    if match:
                        matched_str = match.group(0)
                        issues.append(
                            ReviewIssue(
                                id=_new_issue_id("r1"),
                                dimension=ReviewDimension.TERMINOLOGY,
                                severity=IssueSeverity.MAJOR,
                                section_id=p.section_id,
                                paragraph_id=p.id,
                                reviewer="deterministic:r1_terminology",
                                original_quote=matched_str,
                                issue=(
                                    f"Forbidden terminology variant '{matched_str}' violates "
                                    f"terminology_lock.yaml (preferred: '{rule.preferred}')."
                                ),
                                suggested_fix=rule.preferred,
                            )
                        )

                # 1b. First-use acronym expansion check
                if rule.first_use_expand and rule.preferred.isupper():
                    acr = rule.preferred
                    if acr not in seen_acronyms and re.search(
                        rf"\b{re.escape(acr)}\b", text_no_comments
                    ):
                        seen_acronyms.add(acr)
                        if f"({acr})" not in text_no_comments:
                            issues.append(
                                ReviewIssue(
                                    id=_new_issue_id("r1"),
                                    dimension=ReviewDimension.TERMINOLOGY,
                                    severity=IssueSeverity.MINOR,
                                    section_id=p.section_id,
                                    paragraph_id=p.id,
                                    reviewer="deterministic:r1_terminology",
                                    original_quote=acr,
                                    issue=(
                                        f"Acronym '{acr}' appears for the first time without explicit "
                                        f"expansion (e.g., '{rule.concept} ({acr})')."
                                    ),
                                    suggested_fix=f"{rule.concept} ({acr})" if rule.concept else "",
                                )
                            )

            # 1c. Track hyphenation drift across the manuscript
            for word in re.findall(r"\b[a-z]{3,}-[a-z]{3,}\b", lower_text):
                compact = word.replace("-", "")
                hyphen_variants.setdefault(compact, set()).add(word)
            for compact in list(hyphen_variants.keys()):
                if re.search(rf"\b{re.escape(compact)}\b", lower_text):
                    hyphen_variants[compact].add(compact)

            # 1d. Unverified citation keys
            for grp in re.findall(
                r"\\cite[a-zA-Z]*\*?(?:\[[^\]]*\])*\{([^}]+)\}", text_no_comments
            ):
                for ck in grp.split(","):
                    cleaned = ck.strip()
                    if cleaned and valid_citekeys and cleaned not in valid_citekeys:
                        issues.append(
                            ReviewIssue(
                                id=_new_issue_id("r1"),
                                dimension=ReviewDimension.TERMINOLOGY,
                                severity=IssueSeverity.CRITICAL,
                                section_id=p.section_id,
                                paragraph_id=p.id,
                                reviewer="deterministic:r1_citation",
                                original_quote=cleaned,
                                issue=f"Citation key '{cleaned}' does not exist in 01_literature/references.bib.",
                                suggested_fix="",
                            )
                        )

        # --- R2: Deterministic Logic & Reference Integrity ---
        if ReviewDimension.LOGIC in dim_set:
            # Check broken \ref{fig...} references
            for fig_ref in re.findall(r"\\ref\{(fig[^}]+)\}", text_no_comments):
                if figure_slot_ids and fig_ref not in figure_slot_ids:
                    issues.append(
                        ReviewIssue(
                            id=_new_issue_id("r2"),
                            dimension=ReviewDimension.LOGIC,
                            severity=IssueSeverity.MAJOR,
                            section_id=p.section_id,
                            paragraph_id=p.id,
                            reviewer="deterministic:r2_refs",
                            original_quote=f"\\ref{{{fig_ref}}}",
                            issue=f"Figure reference '{fig_ref}' is not declared in the outline's figure_slots.",
                            suggested_fix="",
                        )
                    )

            # Flag strong unsupported comparative claims lacking citation or numeric evidence
            for sent in _split_sentences(text_no_comments):
                sent_low = sent.lower()
                if any(v in sent_low for v in STRONG_CLAIM_VERBS):
                    has_cite = r"\cite" in sent
                    has_num = bool(re.search(r"\d+(?:\.\d+)?", sent))
                    has_ref = r"\ref{" in sent
                    if not (has_cite or has_num or has_ref):
                        issues.append(
                            ReviewIssue(
                                id=_new_issue_id("r2"),
                                dimension=ReviewDimension.LOGIC,
                                severity=IssueSeverity.MAJOR,
                                section_id=p.section_id,
                                paragraph_id=p.id,
                                reviewer="deterministic:r2_evidence",
                                original_quote=sent[:240],
                                issue=(
                                    "Strong empirical/causal assertion lacks inline citation, "
                                    "quantitative metric, or table/figure evidence."
                                ),
                                suggested_fix="",
                            )
                        )

        # --- R3: Sentence Cohesion & Mechanical Transition Clustering ---
        sentences = _split_sentences(text_no_comments)
        opener_hits: list[str] = []
        for sent in sentences:
            s_low = sent.lower()
            for opener in MECHANICAL_TRANSITION_OPENERS:
                if s_low.startswith((opener + ",", opener + " ")):
                    opener_hits.append(opener)
                    break
        mech_transitions_total += len(opener_hits)

        if ReviewDimension.COHESION in dim_set and len(opener_hits) >= 2:
            issues.append(
                ReviewIssue(
                    id=_new_issue_id("r3"),
                    dimension=ReviewDimension.COHESION,
                    severity=IssueSeverity.MINOR,
                    section_id=p.section_id,
                    paragraph_id=p.id,
                    reviewer="deterministic:r3_transitions",
                    original_quote=sentences[0][:220] if sentences else text_no_comments[:180],
                    issue=(
                        f"Paragraph uses {len(opener_hits)} mechanical sentence-initial transitions "
                        f"({', '.join(opener_hits)}). Prefer organic Given-New lexical bridging."
                    ),
                    suggested_fix="",
                )
            )

        # --- R4: High-Frequency AI Clichés & Structural Tells ---
        for phrase in AI_CLICHE_PHRASES:
            is_ascii = phrase.isascii()
            pattern = rf"\b{re.escape(phrase)}\b" if is_ascii else re.escape(phrase)
            matches = list(re.finditer(pattern, text_no_comments, re.IGNORECASE))
            if matches:
                cliche_counter[phrase] += len(matches)
                if ReviewDimension.DE_AI in dim_set:
                    # Locate surrounding sentence for clean review context
                    hit_pos = matches[0].start()
                    hit_text = matches[0].group(0)
                    ctx_start = max(0, text_no_comments.rfind(".", 0, hit_pos) + 1)
                    ctx_end = text_no_comments.find(".", hit_pos)
                    quote = (
                        text_no_comments[ctx_start : ctx_end + 1].strip()
                        if ctx_end != -1
                        else text_no_comments[ctx_start:].strip()
                    )
                    issues.append(
                        ReviewIssue(
                            id=_new_issue_id("r4"),
                            dimension=ReviewDimension.DE_AI,
                            severity=IssueSeverity.MAJOR
                            if len(matches) >= 2 or " " in phrase
                            else IssueSeverity.MINOR,
                            section_id=p.section_id,
                            paragraph_id=p.id,
                            reviewer="deterministic:r4_lexicon",
                            original_quote=quote[:260] if quote else hit_text,
                            issue=(
                                f"High-frequency AI cliché detected: '{hit_text}' "
                                f"({len(matches)}× in paragraph). Replace with concrete academic phrasing."
                            ),
                            suggested_fix="",
                        )
                    )

        if ReviewDimension.DE_AI in dim_set:
            # Structural tell: em-dash overuse (`---` or `—`)
            em_dashes = len(re.findall(r"---|—", text_no_comments))
            if em_dashes >= 2:
                issues.append(
                    ReviewIssue(
                        id=_new_issue_id("r4"),
                        dimension=ReviewDimension.DE_AI,
                        severity=IssueSeverity.MINOR,
                        section_id=p.section_id,
                        paragraph_id=p.id,
                        reviewer="deterministic:r4_structure",
                        original_quote=text_no_comments[:220],
                        issue=(
                            f"Detected {em_dashes} em-dashes in a single paragraph — frequent AI prose tell. "
                            "Convert into concise subordinate clauses or separate sentences."
                        ),
                        suggested_fix="",
                    )
                )

            # Structural tell: repeated "not only ... but also"
            if re.search(r"\bnot only\b[\s\S]{1,120}\bbut also\b", lower_text):
                issues.append(
                    ReviewIssue(
                        id=_new_issue_id("r4"),
                        dimension=ReviewDimension.DE_AI,
                        severity=IssueSeverity.MINOR,
                        section_id=p.section_id,
                        paragraph_id=p.id,
                        reviewer="deterministic:r4_structure",
                        original_quote=text_no_comments[:220],
                        issue="Formulaic 'not only ... but also' construction detected — consider more direct scholarly phrasing.",
                        suggested_fix="",
                    )
                )

    # Cross-paragraph hyphenation inconsistency check (R1)
    if ReviewDimension.TERMINOLOGY in dim_set and paragraphs:
        for compact, forms in hyphen_variants.items():
            if len(forms) > 1:
                sorted_forms = sorted(forms)
                issues.append(
                    ReviewIssue(
                        id=_new_issue_id("r1"),
                        dimension=ReviewDimension.TERMINOLOGY,
                        severity=IssueSeverity.MINOR,
                        section_id=paragraphs[0].section_id,
                        paragraph_id=paragraphs[0].id,
                        reviewer="deterministic:r1_spelling",
                        original_quote=sorted_forms[0],
                        issue=(
                            f"Inconsistent hyphenation across manuscript for '{compact}': "
                            f"found both {', '.join(sorted_forms)}."
                        ),
                        suggested_fix="",
                    )
                )

    total_cliches = sum(cliche_counter.values())
    density = round((total_cliches / max(total_words, 1)) * 1000.0, 2)
    top_cliches = [
        AiClicheHit(phrase=phrase, count=cnt) for phrase, cnt in cliche_counter.most_common(12)
    ]

    metrics = _compute_metrics(
        issues=issues,
        total_words=total_words,
        paragraphs_reviewed=sum(1 for p in paragraphs if p.latex_text.strip()),
        ai_cliche_count=total_cliches,
        ai_density=density,
        mech_transitions=mech_transitions_total,
        top_cliches=top_cliches,
    )
    return issues, metrics


def _compute_metrics(
    issues: list[ReviewIssue],
    total_words: int,
    paragraphs_reviewed: int,
    ai_cliche_count: int,
    ai_density: float,
    mech_transitions: int,
    top_cliches: list[AiClicheHit],
) -> ReviewMetrics:
    dim_counts = {d.value: 0 for d in ReviewDimension}
    sev_counts = {s.value: 0 for s in IssueSeverity}
    for iss in issues:
        dim_counts[iss.dimension.value] = dim_counts.get(iss.dimension.value, 0) + 1
        sev_counts[iss.severity.value] = sev_counts.get(iss.severity.value, 0) + 1

    # Heuristic 10-point readiness index penalized by open critical/major/minor findings
    penalty = sev_counts["critical"] * 1.5 + sev_counts["major"] * 0.6 + sev_counts["minor"] * 0.2
    score = round(max(1.0, min(10.0, 9.6 - penalty)), 1) if paragraphs_reviewed > 0 else None

    return ReviewMetrics(
        total_words_reviewed=total_words,
        paragraphs_reviewed=paragraphs_reviewed,
        ai_cliche_count=ai_cliche_count,
        ai_density_per_1k=ai_density,
        mechanical_transition_count=mech_transitions,
        top_ai_cliches=top_cliches,
        counts_by_dimension=dim_counts,
        counts_by_severity=sev_counts,
        overall_score=score,
    )
