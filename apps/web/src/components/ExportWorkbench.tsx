"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  Loader2,
  Package,
  Plus,
  RefreshCw,
  Save,
  Trash2,
  XCircle,
} from "lucide-react";
import {
  buildOverleafPackage,
  getExportWorkspace,
  getOverleafZipDownloadUrl,
  saveExportMetadata,
} from "@/lib/api";
import type {
  ExportMetadataConfig,
  ExportWorkspaceResponse,
  ProjectMeta,
} from "@/lib/types";
import { FluidAlert, FluidTabs } from "./FluidPrimitives";
import { LatexStudio } from "./LatexStudio";

interface ExportWorkbenchProps {
  project: ProjectMeta;
  onDataChanged: () => void;
}

export function ExportWorkbench({
  project,
  onDataChanged,
}: ExportWorkbenchProps) {
  const [activeTab, setActiveTab] = useState<"studio" | "package">("studio");
  const [ws, setWs] = useState<ExportWorkspaceResponse | null>(null);
  const [meta, setMeta] = useState<ExportMetadataConfig | null>(null);
  const [keywordsText, setKeywordsText] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [building, setBuilding] = useState(false);
  const [runCompiler, setRunCompiler] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getExportWorkspace(project.id);
      setWs(data);
      setMeta(data.metadata);
      setKeywordsText(data.metadata.keywords.join(", "));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load export.");
    } finally {
      setLoading(false);
    }
  }, [project.id]);

  useEffect(() => {
    setNotice(null);
    loadWorkspace();
  }, [project.id, loadWorkspace]);

  async function handleSaveMetadata(e: React.FormEvent) {
    e.preventDefault();
    if (!meta) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await saveExportMetadata(project.id, {
        ...meta,
        keywords: keywordsText
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      });
      setWs(updated);
      setMeta(updated.metadata);
      setNotice("Saved metadata.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed.");
    } finally {
      setSaving(false);
    }
  }

  async function handleBuildZip() {
    setBuilding(true);
    setError(null);
    setNotice(null);
    try {
      const record = await buildOverleafPackage(project.id, runCompiler);
      await loadWorkspace();
      setNotice(`Built ${record.zip_filename} (${record.zip_size_kb} KB).`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Build failed.");
    } finally {
      setBuilding(false);
    }
  }

  if (loading || !ws || !meta) {
    return <div className="p-10 text-center text-xs text-muted">Loading...</div>;
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* Unified Top Switcher: Overleaf LaTeX Studio vs Submission & Preflight */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-black/[0.07] bg-paper/70 px-6 pt-2.5">
        <div className="flex items-center gap-5">
          <h1 className="pb-2.5 font-serif text-lg font-semibold text-ink">LaTeX Studio</h1>
          <FluidTabs
            layoutId="export-mode-tabs"
            value={activeTab}
            onChange={setActiveTab}
            items={[
              { id: "studio", label: "Editor & PDF" },
              {
                id: "package",
                label: "Metadata & Preflight",
                count: ws.builds.length || undefined,
              },
            ]}
          />
        </div>

        <span
          className={`inline-flex items-center gap-1.5 pb-2.5 text-xs font-medium ${
            ws.preflight_passed ? "text-emerald-800" : "text-amber-800"
          }`}
        >
          {ws.preflight_passed ? (
            <CheckCircle2 className="h-3.5 w-3.5" />
          ) : (
            <AlertTriangle className="h-3.5 w-3.5" />
          )}
          {ws.preflight_passed ? "Preflight passed" : "Preflight warnings"}
        </span>
      </div>

      {activeTab === "studio" ? (
        <LatexStudio
          project={project}
          onDataChanged={onDataChanged}
          onArchiveCreated={loadWorkspace}
        />
      ) : (
        <div className="mx-auto w-full max-w-6xl space-y-6 overflow-y-auto p-6">
          {/* Package Actions */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="font-serif text-xl font-semibold text-ink">
              Overleaf Package &amp; Preflight
            </h2>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={loadWorkspace}
                className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-white px-3 py-1.5 text-xs font-medium text-ink hover:bg-rail"
              >
                <RefreshCw className="h-3.5 w-3.5 text-muted" /> Recheck
              </button>
              {ws.latex_compiler_available && (
                <label className="flex items-center gap-1.5 text-xs text-muted">
                  <input
                    type="checkbox"
                    checked={runCompiler}
                    onChange={(e) => setRunCompiler(e.target.checked)}
                  />
                  {ws.latex_compiler_available}
                </label>
              )}
              <button
                type="button"
                onClick={handleBuildZip}
                disabled={building}
                className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-4 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
              >
                {building ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Package className="h-3.5 w-3.5" />
                )}
                {building ? "Packing..." : "Build ZIP"}
              </button>
            </div>
          </div>

          <FluidAlert tone="success" message={notice} />
          <FluidAlert tone="error" message={error} />

      {/* Flat Preflight List */}
      <section className="surface-card overflow-hidden rounded-xl">
        <div className="grid grid-cols-1 divide-y divide-hairline md:grid-cols-2 md:divide-y-0">
          {ws.preflight_checks.map((chk, idx) => (
            <div
              key={chk.id}
              className={`flex items-start gap-2.5 px-4 py-3 text-xs ${
                idx >= 2 ? "md:border-t md:border-hairline" : ""
              } ${idx % 2 === 1 ? "md:border-l md:border-hairline" : ""}`}
            >
              {chk.passed ? (
                <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-700" />
              ) : chk.severity === "error" ? (
                <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-600" />
              ) : (
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
              )}
              <div className="min-w-0">
                <div className="font-medium text-ink">{chk.label}</div>
                <div className="text-[11px] text-muted">{chk.detail}</div>
              </div>
            </div>
          ))}
        </div>
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left: Metadata */}
        <form
          onSubmit={handleSaveMetadata}
          className="surface-card space-y-4 rounded-xl p-5 lg:col-span-5"
        >
          <div className="flex items-center justify-between border-b border-hairline pb-3">
            <h2 className="font-serif text-base font-semibold text-ink">Metadata</h2>
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-1 rounded-md bg-ink px-2.5 py-1 text-[11px] font-medium text-white hover:bg-stone-800"
            >
              <Save className="h-3 w-3" /> {saving ? "Saving..." : "Save"}
            </button>
          </div>

          <div>
            <label className="mb-1 block text-[11px] text-muted">Title</label>
            <input
              type="text"
              value={meta.title}
              onChange={(e) => setMeta({ ...meta, title: e.target.value })}
              className="w-full rounded-lg border border-hairline bg-paper px-3 py-1.5 text-xs text-ink"
            />
          </div>

          <div className="flex flex-wrap gap-4 text-xs">
            <label className="flex items-center gap-1.5 text-ink">
              <input
                type="checkbox"
                checked={meta.anonymous_submission}
                onChange={(e) =>
                  setMeta({ ...meta, anonymous_submission: e.target.checked })
                }
              />
              Anonymous
            </label>
            <label className="flex items-center gap-1.5 text-muted">
              <input
                type="checkbox"
                checked={meta.include_review_changelog}
                onChange={(e) =>
                  setMeta({ ...meta, include_review_changelog: e.target.checked })
                }
              />
              Include changelog
            </label>
          </div>

          {!meta.anonymous_submission && (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[11px] text-muted">Authors</span>
                <button
                  type="button"
                  onClick={() =>
                    setMeta({
                      ...meta,
                      authors: [
                        ...meta.authors,
                        { name: "", affiliation: "", email: "", orcid: "" },
                      ],
                    })
                  }
                  className="inline-flex items-center gap-0.5 text-[11px] text-accent hover:underline"
                >
                  <Plus className="h-3 w-3" /> Add
                </button>
              </div>
              {meta.authors.map((a, idx) => (
                <div
                  key={idx}
                  className="space-y-1.5 border-t border-hairline pt-2 text-xs"
                >
                  <div className="flex gap-1.5">
                    <input
                      type="text"
                      value={a.name}
                      onChange={(e) => {
                        const next = [...meta.authors];
                        next[idx] = { ...a, name: e.target.value };
                        setMeta({ ...meta, authors: next });
                      }}
                      placeholder="Name"
                      className="flex-1 rounded border border-hairline bg-paper px-2 py-1 text-xs"
                    />
                    <button
                      type="button"
                      onClick={() =>
                        setMeta({
                          ...meta,
                          authors: meta.authors.filter((_, i) => i !== idx),
                        })
                      }
                      aria-label="Remove author"
                      className="p-1 text-subtle hover:text-red-600"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <div className="grid grid-cols-2 gap-1.5">
                    <input
                      type="text"
                      value={a.affiliation}
                      onChange={(e) => {
                        const next = [...meta.authors];
                        next[idx] = { ...a, affiliation: e.target.value };
                        setMeta({ ...meta, authors: next });
                      }}
                      placeholder="Affiliation"
                      className="rounded border border-hairline bg-paper px-2 py-1 text-[11px]"
                    />
                    <input
                      type="email"
                      value={a.email}
                      onChange={(e) => {
                        const next = [...meta.authors];
                        next[idx] = { ...a, email: e.target.value };
                        setMeta({ ...meta, authors: next });
                      }}
                      placeholder="Email"
                      className="rounded border border-hairline bg-paper px-2 py-1 text-[11px]"
                    />
                  </div>
                </div>
              ))}
            </div>
          )}

          <div>
            <label className="mb-1 block text-[11px] text-muted">Keywords</label>
            <input
              type="text"
              value={keywordsText}
              onChange={(e) => setKeywordsText(e.target.value)}
              placeholder="comma-separated"
              className="w-full rounded-lg border border-hairline bg-paper px-3 py-1.5 text-xs"
            />
          </div>

          <div>
            <label className="mb-1 block text-[11px] text-muted">ACM CCS</label>
            <input
              type="text"
              value={meta.acm_ccs_concept}
              onChange={(e) => setMeta({ ...meta, acm_ccs_concept: e.target.value })}
              className="w-full rounded-lg border border-hairline bg-paper px-3 py-1.5 font-mono text-[11px]"
            />
          </div>

          <div>
            <label className="mb-1 block text-[11px] text-muted">Acknowledgments</label>
            <textarea
              rows={2}
              value={meta.acknowledgments}
              onChange={(e) => setMeta({ ...meta, acknowledgments: e.target.value })}
              className="w-full rounded-lg border border-hairline bg-paper px-3 py-1.5 text-xs"
            />
          </div>
        </form>

        {/* Right: Archives + main.tex */}
        <div className="space-y-5 lg:col-span-7">
          <section className="surface-card overflow-hidden rounded-xl">
            <div className="flex items-center justify-between border-b border-hairline px-5 py-3">
              <h2 className="font-serif text-base font-semibold text-ink">Archives</h2>
              <span className="tabular font-mono text-xs text-subtle">
                {ws.builds.length}
              </span>
            </div>

            {ws.builds.length === 0 ? (
              <p className="py-8 text-center text-xs text-muted">No builds yet.</p>
            ) : (
              <div className="divide-y divide-hairline">
                {ws.builds.map((b) => (
                  <div
                    key={b.build_id}
                    className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="truncate font-mono font-semibold text-ink">
                          {b.zip_filename}
                        </span>
                        <span className="tabular font-mono text-[11px] text-subtle">
                          {b.zip_size_kb} KB
                        </span>
                      </div>
                      <div className="tabular mt-0.5 font-mono text-[11px] text-muted">
                        {b.section_count} sec · {b.figure_pdf_count} PDF · {b.citation_count} bib
                      </div>
                    </div>

                    <a
                      href={getOverleafZipDownloadUrl(project.id, b.zip_filename)}
                      className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-ink px-3 py-1.5 text-[11px] font-medium text-white hover:bg-stone-800"
                    >
                      <Download className="h-3.5 w-3.5" /> Download
                    </a>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="surface-card rounded-xl p-5">
            <div className="mb-2.5 font-mono text-xs text-muted">main.tex</div>
            <pre className="max-h-96 overflow-auto rounded-lg bg-paper p-3.5 font-mono text-[11px] leading-relaxed text-ink">
              {ws.main_tex_preview}
            </pre>
          </section>
        </div>
      </div>
        </div>
      )}
    </div>
  );
}
