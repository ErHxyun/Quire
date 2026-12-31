"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Download,
  Eye,
  FileSpreadsheet,
  Heart,
  Image as ImageIcon,
  Loader2,
  Play,
  Plus,
  Save,
  Search,
  Sparkles,
  ThumbsDown,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import {
  createFigureSpec,
  deleteFigureSpec,
  executeFigureScript,
  generateAndRenderFigure,
  getAfgPreviewUrl,
  getFigurePdfUrl,
  getFigurePreviewPngUrl,
  getFigureWorkspace,
  preferAfgReference,
  queryAfgGallery,
  runFigureVlmQa,
  saveAfgStyleGuide,
  updateFigureSpec,
  uploadAndConvertFigureImage,
  uploadFigureDataFile,
} from "@/lib/api";
import type {
  AfgCandidateReference,
  FigureSpec,
  FigureWorkspaceResponse,
  ProjectMeta,
} from "@/lib/types";
import { FluidAlert, FluidTabs, SPRING } from "./FluidPrimitives";

const PLOT_TYPES = [
  "all",
  "bar_chart",
  "benchmark_performance",
  "line_chart",
  "heatmap_matrix",
  "scatter_plot",
  "box_violin_distribution",
  "embedding_plot",
  "multi_panel_figure",
  "spatial_map",
  "microscopy_panel",
];

type FiguresTab = "studio" | "gallery" | "style_guide";

interface FiguresWorkbenchProps {
  project: ProjectMeta;
  onDataChanged: () => void;
}

export function FiguresWorkbench({
  project,
  onDataChanged,
}: FiguresWorkbenchProps) {
  const reduced = useReducedMotion();
  const [ws, setWs] = useState<FigureWorkspaceResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<FiguresTab>("studio");
  const [selectedFigId, setSelectedFigId] = useState<string | null>(null);

  const [showAddForm, setShowAddForm] = useState(false);
  const [newId, setNewId] = useState("");
  const [newTitle, setNewTitle] = useState("");
  const [newSpan, setNewSpan] = useState<"single" | "double">("single");

  const [scriptDraft, setScriptDraft] = useState("");
  const [captionDraft, setCaptionDraft] = useState("");
  const [extraPrompt, setExtraPrompt] = useState("");
  const [styleGuideDraft, setStyleGuideDraft] = useState("");

  const [galleryQuery, setGalleryQuery] = useState(project.topic);
  const [galleryPlotType, setGalleryPlotType] = useState("all");
  const [gallerySession, setGallerySession] = useState("");
  const [galleryCandidates, setGalleryCandidates] = useState<AfgCandidateReference[]>([]);
  const [queryingGallery, setQueryingGallery] = useState(false);

  const [rendering, setRendering] = useState(false);
  const [runningScript, setRunningScript] = useState(false);
  const [convertingImg, setConvertingImg] = useState(false);
  const [runningQa, setRunningQa] = useState(false);
  const [savingGuide, setSavingGuide] = useState(false);
  const [uploadingCsv, setUploadingCsv] = useState(false);

  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getFigureWorkspace(project.id);
      setWs(data);
      setStyleGuideDraft(data.afg_status.style_guide_md);
      setSelectedFigId((prev) => {
        if (prev && data.figures.some((f) => f.id === prev)) return prev;
        return data.figures[0]?.id ?? null;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load figures.");
    } finally {
      setLoading(false);
    }
  }, [project.id]);

  useEffect(() => {
    setNotice(null);
    setGalleryQuery(project.topic);
    loadWorkspace();
  }, [project.id, project.topic, loadWorkspace]);

  const activeFig = useMemo(
    () => ws?.figures.find((f) => f.id === selectedFigId) ?? null,
    [ws, selectedFigId]
  );

  useEffect(() => {
    setScriptDraft(activeFig?.script_code ?? "");
    setCaptionDraft(activeFig?.caption ?? "");
  }, [activeFig?.id, activeFig?.script_code, activeFig?.caption]);

  async function handleCreateFigure(e: React.FormEvent) {
    e.preventDefault();
    if (!newId.trim() || !newTitle.trim()) return;
    setError(null);
    try {
      const created = await createFigureSpec(project.id, {
        id: newId.trim(),
        title: newTitle.trim(),
        column_span: newSpan,
        plot_type: "bar_chart",
      });
      setNewId("");
      setNewTitle("");
      setShowAddForm(false);
      await loadWorkspace();
      setSelectedFigId(created.id);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create figure.");
    }
  }

  async function handleDeleteFigure(figId: string) {
    setError(null);
    try {
      await deleteFigureSpec(project.id, figId);
      await loadWorkspace();
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed.");
    }
  }

  async function handleCsvUpload(file: File | undefined) {
    if (!file) return;
    setUploadingCsv(true);
    setError(null);
    try {
      await uploadFigureDataFile(project.id, file);
      await loadWorkspace();
      setNotice(`Uploaded ${file.name}.`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setUploadingCsv(false);
    }
  }

  async function handleUpdateActive(patch: Partial<FigureSpec>) {
    if (!activeFig) return;
    setError(null);
    try {
      await updateFigureSpec(project.id, activeFig.id, patch);
      await loadWorkspace();
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed.");
    }
  }

  async function handleGenerateAndRender() {
    if (!activeFig) return;
    setRendering(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await generateAndRenderFigure(project.id, activeFig.id, {
        use_llm: true,
        extra_instructions: extraPrompt,
      });
      await loadWorkspace();
      setNotice(
        `Rendered ${updated.id} (${updated.pdf_report?.width_in}×${updated.pdf_report?.height_in} in).`
      );
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Render failed.");
    } finally {
      setRendering(false);
    }
  }

  async function handleRunCustomScript() {
    if (!activeFig || !scriptDraft.trim()) return;
    setRunningScript(true);
    setError(null);
    try {
      const updated = await executeFigureScript(project.id, activeFig.id, scriptDraft);
      await loadWorkspace();
      setNotice(`Saved ${updated.pdf_report?.pdf_path}.`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Script failed.");
    } finally {
      setRunningScript(false);
    }
  }

  async function handleUploadImageToPdf(file: File | undefined) {
    if (!activeFig || !file) return;
    setConvertingImg(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await uploadAndConvertFigureImage(project.id, activeFig.id, file);
      await loadWorkspace();
      const rep = updated.pdf_report;
      setNotice(
        `Saved PDF (${rep?.width_in}×${rep?.height_in} in${
          rep?.effective_dpi ? `, ${rep.effective_dpi} DPI` : ""
        }).`
      );
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Conversion failed.");
    } finally {
      setConvertingImg(false);
    }
  }

  async function handleRunQa() {
    if (!activeFig) return;
    setRunningQa(true);
    setError(null);
    try {
      const updated = await runFigureVlmQa(project.id, activeFig.id, true);
      await loadWorkspace();
      setNotice(
        `QA: ${updated.qa_report?.passed ? "Passed" : "Needs fix"} (${updated.qa_report?.score}/10).`
      );
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Visual QA failed.");
    } finally {
      setRunningQa(false);
    }
  }

  async function handleQueryGallery(e?: React.FormEvent) {
    e?.preventDefault();
    setQueryingGallery(true);
    setError(null);
    try {
      const res = await queryAfgGallery(project.id, {
        task: galleryQuery.trim() || project.topic,
        plot_type: galleryPlotType === "all" ? "" : galleryPlotType,
        limit: 12,
      });
      setGallerySession(res.session_id);
      setGalleryCandidates(res.candidates);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Gallery query failed.");
    } finally {
      setQueryingGallery(false);
    }
  }

  async function handlePrefer(
    cand: AfgCandidateReference,
    action: "like" | "reject"
  ) {
    setError(null);
    try {
      await preferAfgReference(project.id, {
        ref_id: cand.ref_id,
        action,
        session_id: gallerySession,
        tags: cand.tags,
        figure_id: action === "like" ? selectedFigId : null,
      });
      setGalleryCandidates((prev) =>
        prev.map((c) =>
          c.ref_id === cand.ref_id
            ? { ...c, liked: action === "like", rejected: action === "reject" }
            : c
        )
      );
      await loadWorkspace();
      setNotice(action === "like" ? `Liked ${cand.ref_id}.` : `Rejected ${cand.ref_id}.`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Preference update failed.");
    }
  }

  async function handleSaveStyleGuide() {
    setSavingGuide(true);
    setError(null);
    try {
      await saveAfgStyleGuide(project.id, styleGuideDraft);
      await loadWorkspace();
      setNotice("Saved style guide.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed.");
    } finally {
      setSavingGuide(false);
    }
  }

  if (loading || !ws) {
    return <div className="p-10 text-center text-xs text-muted">Loading...</div>;
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Header */}
      <div className="shrink-0 border-b border-hairline bg-white px-6 pt-3.5">
        <div className="flex flex-wrap items-center justify-between gap-3 pb-3">
          <div className="flex flex-wrap items-baseline gap-3">
            <h1 className="font-serif text-xl font-semibold text-ink">Figures</h1>
            <span className="tabular font-mono text-xs text-subtle">
              {ws.template_single_col_in}/{ws.template_double_col_in} in
            </span>
            <span
              title={ws.afg_status.note}
              className="inline-flex items-center gap-1.5 text-[11px] text-muted"
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  ws.afg_status.mounted ? "bg-emerald-600" : "bg-amber-500"
                }`}
              />
              AFG {ws.afg_status.reference_count} refs
            </span>
          </div>

          <div className="flex items-center gap-2">
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-hairline bg-white px-3 py-1.5 text-xs font-medium text-ink hover:bg-rail">
              {uploadingCsv ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <FileSpreadsheet className="h-3.5 w-3.5 text-muted" />
              )}
              CSV ({ws.data_files.length})
              <input
                type="file"
                accept=".csv,.tsv,.json"
                className="hidden"
                onChange={(e) => {
                  handleCsvUpload(e.target.files?.[0]);
                  e.target.value = "";
                }}
              />
            </label>
            <button
              type="button"
              onClick={() => setShowAddForm((v) => !v)}
              className="inline-flex items-center gap-1 rounded-lg bg-ink px-3 py-1.5 text-xs font-medium text-white hover:bg-stone-800"
            >
              <Plus className="h-3.5 w-3.5" /> Figure
            </button>
          </div>
        </div>

        <AnimatePresence initial={false}>
          {showAddForm && (
            <motion.form
              key="fig-add-form"
              onSubmit={handleCreateFigure}
              initial={
                reduced
                  ? { opacity: 0 }
                  : { opacity: 0, y: -4, scale: 0.99, filter: "blur(4px)" }
              }
              animate={
                reduced
                  ? { opacity: 1 }
                  : { opacity: 1, y: 0, scale: 1, filter: "blur(0px)" }
              }
              exit={
                reduced
                  ? { opacity: 0 }
                  : { opacity: 0, y: -4, scale: 0.99, filter: "blur(4px)" }
              }
              transition={reduced ? { duration: 0.1 } : SPRING.materialize}
              className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-hairline bg-paper p-2.5 text-xs"
            >
              <input
                type="text"
                required
                value={newId}
                onChange={(e) => setNewId(e.target.value)}
                placeholder="fig4_latency"
                className="w-36 rounded-md border border-hairline bg-white px-2.5 py-1 font-mono text-xs"
              />
              <input
                type="text"
                required
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                placeholder="Title"
                className="min-w-[180px] flex-1 rounded-md border border-hairline bg-white px-2.5 py-1 text-xs"
              />
              <select
                value={newSpan}
                onChange={(e) => setNewSpan(e.target.value as "single" | "double")}
                className="rounded-md border border-hairline bg-white px-2 py-1 text-xs"
              >
                <option value="single">1-col</option>
                <option value="double">2-col</option>
              </select>
              <button
                type="submit"
                className="rounded-md bg-ink px-3 py-1 text-xs font-medium text-white"
              >
                Create
              </button>
            </motion.form>
          )}
        </AnimatePresence>

        <FluidTabs
          layoutId="figures-main-tabs"
          value={tab}
          onChange={(id) => {
            setTab(id);
            if (id === "gallery" && galleryCandidates.length === 0) {
              handleQueryGallery();
            }
          }}
          items={[
            { id: "studio", label: "Studio" },
            { id: "gallery", label: "Gallery" },
            { id: "style_guide", label: "Style Guide" },
          ]}
        />

        {(notice || error) && (
          <div className="space-y-1.5 pb-2.5">
            <FluidAlert tone="success" message={notice} />
            <FluidAlert tone="error" message={error} />
          </div>
        )}
      </div>

      {/* TAB 1: Studio */}
      {tab === "studio" && (
        <div className="flex min-h-0 flex-1 overflow-hidden">
          <aside className="w-60 shrink-0 overflow-y-auto border-r border-hairline bg-white">
            {ws.figures.length === 0 ? (
              <p className="p-4 text-xs text-muted">No figures yet.</p>
            ) : (
              <div className="divide-y divide-hairline">
                {ws.figures.map((fig) => {
                  const active = fig.id === selectedFigId;
                  const dot =
                    fig.status === "qa_passed"
                      ? "bg-emerald-600"
                      : fig.pdf_report
                        ? "bg-accent"
                        : "bg-stone-300";
                  return (
                    <button
                      key={fig.id}
                      type="button"
                      onClick={() => setSelectedFigId(fig.id)}
                      className={`w-full px-3.5 py-2.5 text-left transition ${
                        active ? "bg-accent-soft" : "hover:bg-paper"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span
                          className={`font-mono text-[11px] font-semibold ${
                            active ? "text-accent-ink" : "text-ink"
                          }`}
                        >
                          {fig.id}
                        </span>
                        <span className={`h-1.5 w-1.5 rounded-full ${dot}`} />
                      </div>
                      <div className="mt-0.5 line-clamp-2 text-xs text-ink">{fig.title}</div>
                      <div className="tabular mt-0.5 font-mono text-[10px] text-subtle">
                        {fig.target_width_in} in
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </aside>

          <div className="flex-1 overflow-y-auto bg-paper p-6">
            {!activeFig ? (
              <div className="rounded-xl border border-hairline bg-white py-14 text-center text-xs text-muted">
                Select or add a figure.
              </div>
            ) : (
              <div className="mx-auto max-w-4xl space-y-5">
                {/* Spec & Action Card */}
                <div className="surface-card space-y-3.5 rounded-xl p-5">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <h2 className="font-serif text-lg font-semibold text-ink">
                        {activeFig.title}
                      </h2>
                      <div className="tabular mt-0.5 font-mono text-[11px] text-subtle">
                        {activeFig.id} · {activeFig.target_width_in} in · {activeFig.section_id}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleDeleteFigure(activeFig.id)}
                      aria-label={`Delete ${activeFig.id}`}
                      className="rounded-md p-1.5 text-subtle hover:bg-red-50 hover:text-red-600"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>

                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <div>
                      <label className="mb-1 block text-[11px] text-muted">Type</label>
                      <select
                        value={activeFig.plot_type}
                        onChange={(e) => handleUpdateActive({ plot_type: e.target.value })}
                        className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 text-xs text-ink"
                      >
                        {PLOT_TYPES.filter((t) => t !== "all").map((pt) => (
                          <option key={pt} value={pt}>
                            {pt}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div>
                      <label className="mb-1 block text-[11px] text-muted">Span</label>
                      <select
                        value={activeFig.column_span}
                        onChange={(e) =>
                          handleUpdateActive({
                            column_span: e.target.value as "single" | "double",
                          })
                        }
                        className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 text-xs text-ink"
                      >
                        <option value="single">1-col ({ws.template_single_col_in} in)</option>
                        <option value="double">2-col ({ws.template_double_col_in} in)</option>
                      </select>
                    </div>

                    <div>
                      <label className="mb-1 block text-[11px] text-muted">Data</label>
                      <select
                        value={activeFig.data_file ?? ""}
                        onChange={(e) =>
                          handleUpdateActive({ data_file: e.target.value || null })
                        }
                        className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
                      >
                        <option value="">Inline</option>
                        {ws.data_files.map((df) => (
                          <option key={df} value={df}>
                            {df}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={captionDraft}
                      onChange={(e) => setCaptionDraft(e.target.value)}
                      placeholder="LaTeX caption..."
                      className="flex-1 rounded-lg border border-hairline bg-paper px-3 py-1.5 text-xs"
                    />
                    <button
                      type="button"
                      onClick={() => handleUpdateActive({ caption: captionDraft })}
                      className="inline-flex items-center gap-1 rounded-lg border border-hairline bg-white px-3 py-1.5 text-xs font-medium text-ink hover:bg-rail"
                    >
                      <Save className="h-3.5 w-3.5" /> Save
                    </button>
                  </div>

                  {activeFig.selected_ref_ids.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                      <span className="text-muted">Style refs:</span>
                      {activeFig.selected_ref_ids.map((rid) => (
                        <span
                          key={rid}
                          className="rounded bg-accent-soft px-2 py-0.5 font-mono text-[10px] text-accent-ink"
                        >
                          {rid}
                        </span>
                      ))}
                    </div>
                  )}

                  <div className="flex flex-wrap items-center gap-2 border-t border-hairline pt-3">
                    <input
                      type="text"
                      value={extraPrompt}
                      onChange={(e) => setExtraPrompt(e.target.value)}
                      placeholder="Plot steering..."
                      className="min-w-[180px] flex-1 rounded-lg border border-hairline bg-paper px-3 py-1.5 text-xs"
                    />
                    <button
                      type="button"
                      onClick={handleGenerateAndRender}
                      disabled={rendering}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
                    >
                      {rendering ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Sparkles className="h-3.5 w-3.5" />
                      )}
                      Render PDF
                    </button>

                    <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-hairline bg-white px-3 py-1.5 text-xs font-medium text-ink hover:bg-rail">
                      {convertingImg ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Upload className="h-3.5 w-3.5 text-muted" />
                      )}
                      Image → PDF
                      <input
                        type="file"
                        accept=".png,.jpg,.jpeg,.webp,.svg,.pdf"
                        className="hidden"
                        onChange={(e) => {
                          handleUploadImageToPdf(e.target.files?.[0]);
                          e.target.value = "";
                        }}
                      />
                    </label>

                    <button
                      type="button"
                      onClick={handleRunQa}
                      disabled={runningQa || !activeFig.pdf_report}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-white px-3 py-1.5 text-xs font-medium text-ink hover:bg-rail disabled:opacity-50"
                    >
                      {runningQa ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Eye className="h-3.5 w-3.5 text-muted" />
                      )}
                      Visual QA
                    </button>
                  </div>
                </div>

                {/* Preview & Reports */}
                {activeFig.pdf_report && (
                  <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
                    <div className="rounded-xl border border-hairline bg-white p-4 lg:col-span-7">
                      <div className="mb-2 flex items-center justify-between">
                        <span className="font-mono text-xs text-muted">
                          {activeFig.pdf_report.pdf_path}
                        </span>
                        <a
                          href={getFigurePdfUrl(project.id, activeFig.id)}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline"
                        >
                          <Download className="h-3.5 w-3.5" /> PDF
                        </a>
                      </div>
                      <div className="flex items-center justify-center rounded-lg bg-paper p-3">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={getFigurePreviewPngUrl(
                            project.id,
                            activeFig.id,
                            activeFig.updated_at || undefined
                          )}
                          alt={activeFig.title}
                          className="max-h-80 w-auto object-contain"
                        />
                      </div>
                    </div>

                    <div className="divide-y divide-hairline rounded-xl border border-hairline bg-white lg:col-span-5">
                      <div className="p-4 text-xs">
                        <h3 className="font-medium text-ink">PDF Report</h3>
                        <dl className="tabular mt-2 space-y-1 font-mono text-[11px]">
                          <div className="flex justify-between">
                            <dt className="text-muted">Source</dt>
                            <dd className="text-ink">
                              {activeFig.pdf_report.source_format.toUpperCase()}
                            </dd>
                          </div>
                          <div className="flex justify-between">
                            <dt className="text-muted">Size</dt>
                            <dd className="text-ink">
                              {activeFig.pdf_report.width_in}×{activeFig.pdf_report.height_in} in ·{" "}
                              {activeFig.pdf_report.file_size_kb} KB
                            </dd>
                          </div>
                          {activeFig.pdf_report.effective_dpi && (
                            <div className="flex justify-between">
                              <dt className="text-muted">DPI</dt>
                              <dd className="text-ink">
                                {activeFig.pdf_report.effective_dpi}
                              </dd>
                            </div>
                          )}
                          <div className="flex justify-between">
                            <dt className="text-muted">Fonts</dt>
                            <dd
                              className={
                                activeFig.pdf_report.has_type3_fonts
                                  ? "text-red-700"
                                  : "text-emerald-800"
                              }
                            >
                              {activeFig.pdf_report.has_type3_fonts ? "Type 3" : "Type 42"}
                            </dd>
                          </div>
                        </dl>
                        {activeFig.pdf_report.warnings.length > 0 && (
                          <div className="mt-2 rounded-md border border-amber-200 bg-amber-50 p-2 text-[11px] text-amber-900">
                            {activeFig.pdf_report.warnings.join(" · ")}
                          </div>
                        )}
                      </div>

                      {activeFig.qa_report && (
                        <div className="p-4 text-xs">
                          <div className="flex items-center justify-between">
                            <h3 className="font-medium text-ink">Visual QA</h3>
                            <span
                              className={`tabular inline-flex items-center gap-1 font-mono text-[11px] font-semibold ${
                                activeFig.qa_report.passed
                                  ? "text-emerald-800"
                                  : "text-amber-800"
                              }`}
                            >
                              {activeFig.qa_report.passed ? (
                                <CheckCircle2 className="h-3.5 w-3.5" />
                              ) : (
                                <AlertTriangle className="h-3.5 w-3.5" />
                              )}
                              {activeFig.qa_report.score}/10
                            </span>
                          </div>
                          <div className="mt-2 flex flex-wrap gap-1.5">
                            {Object.entries(activeFig.qa_report.checks).map(([k, ok]) => (
                              <span
                                key={k}
                                className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] ${
                                  ok
                                    ? "bg-emerald-50 text-emerald-900"
                                    : "bg-red-50 text-red-800"
                                }`}
                              >
                                {ok ? <Check className="h-2.5 w-2.5" /> : <X className="h-2.5 w-2.5" />}
                                {k}
                              </span>
                            ))}
                          </div>
                          {activeFig.qa_report.issues.length > 0 && (
                            <ul className="mt-2 list-disc space-y-1 pl-4 text-[11px] text-amber-900">
                              {activeFig.qa_report.issues.map((iss, i) => (
                                <li key={i}>{iss}</li>
                              ))}
                            </ul>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {/* Script Editor */}
                <div className="rounded-xl border border-hairline bg-white p-4">
                  <div className="mb-2 flex items-center justify-between">
                    <span className="font-mono text-xs text-muted">{activeFig.id}.py</span>
                    <button
                      type="button"
                      onClick={handleRunCustomScript}
                      disabled={runningScript || !scriptDraft.trim()}
                      className="inline-flex items-center gap-1 rounded-md bg-ink px-2.5 py-1 text-[11px] font-medium text-white hover:bg-stone-800 disabled:opacity-50"
                    >
                      {runningScript ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Play className="h-3 w-3" />
                      )}
                      Run
                    </button>
                  </div>
                  <textarea
                    rows={10}
                    value={scriptDraft}
                    onChange={(e) => setScriptDraft(e.target.value)}
                    placeholder="Matplotlib script..."
                    className="w-full rounded-lg border border-hairline bg-paper p-3 font-mono text-xs leading-relaxed text-ink outline-none focus:border-accent focus:bg-white"
                  />
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: Gallery */}
      {tab === "gallery" && (
        <div className="flex-1 overflow-y-auto bg-paper p-6">
          <div className="mx-auto max-w-5xl space-y-5">
            <form
              onSubmit={handleQueryGallery}
              className="flex flex-wrap items-center gap-2 rounded-xl border border-hairline bg-white p-3.5"
            >
              <div className="relative min-w-[200px] flex-1">
                <Search className="pointer-events-none absolute left-3 top-2 h-3.5 w-3.5 text-subtle" />
                <input
                  type="text"
                  value={galleryQuery}
                  onChange={(e) => setGalleryQuery(e.target.value)}
                  placeholder="Describe plot..."
                  className="w-full rounded-lg border border-hairline bg-paper py-1.5 pl-8 pr-3 text-xs outline-none focus:border-accent focus:bg-white"
                />
              </div>
              <select
                aria-label="Plot type"
                value={galleryPlotType}
                onChange={(e) => setGalleryPlotType(e.target.value)}
                className="rounded-lg border border-hairline bg-paper px-2.5 py-1.5 text-xs"
              >
                {PLOT_TYPES.map((pt) => (
                  <option key={pt} value={pt}>
                    {pt === "all" ? "All types" : pt}
                  </option>
                ))}
              </select>
              <button
                type="submit"
                disabled={queryingGallery}
                className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
              >
                {queryingGallery ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Search className="h-3.5 w-3.5" />
                )}
                Search
              </button>
            </form>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {galleryCandidates.map((cand) => (
                <div
                  key={cand.ref_id}
                  className={`flex flex-col overflow-hidden rounded-xl border bg-white transition ${
                    cand.liked
                      ? "border-emerald-300"
                      : cand.rejected
                        ? "border-hairline opacity-45"
                        : "border-hairline"
                  }`}
                >
                  <div className="flex h-44 items-center justify-center border-b border-hairline bg-paper p-2">
                    {cand.preview_image_rel ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        src={getAfgPreviewUrl(project.id, cand.preview_image_rel)}
                        alt={cand.ref_id}
                        className="max-h-40 w-auto object-contain"
                      />
                    ) : (
                      <div className="text-center font-mono text-[11px] text-subtle">
                        <ImageIcon className="mx-auto mb-1 h-5 w-5" />
                        {cand.plot_type}
                      </div>
                    )}
                  </div>

                  <div className="flex flex-1 flex-col justify-between p-3.5">
                    <div>
                      <div className="flex items-center justify-between gap-2 font-mono text-[11px]">
                        <span className="font-semibold text-ink">{cand.ref_id}</span>
                        <span className="tabular text-subtle">{cand.score}</span>
                      </div>
                      <p className="mt-1 line-clamp-2 text-xs text-muted">{cand.title}</p>
                    </div>

                    <div className="mt-3 flex items-center gap-2 border-t border-hairline pt-2.5">
                      <button
                        type="button"
                        onClick={() => handlePrefer(cand, "like")}
                        className={`inline-flex flex-1 items-center justify-center gap-1 rounded-md border py-1 text-[11px] font-medium ${
                          cand.liked
                            ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                            : "border-hairline bg-white text-ink hover:bg-rail"
                        }`}
                      >
                        <Heart className="h-3 w-3" />
                        {cand.liked ? "Liked" : "Like"}
                      </button>
                      <button
                        type="button"
                        onClick={() => handlePrefer(cand, "reject")}
                        className="inline-flex items-center justify-center gap-1 rounded-md border border-hairline bg-white px-2.5 py-1 text-[11px] text-muted hover:border-red-200 hover:text-red-700"
                      >
                        <ThumbsDown className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: Style Guide */}
      {tab === "style_guide" && (
        <div className="flex flex-1 flex-col bg-paper p-6">
          <div className="mx-auto flex w-full max-w-4xl flex-1 flex-col rounded-xl border border-hairline bg-white p-5">
            <div className="mb-3 flex items-center justify-between border-b border-hairline pb-2.5">
              <span className="font-mono text-xs text-muted">LIVING_STYLE_GUIDE.md</span>
              <button
                type="button"
                onClick={handleSaveStyleGuide}
                disabled={savingGuide}
                className="inline-flex items-center gap-1 rounded-md bg-ink px-3 py-1 text-xs font-medium text-white hover:bg-stone-800"
              >
                <Save className="h-3.5 w-3.5" />
                {savingGuide ? "Saving..." : "Save"}
              </button>
            </div>
            <textarea
              value={styleGuideDraft}
              onChange={(e) => setStyleGuideDraft(e.target.value)}
              className="min-h-[380px] flex-1 resize-none rounded-lg border border-hairline bg-paper p-4 font-mono text-xs leading-relaxed text-ink outline-none"
            />
          </div>
        </div>
      )}
    </div>
  );
}
