"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import {
  AlertTriangle,
  ExternalLink,
  Loader2,
  Play,
  RefreshCw,
  Save,
} from "lucide-react";
import {
  getOcrDocument,
  getOcrImageUrl,
  getOcrPdfUrl,
  listOcrDocuments,
  runOcrBatch,
  saveOcrMarkdown,
} from "@/lib/api";
import type {
  OcrDocumentDetail,
  OcrDocumentSummary,
  OcrEngine,
  ProjectMeta,
} from "@/lib/types";
import { FluidAlert, FluidSegmented } from "./FluidPrimitives";

const ENGINE_OPTIONS: { value: OcrEngine; label: string }[] = [
  { value: "mineru_api", label: "MinerU v4" },
  { value: "mistral_ocr", label: "Mistral OCR" },
  { value: "pymupdf_local", label: "PyMuPDF Local" },
  { value: "docling_cpu", label: "Docling CPU" },
];

const GRADE_STYLE: Record<string, string> = {
  A: "bg-emerald-50 text-emerald-900 border-emerald-200",
  B: "bg-amber-50 text-amber-900 border-amber-200",
  C: "bg-red-50 text-red-800 border-red-200",
};

interface OcrWorkbenchProps {
  project: ProjectMeta;
  onDataChanged: () => void;
}

export function OcrWorkbench({ project, onDataChanged }: OcrWorkbenchProps) {
  const [docs, setDocs] = useState<OcrDocumentSummary[]>([]);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [detail, setDetail] = useState<OcrDocumentDetail | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const [engine, setEngine] = useState<OcrEngine>("mineru_api");
  const [fallbackLocal, setFallbackLocal] = useState(true);
  const [running, setRunning] = useState(false);

  const [rightTab, setRightTab] = useState<"rendered" | "body" | "raw">("rendered");
  const [editorText, setEditorText] = useState("");
  const [savingMd, setSavingMd] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadList = useCallback(async () => {
    setLoadingList(true);
    setError(null);
    try {
      const items = await listOcrDocuments(project.id);
      setDocs(items);
      setSelectedKey((prev) => {
        if (prev && items.some((d) => d.citekey === prev)) return prev;
        return items[0]?.citekey ?? null;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load OCR queue.");
    } finally {
      setLoadingList(false);
    }
  }, [project.id]);

  const loadDetail = useCallback(
    async (citekey: string) => {
      setLoadingDetail(true);
      try {
        const d = await getOcrDocument(project.id, citekey);
        setDetail(d);
        setEditorText(d.markdown);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not load document.");
        setDetail(null);
      } finally {
        setLoadingDetail(false);
      }
    },
    [project.id]
  );

  useEffect(() => {
    setNotice(null);
    loadList();
  }, [project.id, loadList]);

  useEffect(() => {
    if (selectedKey) {
      loadDetail(selectedKey);
    } else {
      setDetail(null);
    }
  }, [selectedKey, loadDetail]);

  const stats = useMemo(() => {
    const total = docs.length;
    const completed = docs.filter((d) => d.status === "completed").length;
    const pending = docs.filter((d) => d.status !== "completed").length;
    return { total, completed, pending };
  }, [docs]);

  async function handleRunOcr(opts: { citekeys?: string[]; force?: boolean }) {
    setRunning(true);
    setError(null);
    setNotice(null);
    try {
      const res = await runOcrBatch(project.id, {
        citekeys: opts.citekeys,
        engine,
        force: opts.force ?? false,
        fallback_to_local: fallbackLocal,
      });
      setDocs(res.documents);
      if (selectedKey) {
        await loadDetail(selectedKey);
      } else if (res.documents[0]) {
        setSelectedKey(res.documents[0].citekey);
      }
      setNotice(`Parsed ${res.succeeded_count}/${res.processed_count} PDFs.`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "OCR failed.");
    } finally {
      setRunning(false);
    }
  }

  async function handleSaveMarkdown() {
    if (!selectedKey || !editorText.trim()) return;
    setSavingMd(true);
    setError(null);
    try {
      const updated = await saveOcrMarkdown(project.id, selectedKey, editorText);
      setDetail(updated);
      await loadList();
      setNotice(`Saved @${selectedKey}.`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save Markdown.");
    } finally {
      setSavingMd(false);
    }
  }

  const activeMarkdown =
    rightTab === "body"
      ? detail?.body_markdown || detail?.markdown || ""
      : detail?.markdown || "";

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Header & Controls */}
      <div className="shrink-0 space-y-3 border-b border-hairline bg-white px-6 py-3.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-baseline gap-3">
            <h1 className="font-serif text-xl font-semibold text-ink">OCR</h1>
            <span className="tabular font-mono text-xs text-subtle">
              {stats.completed}/{stats.total} parsed
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="OCR engine"
              value={engine}
              onChange={(e) => setEngine(e.target.value as OcrEngine)}
              className="rounded-lg border border-hairline bg-paper px-2.5 py-1.5 text-xs text-ink"
            >
              {ENGINE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>

            <label
              className="flex items-center gap-1.5 text-xs text-muted"
              title="Fall back to local CPU if cloud OCR key is missing"
            >
              <input
                type="checkbox"
                checked={fallbackLocal}
                onChange={(e) => setFallbackLocal(e.target.checked)}
              />
              CPU fallback
            </label>

            <button
              type="button"
              onClick={() => handleRunOcr({ force: false })}
              disabled={running || stats.pending === 0}
              className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
            >
              {running ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Play className="h-3.5 w-3.5" />
              )}
              Parse ({stats.pending})
            </button>
          </div>
        </div>

        {/* Paper Ribbon */}
        {docs.length > 0 && (
          <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5">
            {docs.map((d) => {
              const active = d.citekey === selectedKey;
              return (
                <button
                  key={d.citekey}
                  type="button"
                  onClick={() => setSelectedKey(d.citekey)}
                  className={`flex shrink-0 items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs transition ${
                    active
                      ? "border-accent-border bg-accent-soft text-accent-ink"
                      : "border-hairline bg-paper text-ink hover:bg-rail"
                  }`}
                >
                  <span className="font-mono font-medium">@{d.citekey}</span>
                  {d.quality ? (
                    <span
                      className={`rounded border px-1 font-mono text-[10px] font-semibold ${
                        GRADE_STYLE[d.quality.grade]
                      }`}
                    >
                      {d.quality.grade}
                    </span>
                  ) : (
                    <span
                      className={`h-1.5 w-1.5 rounded-full ${
                        d.status === "failed" ? "bg-red-500" : "bg-stone-300"
                      }`}
                    />
                  )}
                </button>
              );
            })}
          </div>
        )}

        <FluidAlert tone="success" message={notice} />
        <FluidAlert tone="error" message={error} />
      </div>

      {/* Main Split Area */}
      {loadingList ? (
        <div className="p-10 text-center text-xs text-muted">Loading...</div>
      ) : docs.length === 0 ? (
        <div className="m-6 rounded-xl border border-hairline bg-white py-14 text-center">
          <p className="text-sm font-medium text-ink">No PDFs</p>
          <p className="mt-1 text-xs text-muted">
            Download or upload PDFs in Literature first.
          </p>
        </div>
      ) : !detail ? (
        <div className="p-10 text-center text-xs text-muted">
          {loadingDetail ? "Loading..." : "Select a paper."}
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
          {/* Compact Metrics Strip */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-paper px-5 py-2 text-xs">
            <div className="flex flex-wrap items-center gap-3">
              <span className="max-w-md truncate font-serif font-semibold text-ink">
                {detail.title}
              </span>
              {detail.quality && (
                <span className="tabular font-mono text-[11px] text-muted">
                  {detail.quality.engine_used} · {detail.quality.page_count}p ·{" "}
                  {detail.quality.word_count}w · {detail.quality.formula_count} math ·{" "}
                  {detail.quality.table_count} tables
                </span>
              )}
            </div>

            <button
              type="button"
              disabled={running}
              onClick={() => handleRunOcr({ citekeys: [detail.citekey], force: true })}
              className="inline-flex items-center gap-1 rounded-md border border-hairline bg-white px-2.5 py-1 text-[11px] font-medium text-ink hover:bg-rail disabled:opacity-50"
            >
              <RefreshCw className={`h-3 w-3 ${running ? "animate-spin" : ""}`} />
              Re-parse
            </button>
          </div>

          {detail.quality && detail.quality.warnings.length > 0 && (
            <div className="flex items-center gap-2 border-b border-amber-200 bg-amber-50 px-5 py-1.5 text-[11px] text-amber-900">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
              {detail.quality.warnings.join(" · ")}
            </div>
          )}

          {/* Split Panes */}
          <div className="grid min-h-0 flex-1 grid-cols-1 divide-y divide-hairline lg:grid-cols-2 lg:divide-x lg:divide-y-0">
            <div className="flex min-h-[340px] flex-col bg-rail">
              <div className="flex items-center justify-between border-b border-hairline bg-white px-4 py-2 text-xs">
                <span className="tabular font-mono text-[11px] text-muted">
                  PDF · {detail.pdf_size_kb} KB
                </span>
                <a
                  href={getOcrPdfUrl(project.id, detail.citekey)}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-[11px] text-accent hover:underline"
                >
                  Open <ExternalLink className="h-3 w-3" />
                </a>
              </div>
              <iframe
                key={detail.citekey}
                src={getOcrPdfUrl(project.id, detail.citekey)}
                title={`PDF ${detail.citekey}`}
                className="h-full min-h-[320px] w-full flex-1 bg-white"
              />
            </div>

            <div className="flex min-h-[340px] flex-col overflow-hidden bg-white">
              <div className="flex items-center justify-between border-b border-black/[0.06] px-4 py-1.5">
                <FluidSegmented
                  layoutId="ocr-right-seg"
                  value={rightTab}
                  onChange={setRightTab}
                  items={[
                    { id: "rendered", label: "Preview" },
                    { id: "body", label: "Body" },
                    { id: "raw", label: "Raw" },
                  ]}
                />

                {rightTab === "raw" && detail.status === "completed" && (
                  <button
                    type="button"
                    onClick={handleSaveMarkdown}
                    disabled={savingMd}
                    className="inline-flex items-center gap-1 rounded-md bg-ink px-2.5 py-1 text-[11px] font-medium text-white hover:bg-stone-800 disabled:opacity-50"
                  >
                    <Save className="h-3 w-3" />
                    {savingMd ? "Saving..." : "Save"}
                  </button>
                )}
              </div>

              {detail.status !== "completed" ? (
                <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
                  <p className="text-sm font-medium text-ink">
                    {detail.status === "failed" ? "OCR failed" : "Not parsed"}
                  </p>
                  {detail.error_message && (
                    <p className="mt-1 max-w-md text-xs text-red-700">
                      {detail.error_message}
                    </p>
                  )}
                  <button
                    type="button"
                    disabled={running}
                    onClick={() => handleRunOcr({ citekeys: [detail.citekey], force: true })}
                    className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-ink px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
                  >
                    {running ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Play className="h-3.5 w-3.5" />
                    )}
                    Parse PDF
                  </button>
                </div>
              ) : rightTab === "raw" ? (
                <textarea
                  value={editorText}
                  onChange={(e) => setEditorText(e.target.value)}
                  className="h-full w-full flex-1 resize-none bg-paper p-4 font-mono text-xs leading-relaxed text-ink outline-none"
                />
              ) : (
                <div className="academic-md flex-1 overflow-y-auto px-6 py-4">
                  <ReactMarkdown
                    remarkPlugins={[remarkGfm, remarkMath]}
                    rehypePlugins={[rehypeKatex]}
                    components={{
                      img: ({ src, alt }) => {
                        const raw = typeof src === "string" ? src : "";
                        const resolved = raw.startsWith("images/")
                          ? getOcrImageUrl(
                              project.id,
                              detail.citekey,
                              raw.replace(/^images\//, "")
                            )
                          : raw;
                        return (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img src={resolved} alt={alt || "Figure"} />
                        );
                      },
                    }}
                  >
                    {activeMarkdown}
                  </ReactMarkdown>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
