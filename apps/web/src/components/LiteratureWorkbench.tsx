"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import {
  Check,
  CheckCheck,
  ChevronDown,
  ChevronUp,
  Download,
  ExternalLink,
  FileDown,
  FileUp,
  Loader2,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import {
  applyPaperDecisions,
  deletePaper,
  downloadLiteraturePdfs,
  getBibtexExportUrl,
  getLiterature,
  importBibtex,
  searchLiterature,
  triageLiterature,
  uploadPaperPdf,
} from "@/lib/api";
import type {
  LiteratureSource,
  PaperRecord,
  PaperStatus,
  ProjectMeta,
  SourceSearchReport,
} from "@/lib/types";
import { FluidAlert, FluidTabs, SPRING } from "./FluidPrimitives";

const SOURCE_OPTIONS: { id: LiteratureSource; label: string }[] = [
  { id: "arxiv", label: "arXiv" },
  { id: "openalex", label: "OpenAlex" },
  { id: "semantic_scholar", label: "Semantic Scholar" },
  { id: "pubmed", label: "PubMed" },
  { id: "acm_dl", label: "ACM DL" },
  { id: "ieee", label: "IEEE" },
  { id: "dblp", label: "DBLP" },
  { id: "google_scholar", label: "Scholar" },
];

const DEFAULT_SOURCES: LiteratureSource[] = [
  "arxiv",
  "openalex",
  "semantic_scholar",
  "pubmed",
  "acm_dl",
  "ieee",
  "dblp",
];

const STATUS_META: Record<PaperStatus, { label: string; dot: string; text: string }> = {
  candidate: { label: "Candidate", dot: "bg-stone-400", text: "text-muted" },
  approved: { label: "Approved", dot: "bg-accent", text: "text-accent-ink" },
  downloaded: { label: "PDF ready", dot: "bg-emerald-600", text: "text-emerald-800" },
  manual_pdf_needed: { label: "Needs PDF", dot: "bg-amber-500", text: "text-amber-900" },
  rejected: { label: "Rejected", dot: "bg-red-500", text: "text-red-700" },
};

const PRIORITY_STYLE: Record<string, string> = {
  P0: "bg-emerald-50 text-emerald-900 border-emerald-200",
  P1: "bg-accent-soft text-accent-ink border-accent-border",
  P2: "bg-rail text-muted border-hairline",
};

interface LiteratureWorkbenchProps {
  project: ProjectMeta;
  onDataChanged: () => void;
}

export function LiteratureWorkbench({
  project,
  onDataChanged,
}: LiteratureWorkbenchProps) {
  const reduced = useReducedMotion();
  const [papers, setPapers] = useState<PaperRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [query, setQuery] = useState(project.topic);
  const [sources, setSources] = useState<LiteratureSource[]>(DEFAULT_SOURCES);
  const [maxPerSource, setMaxPerSource] = useState(5);
  const [yearFrom, setYearFrom] = useState("2020");
  const [yearTo, setYearTo] = useState("");
  const [verifyCitations, setVerifyCitations] = useState(true);
  const [showFilters, setShowFilters] = useState(false);
  const [sourceReports, setSourceReports] = useState<SourceSearchReport[]>([]);

  const [searching, setSearching] = useState(false);
  const [triaging, setTriaging] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [uploadingKey, setUploadingKey] = useState<string | null>(null);

  const [statusFilter, setStatusFilter] = useState<"all" | PaperStatus>("all");
  const [localFilter, setLocalFilter] = useState("");
  const [expandedKeys, setExpandedKeys] = useState<Record<string, boolean>>({});
  const [showBibImport, setShowBibImport] = useState(false);
  const [bibtexDraft, setBibtexDraft] = useState("");
  const [importingBib, setImportingBib] = useState(false);

  const loadManifest = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getLiterature(project.id);
      setPapers(data.papers);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load papers.");
    } finally {
      setLoading(false);
    }
  }, [project.id]);

  useEffect(() => {
    setQuery(project.topic);
    setSourceReports([]);
    setNotice(null);
    loadManifest();
  }, [project.id, project.topic, loadManifest]);

  function toggleSource(id: LiteratureSource) {
    setSources((prev) =>
      prev.includes(id) ? prev.filter((s) => s !== id) : [...prev, id]
    );
  }

  async function handleSearch(e: React.FormEvent) {
    e.preventDefault();
    if (!query.trim() || sources.length === 0) return;
    setSearching(true);
    setError(null);
    setNotice(null);
    try {
      const res = await searchLiterature(project.id, {
        query: query.trim(),
        sources,
        max_per_source: maxPerSource,
        year_from: yearFrom ? Number(yearFrom) : null,
        year_to: yearTo ? Number(yearTo) : null,
        verify_citations: verifyCitations,
        min_title_similarity: 0.7,
      });
      setPapers(res.papers);
      setSourceReports(res.source_reports);
      setNotice(`Added ${res.added_count} papers (${res.merged_count} merged).`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search failed.");
    } finally {
      setSearching(false);
    }
  }

  async function handleTriage() {
    setTriaging(true);
    setError(null);
    try {
      const res = await triageLiterature(project.id, {
        research_topic: project.topic,
        use_llm: true,
      });
      setPapers(res.papers);
      setNotice(`Scored ${res.scored_count} papers.`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Triage failed.");
    } finally {
      setTriaging(false);
    }
  }

  async function handleDecision(
    decisions: Record<string, "approved" | "rejected" | "candidate">
  ) {
    setError(null);
    try {
      const res = await applyPaperDecisions(project.id, decisions);
      setPapers(res.papers);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed.");
    }
  }

  async function handleApproveCore() {
    const map: Record<string, "approved"> = {};
    for (const p of papers) {
      if ((p.priority === "P0" || p.priority === "P1") && p.status === "candidate") {
        map[p.citekey] = "approved";
      }
    }
    if (Object.keys(map).length === 0) {
      setNotice("No P0/P1 candidates. Run Triage first.");
      return;
    }
    await handleDecision(map);
    setNotice(`Approved ${Object.keys(map).length} papers.`);
  }

  async function handleDownload(citekeys?: string[]) {
    setDownloading(true);
    setError(null);
    try {
      const res = await downloadLiteraturePdfs(project.id, citekeys);
      setPapers(res.papers);
      setNotice(
        `Saved ${res.downloaded_count} PDFs${
          res.manual_needed_count > 0 ? ` (${res.manual_needed_count} need upload)` : ""
        }.`
      );
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Download failed.");
    } finally {
      setDownloading(false);
    }
  }

  async function handleUploadPdf(citekey: string, file: File | undefined) {
    if (!file) return;
    setUploadingKey(citekey);
    setError(null);
    try {
      const updated = await uploadPaperPdf(project.id, citekey, file);
      setPapers((prev) => prev.map((p) => (p.citekey === citekey ? updated : p)));
      setNotice(`Saved PDF for @${citekey}.`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setUploadingKey(null);
    }
  }

  async function handleImportBibtex(e: React.FormEvent) {
    e.preventDefault();
    if (!bibtexDraft.trim()) return;
    setImportingBib(true);
    setError(null);
    try {
      const res = await importBibtex(project.id, bibtexDraft, verifyCitations);
      setPapers(res.papers);
      setBibtexDraft("");
      setShowBibImport(false);
      setNotice(`Imported ${res.added_count} entries (${res.merged_count} merged).`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "BibTeX import failed.");
    } finally {
      setImportingBib(false);
    }
  }

  async function handleDelete(citekey: string) {
    setError(null);
    try {
      const res = await deletePaper(project.id, citekey);
      setPapers(res.papers);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed.");
    }
  }

  const counts = useMemo(() => {
    const c: Record<string, number> = {
      all: papers.length,
      candidate: 0,
      approved: 0,
      downloaded: 0,
      manual_pdf_needed: 0,
      rejected: 0,
    };
    for (const p of papers) c[p.status] = (c[p.status] || 0) + 1;
    return c;
  }, [papers]);

  const filteredPapers = useMemo(() => {
    const q = localFilter.trim().toLowerCase();
    return papers.filter((p) => {
      if (statusFilter !== "all" && p.status !== statusFilter) return false;
      if (!q) return true;
      return (
        p.title.toLowerCase().includes(q) ||
        p.citekey.toLowerCase().includes(q) ||
        p.venue.toLowerCase().includes(q) ||
        p.authors.some((a) => a.toLowerCase().includes(q))
      );
    });
  }, [papers, statusFilter, localFilter]);

  const downloadableCount = counts.approved + counts.manual_pdf_needed;

  return (
    <div className="mx-auto max-w-6xl space-y-5 p-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-baseline gap-3">
          <h1 className="font-serif text-2xl font-semibold text-ink">Literature</h1>
          <span className="tabular font-mono text-xs text-subtle">
            {counts.downloaded}/{counts.all} PDFs
          </span>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setShowBibImport((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-white px-3 py-1.5 text-xs font-medium text-ink transition hover:bg-rail"
          >
            <FileUp className="h-3.5 w-3.5 text-muted" />
            Import .bib
          </button>
          <a
            href={getBibtexExportUrl(project.id)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-white px-3 py-1.5 text-xs font-medium text-ink transition hover:bg-rail"
          >
            <FileDown className="h-3.5 w-3.5 text-muted" />
            Export .bib
          </a>
        </div>
      </div>

      {/* Search Bar */}
      <form
        onSubmit={handleSearch}
        className="surface-card space-y-3 rounded-xl p-4"
      >
        <div className="flex flex-col gap-2 sm:flex-row">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-subtle" />
            <input
              type="text"
              required
              minLength={2}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search papers..."
              className="w-full rounded-lg border border-hairline bg-paper py-2 pl-9 pr-3 text-sm text-ink outline-none focus:border-accent focus:bg-white"
            />
          </div>
          <button
            type="button"
            onClick={() => setShowFilters((v) => !v)}
            aria-expanded={showFilters}
            className={`inline-flex shrink-0 items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium transition ${
              showFilters
                ? "border-accent-border bg-accent-soft text-accent-ink"
                : "border-hairline bg-white text-muted hover:bg-rail hover:text-ink"
            }`}
          >
            <SlidersHorizontal className="h-3.5 w-3.5" />
            Filters
          </button>
          <button
            type="submit"
            disabled={searching || sources.length === 0}
            className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg bg-ink px-4 py-2 text-xs font-medium text-white transition hover:bg-stone-800 disabled:opacity-50"
          >
            {searching ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Search className="h-3.5 w-3.5" />
            )}
            {searching ? "Searching..." : "Search"}
          </button>
        </div>

        {/* Source toggles */}
        <div className="flex flex-wrap items-center gap-1.5">
          {SOURCE_OPTIONS.map((src) => {
            const active = sources.includes(src.id);
            return (
              <button
                key={src.id}
                type="button"
                onClick={() => toggleSource(src.id)}
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition ${
                  active
                    ? "border-accent-border bg-accent-soft text-accent-ink"
                    : "border-hairline bg-paper text-muted hover:bg-rail"
                }`}
              >
                {active && <Check className="h-3 w-3" />}
                {src.label}
              </button>
            );
          })}
        </div>

        {/* Collapsible Filters */}
        <AnimatePresence initial={false}>
          {showFilters && (
            <motion.div
              key="lit-filters"
              initial={reduced ? { opacity: 0 } : { opacity: 0, y: -4, filter: "blur(4px)" }}
              animate={reduced ? { opacity: 1 } : { opacity: 1, y: 0, filter: "blur(0px)" }}
              exit={reduced ? { opacity: 0 } : { opacity: 0, y: -4, filter: "blur(4px)" }}
              transition={reduced ? { duration: 0.1 } : SPRING.materialize}
              className="flex flex-wrap items-center gap-4 border-t border-black/[0.06] pt-3 text-xs"
            >
              <label className="flex items-center gap-1.5 text-muted">
                Years
                <input
                  type="number"
                  min={1950}
                  max={2035}
                  value={yearFrom}
                  onChange={(e) => setYearFrom(e.target.value)}
                  placeholder="2020"
                  className="tabular w-20 rounded-md border border-hairline bg-paper px-2 py-1 font-mono text-xs text-ink"
                />
                <span>–</span>
                <input
                  type="number"
                  min={1950}
                  max={2035}
                  value={yearTo}
                  onChange={(e) => setYearTo(e.target.value)}
                  placeholder="2026"
                  className="tabular w-20 rounded-md border border-hairline bg-paper px-2 py-1 font-mono text-xs text-ink"
                />
              </label>
              <label className="flex items-center gap-1.5 text-muted">
                Limit / source
                <input
                  type="number"
                  min={1}
                  max={25}
                  value={maxPerSource}
                  onChange={(e) => setMaxPerSource(Number(e.target.value) || 5)}
                  className="tabular w-14 rounded-md border border-hairline bg-paper px-2 py-1 font-mono text-xs text-ink"
                />
              </label>
              <label className="ml-auto flex items-center gap-1.5 text-ink">
                <input
                  type="checkbox"
                  checked={verifyCitations}
                  onChange={(e) => setVerifyCitations(e.target.checked)}
                />
                Verify citations
              </label>
            </motion.div>
          )}
        </AnimatePresence>

        {sourceReports.length > 0 && (
          <div className="flex flex-wrap gap-x-3 gap-y-1 border-t border-hairline pt-2.5 font-mono text-[11px] text-muted">
            {sourceReports.map((rep) => (
              <span
                key={rep.source}
                title={rep.note || rep.status}
                className={
                  rep.status === "error"
                    ? "text-red-700"
                    : rep.status === "skipped"
                      ? "text-amber-800"
                      : "text-muted"
                }
              >
                {rep.source} {rep.count}
              </span>
            ))}
          </div>
        )}
      </form>

      {/* Optional BibTeX Import */}
      <AnimatePresence initial={false}>
        {showBibImport && (
          <motion.form
            key="lit-bib-import"
            onSubmit={handleImportBibtex}
            initial={
              reduced
                ? { opacity: 0 }
                : { opacity: 0, y: -6, scale: 0.99, filter: "blur(6px)" }
            }
            animate={
              reduced
                ? { opacity: 1 }
                : { opacity: 1, y: 0, scale: 1, filter: "blur(0px)" }
            }
            exit={
              reduced
                ? { opacity: 0 }
                : { opacity: 0, y: -6, scale: 0.99, filter: "blur(6px)" }
            }
            transition={reduced ? { duration: 0.1 } : SPRING.materialize}
            className="surface-card space-y-3 rounded-xl p-4 ring-1 ring-accent-border"
          >
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-ink">Paste BibTeX</span>
              <button
                type="button"
                onClick={() => setShowBibImport(false)}
                aria-label="Close BibTeX import"
                className="text-muted hover:text-ink"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <textarea
              rows={4}
              value={bibtexDraft}
              onChange={(e) => setBibtexDraft(e.target.value)}
              placeholder="@inproceedings{key, title={...}, author={...}, year={2025}}"
              className="w-full rounded-lg border border-hairline bg-paper p-2.5 font-mono text-xs text-ink outline-none focus:border-accent focus:bg-white"
            />
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={importingBib || !bibtexDraft.trim()}
                className="rounded-lg bg-ink px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
              >
                {importingBib ? "Importing..." : "Import"}
              </button>
            </div>
          </motion.form>
        )}
      </AnimatePresence>

      <FluidAlert tone="success" message={notice} />
      <FluidAlert tone="error" message={error} />

      {/* Filter & Batch Action Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <FluidTabs
          layoutId="lit-status-tabs"
          value={statusFilter}
          onChange={setStatusFilter}
          className="border-b border-black/[0.06]"
          items={[
            { id: "all", label: "All", count: counts.all },
            { id: "candidate", label: "Candidate", count: counts.candidate },
            { id: "approved", label: "Approved", count: counts.approved },
            { id: "downloaded", label: "PDF", count: counts.downloaded },
            { id: "manual_pdf_needed", label: "Needs PDF", count: counts.manual_pdf_needed },
            { id: "rejected", label: "Rejected", count: counts.rejected },
          ]}
        />

        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={localFilter}
            onChange={(e) => setLocalFilter(e.target.value)}
            placeholder="Filter..."
            className="w-36 rounded-lg border border-hairline bg-white px-2.5 py-1 text-xs text-ink outline-none focus:border-accent"
          />
          <button
            type="button"
            onClick={handleTriage}
            disabled={triaging || papers.length === 0}
            className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-white px-2.5 py-1.5 text-xs font-medium text-ink transition hover:bg-rail disabled:opacity-50"
          >
            {triaging ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5 text-accent" />
            )}
            Triage
          </button>
          <button
            type="button"
            onClick={handleApproveCore}
            disabled={papers.length === 0}
            className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-white px-2.5 py-1.5 text-xs font-medium text-ink transition hover:bg-rail disabled:opacity-50"
          >
            <CheckCheck className="h-3.5 w-3.5 text-muted" />
            Approve P0/P1
          </button>
          <button
            type="button"
            onClick={() => handleDownload()}
            disabled={downloading || downloadableCount === 0}
            className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3 py-1.5 text-xs font-medium text-white transition hover:bg-stone-800 disabled:opacity-50"
          >
            {downloading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Download className="h-3.5 w-3.5" />
            )}
            Download ({downloadableCount})
          </button>
        </div>
      </div>

      {/* Unified Paper List */}
      {loading ? (
        <div className="py-12 text-center text-xs text-muted">Loading...</div>
      ) : filteredPapers.length === 0 ? (
        <div className="surface-card rounded-xl py-14 text-center">
          <p className="text-sm font-medium text-ink">No papers</p>
          <p className="mt-1 text-xs text-muted">
            Search above or import a BibTeX file.
          </p>
        </div>
      ) : (
        <div className="surface-card divide-y divide-black/[0.06] overflow-hidden rounded-xl">
          {filteredPapers.map((p) => {
            const st = STATUS_META[p.status];
            const expanded = !!expandedKeys[p.citekey];
            return (
              <div
                key={p.citekey}
                className={`px-4 py-3.5 transition ${
                  p.status === "rejected" ? "opacity-55" : "hover:bg-paper/60"
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2 text-[11px]">
                      <span className="font-mono font-semibold text-ink">
                        @{p.citekey}
                      </span>
                      <span className={`inline-flex items-center gap-1 font-medium ${st.text}`}>
                        <span className={`h-1.5 w-1.5 rounded-full ${st.dot}`} />
                        {st.label}
                      </span>
                      {p.priority && (
                        <span
                          className={`tabular rounded border px-1.5 py-0.2 font-mono text-[10px] font-medium ${
                            PRIORITY_STYLE[p.priority] || ""
                          }`}
                        >
                          {p.priority} · {p.triage_score}/5
                        </span>
                      )}
                      {p.verified && (
                        <span
                          title={p.verification_note}
                          className="tabular inline-flex items-center gap-0.5 font-mono text-[10px] text-emerald-800"
                        >
                          <ShieldCheck className="h-3 w-3" />
                          {p.verification_score.toFixed(2)}
                        </span>
                      )}
                    </div>

                    <div className="mt-1">
                      {p.url || p.doi ? (
                        <a
                          href={p.url || `https://doi.org/${p.doi}`}
                          target="_blank"
                          rel="noreferrer"
                          className="font-serif text-[15px] font-semibold leading-snug text-ink hover:text-accent hover:underline"
                        >
                          {p.title}
                          <ExternalLink className="ml-1 inline h-3 w-3 text-subtle" />
                        </a>
                      ) : (
                        <h3 className="font-serif text-[15px] font-semibold leading-snug text-ink">
                          {p.title}
                        </h3>
                      )}
                    </div>

                    <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-muted">
                      <span>
                        {p.authors.slice(0, 3).join(", ")}
                        {p.authors.length > 3 ? " et al." : ""}
                      </span>
                      {p.venue && <span>· {p.venue}</span>}
                      {p.year && <span className="tabular font-mono">· {p.year}</span>}
                      {p.citation_count !== null && (
                        <span className="tabular font-mono">
                          · {p.citation_count} cites
                        </span>
                      )}
                    </div>

                    {p.triage_reason && (
                      <p className="mt-1 text-[11px] text-accent-ink">{p.triage_reason}</p>
                    )}
                  </div>

                  {/* Row Actions */}
                  <div className="flex shrink-0 items-center gap-1.5">
                    {p.status !== "approved" && p.status !== "downloaded" && (
                      <button
                        type="button"
                        onClick={() => handleDecision({ [p.citekey]: "approved" })}
                        className="inline-flex items-center gap-1 rounded-md border border-accent-border bg-accent-soft px-2 py-1 text-[11px] font-medium text-accent-ink hover:bg-blue-100"
                      >
                        <Check className="h-3 w-3" /> Approve
                      </button>
                    )}
                    {p.status !== "rejected" && (
                      <button
                        type="button"
                        onClick={() => handleDecision({ [p.citekey]: "rejected" })}
                        className="rounded-md border border-hairline bg-white px-2 py-1 text-[11px] text-muted hover:border-red-200 hover:text-red-700"
                      >
                        Reject
                      </button>
                    )}
                    {p.status !== "downloaded" && (
                      <button
                        type="button"
                        onClick={() => handleDownload([p.citekey])}
                        disabled={downloading}
                        className="inline-flex items-center gap-1 rounded-md border border-hairline bg-white px-2 py-1 text-[11px] text-ink hover:bg-rail"
                      >
                        <Download className="h-3 w-3" /> Fetch
                      </button>
                    )}
                    <label className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-hairline bg-white px-2 py-1 text-[11px] text-ink hover:bg-rail">
                      {uploadingKey === p.citekey ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Upload className="h-3 w-3" />
                      )}
                      PDF
                      <input
                        type="file"
                        accept="application/pdf,.pdf"
                        className="hidden"
                        onChange={(e) => {
                          handleUploadPdf(p.citekey, e.target.files?.[0]);
                          e.target.value = "";
                        }}
                      />
                    </label>
                    <button
                      type="button"
                      onClick={() => handleDelete(p.citekey)}
                      aria-label={`Remove ${p.citekey}`}
                      className="rounded-md p-1 text-subtle hover:bg-red-50 hover:text-red-600"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                {p.abstract && (
                  <div className="mt-2">
                    <button
                      type="button"
                      onClick={() =>
                        setExpandedKeys((prev) => ({
                          ...prev,
                          [p.citekey]: !prev[p.citekey],
                        }))
                      }
                      className="inline-flex items-center gap-1 text-[11px] text-subtle hover:text-ink"
                    >
                      {expanded ? (
                        <ChevronUp className="h-3 w-3" />
                      ) : (
                        <ChevronDown className="h-3 w-3" />
                      )}
                      Abstract
                    </button>
                    {expanded && (
                      <p className="mt-1.5 max-w-[72ch] text-xs leading-relaxed text-muted">
                        {p.abstract}
                      </p>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
