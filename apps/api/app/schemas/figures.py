from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class FigureStatus(str, Enum):
    PLANNED = "planned"
    STYLE_SELECTED = "style_selected"
    RENDERED = "rendered"
    QA_PASSED = "qa_passed"
    QA_NEEDS_FIX = "qa_needs_fix"


class AfgStatus(BaseModel):
    mounted: bool
    repo_root: str
    profile_dir: str
    cli_available: bool
    reference_count: int = 0
    style_guide_md: str = ""
    liked_count: int = 0
    rejected_count: int = 0
    note: str = ""


class AfgCandidateReference(BaseModel):
    ref_id: str
    title: str
    plot_type: str = ""
    source: str = ""
    score: float = 0.0
    tags: list[str] = Field(default_factory=list)
    preview_image_rel: str | None = None
    preview_url: str | None = None
    script_rel: str | None = None
    liked: bool = False
    rejected: bool = False


class PdfNormalizationReport(BaseModel):
    source_format: str  # pdf | png | jpg | jpeg | svg | webp
    converted_from_raster: bool = False
    is_vector: bool = True
    pdf_path: str  # relative inside 06_figures/, e.g. pdf/fig1_overview.pdf
    preview_png_path: str  # relative inside 06_figures/, e.g. rendered/fig1_overview_preview.png
    width_in: float = 0.0
    height_in: float = 0.0
    effective_dpi: int | None = None
    has_type3_fonts: bool = False
    file_size_kb: int = 0
    warnings: list[str] = Field(default_factory=list)


class VlmQaReport(BaseModel):
    passed: bool
    model_used: str
    score: float = 8.0
    checks: dict[str, bool] = Field(default_factory=dict)
    issues: list[str] = Field(default_factory=list)
    suggested_code_fix: str = ""
    checked_at: datetime


class FigureSpec(BaseModel):
    id: str
    title: str
    claim: str = ""
    plot_type: str = "bar_comparison"
    column_span: Literal["single", "double"] = "single"
    target_width_in: float = 3.33
    section_id: str = "04_experiments"
    caption: str = ""
    data_file: str | None = None  # relative inside 06_figures/data/
    selected_ref_ids: list[str] = Field(default_factory=list)
    afg_session_id: str = ""
    script_path: str | None = None  # relative inside 06_figures/scripts/
    script_code: str = ""
    pdf_report: PdfNormalizationReport | None = None
    qa_report: VlmQaReport | None = None
    status: FigureStatus = FigureStatus.PLANNED
    updated_at: datetime | None = None


class FigureWorkspaceResponse(BaseModel):
    afg_status: AfgStatus
    template_single_col_in: float
    template_double_col_in: float
    data_files: list[str] = Field(default_factory=list)
    figures: list[FigureSpec] = Field(default_factory=list)


class CreateFigureRequest(BaseModel):
    id: str = Field(..., min_length=2, max_length=64)
    title: str = Field(..., min_length=2, max_length=200)
    claim: str = ""
    plot_type: str = "bar_comparison"
    column_span: Literal["single", "double"] = "single"
    section_id: str = "04_experiments"
    caption: str = ""
    data_file: str | None = None


class QueryGalleryRequest(BaseModel):
    task: str = Field(..., min_length=2, max_length=500)
    plot_type: str = ""
    limit: int = Field(default=12, ge=1, le=40)


class QueryGalleryResponse(BaseModel):
    session_id: str
    engine: str
    candidates: list[AfgCandidateReference]


class PreferReferenceRequest(BaseModel):
    ref_id: str
    action: Literal["like", "reject", "select"]
    session_id: str = ""
    tags: list[str] = Field(default_factory=list)
    note: str = ""
    figure_id: str | None = None


class GeneratePlotRequest(BaseModel):
    use_llm: bool = True
    extra_instructions: str = ""


class ExecutePlotScriptRequest(BaseModel):
    script_code: str = Field(..., min_length=10)


class RunVlmQaRequest(BaseModel):
    use_llm: bool = True


class SaveStyleGuideRequest(BaseModel):
    markdown: str = Field(..., min_length=1)


class FigureUpdateRequest(BaseModel):
    title: str | None = None
    claim: str | None = None
    plot_type: str | None = None
    column_span: Literal["single", "double"] | None = None
    caption: str | None = None
    data_file: str | None = None
    extra_metadata: dict[str, Any] | None = None
