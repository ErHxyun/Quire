"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import {
  CheckCircle2,
  Loader2,
  Play,
  Quote,
  RefreshCw,
  Save,
  Send,
  Sparkles,
} from "lucide-react";
import {
  extractKnowledgeCards,
  getKnowledgeWorkspace,
  queryKnowledgeBase,
  saveCardMarkdown,
  saveResearchWiki,
  synthesizeKnowledgeBase,
} from "@/lib/api";
import type {
  KnowledgeWorkspaceResponse,
  ProjectMeta,
  QueryKbResponse,
  ReaderEngine,
} from "@/lib/types";
import { FluidAlert, FluidSegmented, FluidTabs } from "./FluidPrimitives";

const READER_OPTIONS: { value: ReaderEngine; label: string }[] = [
  { value: "notebooklm_bridge", label: "NotebookLM" },
  { value: "cloud_rag", label: "Cloud RAG" },
  { value: "local_extractive", label: "Local Extractive" },
];

type SubTab = "cards" | "matrix" | "evidence" | "wiki";

interface KnowledgeWorkbenchProps {
  project: ProjectMeta;
  onDataChanged: () => void;
}

export function KnowledgeWorkbench({
  project,
  onDataChanged,
}: KnowledgeWorkbenchProps) {
  const [data, setData] = useState<KnowledgeWorkspaceResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [subTab, setSubTab] = useState<SubTab>("cards");
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [cardMode, setCardMode] = useState<"structured" | "raw">("structured");

  const [engine, setEngine] = useState<ReaderEngine>("notebooklm_bridge");
  const [allowFallback, setAllowFallback] = useState(true);
  const [extracting, setExtracting] = useState(false);
  const [synthesizing, setSynthesizing] = useState(false);

  const [cardDraft, setCardDraft] = useState("");
  const [wikiDraft, setWikiDraft] = useState("");
  const [savingCard, setSavingCard] = useState(false);
  const [savingWiki, setSavingWiki] = useState(false);

  const [evidenceFilter, setEvidenceFilter] = useState("");
  const [qaQuestion, setQaQuestion] = useState("");
  const [qaUseNlm, setQaUseNlm] = useState(false);
  const [qaLoading, setQaLoading] = useState(false);
  const [qaResult, setQaResult] = useState<QueryKbResponse | null>(null);

  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const ws = await getKnowledgeWorkspace(project.id);
      setData(ws);
      setWikiDraft(ws.synthesis.research_wiki_md);
      setSelectedKey((prev) => {
        if (prev && ws.papers.some((p) => p.citekey === prev)) return prev;
        return ws.papers[0]?.citekey ?? null;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load knowledge base.");
    } finally {
      setLoading(false);
    }
  }, [project.id]);

  useEffect(() => {
    setNotice(null);
    setQaResult(null);
    loadWorkspace();
  }, [project.id, loadWorkspace]);

  const selectedCard = useMemo(
    () => data?.cards.find((c) => c.citekey === selectedKey) ?? null,
    [data, selectedKey]
  );

  useEffect(() => {
    setCardDraft(selectedCard?.markdown ?? "");
  }, [selectedCard?.citekey, selectedCard?.markdown]);

  const stats = useMemo(() => {
    const papers = data?.papers ?? [];
    const total = papers.length;
    const extracted = papers.filter((p) => p.has_card).length;
    const pending = papers.filter((p) => p.has_parsed_md && !p.has_card).length;
    return { total, extracted, pending };
  }, [data]);

  const filteredEvidence = useMemo(() => {
    const items = data?.synthesis.claim_evidence_map ?? [];
    const q = evidenceFilter.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (ev) =>
        ev.citekey.toLowerCase().includes(q) ||
        ev.claim.toLowerCase().includes(q) ||
        ev.verbatim_quote.toLowerCase().includes(q)
    );
  }, [data, evidenceFilter]);

  async function handleExtract(opts: { citekeys?: string[]; force?: boolean }) {
    setExtracting(true);
    setError(null);
    setNotice(null);
    try {
      const res = await extractKnowledgeCards(project.id, {
        citekeys: opts.citekeys,
        engine,
        force: opts.force ?? false,
        allow_fallback: allowFallback,
      });
      await loadWorkspace();
      setNotice(`Extracted ${res.succeeded_count}/${res.processed_count} cards.`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Extraction failed.");
    } finally {
      setExtracting(false);
    }
  }

  async function handleSynthesize() {
    setSynthesizing(true);
    setError(null);
    setNotice(null);
    try {
      await synthesizeKnowledgeBase(project.id, true);
      await loadWorkspace();
      setSubTab("matrix");
      setNotice("Knowledge base synthesized.");
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Synthesis failed.");
    } finally {
      setSynthesizing(false);
    }
  }

  async function handleSaveCard() {
    if (!selectedKey || !cardDraft.trim()) return;
    setSavingCard(true);
    setError(null);
    try {
      await saveCardMarkdown(project.id, selectedKey, cardDraft);
      await loadWorkspace();
      setNotice(`Saved @${selectedKey}.`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save card.");
    } finally {
      setSavingCard(false);
    }
  }

  async function handleSaveWiki() {
    if (!wikiDraft.trim()) return;
    setSavingWiki(true);
    setError(null);
    try {
      await saveResearchWiki(project.id, wikiDraft);
      await loadWorkspace();
      setNotice("Saved wiki.");
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save wiki.");
    } finally {
      setSavingWiki(false);
    }
  }

  async function handleQuery(e: React.FormEvent) {
    e.preventDefault();
    if (!qaQuestion.trim()) return;
    setQaLoading(true);
    setError(null);
    try {
      const res = await queryKnowledgeBase(project.id, {
        question: qaQuestion.trim(),
        use_notebooklm: qaUseNlm,
      });
      setQaResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Query failed.");
    } finally {
      setQaLoading(false);
    }
  }

  const nlm = data?.notebooklm_status;

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Header */}
      <div className="shrink-0 border-b border-hairline bg-white px-6 pt-3.5">
        <div className="flex flex-wrap items-center justify-between gap-3 pb-3">
          <div className="flex flex-wrap items-baseline gap-3">
            <h1 className="font-serif text-xl font-semibold text-ink">Knowledge</h1>
            <span className="tabular font-mono text-xs text-subtle">
              {stats.extracted}/{stats.total} cards
            </span>
            {nlm && (
              <span
                title={nlm.note}
                className="inline-flex items-center gap-1.5 text-[11px] text-muted"
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    nlm.cli_installed && nlm.authenticated
                      ? "bg-emerald-600"
                      : "bg-amber-500"
                  }`}
                />
                {nlm.cli_installed && nlm.authenticated
                  ? `NLM synced (${nlm.synced_source_count})`
                  : "NLM fallback"}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Reader engine"
              value={engine}
              onChange={(e) => setEngine(e.target.value as ReaderEngine)}
              className="rounded-lg border border-hairline bg-paper px-2.5 py-1.5 text-xs text-ink"
            >
              {READER_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>

            <label
              className="flex items-center gap-1.5 text-xs text-muted"
              title="Fall back to Cloud RAG or local extraction if unavailable"
            >
              <input
                type="checkbox"
                checked={allowFallback}
                onChange={(e) => setAllowFallback(e.target.checked)}
              />
              Fallback
            </label>

            <button
              type="button"
              onClick={() => handleExtract({ force: false })}
              disabled={extracting || stats.pending === 0}
              className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-white px-3 py-1.5 text-xs font-medium text-ink hover:bg-rail disabled:opacity-50"
            >
              {extracting ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Play className="h-3.5 w-3.5" />
              )}
              Extract ({stats.pending})
            </button>

            <button
              type="button"
              onClick={handleSynthesize}
              disabled={synthesizing || stats.extracted === 0}
              className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
            >
              {synthesizing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5" />
              )}
              Synthesize
            </button>
          </div>
        </div>

        {/* Underlined Tabs */}
        <FluidTabs
          layoutId="kb-main-tabs"
          value={subTab}
          onChange={setSubTab}
          items={[
            { id: "cards", label: "Cards" },
            { id: "matrix", label: "Matrix & Gaps" },
            { id: "evidence", label: "Evidence & Terms" },
            { id: "wiki", label: "Wiki & Q&A" },
          ]}
        />

        {(notice || error) && (
          <div className="space-y-1.5 pb-2.5">
            <FluidAlert tone="success" message={notice} />
            <FluidAlert tone="error" message={error} />
          </div>
        )}
      </div>

      {/* Main Content */}
      {loading || !data ? (
        <div className="p-10 text-center text-xs text-muted">Loading...</div>
      ) : data.papers.length === 0 ? (
        <div className="m-6 rounded-xl border border-hairline bg-white py-14 text-center">
          <p className="text-sm font-medium text-ink">No parsed papers</p>
          <p className="mt-1 text-xs text-muted">Run OCR on downloaded PDFs first.</p>
        </div>
      ) : subTab === "cards" ? (
        <div className="flex min-h-0 flex-1 overflow-hidden">
          <aside className="w-64 shrink-0 overflow-y-auto border-r border-hairline bg-white">
            <div className="divide-y divide-hairline">
              {data.papers.map((p) => {
                const active = p.citekey === selectedKey;
                return (
                  <button
                    key={p.citekey}
                    type="button"
                    onClick={() => setSelectedKey(p.citekey)}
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
                        @{p.citekey}
                      </span>
                      <span
                        className={`h-1.5 w-1.5 rounded-full ${
                          p.has_card ? "bg-emerald-600" : "bg-stone-300"
                        }`}
                      />
                    </div>
                    <div className="mt-0.5 line-clamp-2 text-xs text-ink">{p.title}</div>
                    <div className="tabular mt-1 font-mono text-[10px] text-subtle">
                      {p.year || "n.d."}
                      {p.has_card && ` · ${p.innovation_count} innov · ${p.evidence_count} quotes`}
                    </div>
                  </button>
                );
              })}
            </div>
          </aside>

          <div className="flex min-w-0 flex-1 flex-col overflow-hidden bg-paper">
            {!selectedCard ? (
              <div className="flex flex-1 flex-col items-center justify-center p-10 text-center">
                <p className="text-sm font-medium text-ink">No card for @{selectedKey}</p>
                {selectedKey && (
                  <button
                    type="button"
                    disabled={extracting}
                    onClick={() => handleExtract({ citekeys: [selectedKey], force: true })}
                    className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-ink px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
                  >
                    {extracting ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Play className="h-3.5 w-3.5" />
                    )}
                    Extract Card
                  </button>
                )}
              </div>
            ) : (
              <>
                <div className="flex items-center justify-between border-b border-black/[0.06] bg-white px-5 py-1.5">
                  <div className="flex items-center gap-3">
                    <FluidSegmented
                      layoutId="kb-card-seg"
                      value={cardMode}
                      onChange={setCardMode}
                      items={[
                        { id: "structured", label: "Card" },
                        { id: "raw", label: "Markdown" },
                      ]}
                    />
                    <span className="font-mono text-[11px] text-subtle">
                      {selectedCard.reader_engine_used}
                    </span>
                  </div>

                  <div className="flex items-center gap-2 py-1.5">
                    {cardMode === "raw" && (
                      <button
                        type="button"
                        onClick={handleSaveCard}
                        disabled={savingCard}
                        className="inline-flex items-center gap-1 rounded-md bg-ink px-2.5 py-1 text-[11px] font-medium text-white hover:bg-stone-800 disabled:opacity-50"
                      >
                        <Save className="h-3 w-3" />
                        {savingCard ? "Saving..." : "Save"}
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={extracting}
                      onClick={() =>
                        handleExtract({ citekeys: [selectedCard.citekey], force: true })
                      }
                      className="inline-flex items-center gap-1 rounded-md border border-hairline bg-white px-2.5 py-1 text-[11px] font-medium text-ink hover:bg-rail"
                    >
                      <RefreshCw className={`h-3 w-3 ${extracting ? "animate-spin" : ""}`} />
                      Re-extract
                    </button>
                  </div>
                </div>

                {cardMode === "raw" ? (
                  <textarea
                    value={cardDraft}
                    onChange={(e) => setCardDraft(e.target.value)}
                    className="h-full w-full flex-1 resize-none bg-paper p-5 font-mono text-xs leading-relaxed text-ink outline-none"
                  />
                ) : (
                  <div className="flex-1 overflow-y-auto p-6">
                    {/* Single flat editorial sheet — no nested cards */}
                    <article className="surface-card mx-auto max-w-3xl divide-y divide-black/[0.06] rounded-xl">
                      <header className="p-5">
                        <h2 className="font-serif text-lg font-semibold text-ink">
                          {selectedCard.title}
                        </h2>
                        <p className="mt-1 text-xs text-muted">
                          {selectedCard.authors.slice(0, 6).join(", ")} ·{" "}
                          {selectedCard.venue || "Venue"} ({selectedCard.year || "n.d."})
                        </p>
                        {selectedCard.fallback_note && (
                          <p className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1 text-[11px] text-amber-900">
                            {selectedCard.fallback_note}
                          </p>
                        )}
                        {selectedCard.relevance_sections.length > 0 && (
                          <div className="mt-2.5 flex flex-wrap gap-1.5">
                            {selectedCard.relevance_sections.map((sec) => (
                              <span
                                key={sec}
                                className="rounded-md bg-accent-soft px-2 py-0.5 text-[11px] font-medium text-accent-ink"
                              >
                                {sec}
                              </span>
                            ))}
                          </div>
                        )}
                      </header>

                      <section className="space-y-1.5 p-5">
                        <h3 className="text-xs font-semibold text-muted">Research gap</h3>
                        <p className="max-w-[70ch] text-xs leading-relaxed text-ink">
                          {selectedCard.research_gap}
                        </p>
                      </section>

                      <section className="space-y-1.5 p-5">
                        <h3 className="text-xs font-semibold text-muted">Innovations</h3>
                        <ul className="list-disc space-y-1 pl-4 text-xs leading-relaxed text-ink">
                          {selectedCard.core_innovations.map((item, i) => (
                            <li key={i}>{item}</li>
                          ))}
                        </ul>
                      </section>

                      <section className="space-y-1.5 p-5">
                        <h3 className="text-xs font-semibold text-muted">Methodology</h3>
                        <p className="max-w-[70ch] text-xs leading-relaxed text-ink">
                          {selectedCard.methodology}
                        </p>
                        {selectedCard.experimental_setup && (
                          <p className="pt-1 text-xs text-muted">
                            Setup: {selectedCard.experimental_setup}
                          </p>
                        )}
                      </section>

                      <section className="space-y-2 p-5">
                        <h3 className="text-xs font-semibold text-muted">Findings</h3>
                        <ul className="list-disc space-y-1 pl-4 text-xs leading-relaxed text-ink">
                          {selectedCard.key_findings.map((f, i) => (
                            <li key={i}>{f}</li>
                          ))}
                        </ul>
                        {selectedCard.limitations.length > 0 && (
                          <div className="pt-2">
                            <h4 className="text-xs font-semibold text-muted">Limitations</h4>
                            <ul className="mt-1 list-disc space-y-1 pl-4 text-xs text-muted">
                              {selectedCard.limitations.map((l, i) => (
                                <li key={i}>{l}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </section>

                      <section className="space-y-2 p-5">
                        <h3 className="text-xs font-semibold text-muted">Takeaways</h3>
                        <p className="max-w-[70ch] text-xs leading-relaxed text-ink">
                          {selectedCard.takeaways_for_our_paper}
                        </p>
                        {selectedCard.candidate_terms.length > 0 && (
                          <div className="flex flex-wrap gap-1.5 pt-1">
                            {selectedCard.candidate_terms.map((t) => (
                              <span
                                key={t}
                                className="rounded-md bg-rail px-2 py-0.5 font-mono text-[11px] text-ink"
                              >
                                {t}
                              </span>
                            ))}
                          </div>
                        )}
                      </section>

                      <section className="space-y-3 p-5">
                        <h3 className="text-xs font-semibold text-muted">Evidence</h3>
                        <div className="space-y-3">
                          {selectedCard.evidence.map((ev, idx) => (
                            <div key={idx} className="space-y-1.5 text-xs">
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-medium text-ink">{ev.claim}</span>
                                <span
                                  className={`shrink-0 text-[11px] font-medium ${
                                    ev.quote_verified_in_source
                                      ? "text-emerald-800"
                                      : "text-amber-800"
                                  }`}
                                >
                                  {ev.quote_verified_in_source ? "Verified" : "Paraphrased"}
                                </span>
                              </div>
                              <blockquote className="flex gap-2 rounded-lg bg-paper px-3 py-2 text-muted">
                                <Quote className="mt-0.5 h-3.5 w-3.5 shrink-0 text-subtle" />
                                <span className="italic">{ev.verbatim_quote}</span>
                              </blockquote>
                            </div>
                          ))}
                        </div>
                      </section>
                    </article>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      ) : subTab === "matrix" ? (
        <div className="flex-1 space-y-5 overflow-y-auto p-6">
          {!data.synthesis.comparison_matrix_md ? (
            <div className="rounded-xl border border-hairline bg-white py-14 text-center">
              <p className="text-sm font-medium text-ink">Not synthesized</p>
              <p className="mt-1 text-xs text-muted">Click Synthesize above.</p>
            </div>
          ) : (
            <div className="mx-auto max-w-5xl divide-y divide-hairline rounded-xl border border-hairline bg-white">
              <div className="academic-md max-w-none overflow-x-auto p-6">
                <ReactMarkdown
                  remarkPlugins={[remarkGfm, remarkMath]}
                  rehypePlugins={[rehypeKatex]}
                >
                  {data.synthesis.comparison_matrix_md}
                </ReactMarkdown>
              </div>
              <div className="academic-md max-w-none p-6">
                <ReactMarkdown
                  remarkPlugins={[remarkGfm, remarkMath]}
                  rehypePlugins={[rehypeKatex]}
                >
                  {data.synthesis.research_gaps_md}
                </ReactMarkdown>
              </div>
            </div>
          )}
        </div>
      ) : subTab === "evidence" ? (
        <div className="flex-1 space-y-6 overflow-y-auto p-6">
          <div className="mx-auto max-w-5xl space-y-6">
            <section className="rounded-xl border border-hairline bg-white p-5">
              <div className="flex items-center justify-between">
                <h2 className="font-serif text-base font-semibold text-ink">
                  Glossary candidates
                </h2>
                <span className="tabular font-mono text-xs text-subtle">
                  {data.synthesis.glossary_candidates.length}
                </span>
              </div>
              <div className="mt-3 flex flex-wrap gap-1.5">
                {data.synthesis.glossary_candidates.length === 0 ? (
                  <p className="text-xs text-muted">Run Synthesize first.</p>
                ) : (
                  data.synthesis.glossary_candidates.map((g) => (
                    <span
                      key={g.term}
                      title={g.citekeys.join(", ")}
                      className="tabular inline-flex items-center gap-1.5 rounded-md bg-paper px-2.5 py-1 font-mono text-[11px] text-ink"
                    >
                      {g.term}
                      <span className="text-subtle">×{g.frequency}</span>
                    </span>
                  ))
                )}
              </div>
            </section>

            <section className="rounded-xl border border-hairline bg-white">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline px-5 py-3.5">
                <h2 className="font-serif text-base font-semibold text-ink">
                  Evidence ({filteredEvidence.length})
                </h2>
                <input
                  type="text"
                  value={evidenceFilter}
                  onChange={(e) => setEvidenceFilter(e.target.value)}
                  placeholder="Filter..."
                  className="w-52 rounded-lg border border-hairline bg-paper px-2.5 py-1 text-xs outline-none focus:border-accent focus:bg-white"
                />
              </div>

              <div className="divide-y divide-hairline">
                {filteredEvidence.map((ev, idx) => (
                  <div key={`${ev.citekey}-${idx}`} className="space-y-1.5 px-5 py-3.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-semibold text-accent-ink">
                          @{ev.citekey}
                        </span>
                        <span className="font-medium text-ink">{ev.claim}</span>
                      </div>
                      {ev.quote_verified_in_source && (
                        <span className="inline-flex items-center gap-1 text-[11px] text-emerald-800">
                          <CheckCircle2 className="h-3 w-3" /> Verified
                        </span>
                      )}
                    </div>
                    <blockquote className="flex gap-2 rounded-lg bg-paper px-3 py-2 text-muted">
                      <Quote className="mt-0.5 h-3.5 w-3.5 shrink-0 text-subtle" />
                      <span className="italic">{ev.verbatim_quote}</span>
                    </blockquote>
                  </div>
                ))}
              </div>
            </section>
          </div>
        </div>
      ) : (
        <div className="grid min-h-0 flex-1 grid-cols-1 divide-y divide-hairline lg:grid-cols-2 lg:divide-x lg:divide-y-0">
          <div className="flex min-h-[340px] flex-col bg-white">
            <div className="flex items-center justify-between border-b border-hairline px-4 py-2">
              <span className="font-mono text-xs text-muted">research_wiki.md</span>
              <button
                type="button"
                onClick={handleSaveWiki}
                disabled={savingWiki}
                className="inline-flex items-center gap-1 rounded-md bg-ink px-2.5 py-1 text-[11px] font-medium text-white hover:bg-stone-800 disabled:opacity-50"
              >
                <Save className="h-3 w-3" />
                {savingWiki ? "Saving..." : "Save"}
              </button>
            </div>
            <textarea
              value={wikiDraft}
              onChange={(e) => setWikiDraft(e.target.value)}
              className="h-full w-full flex-1 resize-none bg-paper p-4 font-mono text-xs leading-relaxed text-ink outline-none"
            />
          </div>

          <div className="flex min-h-[340px] flex-col bg-white">
            <div className="border-b border-hairline px-4 py-2 text-xs font-medium text-ink">
              Grounded Q&amp;A
            </div>

            <div className="flex-1 overflow-y-auto p-4">
              {!qaResult ? (
                <div className="py-10 text-center text-xs text-subtle">
                  Ask across extracted cards.
                </div>
              ) : (
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center gap-1.5 font-mono text-[11px]">
                    <span className="text-subtle">{qaResult.engine_used}</span>
                    {qaResult.cited_citekeys.map((ck) => (
                      <span
                        key={ck}
                        className="rounded bg-accent-soft px-1.5 py-0.5 text-accent-ink"
                      >
                        @{ck}
                      </span>
                    ))}
                  </div>
                  <div className="academic-md">
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>
                      {qaResult.answer}
                    </ReactMarkdown>
                  </div>
                </div>
              )}
            </div>

            <form
              onSubmit={handleQuery}
              className="space-y-2 border-t border-hairline bg-paper p-3"
            >
              <div className="flex gap-2">
                <input
                  type="text"
                  value={qaQuestion}
                  onChange={(e) => setQaQuestion(e.target.value)}
                  placeholder="Ask a question..."
                  className="flex-1 rounded-lg border border-hairline bg-white px-3 py-1.5 text-xs outline-none focus:border-accent"
                />
                <button
                  type="submit"
                  disabled={qaLoading || !qaQuestion.trim()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
                >
                  {qaLoading ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Send className="h-3.5 w-3.5" />
                  )}
                  Ask
                </button>
              </div>
              <label className="flex items-center gap-1.5 text-[11px] text-muted">
                <input
                  type="checkbox"
                  checked={qaUseNlm}
                  onChange={(e) => setQaUseNlm(e.target.checked)}
                />
                Use NotebookLM when synced
              </label>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
