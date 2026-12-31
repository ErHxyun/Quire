"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  Save,
  Sparkles,
  StepForward,
  Trash2,
  Upload,
} from "lucide-react";
import {
  addOutlineParagraph,
  draftNextParagraph,
  draftSingleParagraph,
  generateOutline,
  getWritingWorkspace,
  saveOutline,
  saveParagraph,
  saveTerminologyLock,
  saveWritingPrompts,
} from "@/lib/api";
import type {
  CardReferenceBrief,
  ParagraphItem,
  ProjectMeta,
  TerminologyLock,
  WritingWorkspaceResponse,
} from "@/lib/types";
import { FluidAlert, FluidTabs } from "./FluidPrimitives";

type WritingTab = "paragraphs" | "prompt_terms" | "latex_preview";

interface WritingWorkbenchProps {
  project: ProjectMeta;
  onDataChanged: () => void;
  onOpenTemplateGate: () => void;
}

export function WritingWorkbench({
  project,
  onDataChanged,
  onOpenTemplateGate,
}: WritingWorkbenchProps) {
  const [ws, setWs] = useState<WritingWorkspaceResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<WritingTab>("paragraphs");
  const [selectedSectionId, setSelectedSectionId] = useState<string | null>(null);
  const [inspectCard, setInspectCard] = useState<CardReferenceBrief | null>(null);

  const [promptMd, setPromptMd] = useState("");
  const [expNotesMd, setExpNotesMd] = useState("");
  const [termLock, setTermLock] = useState<TerminologyLock>({
    canonical_terms: [],
    symbols: [],
    metrics_precision: {},
    approved: false,
  });

  const [paraTexts, setParaTexts] = useState<Record<string, string>>({});
  const [paraGoals, setParaGoals] = useState<Record<string, string>>({});
  const [paraNotes, setParaNotes] = useState<Record<string, string>>({});
  const [paraCites, setParaCites] = useState<Record<string, string>>({});

  const [newParaGoal, setNewParaGoal] = useState("");

  const [savingPrompt, setSavingPrompt] = useState(false);
  const [savingTerms, setSavingTerms] = useState(false);
  const [generatingOutline, setGeneratingOutline] = useState(false);
  const [draftingId, setDraftingId] = useState<string | null>(null);
  const [draftingNext, setDraftingNext] = useState(false);
  const [savingParaId, setSavingParaId] = useState<string | null>(null);

  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const hydrateFromWorkspace = useCallback((data: WritingWorkspaceResponse) => {
    setWs(data);
    setPromptMd(data.writing_prompt_md);
    setExpNotesMd(data.experiment_notes_md);
    setTermLock(data.terminology_lock);

    const texts: Record<string, string> = {};
    const goals: Record<string, string> = {};
    const notes: Record<string, string> = {};
    const cites: Record<string, string> = {};
    for (const sec of data.outline?.sections ?? []) {
      for (const p of sec.paragraphs) {
        texts[p.id] = p.latex_text;
        goals[p.id] = p.goal;
        notes[p.id] = p.user_notes;
        cites[p.id] = p.assigned_citekeys.join(", ");
      }
    }
    setParaTexts(texts);
    setParaGoals(goals);
    setParaNotes(notes);
    setParaCites(cites);

    setSelectedSectionId((prev) => {
      const secs = data.outline?.sections ?? [];
      if (prev && secs.some((s) => s.id === prev)) return prev;
      return secs[0]?.id ?? null;
    });
  }, []);

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getWritingWorkspace(project.id);
      hydrateFromWorkspace(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load writing studio.");
    } finally {
      setLoading(false);
    }
  }, [project.id, hydrateFromWorkspace]);

  useEffect(() => {
    setNotice(null);
    setInspectCard(null);
    loadWorkspace();
  }, [project.id, loadWorkspace]);

  const progress = useMemo(() => {
    const secs = ws?.outline?.sections ?? [];
    let total = 0;
    let drafted = 0;
    let words = 0;
    for (const s of secs) {
      for (const p of s.paragraphs) {
        total += 1;
        if (p.latex_text.trim()) {
          drafted += 1;
          words += p.word_count;
        }
      }
    }
    return { total, drafted, words };
  }, [ws]);

  const activeSection = useMemo(
    () => ws?.outline?.sections.find((s) => s.id === selectedSectionId) ?? null,
    [ws, selectedSectionId]
  );

  async function handleSavePrompts() {
    setSavingPrompt(true);
    setError(null);
    try {
      const updated = await saveWritingPrompts(project.id, {
        writing_prompt_md: promptMd,
        experiment_notes_md: expNotesMd,
      });
      hydrateFromWorkspace(updated);
      setNotice("Saved prompts.");
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save prompt.");
    } finally {
      setSavingPrompt(false);
    }
  }

  async function handlePromptFileUpload(file: File | undefined) {
    if (!file) return;
    const content = await file.text();
    setPromptMd(content);
    setNotice(`Loaded ${file.name}. Click Save to persist.`);
  }

  async function handleSaveTerms() {
    setSavingTerms(true);
    setError(null);
    try {
      const saved = await saveTerminologyLock(project.id, termLock);
      setTermLock(saved);
      setNotice("Saved terminology lock.");
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save terms.");
    } finally {
      setSavingTerms(false);
    }
  }

  function promoteGlossaryTerm(term: string) {
    if (termLock.canonical_terms.some((t) => t.preferred.toLowerCase() === term.toLowerCase())) {
      return;
    }
    setTermLock({
      ...termLock,
      canonical_terms: [
        ...termLock.canonical_terms,
        {
          concept: "",
          preferred: term,
          first_use_expand: term === term.toUpperCase() && term.length <= 6,
          forbidden_variants: [],
        },
      ],
    });
  }

  async function handleGenerateOutline() {
    setGeneratingOutline(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await generateOutline(project.id, true);
      hydrateFromWorkspace(updated);
      setTab("paragraphs");
      setNotice("Outline generated. Approve to start drafting.");
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Outline generation failed.");
    } finally {
      setGeneratingOutline(false);
    }
  }

  async function handleToggleApproveOutline() {
    if (!ws?.outline) return;
    setError(null);
    try {
      const updated = await saveOutline(project.id, {
        ...ws.outline,
        approved: !ws.outline.approved,
      });
      hydrateFromWorkspace(updated);
      setNotice(updated.outline?.approved ? "Outline approved." : "Outline unlocked.");
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed.");
    }
  }

  async function handleDraftOne(p: ParagraphItem) {
    setDraftingId(p.id);
    setError(null);
    setNotice(null);
    try {
      const citeList = (paraCites[p.id] || "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      await saveParagraph(project.id, p.id, {
        goal: paraGoals[p.id] ?? p.goal,
        assigned_citekeys: citeList,
        user_notes: paraNotes[p.id] ?? p.user_notes,
      });

      const res = await draftSingleParagraph(project.id, p.id, {
        steering_note: paraNotes[p.id] ?? p.user_notes,
        use_llm: true,
        allow_unapproved_outline: false,
      });
      await loadWorkspace();
      setNotice(`Drafted ${res.paragraph.id} (${res.paragraph.word_count}w).`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Drafting failed.");
    } finally {
      setDraftingId(null);
    }
  }

  async function handleDraftNext() {
    setDraftingNext(true);
    setError(null);
    setNotice(null);
    try {
      const res = await draftNextParagraph(project.id, {
        use_llm: true,
        allow_unapproved_outline: false,
      });
      setSelectedSectionId(res.paragraph.section_id);
      await loadWorkspace();
      setNotice(`Drafted ${res.paragraph.id} (${res.paragraph.word_count}w).`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Drafting failed.");
    } finally {
      setDraftingNext(false);
    }
  }

  async function handleSaveParagraph(p: ParagraphItem, approve = false) {
    setSavingParaId(p.id);
    setError(null);
    try {
      const citeList = (paraCites[p.id] || "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      await saveParagraph(project.id, p.id, {
        goal: paraGoals[p.id] ?? p.goal,
        assigned_citekeys: citeList,
        user_notes: paraNotes[p.id] ?? p.user_notes,
        latex_text: paraTexts[p.id] ?? p.latex_text,
        status: approve ? "approved" : undefined,
      });
      await loadWorkspace();
      setNotice(approve ? `Approved ${p.id}.` : `Saved ${p.id}.`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed.");
    } finally {
      setSavingParaId(null);
    }
  }

  async function handleAddParagraph(e: React.FormEvent) {
    e.preventDefault();
    if (!activeSection || !newParaGoal.trim()) return;
    setError(null);
    try {
      await addOutlineParagraph(project.id, {
        section_id: activeSection.id,
        goal: newParaGoal.trim(),
        target_words: 150,
      });
      setNewParaGoal("");
      await loadWorkspace();
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add paragraph.");
    }
  }

  if (loading || !ws) {
    return <div className="p-10 text-center text-xs text-muted">Loading...</div>;
  }

  const templateMissing = !ws.template_profile;

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Header */}
      <div className="shrink-0 border-b border-hairline bg-white px-6 pt-3.5">
        <div className="flex flex-wrap items-center justify-between gap-3 pb-3">
          <div className="flex flex-wrap items-baseline gap-3">
            <h1 className="font-serif text-xl font-semibold text-ink">Writing</h1>
            {progress.total > 0 && (
              <span className="tabular font-mono text-xs text-subtle">
                {progress.drafted}/{progress.total} · {progress.words}w
              </span>
            )}
            {ws.template_profile && (
              <span className="font-mono text-[11px] text-muted">
                {ws.template_profile.document_class}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleGenerateOutline}
              disabled={generatingOutline || templateMissing}
              className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-white px-3 py-1.5 text-xs font-medium text-ink hover:bg-rail disabled:opacity-50"
            >
              {generatingOutline ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5 text-accent" />
              )}
              {ws.outline ? "Regenerate" : "Outline"}
            </button>

            {ws.outline && (
              <>
                <button
                  type="button"
                  onClick={handleToggleApproveOutline}
                  className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                    ws.outline.approved
                      ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                      : "border-amber-200 bg-amber-50 text-amber-900 hover:bg-amber-100"
                  }`}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  {ws.outline.approved ? "Approved" : "Approve Outline"}
                </button>

                <button
                  type="button"
                  onClick={handleDraftNext}
                  disabled={
                    draftingNext || !ws.outline.approved || progress.drafted >= progress.total
                  }
                  className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
                >
                  {draftingNext ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <StepForward className="h-3.5 w-3.5" />
                  )}
                  Write Next
                </button>
              </>
            )}
          </div>
        </div>

        <FluidTabs
          layoutId="writing-main-tabs"
          value={tab}
          onChange={setTab}
          items={[
            { id: "paragraphs", label: "Paragraphs" },
            { id: "prompt_terms", label: "Prompt & Terms" },
            { id: "latex_preview", label: "LaTeX" },
          ]}
        />

        {(notice || error) && (
          <div className="space-y-1.5 pb-2.5">
            <FluidAlert tone="success" message={notice} />
            <FluidAlert tone="error" message={error} />
          </div>
        )}
      </div>

      {/* Template Gate */}
      {templateMissing && (
        <div className="m-6 flex flex-wrap items-center justify-between gap-4 rounded-xl border border-amber-200 bg-amber-50 px-5 py-4">
          <div className="text-xs text-amber-950">
            Select or upload a LaTeX template before generating the outline.
          </div>
          <button
            type="button"
            onClick={onOpenTemplateGate}
            className="rounded-lg bg-ink px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800"
          >
            Choose Template
          </button>
        </div>
      )}

      {/* TAB 1: Paragraphs */}
      {!templateMissing && tab === "paragraphs" && (
        <>
          {!ws.outline ? (
            <div className="m-6 rounded-xl border border-hairline bg-white py-14 text-center">
              <p className="text-sm font-medium text-ink">No outline</p>
              <button
                type="button"
                onClick={handleGenerateOutline}
                disabled={generatingOutline}
                className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-ink px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800"
              >
                <Sparkles className="h-3.5 w-3.5" />
                Generate Outline
              </button>
            </div>
          ) : (
            <div className="flex min-h-0 flex-1 overflow-hidden">
              <aside className="flex w-60 shrink-0 flex-col overflow-hidden border-r border-hairline bg-white">
                <div className="flex-1 overflow-y-auto">
                  <div className="divide-y divide-hairline">
                    {ws.outline.sections.map((sec) => {
                      const draftedCnt = sec.paragraphs.filter((p) => p.latex_text.trim()).length;
                      const active = sec.id === selectedSectionId;
                      return (
                        <button
                          key={sec.id}
                          type="button"
                          onClick={() => setSelectedSectionId(sec.id)}
                          className={`flex w-full items-center justify-between px-3.5 py-2.5 text-left text-xs transition ${
                            active
                              ? "bg-accent-soft font-medium text-accent-ink"
                              : "text-ink hover:bg-paper"
                          }`}
                        >
                          <span className="truncate">{sec.title}</span>
                          <span className="tabular font-mono text-[10px] text-subtle">
                            {draftedCnt}/{sec.paragraphs.length}
                          </span>
                        </button>
                      );
                    })}
                  </div>

                  {ws.available_cards.length > 0 && (
                    <div className="border-t border-hairline p-3">
                      <div className="mb-2 text-[11px] font-medium text-muted">Cards</div>
                      <div className="flex flex-wrap gap-1">
                        {ws.available_cards.map((c) => (
                          <button
                            key={c.citekey}
                            type="button"
                            onClick={() =>
                              setInspectCard((prev) =>
                                prev?.citekey === c.citekey ? null : c
                              )
                            }
                            className={`rounded px-1.5 py-0.5 font-mono text-[10px] transition ${
                              inspectCard?.citekey === c.citekey
                                ? "bg-accent-soft text-accent-ink"
                                : "bg-paper text-ink hover:bg-rail"
                            }`}
                          >
                            @{c.citekey}
                          </button>
                        ))}
                      </div>
                      {inspectCard && (
                        <div className="mt-2.5 rounded-lg border border-hairline bg-paper p-2.5 text-[11px]">
                          <div className="font-medium text-ink">{inspectCard.title}</div>
                          {inspectCard.core_innovations[0] && (
                            <p className="mt-1 text-muted">{inspectCard.core_innovations[0]}</p>
                          )}
                          {inspectCard.key_findings[0] && (
                            <p className="mt-1 text-muted">{inspectCard.key_findings[0]}</p>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </aside>

              {/* Paragraph Editor Stack */}
              <div className="flex-1 space-y-4 overflow-y-auto bg-paper p-6">
                {activeSection && (
                  <div className="mx-auto max-w-4xl space-y-4">
                    <div className="flex items-baseline justify-between gap-2">
                      <h2 className="font-serif text-lg font-semibold text-ink">
                        {activeSection.title}
                      </h2>
                      <span className="font-mono text-[11px] text-subtle">
                        {activeSection.id}.tex
                      </span>
                    </div>

                    {activeSection.paragraphs.map((p) => {
                      const isDrafting = draftingId === p.id;
                      const isSaving = savingParaId === p.id;
                      const statusDot =
                        p.status === "approved"
                          ? "bg-emerald-600"
                          : p.status === "drafted" || p.status === "edited"
                            ? "bg-accent"
                            : "bg-stone-300";

                      return (
                        <div
                          key={p.id}
                          className="surface-card space-y-3 rounded-xl p-4"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2 text-xs">
                              <span className={`h-2 w-2 rounded-full ${statusDot}`} />
                              <span className="font-mono font-semibold text-ink">
                                P{p.order}
                              </span>
                              <span className="tabular font-mono text-[11px] text-subtle">
                                {p.word_count}/{p.target_words}w
                              </span>
                              {p.figure_slot && (
                                <span className="rounded bg-rail px-1.5 py-0.5 font-mono text-[10px] text-muted">
                                  {p.figure_slot}
                                </span>
                              )}
                            </div>

                            <div className="flex items-center gap-1.5">
                              <button
                                type="button"
                                disabled={isDrafting || !ws.outline?.approved}
                                onClick={() => handleDraftOne(p)}
                                className="inline-flex items-center gap-1 rounded-md bg-ink px-2.5 py-1 text-[11px] font-medium text-white hover:bg-stone-800 disabled:opacity-50"
                              >
                                {isDrafting ? (
                                  <Loader2 className="h-3 w-3 animate-spin" />
                                ) : p.latex_text ? (
                                  <RefreshCw className="h-3 w-3" />
                                ) : (
                                  <Play className="h-3 w-3" />
                                )}
                                {p.latex_text ? "Rewrite" : "Write"}
                              </button>
                              <button
                                type="button"
                                disabled={isSaving}
                                onClick={() => handleSaveParagraph(p, false)}
                                className="inline-flex items-center gap-1 rounded-md border border-hairline bg-white px-2.5 py-1 text-[11px] font-medium text-ink hover:bg-rail"
                              >
                                <Save className="h-3 w-3" /> Save
                              </button>
                              {p.latex_text && p.status !== "approved" && (
                                <button
                                  type="button"
                                  disabled={isSaving}
                                  onClick={() => handleSaveParagraph(p, true)}
                                  className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-medium text-emerald-900 hover:bg-emerald-100"
                                >
                                  <Check className="h-3 w-3" /> Approve
                                </button>
                              )}
                            </div>
                          </div>

                          <div className="grid grid-cols-1 gap-2 lg:grid-cols-12">
                            <input
                              type="text"
                              aria-label="Paragraph goal"
                              value={paraGoals[p.id] ?? ""}
                              onChange={(e) =>
                                setParaGoals({ ...paraGoals, [p.id]: e.target.value })
                              }
                              placeholder="Goal"
                              className="rounded-md border border-hairline bg-paper px-2.5 py-1 text-xs text-ink lg:col-span-6"
                            />
                            <input
                              type="text"
                              aria-label="Citekeys"
                              value={paraCites[p.id] ?? ""}
                              onChange={(e) =>
                                setParaCites({ ...paraCites, [p.id]: e.target.value })
                              }
                              placeholder="Citekeys"
                              className="rounded-md border border-hairline bg-paper px-2.5 py-1 font-mono text-[11px] text-ink lg:col-span-3"
                            />
                            <input
                              type="text"
                              aria-label="Steering note"
                              value={paraNotes[p.id] ?? ""}
                              onChange={(e) =>
                                setParaNotes({ ...paraNotes, [p.id]: e.target.value })
                              }
                              placeholder="Note"
                              className="rounded-md border border-hairline bg-paper px-2.5 py-1 text-xs text-ink lg:col-span-3"
                            />
                          </div>

                          <textarea
                            rows={p.latex_text ? 6 : 3}
                            value={paraTexts[p.id] ?? ""}
                            onChange={(e) =>
                              setParaTexts({ ...paraTexts, [p.id]: e.target.value })
                            }
                            placeholder="Write or paste LaTeX..."
                            className="w-full rounded-lg border border-hairline bg-paper p-3 font-mono text-xs leading-relaxed text-ink outline-none focus:border-accent focus:bg-white"
                          />

                          {p.lint_warnings.length > 0 && (
                            <div className="space-y-1 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900">
                              {p.lint_warnings.map((w, idx) => (
                                <div key={idx} className="flex items-start gap-1.5">
                                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                                  <span>{w}</span>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      );
                    })}

                    <form
                      onSubmit={handleAddParagraph}
                      className="flex items-center gap-2 rounded-xl border border-dashed border-hairline bg-white p-3"
                    >
                      <input
                        type="text"
                        value={newParaGoal}
                        onChange={(e) => setNewParaGoal(e.target.value)}
                        placeholder="New paragraph goal..."
                        className="flex-1 rounded-lg border border-hairline bg-paper px-3 py-1.5 text-xs"
                      />
                      <button
                        type="submit"
                        disabled={!newParaGoal.trim()}
                        className="inline-flex items-center gap-1 rounded-lg border border-hairline bg-white px-3 py-1.5 text-xs font-medium text-ink hover:bg-rail disabled:opacity-50"
                      >
                        <Plus className="h-3.5 w-3.5" /> Add
                      </button>
                    </form>
                  </div>
                )}
              </div>
            </div>
          )}
        </>
      )}

      {/* TAB 2: Prompt & Terms */}
      {!templateMissing && tab === "prompt_terms" && (
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-5 overflow-y-auto bg-paper p-6 lg:grid-cols-2">
          <div className="space-y-4">
            <div className="rounded-xl border border-hairline bg-white p-4">
              <div className="mb-2 flex items-center justify-between gap-2">
                <span className="font-mono text-xs text-muted">writing_prompt.md</span>
                <div className="flex items-center gap-1.5">
                  <label className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-hairline bg-white px-2.5 py-1 text-[11px] font-medium text-ink hover:bg-rail">
                    <Upload className="h-3 w-3" /> Load .md
                    <input
                      type="file"
                      accept=".md,.txt"
                      className="hidden"
                      onChange={(e) => {
                        handlePromptFileUpload(e.target.files?.[0]);
                        e.target.value = "";
                      }}
                    />
                  </label>
                  <button
                    type="button"
                    onClick={handleSavePrompts}
                    disabled={savingPrompt}
                    className="inline-flex items-center gap-1 rounded-md bg-ink px-2.5 py-1 text-[11px] font-medium text-white hover:bg-stone-800"
                  >
                    <Save className="h-3 w-3" />
                    {savingPrompt ? "Saving..." : "Save"}
                  </button>
                </div>
              </div>
              <textarea
                rows={12}
                value={promptMd}
                onChange={(e) => setPromptMd(e.target.value)}
                className="w-full rounded-lg border border-hairline bg-paper p-3 font-mono text-xs leading-relaxed text-ink outline-none focus:border-accent focus:bg-white"
              />
            </div>

            <div className="rounded-xl border border-hairline bg-white p-4">
              <div className="mb-2 font-mono text-xs text-muted">experiment_notes.md</div>
              <textarea
                rows={8}
                value={expNotesMd}
                onChange={(e) => setExpNotesMd(e.target.value)}
                placeholder="Verified tables, ablations, metrics..."
                className="w-full rounded-lg border border-hairline bg-paper p-3 font-mono text-xs leading-relaxed text-ink outline-none focus:border-accent focus:bg-white"
              />
            </div>
          </div>

          <div className="rounded-xl border border-hairline bg-white p-4">
            <div className="mb-3 flex items-center justify-between border-b border-hairline pb-2.5">
              <span className="font-serif text-base font-semibold text-ink">
                Terminology lock
              </span>
              <button
                type="button"
                onClick={handleSaveTerms}
                disabled={savingTerms}
                className="inline-flex items-center gap-1 rounded-md bg-ink px-2.5 py-1 text-[11px] font-medium text-white hover:bg-stone-800"
              >
                <Save className="h-3 w-3" />
                {savingTerms ? "Saving..." : "Save"}
              </button>
            </div>

            {ws.glossary_candidates.length > 0 && (
              <div className="mb-3 flex flex-wrap gap-1.5">
                {ws.glossary_candidates.slice(0, 14).map((g) => (
                  <button
                    key={g.term}
                    type="button"
                    onClick={() => promoteGlossaryTerm(g.term)}
                    className="rounded-md bg-paper px-2 py-0.5 font-mono text-[10px] text-ink hover:bg-accent-soft hover:text-accent-ink"
                  >
                    + {g.term}
                  </button>
                ))}
              </div>
            )}

            <div className="divide-y divide-hairline">
              {termLock.canonical_terms.map((rule, idx) => (
                <div key={idx} className="space-y-1.5 py-2.5 text-xs">
                  <div className="flex items-center gap-2">
                    <input
                      type="text"
                      value={rule.preferred}
                      onChange={(e) => {
                        const next = [...termLock.canonical_terms];
                        next[idx] = { ...rule, preferred: e.target.value };
                        setTermLock({ ...termLock, canonical_terms: next });
                      }}
                      placeholder="Canonical term"
                      className="flex-1 rounded border border-hairline bg-paper px-2 py-1 font-mono text-xs font-medium"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        const next = termLock.canonical_terms.filter((_, i) => i !== idx);
                        setTermLock({ ...termLock, canonical_terms: next });
                      }}
                      aria-label="Remove term"
                      className="p-1 text-subtle hover:text-red-600"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                    <input
                      type="text"
                      value={rule.concept}
                      onChange={(e) => {
                        const next = [...termLock.canonical_terms];
                        next[idx] = { ...rule, concept: e.target.value };
                        setTermLock({ ...termLock, canonical_terms: next });
                      }}
                      placeholder="Concept"
                      className="rounded border border-hairline bg-paper px-2 py-1 text-[11px]"
                    />
                    <input
                      type="text"
                      value={rule.forbidden_variants.join(", ")}
                      onChange={(e) => {
                        const next = [...termLock.canonical_terms];
                        next[idx] = {
                          ...rule,
                          forbidden_variants: e.target.value
                            .split(",")
                            .map((s) => s.trim())
                            .filter(Boolean),
                        };
                        setTermLock({ ...termLock, canonical_terms: next });
                      }}
                      placeholder="Avoid (comma-separated)"
                      className="rounded border border-hairline bg-paper px-2 py-1 font-mono text-[11px]"
                    />
                  </div>
                </div>
              ))}
            </div>

            <button
              type="button"
              onClick={() =>
                setTermLock({
                  ...termLock,
                  canonical_terms: [
                    ...termLock.canonical_terms,
                    {
                      concept: "",
                      preferred: "",
                      first_use_expand: false,
                      forbidden_variants: [],
                    },
                  ],
                })
              }
              className="mt-3 inline-flex items-center gap-1 rounded-lg border border-dashed border-hairline px-3 py-1.5 text-xs text-muted hover:border-stone-400 hover:text-ink"
            >
              <Plus className="h-3.5 w-3.5" /> Add term
            </button>
          </div>
        </div>
      )}

      {/* TAB 3: Assembled LaTeX */}
      {!templateMissing && tab === "latex_preview" && (
        <div className="flex-1 overflow-y-auto bg-paper p-6">
          <div className="mx-auto max-w-4xl rounded-xl border border-hairline bg-white p-5">
            <div className="mb-3 flex items-center justify-between border-b border-hairline pb-2.5 font-mono text-xs">
              <span className="text-ink">manuscript_v1.tex</span>
              <span className="tabular text-subtle">
                {progress.drafted}/{progress.total} · {progress.words}w
              </span>
            </div>
            <pre className="max-h-[68vh] overflow-auto rounded-lg bg-paper p-4 font-mono text-xs leading-relaxed text-ink">
              {ws.manuscript_tex || "% No drafted paragraphs yet."}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}
