from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class ReviewDimension(str, Enum):
    TERMINOLOGY = "terminology"  # R1: 前后文用词对齐
    LOGIC = "logic"  # R2: 逻辑错误与证据链
    COHESION = "cohesion"  # R3: 句间自然衔接
    DE_AI = "de_ai"  # R4: 避免高频 AI 词汇与去 AI 味


class IssueSeverity(str, Enum):
    CRITICAL = "critical"
    MAJOR = "major"
    MINOR = "minor"


class IssueStatus(str, Enum):
    OPEN = "open"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    APPLIED = "applied"


class ReviewEffort(str, Enum):
    LITE = "lite"
    BALANCED = "balanced"
    MAX = "max"


class ReviewIssue(BaseModel):
    id: str
    dimension: ReviewDimension
    severity: IssueSeverity = IssueSeverity.MINOR
    section_id: str
    paragraph_id: str
    reviewer: str  # e.g. "deterministic:r4" or "openai:gpt-6.3-astra"
    original_quote: str
    issue: str
    suggested_fix: str = ""
    status: IssueStatus = IssueStatus.OPEN
    protected_token_warnings: list[str] = Field(default_factory=list)


class AiClicheHit(BaseModel):
    phrase: str
    count: int


class ReviewMetrics(BaseModel):
    total_words_reviewed: int = 0
    paragraphs_reviewed: int = 0
    ai_cliche_count: int = 0
    ai_density_per_1k: float = 0.0
    mechanical_transition_count: int = 0
    top_ai_cliches: list[AiClicheHit] = Field(default_factory=list)
    counts_by_dimension: dict[str, int] = Field(default_factory=dict)
    counts_by_severity: dict[str, int] = Field(default_factory=dict)
    overall_score: float | None = None


class ReviewRound(BaseModel):
    round_number: int
    effort: ReviewEffort
    dimensions: list[ReviewDimension]
    models_used: dict[str, str] = Field(default_factory=dict)
    created_at: datetime
    metrics: ReviewMetrics
    issues: list[ReviewIssue] = Field(default_factory=list)
    changelog_md: str = ""
    applied_count: int = 0


class ReviewWorkspaceResponse(BaseModel):
    rounds: list[ReviewRound] = Field(default_factory=list)
    latest_round: ReviewRound | None = None
    configured_models: dict[str, str] = Field(default_factory=dict)
    drafted_paragraph_count: int = 0


class RunReviewRequest(BaseModel):
    effort: ReviewEffort = ReviewEffort.BALANCED
    dimensions: list[ReviewDimension] = Field(
        default_factory=lambda: [
            ReviewDimension.TERMINOLOGY,
            ReviewDimension.LOGIC,
            ReviewDimension.COHESION,
            ReviewDimension.DE_AI,
        ]
    )
    paragraph_ids: list[str] | None = None


class IssueDecisionRequest(BaseModel):
    status: Literal["open", "accepted", "rejected"]


class ApplyPatchesRequest(BaseModel):
    issue_ids: list[str] | None = None
    skip_token_violations: bool = True


class ApplyPatchesResponse(BaseModel):
    applied_count: int
    skipped_conflicts: int
    skipped_token_violations: int
    changelog_md: str
    round: ReviewRound
