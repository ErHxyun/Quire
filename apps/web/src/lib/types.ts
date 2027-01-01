export type StageId =
  | "literature"
  | "ocr"
  | "knowledge"
  | "template"
  | "writing"
  | "review"
  | "figures"
  | "export";

export type StageStatus =
  | "pending"
  | "running"
  | "waiting_hitl"
  | "completed"
  | "failed";

export interface StageState {
  id: StageId;
  code: string;
  title: string;
  subtitle: string;
  status: StageStatus;
  hitl_gate: string | null;
  summary: string;
  updated_at: string;
}

export interface ProjectMeta {
  id: string;
  title: string;
  topic: string;
  venue_template: string;
  language: "en" | "zh" | "bilingual";
  description: string;
  workspace_path: string;
  created_at: string;
  updated_at: string;
  stages: StageState[];
}

export interface ProjectCreatePayload {
  title: string;
  topic: string;
  venue_template: string;
  language: "en" | "zh" | "bilingual";
  description: string;
}

export interface WorkspaceFileEntry {
  relative_path: string;
  size_bytes: number;
  modified_at: string;
}

export interface WorkspaceFolderSummary {
  folder: string;
  label: string;
  stage_id: StageId;
  file_count: number;
  files: WorkspaceFileEntry[];
}

export interface ProjectWorkspaceResponse {
  project_id: string;
  workspace_path: string;
  folders: WorkspaceFolderSummary[];
}

export interface PipelineEvent {
  id: string;
  project_id: string;
  stage: string;
  level: "info" | "success" | "warning" | "error";
  message: string;
  timestamp: string;
  payload: Record<string, unknown>;
}

export interface SecretStatus {
  is_set: boolean;
  masked: string;
}

export interface KeyTestItem {
  key: string;
  status: "ok" | "error" | "unset";
  detail: string;
  latency_ms: number;
}

export interface SettingsTestResponse {
  results: KeyTestItem[];
}

export interface SettingsData {
  default_language: "en" | "zh" | "bilingual";
  writer_model: string;
  reviewer_gpt_model: string;
  reviewer_claude_model: string;
  r1_terminology_model: string;
  r2_logic_model: string;
  r3_cohesion_model: string;
  r4_de_ai_model: string;
  arbitrator_model: string;
  vlm_qa_model: string;
  gemini_base_url: string;
  openai_base_url: string;
  anthropic_base_url: string;
  ocr_provider: string;
  reader_engine: string;
  unpaywall_email: string;
  agent_figure_gallery_root: string;
  afg_profile_dir: string;
  secrets: Record<string, SecretStatus>;
}

export interface HealthData {
  status: string;
  version: string;
  python_version: string;
  repo_root: string;
  workspaces_dir: string;
  afg_mounted: boolean;
  configured_providers: Record<string, boolean>;
  default_models: Record<string, string>;
}

export type LiteratureSource =
  | "arxiv"
  | "openalex"
  | "semantic_scholar"
  | "pubmed"
  | "acm_dl"
  | "ieee"
  | "dblp"
  | "google_scholar"
  | "manual_import";

export type PaperStatus =
  | "candidate"
  | "approved"
  | "rejected"
  | "downloaded"
  | "manual_pdf_needed";

export interface PaperRecord {
  citekey: string;
  title: string;
  authors: string[];
  year: number | null;
  venue: string;
  doi: string | null;
  arxiv_id: string | null;
  pmid: string | null;
  url: string | null;
  pdf_url: string | null;
  abstract: string;
  citation_count: number | null;
  sources: string[];
  verified: boolean;
  verification_score: number;
  verification_note: string;
  triage_score: number | null;
  priority: "P0" | "P1" | "P2" | null;
  triage_reason: string;
  status: PaperStatus;
  pdf_local_path: string | null;
  bibtex: string;
  added_at: string;
}

export interface SourceSearchReport {
  source: string;
  status: "ok" | "fallback" | "skipped" | "error";
  count: number;
  latency_ms: number;
  note: string;
}

export interface LiteratureManifest {
  project_id: string;
  updated_at: string | null;
  papers: PaperRecord[];
}

export interface LiteratureSearchPayload {
  query: string;
  sources: LiteratureSource[];
  max_per_source: number;
  year_from: number | null;
  year_to: number | null;
  verify_citations: boolean;
  min_title_similarity: number;
}

export interface LiteratureSearchResponse {
  added_count: number;
  merged_count: number;
  filtered_count: number;
  source_reports: SourceSearchReport[];
  papers: PaperRecord[];
}

export interface LiteratureTriageResponse {
  scored_count: number;
  engine: string;
  papers: PaperRecord[];
}

export interface DownloadItemResult {
  citekey: string;
  status: PaperStatus;
  pdf_local_path: string | null;
  note: string;
}

export interface LiteratureDownloadResponse {
  downloaded_count: number;
  manual_needed_count: number;
  results: DownloadItemResult[];
  papers: PaperRecord[];
}

export type OcrEngine =
  | "mineru_api"
  | "mistral_ocr"
  | "pymupdf_local"
  | "docling_cpu";

export type OcrStatus = "pending" | "running" | "completed" | "failed";

export interface OcrQualityReport {
  engine_requested: string;
  engine_used: string;
  fallback_note: string;
  page_count: number;
  word_count: number;
  words_per_page: number;
  formula_count: number;
  unbalanced_math_lines: number;
  table_count: number;
  image_count: number;
  references_stripped: boolean;
  grade: "A" | "B" | "C";
  warnings: string[];
  parsed_at: string;
}

export interface OcrDocumentSummary {
  citekey: string;
  title: string;
  year: number | null;
  venue: string;
  pdf_exists: boolean;
  pdf_size_kb: number;
  status: OcrStatus;
  engine_used: string | null;
  parsed_at: string | null;
  quality: OcrQualityReport | null;
  error_message: string;
}

export interface OcrDocumentDetail extends OcrDocumentSummary {
  markdown: string;
  body_markdown: string;
  references_markdown: string;
  images: string[];
}

export interface OcrRunResponse {
  processed_count: number;
  succeeded_count: number;
  failed_count: number;
  documents: OcrDocumentSummary[];
}

export type ReaderEngine =
  | "notebooklm_bridge"
  | "cloud_rag"
  | "local_extractive";

export interface EvidenceItem {
  citekey: string;
  claim: string;
  verbatim_quote: string;
  section_hint: string;
  quote_verified_in_source: boolean;
}

export interface PaperCard {
  citekey: string;
  title: string;
  authors: string[];
  year: number | null;
  venue: string;
  reader_engine_used: string;
  fallback_note: string;
  generated_at: string;
  research_gap: string;
  core_innovations: string[];
  methodology: string;
  experimental_setup: string;
  key_findings: string[];
  limitations: string[];
  relevance_sections: string[];
  takeaways_for_our_paper: string;
  candidate_terms: string[];
  evidence: EvidenceItem[];
  markdown: string;
}

export interface KnowledgePaperStatus {
  citekey: string;
  title: string;
  year: number | null;
  venue: string;
  has_parsed_md: boolean;
  has_card: boolean;
  reader_engine_used: string | null;
  innovation_count: number;
  evidence_count: number;
  synced_to_notebooklm: boolean;
}

export interface NotebookLmStatus {
  cli_installed: boolean;
  cli_path: string;
  authenticated: boolean;
  notebook_id: string | null;
  synced_source_count: number;
  note: string;
}

export interface GlossaryCandidate {
  term: string;
  frequency: number;
  citekeys: string[];
}

export interface SynthesisOverview {
  comparison_matrix_md: string;
  research_gaps_md: string;
  claim_evidence_map: EvidenceItem[];
  glossary_candidates: GlossaryCandidate[];
  research_wiki_md: string;
  updated_at: string | null;
}

export interface KnowledgeWorkspaceResponse {
  notebooklm_status: NotebookLmStatus;
  papers: KnowledgePaperStatus[];
  cards: PaperCard[];
  synthesis: SynthesisOverview;
}

export interface ExtractCardsResponse {
  processed_count: number;
  succeeded_count: number;
  failed_count: number;
  cards: PaperCard[];
}

export interface QueryKbResponse {
  answer: string;
  engine_used: string;
  cited_citekeys: string[];
  supporting_evidence: EvidenceItem[];
}

// --- Stage 4.0 & 4: LaTeX Template & Paragraph-by-Paragraph Writing ---

export interface TemplateProfile {
  preset_id: string;
  name: string;
  document_class: string;
  class_options: string;
  columns: 1 | 2;
  single_col_width_in: number;
  double_col_width_in: number;
  citation_command: string;
  bib_style: string;
  page_limit: number;
  target_word_budget: number;
  required_blocks: string[];
  packages: string[];
  journal_name?: string;
  uploaded_files: string[];
  main_tex_sample: string;
  source: "uploaded_zip" | "preset";
  confirmed: boolean;
  updated_at: string;
}

export interface TermRule {
  concept: string;
  preferred: string;
  first_use_expand: boolean;
  forbidden_variants: string[];
}

export interface SymbolRule {
  symbol: string;
  meaning: string;
  domain: string;
}

export interface TerminologyLock {
  canonical_terms: TermRule[];
  symbols: SymbolRule[];
  metrics_precision: Record<string, number>;
  approved: boolean;
}

export type ParagraphStatus = "planned" | "drafted" | "edited" | "approved";

export interface ParagraphItem {
  id: string;
  section_id: string;
  order: number;
  goal: string;
  target_words: number;
  assigned_citekeys: string[];
  figure_slot: string | null;
  user_notes: string;
  status: ParagraphStatus;
  latex_text: string;
  word_count: number;
  model_used: string;
  lint_warnings: string[];
  updated_at: string | null;
}

export interface FigureSlotPlan {
  id: string;
  title: string;
  claim: string;
  column_span: "single" | "double";
  section_id: string;
}

export interface SectionOutline {
  id: string;
  title: string;
  latex_heading: string;
  writing_order: number;
  paragraphs: ParagraphItem[];
}

export interface DraftOutline {
  storyline_summary: string;
  core_contributions: string[];
  figure_slots: FigureSlotPlan[];
  sections: SectionOutline[];
  approved: boolean;
  updated_at: string | null;
}

export interface CardReferenceBrief {
  citekey: string;
  title: string;
  year: number | null;
  venue: string;
  core_innovations: string[];
  key_findings: string[];
  relevance_sections: string[];
}

export interface WritingWorkspaceResponse {
  template_profile: TemplateProfile | null;
  template_presets: Array<Record<string, unknown>>;
  writing_prompt_md: string;
  experiment_notes_md: string;
  terminology_lock: TerminologyLock;
  outline: DraftOutline | null;
  glossary_candidates: GlossaryCandidate[];
  available_cards: CardReferenceBrief[];
  manuscript_tex: string;
}

export interface DraftParagraphResponse {
  paragraph: ParagraphItem;
  section_tex: string;
  manuscript_tex: string;
}

// --- Stage 5: Cross-Model 4D Review Console ---

export type ReviewDimension = "terminology" | "logic" | "cohesion" | "de_ai";
export type IssueSeverity = "critical" | "major" | "minor";
export type IssueStatus = "open" | "accepted" | "rejected" | "applied";
export type ReviewEffort = "lite" | "balanced" | "max";

export interface ReviewIssue {
  id: string;
  dimension: ReviewDimension;
  severity: IssueSeverity;
  section_id: string;
  paragraph_id: string;
  reviewer: string;
  original_quote: string;
  issue: string;
  suggested_fix: string;
  status: IssueStatus;
  protected_token_warnings: string[];
}

export interface AiClicheHit {
  phrase: string;
  count: number;
}

export interface ReviewMetrics {
  total_words_reviewed: number;
  paragraphs_reviewed: number;
  ai_cliche_count: number;
  ai_density_per_1k: number;
  mechanical_transition_count: number;
  top_ai_cliches: AiClicheHit[];
  counts_by_dimension: Record<string, number>;
  counts_by_severity: Record<string, number>;
  overall_score: number | null;
}

export interface ReviewRound {
  round_number: number;
  effort: ReviewEffort;
  dimensions: ReviewDimension[];
  models_used: Record<string, string>;
  created_at: string;
  metrics: ReviewMetrics;
  issues: ReviewIssue[];
  changelog_md: string;
  applied_count: number;
}

export interface ReviewWorkspaceResponse {
  rounds: ReviewRound[];
  latest_round: ReviewRound | null;
  configured_models: Record<string, string>;
  drafted_paragraph_count: number;
}

export interface ApplyPatchesResponse {
  applied_count: number;
  skipped_conflicts: number;
  skipped_token_violations: number;
  changelog_md: string;
  round: ReviewRound;
}

// --- Stage 6: AgentFigureGallery & PDF Figure Studio ---

export type FigureStatus =
  | "planned"
  | "style_selected"
  | "rendered"
  | "qa_passed"
  | "qa_needs_fix";

export interface AfgStatus {
  mounted: boolean;
  repo_root: string;
  profile_dir: string;
  cli_available: boolean;
  reference_count: number;
  style_guide_md: string;
  liked_count: number;
  rejected_count: number;
  note: string;
}

export interface AfgCandidateReference {
  ref_id: string;
  title: string;
  plot_type: string;
  source: string;
  score: number;
  tags: string[];
  preview_image_rel: string | null;
  preview_url: string | null;
  script_rel: string | null;
  liked: boolean;
  rejected: boolean;
}

export interface PdfNormalizationReport {
  source_format: string;
  converted_from_raster: boolean;
  is_vector: boolean;
  pdf_path: string;
  preview_png_path: string;
  width_in: number;
  height_in: number;
  effective_dpi: number | null;
  has_type3_fonts: boolean;
  file_size_kb: number;
  warnings: string[];
}

export interface VlmQaReport {
  passed: boolean;
  model_used: string;
  score: number;
  checks: Record<string, boolean>;
  issues: string[];
  suggested_code_fix: string;
  checked_at: string;
}

export interface FigureSpec {
  id: string;
  title: string;
  claim: string;
  plot_type: string;
  column_span: "single" | "double";
  target_width_in: number;
  section_id: string;
  caption: string;
  data_file: string | null;
  selected_ref_ids: string[];
  afg_session_id: string;
  script_path: string | null;
  script_code: string;
  pdf_report: PdfNormalizationReport | null;
  qa_report: VlmQaReport | null;
  status: FigureStatus;
  updated_at: string | null;
}

export interface FigureWorkspaceResponse {
  afg_status: AfgStatus;
  template_single_col_in: number;
  template_double_col_in: number;
  data_files: string[];
  figures: FigureSpec[];
}

export interface QueryGalleryResponse {
  session_id: string;
  engine: string;
  candidates: AfgCandidateReference[];
}

// --- Stage 7: Overleaf LaTeX Export Center ---

export interface AuthorMetadata {
  name: string;
  affiliation: string;
  email: string;
  orcid: string;
}

export interface ExportMetadataConfig {
  title: string;
  authors: AuthorMetadata[];
  keywords: string[];
  acm_ccs_concept: string;
  acknowledgments: string;
  anonymous_submission: boolean;
  include_review_changelog: boolean;
}

export interface PreflightCheckItem {
  id: string;
  label: string;
  passed: boolean;
  severity: "error" | "warning" | "info";
  detail: string;
}

export interface ExportBuildRecord {
  build_id: string;
  zip_filename: string;
  created_at: string;
  template_name: string;
  section_count: number;
  figure_pdf_count: number;
  citation_count: number;
  zip_size_kb: number;
  files_in_zip: string[];
  preflight_passed: boolean;
  compiler_used: string | null;
  compiler_log: string;
}

export interface ExportWorkspaceResponse {
  metadata: ExportMetadataConfig;
  preflight_checks: PreflightCheckItem[];
  preflight_passed: boolean;
  main_tex_preview: string;
  builds: ExportBuildRecord[];
  latex_compiler_available: string | null;
}

export interface StudioFileItem {
  path: string;
  size_bytes: number;
  editable: boolean;
  kind: "tex" | "bib" | "style" | "pdf" | "image" | "other";
}

export interface StudioFileContent {
  path: string;
  content: string;
  size_bytes: number;
}

export interface LatexDiagnostic {
  severity: "error" | "warning";
  file: string;
  line: number | null;
  message: string;
}

export interface LatexCompileResponse {
  ok: boolean;
  compiler_used: string | null;
  entry_file: string;
  pdf_ready: boolean;
  pdf_size_kb: number;
  duration_ms: number;
  log: string;
  diagnostics: LatexDiagnostic[];
}

export interface LatexStudioResponse {
  compiler_available: string | null;
  entry_file: string;
  has_template_zip: boolean;
  files: StudioFileItem[];
  pdf_ready: boolean;
  pdf_updated_at: string | null;
  pdf_size_kb: number;
  last_compile_ok: boolean | null;
  last_compile_duration_ms: number;
  last_compile_log: string;
  diagnostics: LatexDiagnostic[];
}
