from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException

from app.core.events import event_bus
from app.core.workspace import load_project, update_stage_status
from app.schemas.models import StageId, StageStatus
from app.schemas.review import (
    ApplyPatchesRequest,
    ApplyPatchesResponse,
    IssueDecisionRequest,
    IssueSeverity,
    IssueStatus,
    ReviewIssue,
    ReviewRound,
    ReviewWorkspaceResponse,
    RunReviewRequest,
)
from app.services.knowledge.service import _kb_dir, _load_all_cards
from app.services.literature.service import load_manifest
from app.services.review.arbitrator import arbitrate_and_apply_patches
from app.services.review.reviewers import (
    get_configured_review_models,
    run_cross_model_reviewers,
)
from app.services.review.scanners import _compute_metrics, run_deterministic_scanners
from app.services.writing.service import (
    _draft_dir,
    _persist_outline_and_tex,
    load_outline,
    load_terminology_lock,
)

logger = logging.getLogger(__name__)


def _review_dir(project_id: str) -> Path:
    project = load_project(project_id)
    path = Path(project.workspace_path) / "05_review"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _round_dir(project_id: str, round_number: int) -> Path:
    path = _review_dir(project_id) / f"round_{round_number}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _save_round(project_id: str, review_round: ReviewRound) -> None:
    rdir = _round_dir(project_id, review_round.round_number)
    (rdir / "review_report.json").write_text(
        review_round.model_dump_json(indent=2), encoding="utf-8"
    )
    if review_round.changelog_md:
        (rdir / "diff_changelog.md").write_text(review_round.changelog_md, encoding="utf-8")


def _load_rounds(project_id: str) -> list[ReviewRound]:
    rroot = _review_dir(project_id)
    rounds: list[ReviewRound] = []
    for child in sorted(rroot.glob("round_*")):
        rep = child / "review_report.json"
        if rep.is_file():
            try:
                rounds.append(ReviewRound.model_validate_json(rep.read_text(encoding="utf-8")))
            except Exception as exc:  # noqa: BLE001
                logger.warning("Corrupt review round %s: %s", rep, exc)
    rounds.sort(key=lambda r: r.round_number)
    return rounds


def _load_round(project_id: str, round_number: int) -> ReviewRound:
    rep = _round_dir(project_id, round_number) / "review_report.json"
    if not rep.is_file():
        raise HTTPException(status_code=404, detail=f"Review round {round_number} not found")
    return ReviewRound.model_validate_json(rep.read_text(encoding="utf-8"))


def _sync_review_stage(project_id: str, rounds: list[ReviewRound]) -> None:
    if not rounds:
        update_stage_status(
            project_id, StageId.REVIEW, StageStatus.PENDING, "No review rounds executed yet"
        )
        return
    latest = rounds[-1]
    open_crit = sum(
        1
        for i in latest.issues
        if i.severity == IssueSeverity.CRITICAL
        and i.status in (IssueStatus.OPEN, IssueStatus.ACCEPTED)
    )
    open_maj = sum(
        1
        for i in latest.issues
        if i.severity == IssueSeverity.MAJOR
        and i.status in (IssueStatus.OPEN, IssueStatus.ACCEPTED)
    )
    if open_crit == 0 and open_maj == 0:
        update_stage_status(
            project_id,
            StageId.REVIEW,
            StageStatus.COMPLETED,
            f"Round {latest.round_number} converged (0 critical, 0 major open; score {latest.metrics.overall_score}/10)",
        )
    else:
        update_stage_status(
            project_id,
            StageId.REVIEW,
            StageStatus.WAITING_HITL,
            f"Round {latest.round_number}: {open_crit} critical, {open_maj} major open — review diffs",
        )


def get_review_workspace(project_id: str) -> ReviewWorkspaceResponse:
    load_project(project_id)
    rounds = _load_rounds(project_id)
    outline = load_outline(project_id)
    drafted_cnt = (
        sum(1 for s in outline.sections for p in s.paragraphs if p.latex_text.strip())
        if outline
        else 0
    )
    return ReviewWorkspaceResponse(
        rounds=rounds,
        latest_round=rounds[-1] if rounds else None,
        configured_models=get_configured_review_models(),
        drafted_paragraph_count=drafted_cnt,
    )


async def run_review_round(project_id: str, req: RunReviewRequest) -> ReviewRound:
    load_project(project_id)
    outline = load_outline(project_id)
    if outline is None:
        raise HTTPException(
            status_code=400, detail="Draft at least one paragraph in W4 before running 4D Review."
        )

    all_drafted = [p for sec in outline.sections for p in sec.paragraphs if p.latex_text.strip()]
    if req.paragraph_ids:
        target_set = set(req.paragraph_ids)
        paragraphs = [p for p in all_drafted if p.id in target_set]
    else:
        paragraphs = all_drafted

    if not paragraphs:
        raise HTTPException(
            status_code=400,
            detail="No drafted paragraphs available to review. Write at least 1 paragraph in W4 first.",
        )

    existing_rounds = _load_rounds(project_id)
    next_round_num = (existing_rounds[-1].round_number + 1) if existing_rounds else 1

    update_stage_status(
        project_id,
        StageId.REVIEW,
        StageStatus.RUNNING,
        f"Running Round {next_round_num} ({req.effort.value}) across {len(paragraphs)} paragraph(s)...",
    )
    await event_bus.publish(
        project_id,
        stage="review",
        level="info",
        message=(
            f"Starting Review Round {next_round_num} (effort={req.effort.value}, "
            f"dims={[d.value for d in req.dimensions]}) on {len(paragraphs)} paragraph(s)..."
        ),
    )

    terminology = load_terminology_lock(project_id)
    manifest = load_manifest(project_id)
    valid_citekeys = {p.citekey for p in manifest.papers}
    figure_slot_ids = {f.id for f in outline.figure_slots}

    # Step A: Fast deterministic R1-R4 pre-scanners
    det_issues, det_metrics = run_deterministic_scanners(
        paragraphs=paragraphs,
        terminology_lock=terminology,
        valid_citekeys=valid_citekeys,
        figure_slot_ids=figure_slot_ids,
        dimensions=req.dimensions,
    )

    # Step B: Parallel cross-model reviewers (GPT-6.3-Astra + Claude Opus 5.5)
    cards = _load_all_cards(_kb_dir(project_id))
    exp_file = _draft_dir(project_id) / "experiment_notes.md"
    exp_notes = exp_file.read_text(encoding="utf-8") if exp_file.is_file() else ""

    llm_issues, models_used = await run_cross_model_reviewers(
        dimensions=req.dimensions,
        effort=req.effort,
        paragraphs=paragraphs,
        terminology_lock=terminology,
        cards=cards,
        experiment_notes_md=exp_notes,
    )

    merged_issues: list[ReviewIssue] = det_issues + llm_issues
    metrics = _compute_metrics(
        issues=merged_issues,
        total_words=det_metrics.total_words_reviewed,
        paragraphs_reviewed=det_metrics.paragraphs_reviewed,
        ai_cliche_count=det_metrics.ai_cliche_count,
        ai_density=det_metrics.ai_density_per_1k,
        mech_transitions=det_metrics.mechanical_transition_count,
        top_cliches=det_metrics.top_ai_cliches,
    )

    review_round = ReviewRound(
        round_number=next_round_num,
        effort=req.effort,
        dimensions=req.dimensions,
        models_used=models_used,
        created_at=datetime.now(UTC),
        metrics=metrics,
        issues=merged_issues,
    )
    _save_round(project_id, review_round)
    _sync_review_stage(project_id, _load_rounds(project_id))

    await event_bus.publish(
        project_id,
        stage="review",
        level="success",
        message=(
            f"Round {next_round_num} complete: {len(merged_issues)} findings "
            f"(AI density: {metrics.ai_density_per_1k}/1k words, score: {metrics.overall_score}/10)."
        ),
    )
    return review_round


async def update_issue_decision(
    project_id: str,
    round_number: int,
    issue_id: str,
    req: IssueDecisionRequest,
) -> ReviewRound:
    review_round = _load_round(project_id, round_number)
    target = next((i for i in review_round.issues if i.id == issue_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail=f"Issue '{issue_id}' not found")
    if target.status == IssueStatus.APPLIED:
        raise HTTPException(status_code=400, detail="Issue has already been applied to manuscript.")
    target.status = IssueStatus(req.status)
    _save_round(project_id, review_round)
    _sync_review_stage(project_id, _load_rounds(project_id))
    return review_round


async def apply_round_patches(
    project_id: str,
    round_number: int,
    req: ApplyPatchesRequest,
) -> ApplyPatchesResponse:
    outline = load_outline(project_id)
    if outline is None:
        raise HTTPException(status_code=404, detail="Outline not found")
    review_round = _load_round(project_id, round_number)
    terminology = load_terminology_lock(project_id)
    manifest = load_manifest(project_id)
    valid_citekeys = {p.citekey for p in manifest.papers}

    applied, conflicts, token_skips, changelog = arbitrate_and_apply_patches(
        outline=outline,
        review_round=review_round,
        terminology_lock=terminology,
        valid_citekeys=valid_citekeys,
        issue_ids=req.issue_ids,
        skip_token_violations=req.skip_token_violations,
    )

    if applied > 0:
        _persist_outline_and_tex(project_id, outline)

    review_round.applied_count += applied
    review_round.changelog_md = changelog
    _save_round(project_id, review_round)
    _sync_review_stage(project_id, _load_rounds(project_id))

    await event_bus.publish(
        project_id,
        stage="review",
        level="success" if applied > 0 else "warning",
        message=(
            f"Round {round_number} arbitration applied {applied} patch(es) to 04_draft/ "
            f"({conflicts} overlap skipped, {token_skips} protected-token violations blocked)."
        ),
    )

    return ApplyPatchesResponse(
        applied_count=applied,
        skipped_conflicts=conflicts,
        skipped_token_violations=token_skips,
        changelog_md=changelog,
        round=review_round,
    )
