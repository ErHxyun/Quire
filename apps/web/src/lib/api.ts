import type {
  AfgStatus,
  ApplyPatchesResponse,
  DraftOutline,
  DraftParagraphResponse,
  ExportBuildRecord,
  ExportMetadataConfig,
  ExportWorkspaceResponse,
  ExtractCardsResponse,
  FigureSpec,
  FigureWorkspaceResponse,
  HealthData,
  KnowledgeWorkspaceResponse,
  LatexCompileResponse,
  LatexStudioResponse,
  LiteratureDownloadResponse,
  LiteratureManifest,
  LiteratureSearchPayload,
  LiteratureSearchResponse,
  LiteratureTriageResponse,
  OcrDocumentDetail,
  OcrDocumentSummary,
  OcrEngine,
  OcrRunResponse,
  PaperCard,
  PaperRecord,
  ParagraphStatus,
  PipelineEvent,
  ProjectCreatePayload,
  ProjectMeta,
  ProjectWorkspaceResponse,
  QueryGalleryResponse,
  QueryKbResponse,
  ReaderEngine,
  ReviewDimension,
  ReviewEffort,
  ReviewRound,
  ReviewWorkspaceResponse,
  SettingsData,
  SettingsTestResponse,
  StudioFileContent,
  SynthesisOverview,
  TemplateProfile,
  TerminologyLock,
  WritingWorkspaceResponse,
} from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://127.0.0.1:8000";

export function getStoredStudioToken(): string {
  if (typeof window === "undefined") return "";
  return window.localStorage.getItem("studio_access_token") || "";
}

export function setStoredStudioToken(token: string): void {
  if (typeof window === "undefined") return;
  const cleaned = token.trim();
  if (cleaned) {
    window.localStorage.setItem("studio_access_token", cleaned);
  } else {
    window.localStorage.removeItem("studio_access_token");
  }
}

function appendTokenParam(url: string): string {
  const token = getStoredStudioToken();
  if (!token) return url;
  const sep = url.includes("?") ? "&" : "?";
  return `${url}${sep}token=${encodeURIComponent(token)}`;
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getStoredStudioToken();
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { "X-Studio-Token": token } : {}),
      ...(init?.headers ?? {}),
    },
    cache: "no-store",
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`API ${res.status}: ${text || res.statusText}`);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export function getHealth(): Promise<HealthData> {
  return apiFetch<HealthData>("/api/health");
}

export function listProjects(): Promise<ProjectMeta[]> {
  return apiFetch<ProjectMeta[]>("/api/projects");
}

export function createProject(payload: ProjectCreatePayload): Promise<ProjectMeta> {
  return apiFetch<ProjectMeta>("/api/projects", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteProject(projectId: string): Promise<void> {
  return apiFetch<void>(`/api/projects/${encodeURIComponent(projectId)}`, {
    method: "DELETE",
  });
}

export function getProjectWorkspace(
  projectId: string
): Promise<ProjectWorkspaceResponse> {
  return apiFetch<ProjectWorkspaceResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/workspace`
  );
}

export function pingPipeline(projectId: string): Promise<PipelineEvent[]> {
  return apiFetch<PipelineEvent[]>(
    `/api/projects/${encodeURIComponent(projectId)}/ping-pipeline`,
    { method: "POST" }
  );
}

export function getSettings(): Promise<SettingsData> {
  return apiFetch<SettingsData>("/api/settings");
}

export function updateSettings(
  payload: Record<string, unknown>
): Promise<SettingsData> {
  return apiFetch<SettingsData>("/api/settings", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function testSettingsKeys(): Promise<SettingsTestResponse> {
  return apiFetch<SettingsTestResponse>("/api/settings/test", {
    method: "POST",
  });
}

export function getProjectEventsUrl(projectId: string): string {
  return appendTokenParam(
    `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/events`
  );
}

// --- Stage 1: Literature Discovery API ---

export function getLiterature(projectId: string): Promise<LiteratureManifest> {
  return apiFetch<LiteratureManifest>(
    `/api/projects/${encodeURIComponent(projectId)}/literature`
  );
}

export function searchLiterature(
  projectId: string,
  payload: LiteratureSearchPayload
): Promise<LiteratureSearchResponse> {
  return apiFetch<LiteratureSearchResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/literature/search`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

export function triageLiterature(
  projectId: string,
  payload: { research_topic?: string; use_llm?: boolean }
): Promise<LiteratureTriageResponse> {
  return apiFetch<LiteratureTriageResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/literature/triage`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

export function applyPaperDecisions(
  projectId: string,
  decisions: Record<string, "approved" | "rejected" | "candidate">
): Promise<LiteratureManifest> {
  return apiFetch<LiteratureManifest>(
    `/api/projects/${encodeURIComponent(projectId)}/literature/decisions`,
    { method: "PATCH", body: JSON.stringify({ decisions }) }
  );
}

export function downloadLiteraturePdfs(
  projectId: string,
  citekeys?: string[]
): Promise<LiteratureDownloadResponse> {
  return apiFetch<LiteratureDownloadResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/literature/download`,
    { method: "POST", body: JSON.stringify({ citekeys: citekeys ?? null }) }
  );
}

export async function uploadPaperPdf(
  projectId: string,
  citekey: string,
  file: File
): Promise<PaperRecord> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(
    `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/literature/${encodeURIComponent(citekey)}/upload-pdf`,
    { method: "POST", body: form }
  );
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`Upload failed (${res.status}): ${text}`);
  }
  return (await res.json()) as PaperRecord;
}

export function importBibtex(
  projectId: string,
  bibtexContent: string,
  verifyCitations = true
): Promise<LiteratureSearchResponse> {
  return apiFetch<LiteratureSearchResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/literature/import-bibtex`,
    {
      method: "POST",
      body: JSON.stringify({
        bibtex_content: bibtexContent,
        verify_citations: verifyCitations,
      }),
    }
  );
}

export function deletePaper(
  projectId: string,
  citekey: string
): Promise<LiteratureManifest> {
  return apiFetch<LiteratureManifest>(
    `/api/projects/${encodeURIComponent(projectId)}/literature/${encodeURIComponent(citekey)}`,
    { method: "DELETE" }
  );
}

export function getBibtexExportUrl(projectId: string): string {
  return `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/literature/bibtex`;
}

// --- Stage 2: Specialized OCR API ---

export function listOcrDocuments(projectId: string): Promise<OcrDocumentSummary[]> {
  return apiFetch<OcrDocumentSummary[]>(
    `/api/projects/${encodeURIComponent(projectId)}/ocr`
  );
}

export function runOcrBatch(
  projectId: string,
  payload: {
    citekeys?: string[];
    engine?: OcrEngine;
    force?: boolean;
    fallback_to_local?: boolean;
  }
): Promise<OcrRunResponse> {
  return apiFetch<OcrRunResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/ocr/run`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

export function getOcrDocument(
  projectId: string,
  citekey: string
): Promise<OcrDocumentDetail> {
  return apiFetch<OcrDocumentDetail>(
    `/api/projects/${encodeURIComponent(projectId)}/ocr/${encodeURIComponent(citekey)}`
  );
}

export function saveOcrMarkdown(
  projectId: string,
  citekey: string,
  markdown: string
): Promise<OcrDocumentDetail> {
  return apiFetch<OcrDocumentDetail>(
    `/api/projects/${encodeURIComponent(projectId)}/ocr/${encodeURIComponent(citekey)}/markdown`,
    { method: "PUT", body: JSON.stringify({ markdown }) }
  );
}

export function getOcrPdfUrl(projectId: string, citekey: string): string {
  return `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/ocr/${encodeURIComponent(citekey)}/pdf`;
}

export function getOcrImageUrl(
  projectId: string,
  citekey: string,
  filename: string
): string {
  return `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/ocr/${encodeURIComponent(citekey)}/images/${encodeURIComponent(filename)}`;
}

// --- Stage 3: NotebookLM & Dual-Layer Knowledge Base API ---

export function getKnowledgeWorkspace(
  projectId: string
): Promise<KnowledgeWorkspaceResponse> {
  return apiFetch<KnowledgeWorkspaceResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/knowledge`
  );
}

export function extractKnowledgeCards(
  projectId: string,
  payload: {
    citekeys?: string[];
    engine?: ReaderEngine;
    force?: boolean;
    allow_fallback?: boolean;
  }
): Promise<ExtractCardsResponse> {
  return apiFetch<ExtractCardsResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/knowledge/extract`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

export function saveCardMarkdown(
  projectId: string,
  citekey: string,
  markdown: string
): Promise<PaperCard> {
  return apiFetch<PaperCard>(
    `/api/projects/${encodeURIComponent(projectId)}/knowledge/cards/${encodeURIComponent(citekey)}`,
    { method: "PUT", body: JSON.stringify({ markdown }) }
  );
}

export function synthesizeKnowledgeBase(
  projectId: string,
  useLlm = true
): Promise<SynthesisOverview> {
  return apiFetch<SynthesisOverview>(
    `/api/projects/${encodeURIComponent(projectId)}/knowledge/synthesize`,
    { method: "POST", body: JSON.stringify({ use_llm: useLlm }) }
  );
}

export function saveResearchWiki(
  projectId: string,
  markdown: string
): Promise<SynthesisOverview> {
  return apiFetch<SynthesisOverview>(
    `/api/projects/${encodeURIComponent(projectId)}/knowledge/wiki`,
    { method: "PUT", body: JSON.stringify({ markdown }) }
  );
}

export function queryKnowledgeBase(
  projectId: string,
  payload: { question: string; citekeys?: string[]; use_notebooklm?: boolean }
): Promise<QueryKbResponse> {
  return apiFetch<QueryKbResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/knowledge/query`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

// --- Stage 4.0 & 4: LaTeX Template & Paragraph-by-Paragraph Writing API ---

export function getWritingWorkspace(
  projectId: string
): Promise<WritingWorkspaceResponse> {
  return apiFetch<WritingWorkspaceResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/writing`
  );
}

export async function uploadTemplateZip(
  projectId: string,
  file: File
): Promise<TemplateProfile> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(
    `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/writing/template/upload`,
    { method: "POST", body: form }
  );
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`Template upload failed (${res.status}): ${text}`);
  }
  return (await res.json()) as TemplateProfile;
}

export function selectTemplatePreset(
  projectId: string,
  presetId: string
): Promise<TemplateProfile> {
  return apiFetch<TemplateProfile>(
    `/api/projects/${encodeURIComponent(projectId)}/writing/template/preset`,
    { method: "POST", body: JSON.stringify({ preset_id: presetId }) }
  );
}

export function updateTemplateProfile(
  projectId: string,
  payload: Partial<TemplateProfile>
): Promise<TemplateProfile> {
  return apiFetch<TemplateProfile>(
    `/api/projects/${encodeURIComponent(projectId)}/writing/template/profile`,
    { method: "PUT", body: JSON.stringify(payload) }
  );
}

export function saveWritingPrompts(
  projectId: string,
  payload: { writing_prompt_md: string; experiment_notes_md: string }
): Promise<WritingWorkspaceResponse> {
  return apiFetch<WritingWorkspaceResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/writing/prompt`,
    { method: "PUT", body: JSON.stringify(payload) }
  );
}

export function saveTerminologyLock(
  projectId: string,
  lock: TerminologyLock
): Promise<TerminologyLock> {
  return apiFetch<TerminologyLock>(
    `/api/projects/${encodeURIComponent(projectId)}/writing/terminology`,
    { method: "PUT", body: JSON.stringify(lock) }
  );
}

export function generateOutline(
  projectId: string,
  useLlm = true
): Promise<WritingWorkspaceResponse> {
  return apiFetch<WritingWorkspaceResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/writing/outline/generate`,
    { method: "POST", body: JSON.stringify({ use_llm: useLlm }) }
  );
}

export function saveOutline(
  projectId: string,
  outline: DraftOutline
): Promise<WritingWorkspaceResponse> {
  return apiFetch<WritingWorkspaceResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/writing/outline`,
    { method: "PUT", body: JSON.stringify(outline) }
  );
}

export function addOutlineParagraph(
  projectId: string,
  payload: {
    section_id: string;
    goal: string;
    target_words?: number;
    assigned_citekeys?: string[];
    figure_slot?: string | null;
    user_notes?: string;
  }
): Promise<DraftOutline> {
  return apiFetch<DraftOutline>(
    `/api/projects/${encodeURIComponent(projectId)}/writing/paragraphs`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

export function draftSingleParagraph(
  projectId: string,
  paragraphId: string,
  payload: {
    steering_note?: string;
    use_llm?: boolean;
    allow_unapproved_outline?: boolean;
  }
): Promise<DraftParagraphResponse> {
  return apiFetch<DraftParagraphResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/writing/paragraphs/${encodeURIComponent(paragraphId)}/draft`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

export function draftNextParagraph(
  projectId: string,
  payload: {
    steering_note?: string;
    use_llm?: boolean;
    allow_unapproved_outline?: boolean;
  }
): Promise<DraftParagraphResponse> {
  return apiFetch<DraftParagraphResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/writing/paragraphs/draft-next`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

export function saveParagraph(
  projectId: string,
  paragraphId: string,
  payload: {
    latex_text?: string;
    goal?: string;
    target_words?: number;
    assigned_citekeys?: string[];
    figure_slot?: string | null;
    user_notes?: string;
    status?: ParagraphStatus;
  }
): Promise<DraftParagraphResponse> {
  return apiFetch<DraftParagraphResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/writing/paragraphs/${encodeURIComponent(paragraphId)}`,
    { method: "PUT", body: JSON.stringify(payload) }
  );
}

// --- Stage 5: Cross-Model 4D Review Console API ---

export function getReviewWorkspace(
  projectId: string
): Promise<ReviewWorkspaceResponse> {
  return apiFetch<ReviewWorkspaceResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/review`
  );
}

export function runReviewRound(
  projectId: string,
  payload: {
    effort: ReviewEffort;
    dimensions: ReviewDimension[];
    paragraph_ids?: string[];
  }
): Promise<ReviewRound> {
  return apiFetch<ReviewRound>(
    `/api/projects/${encodeURIComponent(projectId)}/review/run`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

export function setReviewIssueDecision(
  projectId: string,
  roundNumber: number,
  issueId: string,
  status: "open" | "accepted" | "rejected"
): Promise<ReviewRound> {
  return apiFetch<ReviewRound>(
    `/api/projects/${encodeURIComponent(projectId)}/review/rounds/${roundNumber}/issues/${encodeURIComponent(issueId)}`,
    { method: "PATCH", body: JSON.stringify({ status }) }
  );
}

export function applyReviewPatches(
  projectId: string,
  roundNumber: number,
  payload: { issue_ids?: string[]; skip_token_violations?: boolean }
): Promise<ApplyPatchesResponse> {
  return apiFetch<ApplyPatchesResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/review/rounds/${roundNumber}/apply`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

// --- Stage 6: AgentFigureGallery & PDF Figure Studio API ---

export function getFigureWorkspace(
  projectId: string
): Promise<FigureWorkspaceResponse> {
  return apiFetch<FigureWorkspaceResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/figures`
  );
}

export function createFigureSpec(
  projectId: string,
  payload: {
    id: string;
    title: string;
    claim?: string;
    plot_type?: string;
    column_span?: "single" | "double";
    section_id?: string;
    caption?: string;
    data_file?: string | null;
  }
): Promise<FigureSpec> {
  return apiFetch<FigureSpec>(
    `/api/projects/${encodeURIComponent(projectId)}/figures`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

export function updateFigureSpec(
  projectId: string,
  figureId: string,
  payload: Partial<FigureSpec>
): Promise<FigureSpec> {
  return apiFetch<FigureSpec>(
    `/api/projects/${encodeURIComponent(projectId)}/figures/${encodeURIComponent(figureId)}`,
    { method: "PUT", body: JSON.stringify(payload) }
  );
}

export function deleteFigureSpec(
  projectId: string,
  figureId: string
): Promise<FigureSpec[]> {
  return apiFetch<FigureSpec[]>(
    `/api/projects/${encodeURIComponent(projectId)}/figures/${encodeURIComponent(figureId)}`,
    { method: "DELETE" }
  );
}

export async function uploadFigureDataFile(
  projectId: string,
  file: File
): Promise<string[]> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(
    `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/figures/data/upload`,
    { method: "POST", body: form }
  );
  if (!res.ok) throw new Error(`CSV upload failed (${res.status}): ${await res.text()}`);
  return (await res.json()) as string[];
}

export function queryAfgGallery(
  projectId: string,
  payload: { task: string; plot_type?: string; limit?: number }
): Promise<QueryGalleryResponse> {
  return apiFetch<QueryGalleryResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/figures/gallery/query`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

export function preferAfgReference(
  projectId: string,
  payload: {
    ref_id: string;
    action: "like" | "reject" | "select";
    session_id?: string;
    tags?: string[];
    note?: string;
    figure_id?: string | null;
  }
): Promise<AfgStatus> {
  return apiFetch<AfgStatus>(
    `/api/projects/${encodeURIComponent(projectId)}/figures/gallery/prefer`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

export function saveAfgStyleGuide(
  projectId: string,
  markdown: string
): Promise<AfgStatus> {
  return apiFetch<AfgStatus>(
    `/api/projects/${encodeURIComponent(projectId)}/figures/gallery/style-guide`,
    { method: "PUT", body: JSON.stringify({ markdown }) }
  );
}

export function getAfgPreviewUrl(projectId: string, relPath: string): string {
  return `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/figures/gallery/preview?path=${encodeURIComponent(relPath)}`;
}

export function generateAndRenderFigure(
  projectId: string,
  figureId: string,
  payload: { use_llm?: boolean; extra_instructions?: string }
): Promise<FigureSpec> {
  return apiFetch<FigureSpec>(
    `/api/projects/${encodeURIComponent(projectId)}/figures/${encodeURIComponent(figureId)}/generate`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

export function executeFigureScript(
  projectId: string,
  figureId: string,
  scriptCode: string
): Promise<FigureSpec> {
  return apiFetch<FigureSpec>(
    `/api/projects/${encodeURIComponent(projectId)}/figures/${encodeURIComponent(figureId)}/execute`,
    { method: "POST", body: JSON.stringify({ script_code: scriptCode }) }
  );
}

export async function uploadAndConvertFigureImage(
  projectId: string,
  figureId: string,
  file: File
): Promise<FigureSpec> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(
    `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/figures/${encodeURIComponent(figureId)}/upload-image`,
    { method: "POST", body: form }
  );
  if (!res.ok) throw new Error(`Image conversion failed (${res.status}): ${await res.text()}`);
  return (await res.json()) as FigureSpec;
}

export function runFigureVlmQa(
  projectId: string,
  figureId: string,
  useLlm = true
): Promise<FigureSpec> {
  return apiFetch<FigureSpec>(
    `/api/projects/${encodeURIComponent(projectId)}/figures/${encodeURIComponent(figureId)}/qa`,
    { method: "POST", body: JSON.stringify({ use_llm: useLlm }) }
  );
}

export function getFigurePdfUrl(projectId: string, figureId: string): string {
  return `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/figures/${encodeURIComponent(figureId)}/pdf`;
}

export function getFigurePreviewPngUrl(
  projectId: string,
  figureId: string,
  cacheBust?: string
): string {
  const q = cacheBust ? `?t=${encodeURIComponent(cacheBust)}` : "";
  return appendTokenParam(
    `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/figures/${encodeURIComponent(figureId)}/preview.png${q}`
  );
}

// --- Stage 7: Overleaf LaTeX Export API ---

export function getExportWorkspace(
  projectId: string
): Promise<ExportWorkspaceResponse> {
  return apiFetch<ExportWorkspaceResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/export`
  );
}

export function saveExportMetadata(
  projectId: string,
  metadata: ExportMetadataConfig
): Promise<ExportWorkspaceResponse> {
  return apiFetch<ExportWorkspaceResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/export/metadata`,
    { method: "PUT", body: JSON.stringify(metadata) }
  );
}

export function buildOverleafPackage(
  projectId: string,
  runCompilerCheck = false
): Promise<ExportBuildRecord> {
  return apiFetch<ExportBuildRecord>(
    `/api/projects/${encodeURIComponent(projectId)}/export/build`,
    { method: "POST", body: JSON.stringify({ run_compiler_check: runCompilerCheck }) }
  );
}

export function getOverleafZipDownloadUrl(
  projectId: string,
  zipFilename: string
): string {
  return appendTokenParam(
    `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/export/download/${encodeURIComponent(zipFilename)}`
  );
}

// --- Stage 7+: Overleaf-Style Visual LaTeX Studio ---

export function getLatexStudio(projectId: string): Promise<LatexStudioResponse> {
  return apiFetch<LatexStudioResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/export/studio`
  );
}

export function readStudioFile(
  projectId: string,
  path: string
): Promise<StudioFileContent> {
  return apiFetch<StudioFileContent>(
    `/api/projects/${encodeURIComponent(projectId)}/export/studio/file?path=${encodeURIComponent(path)}`
  );
}

export function writeStudioFile(
  projectId: string,
  path: string,
  content: string
): Promise<StudioFileContent> {
  return apiFetch<StudioFileContent>(
    `/api/projects/${encodeURIComponent(projectId)}/export/studio/file`,
    { method: "PUT", body: JSON.stringify({ path, content }) }
  );
}

export function deleteStudioFile(
  projectId: string,
  path: string
): Promise<LatexStudioResponse> {
  return apiFetch<LatexStudioResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/export/studio/file?path=${encodeURIComponent(path)}`,
    { method: "DELETE" }
  );
}

export function syncLatexStudio(
  projectId: string,
  mode: "pipeline" | "template_raw"
): Promise<LatexStudioResponse> {
  return apiFetch<LatexStudioResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/export/studio/sync`,
    { method: "POST", body: JSON.stringify({ mode }) }
  );
}

export function compileLatexStudio(
  projectId: string,
  entryFile?: string
): Promise<LatexCompileResponse> {
  return apiFetch<LatexCompileResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/export/studio/compile`,
    { method: "POST", body: JSON.stringify({ entry_file: entryFile ?? null }) }
  );
}

export async function fetchStudioPdfBlob(projectId: string): Promise<Blob> {
  const token = getStoredStudioToken();
  const headers: Record<string, string> = {};
  if (token) headers["X-Studio-Token"] = token;
  const resp = await fetch(
    `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/export/studio/pdf?t=${Date.now()}`,
    { headers, cache: "no-store" }
  );
  if (!resp.ok) {
    throw new Error(`Could not load PDF (${resp.status}).`);
  }
  return resp.blob();
}

export function getStudioPdfDownloadUrl(projectId: string): string {
  return appendTokenParam(
    `${API_BASE}/api/projects/${encodeURIComponent(projectId)}/export/studio/pdf?download=1`
  );
}

export function packLatexStudioZip(projectId: string): Promise<ExportBuildRecord> {
  return apiFetch<ExportBuildRecord>(
    `/api/projects/${encodeURIComponent(projectId)}/export/studio/pack-zip`,
    { method: "POST" }
  );
}
