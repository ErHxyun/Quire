from __future__ import annotations

from datetime import UTC, datetime

from app.schemas.review import (
    IssueStatus,
    ReviewDimension,
    ReviewIssue,
    ReviewRound,
)
from app.schemas.writing import DraftOutline, ParagraphStatus, TerminologyLock
from app.services.review.scanners import check_protected_tokens
from app.services.writing.drafter import count_latex_words, lint_latex_paragraph

# Priority resolution: Logic (R2) > Terminology Lock (R1) > Cohesion (R3) > De-AI (R4)
DIMENSION_PRIORITY: dict[ReviewDimension, int] = {
    ReviewDimension.LOGIC: 0,
    ReviewDimension.TERMINOLOGY: 1,
    ReviewDimension.COHESION: 2,
    ReviewDimension.DE_AI: 3,
}


def arbitrate_and_apply_patches(
    outline: DraftOutline,
    review_round: ReviewRound,
    terminology_lock: TerminologyLock,
    valid_citekeys: set[str],
    issue_ids: list[str] | None = None,
    skip_token_violations: bool = True,
) -> tuple[int, int, int, str]:
    """
    Editor-in-Chief deterministic arbitration:
    1. Sort target issues by priority (R2 Logic > R1 Terminology > R3 Cohesion > R4 De-AI)
    2. Enforce TeX-Safe Protected Tokens guardrail before any text replacement
    3. Apply non-conflicting surgical patches to paragraphs & generate diff changelog
    """
    id_filter = set(issue_ids) if issue_ids else None
    candidates: list[ReviewIssue] = []
    for iss in review_round.issues:
        if iss.status == IssueStatus.APPLIED:
            continue
        if id_filter is not None:
            if iss.id not in id_filter:
                continue
        elif iss.status != IssueStatus.ACCEPTED:
            continue
        if not iss.suggested_fix.strip() or not iss.original_quote.strip():
            continue
        candidates.append(iss)

    candidates.sort(key=lambda x: DIMENSION_PRIORITY.get(x.dimension, 99))

    para_lookup = {p.id: p for sec in outline.sections for p in sec.paragraphs}

    applied_count = 0
    skipped_conflicts = 0
    skipped_token_violations = 0
    diff_entries: list[str] = [
        f"# Review Round {review_round.round_number} — Revision Changelog",
        "",
        (
            f"_Applied on {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')} "
            "(Priority arbitration: R2 Logic > R1 Terminology > R3 Cohesion > R4 De-AI)._"
        ),
        "",
    ]

    for iss in candidates:
        para = para_lookup.get(iss.paragraph_id)
        if para is None:
            skipped_conflicts += 1
            continue

        # Re-verify Protected Tokens right before mutating LaTeX
        warnings = check_protected_tokens(iss.original_quote, iss.suggested_fix, iss.dimension)
        iss.protected_token_warnings = warnings
        if skip_token_violations and warnings:
            skipped_token_violations += 1
            diff_entries.append(
                f"- **[SKIPPED — PROTECTED TOKEN]** `{iss.id}` (`{iss.dimension.value}` on `{iss.paragraph_id}`): "
                f"{'; '.join(warnings)}"
            )
            continue

        if iss.original_quote not in para.latex_text:
            # Already modified by a higher-priority issue -> conflict skipped cleanly
            skipped_conflicts += 1
            diff_entries.append(
                f"- **[SKIPPED — OVERLAP CONFLICT]** `{iss.id}` (`{iss.dimension.value}` on `{iss.paragraph_id}`): "
                "Target span already modified by higher-priority revision."
            )
            continue

        para.latex_text = para.latex_text.replace(iss.original_quote, iss.suggested_fix, 1)
        para.word_count = count_latex_words(para.latex_text)
        para.status = ParagraphStatus.EDITED
        para.lint_warnings = lint_latex_paragraph(para.latex_text, valid_citekeys, terminology_lock)
        para.updated_at = datetime.now(UTC)

        iss.status = IssueStatus.APPLIED
        applied_count += 1
        diff_entries.extend(
            [
                f"## [{iss.dimension.value.upper()}] `{iss.paragraph_id}` (`{iss.id}` · `{iss.reviewer}`)",
                f"- **Issue**: {iss.issue}",
                f"- **Before**: `{iss.original_quote}`",
                f"- **After**:  `{iss.suggested_fix}`",
                "",
            ]
        )

    changelog_md = "\n".join(diff_entries).rstrip() + "\n"
    return applied_count, skipped_conflicts, skipped_token_violations, changelog_md
