from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class StageId(str, Enum):
    LITERATURE = "literature"
    OCR = "ocr"
    KNOWLEDGE = "knowledge"
    TEMPLATE = "template"
    WRITING = "writing"
    REVIEW = "review"
    FIGURES = "figures"
    EXPORT = "export"


class StageStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_HITL = "waiting_hitl"
    COMPLETED = "completed"
    FAILED = "failed"


class StageState(BaseModel):
    id: StageId
    code: str
    title: str
    subtitle: str
    status: StageStatus = StageStatus.PENDING
    hitl_gate: str | None = None
    summary: str = ""
    updated_at: datetime


class ProjectCreateRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=180)
    topic: str = Field(..., min_length=2, max_length=500)
    venue_template: str = Field(default="ACM sigconf (acmart)", max_length=120)
    language: str = Field(default="en", pattern="^(en|zh|bilingual)$")
    description: str = Field(default="", max_length=2000)


class ProjectMeta(BaseModel):
    id: str
    title: str
    topic: str
    venue_template: str
    language: str
    description: str
    workspace_path: str
    created_at: datetime
    updated_at: datetime
    stages: list[StageState]


class WorkspaceFileEntry(BaseModel):
    relative_path: str
    size_bytes: int
    modified_at: datetime


class WorkspaceFolderSummary(BaseModel):
    folder: str
    label: str
    stage_id: StageId
    file_count: int
    files: list[WorkspaceFileEntry]


class ProjectWorkspaceResponse(BaseModel):
    project_id: str
    workspace_path: str
    folders: list[WorkspaceFolderSummary]


class PipelineEvent(BaseModel):
    id: str
    project_id: str
    stage: str
    level: str = "info"  # info | success | warning | error
    message: str
    timestamp: datetime
    payload: dict[str, Any] = Field(default_factory=dict)


class SecretStatus(BaseModel):
    is_set: bool
    masked: str


class SettingsReadResponse(BaseModel):
    default_language: str
    # Models
    writer_model: str
    reviewer_gpt_model: str
    reviewer_claude_model: str
    r1_terminology_model: str
    r2_logic_model: str
    r3_cohesion_model: str
    r4_de_ai_model: str
    arbitrator_model: str
    vlm_qa_model: str
    # Base URLs
    gemini_base_url: str
    openai_base_url: str
    anthropic_base_url: str
    # OCR & Reader & Literature
    ocr_provider: str
    reader_engine: str
    unpaywall_email: str
    agent_figure_gallery_root: str
    afg_profile_dir: str
    # Masked secrets
    secrets: dict[str, SecretStatus]


class SettingsUpdateRequest(BaseModel):
    default_language: str | None = Field(default=None, pattern="^(en|zh|bilingual)$")
    writer_model: str | None = None
    reviewer_gpt_model: str | None = None
    reviewer_claude_model: str | None = None
    r1_terminology_model: str | None = None
    r2_logic_model: str | None = None
    r3_cohesion_model: str | None = None
    r4_de_ai_model: str | None = None
    arbitrator_model: str | None = None
    vlm_qa_model: str | None = None
    gemini_base_url: str | None = None
    openai_base_url: str | None = None
    anthropic_base_url: str | None = None
    ocr_provider: str | None = None
    reader_engine: str | None = None
    unpaywall_email: str | None = None
    agent_figure_gallery_root: str | None = None
    afg_profile_dir: str | None = None
    # Optional secret updates: omit or empty string keeps existing; "__CLEAR__" clears
    secrets: dict[str, str] | None = None


class KeyTestItem(BaseModel):
    key: str
    status: Literal["ok", "error", "unset"]
    detail: str = ""
    latency_ms: int = 0


class SettingsTestResponse(BaseModel):
    results: list[KeyTestItem]


class HealthResponse(BaseModel):
    status: str
    version: str
    python_version: str
    repo_root: str
    workspaces_dir: str
    afg_mounted: bool
    configured_providers: dict[str, bool]
    default_models: dict[str, str]
