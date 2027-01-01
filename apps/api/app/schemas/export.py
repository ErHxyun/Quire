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


class StudioFileItem(BaseModel):
    path: str
    size_bytes: int = 0
    editable: bool = True
    kind: Literal["tex", "bib", "style", "pdf", "image", "other"] = "other"


class StudioFileContent(BaseModel):
    path: str
    content: str
    size_bytes: int = 0


class StudioFileWriteRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=200)
    content: str = ""


class StudioSyncRequest(BaseModel):
    mode: Literal["pipeline", "template_raw"] = "pipeline"


class LatexDiagnostic(BaseModel):
    severity: Literal["error", "warning"] = "error"
    file: str = ""
    line: int | None = None
    message: str


class LatexCompileRequest(BaseModel):
    entry_file: str | None = None


class LatexCompileResponse(BaseModel):
    ok: bool
    compiler_used: str | None = None
    entry_file: str
    pdf_ready: bool = False
    pdf_size_kb: int = 0
    duration_ms: int = 0
    log: str = ""
    diagnostics: list[LatexDiagnostic] = Field(default_factory=list)


class LatexStudioResponse(BaseModel):
    compiler_available: str | None = None
    entry_file: str = "main.tex"
    has_template_zip: bool = False
    files: list[StudioFileItem] = Field(default_factory=list)
    pdf_ready: bool = False
    pdf_updated_at: datetime | None = None
    pdf_size_kb: int = 0
    last_compile_ok: bool | None = None
    last_compile_duration_ms: int = 0
    last_compile_log: str = ""
    diagnostics: list[LatexDiagnostic] = Field(default_factory=list)
