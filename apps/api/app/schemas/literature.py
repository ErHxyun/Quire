from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class LiteratureSource(str, Enum):
    ARXIV = "arxiv"
    OPENALEX = "openalex"
    SEMANTIC_SCHOLAR = "semantic_scholar"
    PUBMED = "pubmed"
    ACM_DL = "acm_dl"
    IEEE = "ieee"
    DBLP = "dblp"
    GOOGLE_SCHOLAR = "google_scholar"
    MANUAL_IMPORT = "manual_import"


class PaperStatus(str, Enum):
    CANDIDATE = "candidate"
    APPROVED = "approved"
    REJECTED = "rejected"
    DOWNLOADED = "downloaded"
    MANUAL_PDF_NEEDED = "manual_pdf_needed"


class RawCandidatePaper(BaseModel):
    """Normalized record emitted by any individual bibliographic connector."""

    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    venue: str = ""
    doi: str | None = None
    arxiv_id: str | None = None
    pmid: str | None = None
    url: str | None = None
    pdf_url: str | None = None
    abstract: str = ""
    citation_count: int | None = None
    source: LiteratureSource
    authoritative: bool = True


class PaperRecord(BaseModel):
    """Canonical verified paper entry persisted in 01_literature/manifest.json."""

    citekey: str
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    venue: str = ""
    doi: str | None = None
    arxiv_id: str | None = None
    pmid: str | None = None
    url: str | None = None
    pdf_url: str | None = None
    abstract: str = ""
    citation_count: int | None = None
    sources: list[str] = Field(default_factory=list)
    verified: bool = False
    verification_score: float = 0.0
    verification_note: str = ""
    triage_score: int | None = Field(default=None, ge=1, le=5)
    priority: Literal["P0", "P1", "P2"] | None = None
    triage_reason: str = ""
    status: PaperStatus = PaperStatus.CANDIDATE
    pdf_local_path: str | None = None
    bibtex: str = ""
    added_at: datetime


class SourceSearchReport(BaseModel):
    source: str
    status: Literal["ok", "fallback", "skipped", "error"]
    count: int = 0
    latency_ms: int = 0
    note: str = ""


class LiteratureManifest(BaseModel):
    project_id: str
    updated_at: datetime | None = None
    papers: list[PaperRecord] = Field(default_factory=list)


class LiteratureSearchRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=400)
    sources: list[LiteratureSource] = Field(
        default_factory=lambda: [
            LiteratureSource.ARXIV,
            LiteratureSource.OPENALEX,
            LiteratureSource.SEMANTIC_SCHOLAR,
            LiteratureSource.PUBMED,
            LiteratureSource.ACM_DL,
            LiteratureSource.IEEE,
            LiteratureSource.DBLP,
        ]
    )
    max_per_source: int = Field(default=6, ge=1, le=25)
    year_from: int | None = Field(default=None, ge=1950, le=2035)
    year_to: int | None = Field(default=None, ge=1950, le=2035)
    verify_citations: bool = True
    min_title_similarity: float = Field(default=0.7, ge=0.5, le=1.0)


class LiteratureSearchResponse(BaseModel):
    added_count: int
    merged_count: int
    filtered_count: int
    source_reports: list[SourceSearchReport]
    papers: list[PaperRecord]


class LiteratureTriageRequest(BaseModel):
    research_topic: str | None = None
    use_llm: bool = True


class LiteratureTriageResponse(BaseModel):
    scored_count: int
    engine: str
    papers: list[PaperRecord]


class PaperDecisionsRequest(BaseModel):
    decisions: dict[str, Literal["approved", "rejected", "candidate"]]


class LiteratureDownloadRequest(BaseModel):
    citekeys: list[str] | None = None


class DownloadItemResult(BaseModel):
    citekey: str
    status: PaperStatus
    pdf_local_path: str | None = None
    note: str = ""


class LiteratureDownloadResponse(BaseModel):
    downloaded_count: int
    manual_needed_count: int
    results: list[DownloadItemResult]
    papers: list[PaperRecord]


class BibtexImportRequest(BaseModel):
    bibtex_content: str = Field(..., min_length=10, max_length=500_000)
    verify_citations: bool = True
