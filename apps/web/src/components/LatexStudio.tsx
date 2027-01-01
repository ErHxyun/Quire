"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  BookMarked,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Download,
  FileCode2,
  FileImage,
  FileText,
  FolderSync,
  Loader2,
  Package,
  PanelLeftClose,
  PanelLeftOpen,
  Play,
  Plus,
  Save,
  Trash2,
  Upload,
  XCircle,
} from "lucide-react";
import {
  compileLatexStudio,
  deleteStudioFile,
  fetchStudioPdfBlob,
  getLatexStudio,
  getOverleafZipDownloadUrl,
  getStudioPdfDownloadUrl,
  packLatexStudioZip,
  readStudioFile,
  syncLatexStudio,
  writeStudioFile,
} from "@/lib/api";
import type {
  LatexDiagnostic,
  LatexStudioResponse,
  ProjectMeta,
  StudioFileItem,
} from "@/lib/types";
import { LatexCodeEditor } from "./LatexCodeEditor";

interface LatexStudioProps {
  project: ProjectMeta;
  onDataChanged: () => void;
  onArchiveCreated?: () => void;
}

function fileIcon(kind: StudioFileItem["kind"]) {
  switch (kind) {
    case "tex":
      return <FileCode2 className="h-3.5 w-3.5 shrink-0 text-sky-700" />;
    case "bib":
      return <BookMarked className="h-3.5 w-3.5 shrink-0 text-emerald-700" />;
    case "pdf":
    case "image":
      return <FileImage className="h-3.5 w-3.5 shrink-0 text-amber-700" />;
    default:
      return <FileText className="h-3.5 w-3.5 shrink-0 text-muted" />;
  }
}

export function LatexStudio({
  project,
  onDataChanged,
  onArchiveCreated,
}: LatexStudioProps) {
  const [studio, setStudio] = useState<LatexStudioResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [activeFile, setActiveFile] = useState<string>("");
  const [editorText, setEditorText] = useState<string>("");
  const [savedText, setSavedText] = useState<string>("");
  const [loadingFile, setLoadingFile] = useState(false);
  const [saving, setSaving] = useState(false);
  const [compiling, setCompiling] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [packing, setPacking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [showFiles, setShowFiles] = useState(true);
  const [newFileOpen, setNewFileOpen] = useState(false);
  const [newFileName, setNewFileName] = useState("sections/");
  const [splitPct, setSplitPct] = useState(50);
  const [highlightLine, setHighlightLine] = useState<number | null>(null);
  const [logOpen, setLogOpen] = useState(false);
  const [logTab, setLogTab] = useState<"issues" | "raw">("issues");

  const [pdfBlobUrl, setPdfBlobUrl] = useState<string | null>(null);
  const pdfUrlRef = useRef<string | null>(null);
  const splitContainerRef = useRef<HTMLDivElement | null>(null);

  const isDirty = editorText !== savedText;

  const replacePdfBlob = useCallback((blob: Blob | null) => {
    if (pdfUrlRef.current) {
      URL.revokeObjectURL(pdfUrlRef.current);
      pdfUrlRef.current = null;
    }
    if (!blob) {
      setPdfBlobUrl(null);
      return;
    }
    const url = URL.createObjectURL(blob);
    pdfUrlRef.current = url;
    setPdfBlobUrl(url);
  }, []);

  useEffect(() => {
    return () => {
      if (pdfUrlRef.current) {
        URL.revokeObjectURL(pdfUrlRef.current);
        pdfUrlRef.current = null;
      }
    };
  }, []);

  const refreshPdfPreview = useCallback(async () => {
    try {
      const blob = await fetchStudioPdfBlob(project.id);
      replacePdfBlob(blob);
    } catch {
      // PDF not compiled yet
    }
  }, [project.id, replacePdfBlob]);

  const openFile = useCallback(
    async (path: string, lineToJump?: number | null) => {
      setLoadingFile(true);
      setError(null);
      try {
        const res = await readStudioFile(project.id, path);
        setActiveFile(res.path);
        setEditorText(res.content);
        setSavedText(res.content);
        setHighlightLine(lineToJump ?? null);
      } catch (err) {
        setError(err instanceof Error ? err.message : `Could not open ${path}.`);
      } finally {
        setLoadingFile(false);
      }
    },
    [project.id]
  );

  const loadStudio = useCallback(
    async (preferredFile?: string) => {
      setLoading(true);
      setError(null);
      try {
        const data = await getLatexStudio(project.id);
        setStudio(data);
        const editableFiles = data.files.filter((f) => f.editable);
        const target =
          (preferredFile && editableFiles.some((f) => f.path === preferredFile)
            ? preferredFile
            : null) ||
          (editableFiles.some((f) => f.path === data.entry_file)
            ? data.entry_file
            : editableFiles[0]?.path || "");
        if (target) {
          await openFile(target);
        } else {
          setActiveFile("");
          setEditorText("");
          setSavedText("");
        }
        if (data.pdf_ready) {
          await refreshPdfPreview();
        } else {
          replacePdfBlob(null);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not load LaTeX Studio.");
      } finally {
        setLoading(false);
      }
    },
    [project.id, openFile, refreshPdfPreview, replacePdfBlob]
  );

  useEffect(() => {
    setNotice(null);
    loadStudio();
  }, [project.id, loadStudio]);

  const handleSaveFile = useCallback(async (): Promise<boolean> => {
    if (!activeFile) return true;
    setSaving(true);
    setError(null);
    try {
      const saved = await writeStudioFile(project.id, activeFile, editorText);
      setSavedText(saved.content);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save file.");
      return false;
    } finally {
      setSaving(false);
    }
  }, [project.id, activeFile, editorText]);

  const handleCompile = useCallback(
    async (overrideEntry?: string) => {
      if (isDirty) {
        const ok = await handleSaveFile();
        if (!ok) return;
      }
      setCompiling(true);
      setError(null);
      setNotice(null);
      try {
        const entry = overrideEntry || studio?.entry_file || "main.tex";
        const res = await compileLatexStudio(project.id, entry);
        setStudio((prev) =>
          prev
            ? {
                ...prev,
                entry_file: res.entry_file,
                pdf_ready: res.pdf_ready,
                pdf_size_kb: res.pdf_size_kb,
                last_compile_ok: res.ok,
                last_compile_duration_ms: res.duration_ms,
                last_compile_log: res.log,
                diagnostics: res.diagnostics,
              }
            : prev
        );
        if (res.pdf_ready) {
          await refreshPdfPreview();
        }
        if (res.ok) {
          setNotice(
            `Compiled ${res.entry_file} (${res.pdf_size_kb} KB · ${(res.duration_ms / 1000).toFixed(1)}s).`
          );
          onDataChanged();
        } else {
          setLogOpen(true);
          setLogTab(res.diagnostics.length > 0 ? "issues" : "raw");
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Compilation request failed.");
      } finally {
        setCompiling(false);
      }
    },
    [isDirty, handleSaveFile, studio?.entry_file, project.id, refreshPdfPreview, onDataChanged]
  );

  async function handleSelectFile(item: StudioFileItem) {
    if (!item.editable || item.path === activeFile) return;
    if (isDirty) {
      await handleSaveFile();
    }
    await openFile(item.path);
  }

  async function handleCreateFile(e: React.FormEvent) {
    e.preventDefault();
    const cleaned = newFileName.trim().replace(/^\/+/, "");
    if (!cleaned || cleaned.endsWith("/")) return;
    setError(null);
    try {
      await writeStudioFile(project.id, cleaned, "");
      setNewFileOpen(false);
      setNewFileName("sections/");
      await loadStudio(cleaned);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create file.");
    }
  }

  async function handleDeleteFile(path: string) {
    if (!window.confirm(`Delete "${path}" from LaTeX Studio?`)) return;
    try {
      const updated = await deleteStudioFile(project.id, path);
      setStudio(updated);
      if (activeFile === path) {
        const next = updated.files.find((f) => f.editable)?.path || "";
        if (next) await openFile(next);
        else {
          setActiveFile("");
          setEditorText("");
          setSavedText("");
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed.");
    }
  }

  async function handleSync(mode: "pipeline" | "template_raw") {
    const label =
      mode === "template_raw"
        ? "Replace matching files with your uploaded Template ZIP?"
        : "Sync latest drafts, figures & references from Quire pipeline?";
    if (isDirty && !window.confirm(`${label} Unsaved editor changes will be overwritten.`)) {
      return;
    }
    setSyncing(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await syncLatexStudio(project.id, mode);
      setStudio(updated);
      await openFile(updated.entry_file);
      setNotice(
        mode === "template_raw"
          ? `Loaded template ZIP (entry: ${updated.entry_file}).`
          : "Synced latest pipeline files."
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sync failed.");
    } finally {
      setSyncing(false);
    }
  }

  async function handlePackZip() {
    if (isDirty) {
      await handleSaveFile();
    }
    setPacking(true);
    setError(null);
    try {
      const rec = await packLatexStudioZip(project.id);
      setNotice(`Packed ${rec.zip_filename} (${rec.zip_size_kb} KB).`);
      onArchiveCreated?.();
      window.open(getOverleafZipDownloadUrl(project.id, rec.zip_filename), "_blank");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not pack ZIP.");
    } finally {
      setPacking(false);
    }
  }

  function handleJumpDiagnostic(diag: LatexDiagnostic) {
    const target = diag.file || studio?.entry_file || activeFile;
    if (!target) return;
    if (target === activeFile) {
      setHighlightLine(null);
      requestAnimationFrame(() => setHighlightLine(diag.line));
    } else if (studio?.files.some((f) => f.path === target && f.editable)) {
      openFile(target, diag.line);
    }
  }

  // Pointer-capture 1:1 resizable split handle (Apple fluid direct manipulation)
  function handleSplitPointerDown(e: React.PointerEvent<HTMLDivElement>) {
    e.preventDefault();
    const target = e.currentTarget;
    target.setPointerCapture(e.pointerId);
    const onMove = (ev: PointerEvent) => {
      const box = splitContainerRef.current?.getBoundingClientRect();
      if (!box || box.width <= 0) return;
      const pct = ((ev.clientX - box.left) / box.width) * 100;
      setSplitPct(Math.max(28, Math.min(72, pct)));
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  }

  const texEntryCandidates = useMemo(
    () =>
      (studio?.files ?? []).filter(
        (f) => f.kind === "tex" && !f.path.startsWith("sections/")
      ),
    [studio]
  );

  const errorCount = (studio?.diagnostics ?? []).filter((d) => d.severity === "error").length;
  const warnCount = (studio?.diagnostics ?? []).filter((d) => d.severity === "warning").length;

  if (loading || !studio) {
    return <div className="p-10 text-center text-xs text-muted">Loading LaTeX Studio...</div>;
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* Studio Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-black/[0.07] bg-white/80 px-4 py-2 backdrop-blur-md">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setShowFiles((v) => !v)}
            aria-label="Toggle files"
            title="Toggle file tree"
            className="rounded-md p-1.5 text-muted hover:bg-rail hover:text-ink"
          >
            {showFiles ? (
              <PanelLeftClose className="h-3.5 w-3.5" />
            ) : (
              <PanelLeftOpen className="h-3.5 w-3.5" />
            )}
          </button>

          <select
            value={studio.entry_file}
            onChange={(e) => {
              const nextEntry = e.target.value;
              setStudio({ ...studio, entry_file: nextEntry });
              if (nextEntry !== activeFile) {
                openFile(nextEntry);
              }
            }}
            aria-label="Entry LaTeX file"
            className="rounded-md border border-hairline bg-paper px-2 py-1 font-mono text-[11px] text-ink"
          >
            {(texEntryCandidates.length > 0
              ? texEntryCandidates
              : [{ path: studio.entry_file }]
            ).map((f) => (
              <option key={f.path} value={f.path}>
                Entry: {f.path}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => handleSync("pipeline")}
            disabled={syncing}
            className="inline-flex items-center gap-1 rounded-md border border-hairline bg-white px-2.5 py-1 text-[11px] font-medium text-ink hover:bg-rail disabled:opacity-50"
          >
            <FolderSync className="h-3 w-3 text-muted" />
            Sync Pipeline
          </button>

          {studio.has_template_zip && (
            <button
              type="button"
              onClick={() => handleSync("template_raw")}
              disabled={syncing}
              className="inline-flex items-center gap-1 rounded-md border border-hairline bg-white px-2.5 py-1 text-[11px] font-medium text-ink hover:bg-rail disabled:opacity-50"
            >
              <Upload className="h-3 w-3 text-muted" />
              Import Template ZIP
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {studio.last_compile_ok !== null && (
            <button
              type="button"
              onClick={() => setLogOpen((v) => !v)}
              className={`tabular inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium ${
                studio.last_compile_ok
                  ? "bg-emerald-50 text-emerald-800"
                  : "bg-red-50 text-red-700"
              }`}
            >
              {studio.last_compile_ok ? (
                <CheckCircle2 className="h-3 w-3" />
              ) : (
                <XCircle className="h-3 w-3" />
              )}
              {studio.last_compile_ok
                ? `Compiled · ${(studio.last_compile_duration_ms / 1000).toFixed(1)}s`
                : `${errorCount || 1} error${errorCount === 1 ? "" : "s"}`}
              {warnCount > 0 && ` · ${warnCount} warn`}
            </button>
          )}

          {isDirty && (
            <button
              type="button"
              onClick={handleSaveFile}
              disabled={saving}
              className="inline-flex items-center gap-1 rounded-md border border-hairline bg-white px-2.5 py-1 text-[11px] font-medium text-ink hover:bg-rail"
            >
              <Save className="h-3 w-3 text-muted" />
              {saving ? "Saving..." : "Save"}
            </button>
          )}

          <button
            type="button"
            onClick={() => handleCompile()}
            disabled={compiling || !studio.compiler_available}
            title={
              studio.compiler_available
                ? `Compile with ${studio.compiler_available} (Ctrl/Cmd+S)`
                : "No LaTeX compiler installed on server"
            }
            className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
          >
            {compiling ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Play className="h-3.5 w-3.5" />
            )}
            {compiling ? "Compiling..." : "Recompile"}
          </button>

          {studio.pdf_ready && (
            <a
              href={getStudioPdfDownloadUrl(project.id)}
              className="inline-flex items-center gap-1 rounded-md border border-hairline bg-white px-2.5 py-1.5 text-[11px] font-medium text-ink hover:bg-rail"
            >
              <Download className="h-3 w-3 text-muted" />
              PDF
            </a>
          )}

          <button
            type="button"
            onClick={handlePackZip}
            disabled={packing}
            className="inline-flex items-center gap-1 rounded-md border border-hairline bg-white px-2.5 py-1.5 text-[11px] font-medium text-ink hover:bg-rail disabled:opacity-50"
          >
            {packing ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <Package className="h-3 w-3 text-muted" />
            )}
            ZIP
          </button>
        </div>
      </div>

      {/* Inline subtle status strip */}
      {(error || notice || !studio.compiler_available) && (
        <div
          className={`flex items-center justify-between border-b border-black/[0.06] px-4 py-1.5 text-[11px] ${
            error || !studio.compiler_available
              ? "bg-amber-50/90 text-amber-900"
              : "bg-emerald-50/80 text-emerald-900"
          }`}
        >
          <span>
            {error ||
              notice ||
              "Local server has no Tectonic/pdfLaTeX installed — editing & ZIP export still work; live PDF compilation runs on the cloud deployment."}
          </span>
          {(error || notice) && (
            <button
              type="button"
              onClick={() => {
                setError(null);
                setNotice(null);
              }}
              className="ml-3 text-[10px] underline"
            >
              Dismiss
            </button>
          )}
        </div>
      )}

      {/* Main Overleaf Split Body */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* Left File Tree */}
        {showFiles && (
          <aside className="flex w-52 shrink-0 flex-col border-r border-black/[0.07] bg-paper/60">
            <div className="flex items-center justify-between border-b border-black/[0.06] px-3 py-2">
              <span className="text-[11px] font-medium text-muted">
                Files ({studio.files.length})
              </span>
              <button
                type="button"
                onClick={() => setNewFileOpen((v) => !v)}
                aria-label="New file"
                className="rounded p-0.5 text-muted hover:bg-black/[0.06] hover:text-ink"
              >
                <Plus className="h-3.5 w-3.5" />
              </button>
            </div>

            {newFileOpen && (
              <form
                onSubmit={handleCreateFile}
                className="flex items-center gap-1 border-b border-black/[0.06] bg-white px-2 py-1.5"
              >
                <input
                  type="text"
                  value={newFileName}
                  onChange={(e) => setNewFileName(e.target.value)}
                  placeholder="sections/new.tex"
                  autoFocus
                  className="min-w-0 flex-1 rounded border border-hairline bg-paper px-1.5 py-0.5 font-mono text-[11px] text-ink"
                />
                <button
                  type="submit"
                  className="rounded bg-ink px-2 py-0.5 text-[10px] font-medium text-white"
                >
                  Add
                </button>
              </form>
            )}

            <div className="flex-1 overflow-y-auto py-1">
              {studio.files.map((item) => {
                const isSelected = item.path === activeFile;
                const isEntry = item.path === studio.entry_file;
                return (
                  <div
                    key={item.path}
                    className={`group flex items-center justify-between gap-1 px-2.5 py-1 text-[11.5px] ${
                      isSelected
                        ? "bg-black/[0.06] font-medium text-ink"
                        : item.editable
                          ? "cursor-pointer text-muted hover:bg-black/[0.03] hover:text-ink"
                          : "text-subtle"
                    }`}
                    onClick={() => handleSelectFile(item)}
                  >
                    <div className="flex min-w-0 items-center gap-1.5">
                      {fileIcon(item.kind)}
                      <span className="truncate font-mono text-[11px]">{item.path}</span>
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      {isSelected && isDirty && (
                        <span className="h-1.5 w-1.5 rounded-full bg-amber-500" title="Unsaved" />
                      )}
                      {isEntry && (
                        <span className="rounded bg-black/[0.07] px-1 text-[9px] font-medium text-ink">
                          main
                        </span>
                      )}
                      {item.editable && !isEntry && (
                        <button
                          type="button"
                          onClick={(ev) => {
                            ev.stopPropagation();
                            handleDeleteFile(item.path);
                          }}
                          aria-label={`Delete ${item.path}`}
                          className="hidden rounded p-0.5 text-subtle hover:text-red-600 group-hover:block"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </aside>
        )}

        {/* Center Editor + Draggable Divider + Right PDF Preview */}
        <div ref={splitContainerRef} className="flex min-h-0 min-w-0 flex-1 overflow-hidden">
          {/* Code Editor Pane */}
          <section
            style={{ width: `${splitPct}%` }}
            className="flex min-h-0 min-w-0 flex-col border-r border-black/[0.07]"
          >
            <div className="flex items-center justify-between border-b border-black/[0.06] bg-paper/50 px-3 py-1.5 text-[11px]">
              <div className="flex items-center gap-2 font-mono text-ink">
                <span>{activeFile || "No file selected"}</span>
                {isDirty && <span className="text-[10px] text-amber-700">· unsaved</span>}
              </div>
              <span className="font-mono text-[10px] text-subtle">
                {studio.compiler_available ? "⌘/Ctrl+S to compile" : "Read/Edit"}
              </span>
            </div>

            {loadingFile ? (
              <div className="flex flex-1 items-center justify-center text-xs text-muted">
                Loading file...
              </div>
            ) : activeFile ? (
              <LatexCodeEditor
                value={editorText}
                onChange={(val) => {
                  setEditorText(val);
                  if (highlightLine) setHighlightLine(null);
                }}
                onSaveAndCompile={() => handleCompile()}
                highlightLine={highlightLine}
              />
            ) : (
              <div className="flex flex-1 items-center justify-center text-xs text-muted">
                Select a `.tex` or `.bib` file from the left tree.
              </div>
            )}
          </section>

          {/* Draggable Split Handle */}
          <div
            role="separator"
            aria-orientation="vertical"
            aria-label="Resize editor and preview"
            onPointerDown={handleSplitPointerDown}
            className="w-1.5 shrink-0 cursor-col-resize bg-transparent transition-colors hover:bg-accent/25 active:bg-accent/40"
          />

          {/* Live Compiled PDF Preview Pane */}
          <section
            style={{ width: `${100 - splitPct}%` }}
            className="relative flex min-h-0 min-w-0 flex-col bg-stone-100/70"
          >
            <div className="flex items-center justify-between border-b border-black/[0.06] bg-paper/60 px-3 py-1.5 text-[11px]">
              <span className="font-medium text-ink">
                PDF Preview
                {studio.pdf_ready && (
                  <span className="tabular ml-2 font-mono text-[10px] text-subtle">
                    {studio.pdf_size_kb} KB
                  </span>
                )}
              </span>
              <button
                type="button"
                onClick={() => setLogOpen((v) => !v)}
                className="inline-flex items-center gap-1 font-mono text-[10px] text-muted hover:text-ink"
              >
                Logs
                {studio.diagnostics.length > 0 && ` (${studio.diagnostics.length})`}
                {logOpen ? (
                  <ChevronDown className="h-3 w-3" />
                ) : (
                  <ChevronUp className="h-3 w-3" />
                )}
              </button>
            </div>

            {/* PDF Canvas */}
            <div className="relative min-h-0 flex-1">
              {pdfBlobUrl ? (
                <iframe
                  src={pdfBlobUrl}
                  title="Compiled LaTeX PDF Preview"
                  className="h-full w-full border-0 bg-white"
                />
              ) : (
                <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
                  <FileText className="h-8 w-8 text-stone-300" />
                  <p className="max-w-xs text-xs text-muted">
                    {studio.compiler_available
                      ? `Click Recompile to typeset ${studio.entry_file} with ${studio.compiler_available}.`
                      : "Tectonic PDF compilation is available on the deployed cloud instance."}
                  </p>
                  {studio.compiler_available && (
                    <button
                      type="button"
                      onClick={() => handleCompile()}
                      disabled={compiling}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-4 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
                    >
                      {compiling ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Play className="h-3.5 w-3.5" />
                      )}
                      {compiling ? "Compiling..." : "Compile PDF"}
                    </button>
                  )}
                </div>
              )}

              {/* Non-blocking translucent pill while recompiling */}
              {compiling && pdfBlobUrl && (
                <div className="pointer-events-none absolute right-3 top-3 inline-flex items-center gap-1.5 rounded-full bg-ink/85 px-3 py-1 text-[11px] font-medium text-white shadow-sm backdrop-blur">
                  <Loader2 className="h-3 w-3 animate-spin" />
                  Recompiling...
                </div>
              )}
            </div>

            {/* Collapsible Compiler Diagnostics & Raw Log */}
            {logOpen && (
              <div className="flex h-48 shrink-0 flex-col border-t border-black/[0.08] bg-white">
                <div className="flex items-center justify-between border-b border-black/[0.06] px-3 py-1.5 text-[11px]">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setLogTab("issues")}
                      className={`rounded px-2 py-0.5 font-medium ${
                        logTab === "issues"
                          ? "bg-black/[0.07] text-ink"
                          : "text-muted hover:text-ink"
                      }`}
                    >
                      Issues ({studio.diagnostics.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setLogTab("raw")}
                      className={`rounded px-2 py-0.5 font-medium ${
                        logTab === "raw"
                          ? "bg-black/[0.07] text-ink"
                          : "text-muted hover:text-ink"
                      }`}
                    >
                      Raw Log
                    </button>
                  </div>
                  <button
                    type="button"
                    onClick={() => setLogOpen(false)}
                    className="text-[10px] text-muted hover:text-ink"
                  >
                    Close
                  </button>
                </div>

                <div className="flex-1 overflow-y-auto p-2.5 font-mono text-[11px]">
                  {logTab === "issues" ? (
                    studio.diagnostics.length === 0 ? (
                      <div className="py-4 text-center text-muted">
                        No errors or warnings.
                      </div>
                    ) : (
                      <div className="space-y-1">
                        {studio.diagnostics.map((d, idx) => (
                          <button
                            key={idx}
                            type="button"
                            onClick={() => handleJumpDiagnostic(d)}
                            className="flex w-full items-start gap-2 rounded-md px-2 py-1 text-left hover:bg-paper"
                          >
                            {d.severity === "error" ? (
                              <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-600" />
                            ) : (
                              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                            )}
                            <span className="shrink-0 text-subtle">
                              {d.file}
                              {d.line ? `:${d.line}` : ""}
                            </span>
                            <span className="min-w-0 flex-1 text-ink">{d.message}</span>
                          </button>
                        ))}
                      </div>
                    )
                  ) : (
                    <pre className="whitespace-pre-wrap text-[10.5px] leading-relaxed text-ink">
                      {studio.last_compile_log || "No compiler output yet."}
                    </pre>
                  )}
                </div>
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
