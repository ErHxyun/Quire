"use client";

import { useCallback, useEffect, useState } from "react";
import { ArrowRight, CheckCircle2, Loader2, Save, Upload } from "lucide-react";
import {
  getWritingWorkspace,
  selectTemplatePreset,
  updateTemplateProfile,
  uploadTemplateZip,
} from "@/lib/api";
import type { ProjectMeta, TemplateProfile } from "@/lib/types";
import { FluidAlert } from "./FluidPrimitives";

interface TemplateWorkbenchProps {
  project: ProjectMeta;
  onDataChanged: () => void;
  onProceedToWriting: () => void;
}

export function TemplateWorkbench({
  project,
  onDataChanged,
  onProceedToWriting,
}: TemplateWorkbenchProps) {
  const [profile, setProfile] = useState<TemplateProfile | null>(null);
  const [presets, setPresets] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const ws = await getWritingWorkspace(project.id);
      setProfile(ws.template_profile);
      setPresets(ws.template_presets);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load template.");
    } finally {
      setLoading(false);
    }
  }, [project.id]);

  useEffect(() => {
    setNotice(null);
    loadData();
  }, [project.id, loadData]);

  async function handleZipUpload(file: File | undefined) {
    if (!file) return;
    setUploading(true);
    setError(null);
    setNotice(null);
    try {
      const parsed = await uploadTemplateZip(project.id, file);
      setProfile(parsed);
      setNotice(`Loaded ${parsed.document_class} (${parsed.uploaded_files.length} files).`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setUploading(false);
    }
  }

  async function handleSelectPreset(presetId: string) {
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const parsed = await selectTemplatePreset(project.id, presetId);
      setProfile(parsed);
      setNotice(`Selected ${parsed.name}.`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Preset selection failed.");
    } finally {
      setSaving(false);
    }
  }

  async function handleSaveProfile(e: React.FormEvent) {
    e.preventDefault();
    if (!profile) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await updateTemplateProfile(project.id, {
        name: profile.name,
        document_class: profile.document_class,
        class_options: profile.class_options,
        columns: profile.columns,
        single_col_width_in: profile.single_col_width_in,
        double_col_width_in: profile.double_col_width_in,
        citation_command: profile.citation_command,
        bib_style: profile.bib_style,
        page_limit: profile.page_limit,
        target_word_budget: profile.target_word_budget,
        journal_name: profile.journal_name ?? "",
        confirmed: true,
      });
      setProfile(updated);
      setNotice("Template saved.");
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed.");
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return <div className="p-10 text-center text-xs text-muted">Loading...</div>;
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <h1 className="font-serif text-2xl font-semibold text-ink">Template</h1>
          {profile?.confirmed && (
            <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-800">
              <CheckCircle2 className="h-3.5 w-3.5" /> Locked
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-hairline bg-white px-3 py-1.5 text-xs font-medium text-ink transition hover:bg-rail">
            {uploading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Upload className="h-3.5 w-3.5 text-muted" />
            )}
            {uploading ? "Parsing..." : "Upload .zip"}
            <input
              type="file"
              accept=".zip,application/zip"
              className="hidden"
              onChange={(e) => {
                handleZipUpload(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
          </label>
          {profile?.confirmed && (
            <button
              type="button"
              onClick={onProceedToWriting}
              className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800"
            >
              Writing <ArrowRight className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      <FluidAlert tone="success" message={notice} />
      <FluidAlert tone="error" message={error} />

      {/* Venue Presets */}
      <section className="space-y-2.5">
        <h2 className="text-xs font-medium text-muted">Presets</h2>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {presets.map((p) => {
            const pid = String(p.preset_id);
            const active = profile?.preset_id === pid && profile?.source === "preset";
            return (
              <button
                key={pid}
                type="button"
                disabled={saving}
                onClick={() => handleSelectPreset(pid)}
                className={`rounded-lg border px-3.5 py-2.5 text-left transition ${
                  active
                    ? "border-accent-border bg-accent-soft text-accent-ink"
                    : "border-hairline bg-white text-ink hover:bg-paper"
                }`}
              >
                <div className="text-xs font-semibold">{String(p.name)}</div>
                <div className="tabular mt-0.5 font-mono text-[10px] text-muted">
                  {String(p.document_class)} · {String(p.columns)}-col ·{" "}
                  {String(p.single_col_width_in)}/{String(p.double_col_width_in)}in
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {/* Active Specification */}
      {profile && (
        <form
          onSubmit={handleSaveProfile}
          className="surface-card space-y-4 rounded-xl p-5"
        >
          <div className="flex items-center justify-between border-b border-hairline pb-3">
            <h2 className="font-serif text-base font-semibold text-ink">
              Specification
            </h2>
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" />
              {saving ? "Saving..." : "Save"}
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="sm:col-span-2">
              <label className="mb-1 block text-[11px] text-muted">Name</label>
              <input
                type="text"
                value={profile.name}
                onChange={(e) => setProfile({ ...profile, name: e.target.value })}
                className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 text-xs text-ink"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-muted">Class</label>
              <input
                type="text"
                value={profile.document_class}
                onChange={(e) => setProfile({ ...profile, document_class: e.target.value })}
                className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-muted">Options</label>
              <input
                type="text"
                value={profile.class_options}
                onChange={(e) => setProfile({ ...profile, class_options: e.target.value })}
                className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>

            <div>
              <label className="mb-1 block text-[11px] text-muted">Columns</label>
              <select
                value={profile.columns}
                onChange={(e) =>
                  setProfile({ ...profile, columns: Number(e.target.value) as 1 | 2 })
                }
                className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 text-xs text-ink"
              >
                <option value={2}>2</option>
                <option value={1}>1</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-muted">Single-col (in)</label>
              <input
                type="number"
                step="0.01"
                value={profile.single_col_width_in}
                onChange={(e) =>
                  setProfile({ ...profile, single_col_width_in: Number(e.target.value) })
                }
                className="tabular w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-muted">Double-col (in)</label>
              <input
                type="number"
                step="0.01"
                value={profile.double_col_width_in}
                onChange={(e) =>
                  setProfile({ ...profile, double_col_width_in: Number(e.target.value) })
                }
                className="tabular w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-muted">Cite command</label>
              <input
                type="text"
                value={profile.citation_command}
                onChange={(e) => setProfile({ ...profile, citation_command: e.target.value })}
                className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-muted">BibTeX style</label>
              <input
                type="text"
                value={profile.bib_style}
                onChange={(e) => setProfile({ ...profile, bib_style: e.target.value })}
                className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-muted">Page limit</label>
              <input
                type="number"
                value={profile.page_limit}
                onChange={(e) => setProfile({ ...profile, page_limit: Number(e.target.value) })}
                className="tabular w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-muted">Word budget</label>
              <input
                type="number"
                value={profile.target_word_budget}
                onChange={(e) =>
                  setProfile({ ...profile, target_word_budget: Number(e.target.value) })
                }
                className="tabular w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
            {(profile.document_class.toLowerCase().includes("elsarticle") ||
              profile.journal_name) && (
              <div>
                <label className="mb-1 block text-[11px] text-muted">Journal</label>
                <input
                  type="text"
                  value={profile.journal_name ?? ""}
                  onChange={(e) => setProfile({ ...profile, journal_name: e.target.value })}
                  placeholder="Smart Health"
                  className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 text-xs text-ink"
                />
              </div>
            )}
          </div>

          {profile.required_blocks.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 border-t border-hairline pt-3 text-[11px]">
              <span className="text-muted">Blocks</span>
              {profile.required_blocks.map((b) => (
                <span
                  key={b}
                  className="rounded bg-paper px-2 py-0.5 font-mono text-[10px] text-ink"
                >
                  {b}
                </span>
              ))}
            </div>
          )}

          {profile.uploaded_files.length > 0 && (
            <div className="border-t border-hairline pt-3">
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted">
                <span>Files ({profile.uploaded_files.length})</span>
                {profile.main_tex_sample && (
                  <span className="font-mono text-[10px] text-ink">
                    Entry: {profile.main_tex_sample}
                  </span>
                )}
              </div>
              <div className="mt-1.5 flex flex-wrap gap-1.5 font-mono text-[10px] text-subtle">
                {profile.uploaded_files.slice(0, 16).map((f) => (
                  <span key={f} className="rounded bg-paper px-1.5 py-0.5 text-ink">
                    {f}
                  </span>
                ))}
                {profile.uploaded_files.length > 16 && (
                  <span>+{profile.uploaded_files.length - 16}</span>
                )}
              </div>
            </div>
          )}
        </form>
      )}
    </div>
  );
}
