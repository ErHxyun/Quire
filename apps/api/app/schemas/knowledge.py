from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class ReaderEngine(str, Enum):
    NOTEBOOKLM_BRIDGE = "notebooklm_bridge"
    CLOUD_RAG = "cloud_rag"
    LOCAL_EXTRACTIVE = "local_extractive"


class EvidenceItem(BaseModel):
    citekey: str
    claim: str
    verbatim_quote: str
    section_hint: str = ""
    quote_verified_in_source: bool = False


class PaperCard(BaseModel):
    citekey: str
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    venue: str = ""
    reader_engine_used: str
    fallback_note: str = ""
    generated_at: datetime
    research_gap: str = ""
    core_innovations: list[str] = Field(default_factory=list)
    methodology: str = ""
    experimental_setup: str = ""
    key_findings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    relevance_sections: list[str] = Field(default_factory=list)
    takeaways_for_our_paper: str = ""
    candidate_terms: list[str] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    markdown: str = ""


class KnowledgePaperStatus(BaseModel):
    citekey: str
    title: str
    year: int | None = None
    venue: str = ""
    has_parsed_md: bool
    has_card: bool
    reader_engine_used: str | None = None
    innovation_count: int = 0
    evidence_count: int = 0
    synced_to_notebooklm: bool = False


class NotebookLmStatus(BaseModel):
    cli_installed: bool
    cli_path: str = ""
    authenticated: bool = False
    notebook_id: str | None = None
    synced_source_count: int = 0
    note: str = ""


class GlossaryCandidate(BaseModel):
    term: str
    frequency: int
    citekeys: list[str] = Field(default_factory=list)


class SynthesisOverview(BaseModel):
    comparison_matrix_md: str = ""
    research_gaps_md: str = ""
    claim_evidence_map: list[EvidenceItem] = Field(default_factory=list)
    glossary_candidates: list[GlossaryCandidate] = Field(default_factory=list)
    research_wiki_md: str = ""
    updated_at: datetime | None = None


class KnowledgeWorkspaceResponse(BaseModel):
    notebooklm_status: NotebookLmStatus
    papers: list[KnowledgePaperStatus]
    cards: list[PaperCard]
    synthesis: SynthesisOverview


class ExtractCardsRequest(BaseModel):
    citekeys: list[str] | None = None
    engine: ReaderEngine | None = None
    force: bool = False
    allow_fallback: bool = True


class ExtractCardsResponse(BaseModel):
    processed_count: int
    succeeded_count: int
    failed_count: int
    cards: list[PaperCard]


class SynthesizeKbRequest(BaseModel):
    use_llm: bool = True


class SaveMarkdownPayload(BaseModel):
    markdown: str = Field(..., min_length=1)


class QueryKbRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=2000)
    citekeys: list[str] | None = None
    use_notebooklm: bool = False


class QueryKbResponse(BaseModel):
    answer: str
    engine_used: str
    cited_citekeys: list[str] = Field(default_factory=list)
    supporting_evidence: list[EvidenceItem] = Field(default_factory=list)
