"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  Check,
  CheckCheck,
  Loader2,
  Play,
  ShieldAlert,
  ShieldCheck,
  X,
} from "lucide-react";
import {
  applyReviewPatches,
  getReviewWorkspace,
  runReviewRound,
  setReviewIssueDecision,
} from "@/lib/api";
import type {
  IssueSeverity,
  IssueStatus,
  ProjectMeta,
  ReviewDimension,
  ReviewEffort,
  ReviewWorkspaceResponse,
} from "@/lib/types";
import { FluidAlert, FluidSegmented, FluidTabs } from "./FluidPrimitives";

const DIMENSION_META: Record<
  ReviewDimension,
  { code: string; label: string; activeCls: string }
> = {
  terminology: {
    code: "R1",
    label: "Alignment",
    activeCls: "border-accent-border bg-accent-soft text-accent-ink",
  },
  logic: {
    code: "R2",
    label: "Logic",
    activeCls: "border-red-200 bg-red-50 text-red-900",
  },
  cohesion: {
    code: "R3",
    label: "Cohesion",
    activeCls: "border-amber-200 bg-amber-50 text-amber-900",
  },
  de_ai: {
    code: "R4",
    label: "De-AI",
    activeCls: "border-purple-200 bg-purple-50 text-purple-900",
  },
};

const ALL_DIMENSIONS: ReviewDimension[] = [
  "terminology",
  "logic",
  "cohesion",
  "de_ai",
];

const SEVERITY_TEXT: Record<IssueSeverity, string> = {
  critical: "text-red-700 font-semibold",
  major: "text-amber-800 font-medium",
  minor: "text-subtle",
};

interface ReviewWorkbenchProps {
  project: ProjectMeta;
  onDataChanged: () => void;
}

export function ReviewWorkbench({
  project,
  onDataChanged,
}: ReviewWorkbenchProps) {
  const [ws, setWs] = useState<ReviewWorkspaceResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [selectedRoundNum, setSelectedRoundNum] = useState<number | null>(null);
  const [subTab, setSubTab] = useState<"issues" | "changelog">("issues");

  const [effort, setEffort] = useState<ReviewEffort>("balanced");
  const [selectedDims, setSelectedDims] = useState<ReviewDimension[]>(ALL_DIMENSIONS);
  const [running, setRunning] = useState(false);
  const [applying, setApplying] = useState(false);

  const [dimFilter, setDimFilter] = useState<"all" | ReviewDimension>("all");
  const [sevFilter, setSevFilter] = useState<"all" | IssueSeverity>("all");
  const [statusFilter, setStatusFilter] = useState<"all" | IssueStatus>("all");

  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getReviewWorkspace(project.id);
      setWs(data);
      setSelectedRoundNum((prev) => {
        if (prev && data.rounds.some((r) => r.round_number === prev)) return prev;
        return data.latest_round?.round_number ?? null;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load review.");
    } finally {
      setLoading(false);
    }
  }, [project.id]);

  useEffect(() => {
    setNotice(null);
    loadWorkspace();
  }, [project.id, loadWorkspace]);

  const activeRound = useMemo(
    () =>
      ws?.rounds.find((r) => r.round_number === selectedRoundNum) ??
      ws?.latest_round ??
      null,
    [ws, selectedRoundNum]
  );

  const filteredIssues = useMemo(() => {
    if (!activeRound) return [];
    return activeRound.issues.filter((i) => {
      if (dimFilter !== "all" && i.dimension !== dimFilter) return false;
      if (sevFilter !== "all" && i.severity !== sevFilter) return false;
      if (statusFilter !== "all" && i.status !== statusFilter) return false;
      return true;
    });
  }, [activeRound, dimFilter, sevFilter, statusFilter]);

  const acceptedPatchCount = useMemo(
    () =>
      (activeRound?.issues ?? []).filter(
        (i) => i.status === "accepted" && i.suggested_fix.trim()
      ).length,
    [activeRound]
  );

  function toggleDim(d: ReviewDimension) {
    setSelectedDims((prev) =>
      prev.includes(d) ? prev.filter((x) => x !== d) : [...prev, d]
    );
  }

  async function handleRunReview() {
    if (selectedDims.length === 0) return;
    setRunning(true);
    setError(null);
    setNotice(null);
    try {
      const round = await runReviewRound(project.id, {
        effort,
        dimensions: selectedDims,
      });
      await loadWorkspace();
      setSelectedRoundNum(round.round_number);
      setSubTab("issues");
      setNotice(`Round ${round.round_number}: ${round.issues.length} findings.`);
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Review failed.");
    } finally {
      setRunning(false);
    }
  }

  async function handleDecision(
    issueId: string,
    status: "open" | "accepted" | "rejected"
  ) {
    if (!activeRound) return;
    setError(null);
    try {
      const updated = await setReviewIssueDecision(
        project.id,
        activeRound.round_number,
        issueId,
        status
      );
      setWs((prev) =>
        prev
          ? {
              ...prev,
              rounds: prev.rounds.map((r) =>
                r.round_number === updated.round_number ? updated : r
              ),
              latest_round:
                prev.latest_round?.round_number === updated.round_number
                  ? updated
                  : prev.latest_round,
            }
          : prev
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed.");
    }
  }

  async function handleAcceptAllSafe() {
    if (!activeRound) return;
    const safeOpen = activeRound.issues.filter(
      (i) =>
        i.status === "open" &&
        i.suggested_fix.trim() &&
        i.protected_token_warnings.length === 0
    );
    if (safeOpen.length === 0) {
      setNotice("No safe patches to accept.");
      return;
    }
    setError(null);
    for (const iss of safeOpen) {
      await setReviewIssueDecision(
        project.id,
        activeRound.round_number,
        iss.id,
        "accepted"
      );
    }
    await loadWorkspace();
    setNotice(`Accepted ${safeOpen.length} patches.`);
  }

  async function handleApplyPatches() {
    if (!activeRound) return;
    setApplying(true);
    setError(null);
    setNotice(null);
    try {
      const res = await applyReviewPatches(project.id, activeRound.round_number, {
        skip_token_violations: true,
      });
      await loadWorkspace();
      setNotice(`Applied ${res.applied_count} patches.`);
      if (res.applied_count > 0) setSubTab("changelog");
      onDataChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Apply failed.");
    } finally {
      setApplying(false);
    }
  }

  if (loading || !ws) {
    return <div className="p-10 text-center text-xs text-muted">Loading...</div>;
  }

  const aiDensity = activeRound?.metrics.ai_density_per_1k ?? 0;
  const densityText =
    aiDensity <= 3
      ? "text-emerald-800"
      : aiDensity <= 8
        ? "text-amber-800"
        : "text-red-700";

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Header */}
      <div className="shrink-0 space-y-3 border-b border-hairline bg-white px-6 py-3.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-baseline gap-3">
            <h1 className="font-serif text-xl font-semibold text-ink">Review</h1>
            <span className="tabular font-mono text-xs text-subtle">
              {ws.drafted_paragraph_count} paragraphs
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <FluidSegmented
              layoutId="review-effort-seg"
              value={effort}
              onChange={setEffort}
              items={[
                { id: "lite", label: "Lite" },
                { id: "balanced", label: "Balanced" },
                { id: "max", label: "Max" },
              ]}
            />

            <button
              type="button"
              onClick={handleRunReview}
              disabled={
                running || selectedDims.length === 0 || ws.drafted_paragraph_count === 0
              }
              className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
            >
              {running ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Play className="h-3.5 w-3.5" />
              )}
              {running ? "Reviewing..." : "Run Review"}
            </button>
          </div>
        </div>

        {/* Dimension Toggles */}
        <div className="flex flex-wrap items-center gap-1.5">
          {ALL_DIMENSIONS.map((d) => {
            const meta = DIMENSION_META[d];
            const active = selectedDims.includes(d);
            return (
              <button
                key={d}
                type="button"
                onClick={() => toggleDim(d)}
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition ${
                  active
                    ? meta.activeCls
                    : "border-hairline bg-paper text-muted hover:bg-rail"
                }`}
              >
                {active && <Check className="h-3 w-3" />}
                {meta.code} {meta.label}
              </button>
            );
          })}
        </div>

        <FluidAlert tone="success" message={notice} />
        <FluidAlert tone="error" message={error} />
      </div>

      {/* Main Body */}
      <div className="flex-1 overflow-y-auto bg-paper p-6">
        <div className="mx-auto max-w-5xl space-y-5">
          {ws.drafted_paragraph_count === 0 ? (
            <div className="rounded-xl border border-hairline bg-white py-14 text-center">
              <p className="text-sm font-medium text-ink">No drafted paragraphs</p>
              <p className="mt-1 text-xs text-muted">Draft in Writing first.</p>
            </div>
          ) : !activeRound ? (
            <div className="rounded-xl border border-hairline bg-white py-14 text-center">
              <p className="text-sm font-medium text-ink">No review rounds yet</p>
              <p className="mt-1 text-xs text-muted">Click Run Review above.</p>
            </div>
          ) : (
            <>
              {/* Compact Metrics Strip (replaces 5 hero-metric cards) */}
              <div className="surface-card flex flex-wrap items-center justify-between gap-3 rounded-xl px-4 py-3 text-xs">
                <div className="flex flex-wrap items-center gap-1.5">
                  {ALL_DIMENSIONS.map((d) => {
                    const meta = DIMENSION_META[d];
                    const cnt = activeRound.metrics.counts_by_dimension[d] ?? 0;
                    const selected = dimFilter === d;
                    return (
                      <button
                        key={d}
                        type="button"
                        onClick={() => setDimFilter(selected ? "all" : d)}
                        className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs transition ${
                          selected
                            ? meta.activeCls
                            : "border-hairline bg-paper text-ink hover:bg-rail"
                        }`}
                      >
                        <span className="font-mono text-[11px]">{meta.code}</span>
                        <span>{meta.label}</span>
                        <span className="tabular font-mono font-semibold">{cnt}</span>
                      </button>
                    );
                  })}
                </div>

                <div className="tabular flex flex-wrap items-center gap-4 font-mono text-xs">
                  <span className={densityText}>
                    AI {activeRound.metrics.ai_density_per_1k}/1k
                  </span>
                  <span className="text-muted">
                    {activeRound.metrics.ai_cliche_count} clichés
                  </span>
                  {activeRound.metrics.overall_score !== null && (
                    <span className="font-semibold text-ink">
                      {activeRound.metrics.overall_score}/10
                    </span>
                  )}
                </div>
              </div>

              {activeRound.metrics.top_ai_cliches.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
                  <span>Clichés:</span>
                  {activeRound.metrics.top_ai_cliches.map((hit) => (
                    <span
                      key={hit.phrase}
                      className="tabular rounded bg-white px-2 py-0.5 font-mono text-[11px] text-ink ring-1 ring-hairline"
                    >
                      {hit.phrase} ×{hit.count}
                    </span>
                  ))}
                </div>
              )}

              {/* Round & Filter Toolbar */}
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-4">
                  <select
                    aria-label="Review round"
                    value={activeRound.round_number}
                    onChange={(e) => setSelectedRoundNum(Number(e.target.value))}
                    className="rounded-lg border border-hairline bg-white px-2.5 py-1 font-mono text-xs text-ink"
                  >
                    {ws.rounds.map((r) => (
                      <option key={r.round_number} value={r.round_number}>
                        Round {r.round_number} ({r.effort})
                      </option>
                    ))}
                  </select>

                  <FluidTabs
                    layoutId="review-sub-tabs"
                    value={subTab}
                    onChange={setSubTab}
                    className="border-b border-black/[0.06]"
                    items={[
                      { id: "issues", label: "Issues", count: filteredIssues.length },
                      { id: "changelog", label: "Changelog", count: activeRound.applied_count },
                    ]}
                  />
                </div>

                {subTab === "issues" && (
                  <div className="flex flex-wrap items-center gap-2">
                    <select
                      aria-label="Severity filter"
                      value={sevFilter}
                      onChange={(e) => setSevFilter(e.target.value as "all" | IssueSeverity)}
                      className="rounded-lg border border-hairline bg-white px-2 py-1 text-xs text-ink"
                    >
                      <option value="all">Severity</option>
                      <option value="critical">Critical</option>
                      <option value="major">Major</option>
                      <option value="minor">Minor</option>
                    </select>
                    <select
                      aria-label="Status filter"
                      value={statusFilter}
                      onChange={(e) => setStatusFilter(e.target.value as "all" | IssueStatus)}
                      className="rounded-lg border border-hairline bg-white px-2 py-1 text-xs text-ink"
                    >
                      <option value="all">Status</option>
                      <option value="open">Open</option>
                      <option value="accepted">Accepted</option>
                      <option value="applied">Applied</option>
                      <option value="rejected">Rejected</option>
                    </select>
                    <button
                      type="button"
                      onClick={handleAcceptAllSafe}
                      className="inline-flex items-center gap-1 rounded-lg border border-hairline bg-white px-2.5 py-1 text-xs font-medium text-ink hover:bg-rail"
                    >
                      <CheckCheck className="h-3.5 w-3.5 text-muted" /> Accept Safe
                    </button>
                    <button
                      type="button"
                      onClick={handleApplyPatches}
                      disabled={applying || acceptedPatchCount === 0}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3 py-1 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
                    >
                      {applying ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <ShieldCheck className="h-3.5 w-3.5" />
                      )}
                      Apply ({acceptedPatchCount})
                    </button>
                  </div>
                )}
              </div>

              {subTab === "changelog" ? (
                <div className="academic-md max-w-none rounded-xl border border-hairline bg-white p-6">
                  {activeRound.changelog_md ? (
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>
                      {activeRound.changelog_md}
                    </ReactMarkdown>
                  ) : (
                    <p className="text-xs text-muted">No patches applied yet.</p>
                  )}
                </div>
              ) : filteredIssues.length === 0 ? (
                <div className="rounded-xl border border-hairline bg-white py-12 text-center text-xs text-muted">
                  No matching issues.
                </div>
              ) : (
                <div className="surface-card divide-y divide-black/[0.06] overflow-hidden rounded-xl">
                  {filteredIssues.map((iss) => {
                    const meta = DIMENSION_META[iss.dimension];
                    return (
                      <div
                        key={iss.id}
                        className={`p-4 ${
                          iss.status === "rejected"
                            ? "opacity-50"
                            : iss.status === "applied"
                              ? "bg-emerald-50/25"
                              : ""
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2 text-[11px]">
                            <span
                              className={`rounded border px-1.5 py-0.2 font-mono font-medium ${meta.activeCls}`}
                            >
                              {meta.code}
                            </span>
                            <span className={`capitalize ${SEVERITY_TEXT[iss.severity]}`}>
                              {iss.severity}
                            </span>
                            <span className="font-mono text-ink">{iss.paragraph_id}</span>
                            <span className="font-mono text-subtle">{iss.reviewer}</span>
                            {iss.status !== "open" && (
                              <span className="capitalize text-muted">· {iss.status}</span>
                            )}
                          </div>

                          {iss.status !== "applied" && (
                            <div className="flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() =>
                                  handleDecision(
                                    iss.id,
                                    iss.status === "accepted" ? "open" : "accepted"
                                  )
                                }
                                className={`inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[11px] font-medium ${
                                  iss.status === "accepted"
                                    ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                                    : "border-hairline bg-white text-ink hover:bg-rail"
                                }`}
                              >
                                <Check className="h-3 w-3" />
                                {iss.status === "accepted" ? "Accepted" : "Accept"}
                              </button>
                              <button
                                type="button"
                                onClick={() =>
                                  handleDecision(
                                    iss.id,
                                    iss.status === "rejected" ? "open" : "rejected"
                                  )
                                }
                                className="inline-flex items-center gap-1 rounded-md border border-hairline bg-white px-2 py-1 text-[11px] text-muted hover:border-red-200 hover:text-red-700"
                              >
                                <X className="h-3 w-3" /> Reject
                              </button>
                            </div>
                          )}
                        </div>

                        <p className="mt-2 text-xs text-ink">{iss.issue}</p>

                        <div className="mt-2.5 grid grid-cols-1 gap-2 lg:grid-cols-2">
                          <div className="rounded-lg border border-red-200/70 bg-red-50/40 p-2.5 font-mono text-[11px] text-red-950">
                            <div className="mb-1 text-[10px] font-medium text-red-800">
                              Before
                            </div>
                            {iss.original_quote}
                          </div>
                          <div className="rounded-lg border border-emerald-200/70 bg-emerald-50/40 p-2.5 font-mono text-[11px] text-emerald-950">
                            <div className="mb-1 text-[10px] font-medium text-emerald-800">
                              After
                            </div>
                            {iss.suggested_fix || (
                              <span className="italic text-muted">Manual edit</span>
                            )}
                          </div>
                        </div>

                        {iss.protected_token_warnings.length > 0 && (
                          <div className="mt-2 flex items-start gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-[11px] text-amber-900">
                            <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                            <span>{iss.protected_token_warnings.join(" · ")}</span>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
