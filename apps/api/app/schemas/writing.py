from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class TemplateProfile(BaseModel):
    """Parsed conference/journal LaTeX template specification stored in 00_template/template_profile.json."""

    preset_id: str = "custom_zip"
    name: str
    document_class: str = "acmart"
    class_options: str = "sigconf"
    columns: Literal[1, 2] = 2
    single_col_width_in: float = 3.33
    double_col_width_in: float = 7.0
    citation_command: str = r"\citep"
    bib_style: str = "ACM-Reference-Format"
    page_limit: int = 8
    target_word_budget: int = 6500
    required_blocks: list[str] = Field(default_factory=list)
    packages: list[str] = Field(default_factory=list)
    journal_name: str = ""
    uploaded_files: list[str] = Field(default_factory=list)
    main_tex_sample: str = ""
    source: Literal["uploaded_zip", "preset"] = "preset"
    confirmed: bool = True
    updated_at: datetime


class TermRule(BaseModel):
    concept: str
    preferred: str
    first_use_expand: bool = False
    forbidden_variants: list[str] = Field(default_factory=list)


class SymbolRule(BaseModel):
    symbol: str
    meaning: str
    domain: str = ""


class TerminologyLock(BaseModel):
    canonical_terms: list[TermRule] = Field(default_factory=list)
    symbols: list[SymbolRule] = Field(default_factory=list)
    metrics_precision: dict[str, int] = Field(default_factory=dict)
    approved: bool = False


class ParagraphStatus(str, Enum):
    PLANNED = "planned"
    DRAFTED = "drafted"
    EDITED = "edited"
    APPROVED = "approved"


class ParagraphItem(BaseModel):
    id: str
    section_id: str
    order: int
    goal: str
    target_words: int = Field(default=150, ge=40, le=600)
    assigned_citekeys: list[str] = Field(default_factory=list)
    figure_slot: str | None = None
    user_notes: str = ""
    status: ParagraphStatus = ParagraphStatus.PLANNED
    latex_text: str = ""
    word_count: int = 0
    model_used: str = ""
    lint_warnings: list[str] = Field(default_factory=list)
    updated_at: datetime | None = None


class FigureSlotPlan(BaseModel):
    id: str
    title: str
    claim: str = ""
    column_span: Literal["single", "double"] = "single"
    section_id: str = ""


class SectionOutline(BaseModel):
    id: str
    title: str
    latex_heading: str
    writing_order: int
    paragraphs: list[ParagraphItem] = Field(default_factory=list)


class DraftOutline(BaseModel):
    storyline_summary: str = ""
    core_contributions: list[str] = Field(default_factory=list)
    figure_slots: list[FigureSlotPlan] = Field(default_factory=list)
    sections: list[SectionOutline] = Field(default_factory=list)
    approved: bool = False
    updated_at: datetime | None = None


class CardReferenceBrief(BaseModel):
    citekey: str
    title: str
    year: int | None = None
    venue: str = ""
    core_innovations: list[str] = Field(default_factory=list)
    key_findings: list[str] = Field(default_factory=list)
    relevance_sections: list[str] = Field(default_factory=list)


class WritingWorkspaceResponse(BaseModel):
    template_profile: TemplateProfile | None = None
    template_presets: list[dict[str, Any]] = Field(default_factory=list)
    writing_prompt_md: str = ""
    experiment_notes_md: str = ""
    terminology_lock: TerminologyLock
    outline: DraftOutline | None = None
    glossary_candidates: list[dict[str, Any]] = Field(default_factory=list)
    available_cards: list[CardReferenceBrief] = Field(default_factory=list)
    manuscript_tex: str = ""


class TemplatePresetRequest(BaseModel):
    preset_id: str


class TemplateProfileUpdateRequest(BaseModel):
    name: str | None = None
    document_class: str | None = None
    class_options: str | None = None
    columns: Literal[1, 2] | None = None
    single_col_width_in: float | None = Field(default=None, gt=1.0, lt=10.0)
    double_col_width_in: float | None = Field(default=None, gt=2.0, lt=12.0)
    citation_command: str | None = None
    bib_style: str | None = None
    page_limit: int | None = Field(default=None, ge=1, le=60)
    target_word_budget: int | None = Field(default=None, ge=500, le=30000)
    required_blocks: list[str] | None = None
    journal_name: str | None = None
    confirmed: bool | None = None


class SavePromptsRequest(BaseModel):
    writing_prompt_md: str
    experiment_notes_md: str = ""


class GenerateOutlineRequest(BaseModel):
    use_llm: bool = True


class DraftParagraphRequest(BaseModel):
    steering_note: str | None = None
    use_llm: bool = True
    allow_unapproved_outline: bool = False


class SaveParagraphRequest(BaseModel):
    latex_text: str | None = None
    goal: str | None = None
    target_words: int | None = Field(default=None, ge=40, le=600)
    assigned_citekeys: list[str] | None = None
    figure_slot: str | None = None
    user_notes: str | None = None
    status: ParagraphStatus | None = None


class AddParagraphRequest(BaseModel):
    section_id: str
    goal: str = Field(..., min_length=3, max_length=600)
    target_words: int = Field(default=150, ge=40, le=600)
    assigned_citekeys: list[str] = Field(default_factory=list)
    figure_slot: str | None = None
    user_notes: str = ""


class DraftParagraphResponse(BaseModel):
    paragraph: ParagraphItem
    section_tex: str
    manuscript_tex: str
