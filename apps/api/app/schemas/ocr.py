from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class OcrEngine(str, Enum):
    MINERU_API = "mineru_api"
    MISTRAL_OCR = "mistral_ocr"
    PYMUPDF_LOCAL = "pymupdf_local"
    DOCLING_CPU = "docling_cpu"


class OcrStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class OcrQualityReport(BaseModel):
    engine_requested: str
    engine_used: str
    fallback_note: str = ""
    page_count: int = 0
    word_count: int = 0
    words_per_page: float = 0.0
    formula_count: int = 0
    unbalanced_math_lines: int = 0
    table_count: int = 0
    image_count: int = 0
    references_stripped: bool = False
    grade: Literal["A", "B", "C"] = "B"
    warnings: list[str] = Field(default_factory=list)
    parsed_at: datetime


class OcrDocumentSummary(BaseModel):
    citekey: str
    title: str
    year: int | None = None
    venue: str = ""
    pdf_exists: bool
    pdf_size_kb: int = 0
    status: OcrStatus = OcrStatus.PENDING
    engine_used: str | None = None
    parsed_at: datetime | None = None
    quality: OcrQualityReport | None = None
    error_message: str = ""


class OcrDocumentDetail(OcrDocumentSummary):
    markdown: str = ""
    body_markdown: str = ""
    references_markdown: str = ""
    images: list[str] = Field(default_factory=list)


class OcrRunRequest(BaseModel):
    citekeys: list[str] | None = None
    engine: OcrEngine | None = None
    force: bool = False
    fallback_to_local: bool = True


class OcrRunResponse(BaseModel):
    processed_count: int
    succeeded_count: int
    failed_count: int
    documents: list[OcrDocumentSummary]


class OcrSaveMarkdownRequest(BaseModel):
    markdown: str = Field(..., min_length=1)
