from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class AuthorMetadata(BaseModel):
    name: str = ""
    affiliation: str = ""
    email: str = ""
    orcid: str = ""


class ExportMetadataConfig(BaseModel):
    title: str = ""
    authors: list[AuthorMetadata] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    acm_ccs_concept: str = "Computing methodologies~Natural language generation"
    acknowledgments: str = ""
    anonymous_submission: bool = False
    include_review_changelog: bool = True


class PreflightCheckItem(BaseModel):
    id: str
    label: str
    passed: bool
    severity: Literal["error", "warning", "info"] = "info"
    detail: str = ""


class ExportBuildRecord(BaseModel):
    build_id: str
    zip_filename: str
    created_at: datetime
    template_name: str
    section_count: int = 0
    figure_pdf_count: int = 0
    citation_count: int = 0
    zip_size_kb: int = 0
    files_in_zip: list[str] = Field(default_factory=list)
    preflight_passed: bool = False
    compiler_used: str | None = None
    compiler_log: str = ""


class ExportWorkspaceResponse(BaseModel):
    metadata: ExportMetadataConfig
    preflight_checks: list[PreflightCheckItem] = Field(default_factory=list)
    preflight_passed: bool = False
    main_tex_preview: str = ""
    builds: list[ExportBuildRecord] = Field(default_factory=list)
    latex_compiler_available: str | None = None


class BuildExportRequest(BaseModel):
    run_compiler_check: bool = False
