"use client";

import { type ComponentType, useCallback, useEffect, useState } from "react";
import { motion, MotionConfig, useReducedMotion } from "motion/react";
import {
  ArrowUpRight,
  BookOpen,
  FileCode2,
  FileSearch,
  Image as ImageIcon,
  Layers,
  Package,
  PenTool,
  Plus,
  RefreshCw,
  ScanText,
  Settings,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import {
  createProject,
  deleteProject,
  getProjectEventsUrl,
  getProjectWorkspace,
  listProjects,
  pingPipeline,
} from "@/lib/api";
import type {
  PipelineEvent,
  ProjectCreatePayload,
  ProjectMeta,
  ProjectWorkspaceResponse,
  StageId,
  StageState,
} from "@/lib/types";
import { ExportWorkbench } from "./ExportWorkbench";
import { FiguresWorkbench } from "./FiguresWorkbench";
import { SPRING } from "./FluidPrimitives";
import { KnowledgeWorkbench } from "./KnowledgeWorkbench";
import { LiveLogDrawer } from "./LiveLogDrawer";
import { LiteratureWorkbench } from "./LiteratureWorkbench";
import { NewProjectModal } from "./NewProjectModal";
import { OcrWorkbench } from "./OcrWorkbench";
import { ReviewWorkbench } from "./ReviewWorkbench";
import { SettingsPanel } from "./SettingsPanel";
import { TemplateWorkbench } from "./TemplateWorkbench";
import { WritingWorkbench } from "./WritingWorkbench";

type ActiveView = "overview" | "settings" | StageId;

const STAGE_META: Record<
  StageId,
  { label: string; step: number; icon: ComponentType<{ className?: string }> }
> = {
  literature: { label: "Literature", step: 1, icon: FileSearch },
  ocr: { label: "OCR", step: 2, icon: ScanText },
  knowledge: { label: "Knowledge", step: 3, icon: BookOpen },
  template: { label: "Template", step: 4, icon: FileCode2 },
  writing: { label: "Writing", step: 5, icon: PenTool },
  review: { label: "Review", step: 6, icon: ShieldCheck },
  figures: { label: "Figures", step: 7, icon: ImageIcon },
  export: { label: "LaTeX Studio", step: 8, icon: Package },
};

function statusDotClass(status: StageState["status"]): string {
  switch (status) {
    case "completed":
      return "bg-emerald-600";
    case "running":
      return "bg-accent animate-pulse";
    case "waiting_hitl":
      return "bg-amber-500";
    case "failed":
      return "bg-red-600";
    default:
      return "bg-stone-300";
  }
}

export function StudioShell() {
  const reduced = useReducedMotion();
  const [apiError, setApiError] = useState<string | null>(null);
  const [projects, setProjects] = useState<ProjectMeta[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null);
  const [workspace, setWorkspace] = useState<ProjectWorkspaceResponse | null>(null);
  const [activeView, setActiveView] = useState<ActiveView>("overview");
  const [modalOpen, setModalOpen] = useState(false);

  const [events, setEvents] = useState<PipelineEvent[]>([]);
  const [sseConnected, setSseConnected] = useState(false);
  const [logExpanded, setLogExpanded] = useState(false);
  const [pinging, setPinging] = useState(false);

  const activeProject = projects.find((p) => p.id === activeProjectId) || null;

  const refreshCore = useCallback(async () => {
    try {
      const projs = await listProjects();
      setApiError(null);
      setProjects(projs);
      setActiveProjectId((prev) => {
        if (prev && projs.some((p) => p.id === prev)) return prev;
        return projs[0]?.id ?? null;
      });
    } catch (err) {
      setApiError(err instanceof Error ? err.message : "API offline");
    }
  }, []);

  const refreshWorkspace = useCallback(async (projectId: string) => {
    try {
      const ws = await getProjectWorkspace(projectId);
      setWorkspace(ws);
    } catch {
      setWorkspace(null);
    }
  }, []);

  useEffect(() => {
    refreshCore();
  }, [refreshCore]);

  useEffect(() => {
    if (!activeProjectId) {
      setWorkspace(null);
      setEvents([]);
      setSseConnected(false);
      return;
    }

    refreshWorkspace(activeProjectId);
    setEvents([]);

    const source = new EventSource(getProjectEventsUrl(activeProjectId));
    source.onopen = () => setSseConnected(true);
    source.onerror = () => setSseConnected(false);
    source.addEventListener("pipeline", (msg) => {
      try {
        const parsed = JSON.parse((msg as MessageEvent).data) as PipelineEvent;
        setEvents((prev) => {
          if (prev.some((e) => e.id === parsed.id)) return prev;
          return [...prev.slice(-199), parsed];
        });
      } catch {
        // Ignore malformed frames
      }
    });

    return () => {
      source.close();
      setSseConnected(false);
    };
  }, [activeProjectId, refreshWorkspace]);

  async function handleCreateProject(payload: ProjectCreatePayload) {
    const created = await createProject(payload);
    await refreshCore();
    setActiveProjectId(created.id);
    setActiveView("overview");
  }

  async function handleDeleteActive() {
    if (!activeProject) return;
    if (!window.confirm(`Delete "${activeProject.title}" and all its files?`)) {
      return;
    }
    await deleteProject(activeProject.id);
    await refreshCore();
  }

  async function handlePingSse() {
    if (!activeProject) return;
    setPinging(true);
    setLogExpanded(true);
    try {
      await pingPipeline(activeProject.id);
      await refreshWorkspace(activeProject.id);
    } finally {
      setPinging(false);
    }
  }

  const handleDataChanged = useCallback(() => {
    refreshCore();
    if (activeProjectId) refreshWorkspace(activeProjectId);
  }, [activeProjectId, refreshCore, refreshWorkspace]);

  const stages = activeProject?.stages ?? [];
  const completedCount = stages.filter((s) => s.status === "completed").length;

  return (
    <MotionConfig reducedMotion="user">
      <div className="flex h-screen flex-col overflow-hidden bg-paper">
        <div className="flex min-h-0 flex-1 overflow-hidden">
          {/* Left Vibrant macOS-Style Sidebar */}
          <aside className="material-sidebar flex w-60 shrink-0 flex-col border-r border-black/[0.07]">
            {/* Brand + Project Switcher */}
            <div className="border-b border-black/[0.06] px-4 py-3.5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src="/quire-icon.png"
                    alt=""
                    className="h-6 w-6 shrink-0 select-none"
                  />
                  <span className="font-serif text-[16px] font-semibold tracking-tight text-ink">
                    Quire
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => setModalOpen(true)}
                  aria-label="New project"
                  title="New project"
                  className="inline-flex h-6 w-6 items-center justify-center rounded-md bg-ink text-white transition-colors hover:bg-stone-800"
                >
                  <Plus className="h-3.5 w-3.5" />
                </button>
              </div>

              <select
                aria-label="Active project"
                value={activeProjectId ?? ""}
                onChange={(e) => {
                  setActiveProjectId(e.target.value || null);
                  if (activeView === "settings") setActiveView("overview");
                }}
                disabled={projects.length === 0}
                className="mt-2.5 w-full rounded-lg bg-white/90 px-2.5 py-1.5 text-xs font-medium text-ink shadow-apple-card outline-none transition-colors focus:ring-2 focus:ring-accent/30 disabled:opacity-60"
              >
                {projects.length === 0 ? (
                  <option value="">No projects</option>
                ) : (
                  projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.title}
                    </option>
                  ))
                )}
              </select>
            </div>

            {/* Interruptible Shared-Element Navigation Rail */}
            <nav className="flex-1 overflow-y-auto px-3 py-3">
              <button
                type="button"
                onClick={() => setActiveView("overview")}
                className={`relative flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors duration-150 ${
                  activeView === "overview"
                    ? "text-ink"
                    : "text-muted hover:bg-black/[0.035] hover:text-ink"
                }`}
              >
                {activeView === "overview" && (
                  <motion.span
                    layoutId="studio-nav-pill"
                    transition={reduced ? { duration: 0 } : SPRING.move}
                    className="absolute inset-0 rounded-lg bg-white shadow-apple-thumb"
                  />
                )}
                <span className="relative z-10 inline-flex items-center gap-2">
                  <Layers className="h-3.5 w-3.5" />
                  Overview
                </span>
                {stages.length > 0 && (
                  <span className="tabular relative z-10 font-mono text-[10px] text-subtle">
                    {completedCount}/{stages.length}
                  </span>
                )}
              </button>

              {stages.length > 0 && (
                <div className="relative mt-4 space-y-0.5 pl-1">
                  {/* Continuous vertical progress spine */}
                  <div
                    aria-hidden="true"
                    className="pointer-events-none absolute bottom-3 left-[17px] top-3 w-px bg-black/[0.08]"
                  />
                  {stages.map((stage) => {
                    const meta = STAGE_META[stage.id];
                    const Icon = meta.icon;
                    const selected = activeView === stage.id;
                    return (
                      <button
                        key={stage.id}
                        type="button"
                        onClick={() => setActiveView(stage.id)}
                        className={`relative flex w-full items-center justify-between rounded-lg py-1.5 pl-2 pr-2.5 text-left text-xs transition-colors duration-150 ${
                          selected
                            ? "font-medium text-accent-ink"
                            : "text-ink/85 hover:bg-black/[0.035] hover:text-ink"
                        }`}
                      >
                        {selected && (
                          <motion.span
                            layoutId="studio-nav-pill"
                            transition={reduced ? { duration: 0 } : SPRING.move}
                            className="absolute inset-0 rounded-lg bg-white shadow-apple-thumb"
                          />
                        )}
                        <span className="relative z-10 flex min-w-0 items-center gap-2.5">
                          <span
                            className={`flex h-4 w-4 shrink-0 items-center justify-center rounded-full border ${
                              selected
                                ? "border-accent/40 bg-accent-soft"
                                : "border-black/[0.1] bg-rail"
                            }`}
                          >
                            <span
                              className={`h-1.5 w-1.5 rounded-full ${statusDotClass(
                                stage.status
                              )}`}
                            />
                          </span>
                          <Icon
                            className={`h-3.5 w-3.5 shrink-0 ${
                              selected ? "text-accent" : "text-subtle"
                            }`}
                          />
                          <span className="truncate">{meta.label}</span>
                        </span>
                        <span className="tabular relative z-10 font-mono text-[10px] text-subtle">
                          {meta.step}
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}
            </nav>

            {/* Footer: Settings */}
            <div className="border-t border-black/[0.06] px-3 py-2.5">
              <button
                type="button"
                onClick={() => setActiveView("settings")}
                className={`relative flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors duration-150 ${
                  activeView === "settings"
                    ? "text-ink"
                    : "text-muted hover:bg-black/[0.035] hover:text-ink"
                }`}
              >
                {activeView === "settings" && (
                  <motion.span
                    layoutId="studio-nav-pill"
                    transition={reduced ? { duration: 0 } : SPRING.move}
                    className="absolute inset-0 rounded-lg bg-white shadow-apple-thumb"
                  />
                )}
                <Settings className="relative z-10 h-3.5 w-3.5" />
                <span className="relative z-10">Settings</span>
              </button>
              {apiError && (
                <div className="mt-1.5 px-2.5 text-[11px] text-red-700">
                  {apiError}
                </div>
              )}
            </div>
          </aside>

          {/* Main Viewport */}
          <main className="relative flex min-w-0 flex-1 flex-col overflow-hidden">
            {/* Translucent Sticky Toolbar (content glides smoothly beneath) */}
            <header className="material-bar z-10 flex h-12 shrink-0 items-center justify-between gap-3 border-b border-black/[0.07] px-6">
              <div className="flex min-w-0 items-center gap-2.5">
                {activeView === "settings" ? (
                  <span className="text-xs font-medium text-muted">Settings</span>
                ) : activeProject ? (
                  <>
                    <span className="truncate font-serif text-[15px] font-semibold text-ink">
                      {activeProject.title}
                    </span>
                    <span className="shrink-0 rounded-md bg-black/[0.045] px-2 py-0.5 text-[11px] text-muted">
                      {activeProject.venue_template}
                    </span>
                  </>
                ) : (
                  <span className="text-xs text-muted">No project selected</span>
                )}
              </div>

              {activeProject && activeView !== "settings" && (
                <div className="flex shrink-0 items-center gap-1">
                  <button
                    type="button"
                    onClick={() => refreshWorkspace(activeProject.id)}
                    aria-label="Refresh workspace"
                    title="Refresh"
                    className="rounded-md p-1.5 text-muted transition-colors hover:bg-black/[0.05] hover:text-ink"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={handleDeleteActive}
                    aria-label="Delete project"
                    title="Delete project"
                    className="rounded-md p-1.5 text-muted transition-colors hover:bg-red-50 hover:text-red-600"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}
            </header>

            {/* Content Area — interruptible micro-materialize transition */}
            <motion.div
              key={`${activeProjectId ?? "none"}-${activeView}`}
              initial={reduced ? { opacity: 0 } : { opacity: 0, y: 5 }}
              animate={{ opacity: 1, y: 0 }}
              transition={reduced ? { duration: 0.1 } : SPRING.snappy}
              className={`flex min-h-0 flex-1 flex-col ${
                activeView === "export" ? "overflow-hidden" : "overflow-y-auto"
              }`}
            >
              {activeView === "settings" ? (
                <SettingsPanel onSaved={refreshCore} />
              ) : !activeProject ? (
                <div className="mx-auto flex max-w-md flex-col items-center justify-center px-6 py-28 text-center">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src="/quire-icon.png"
                    alt="Quire"
                    className="mb-4 h-14 w-14 select-none drop-shadow-sm"
                  />
                  <h1 className="font-serif text-3xl font-semibold text-ink">
                    Quire
                  </h1>
                  <p className="mt-2 text-sm text-muted">
                    Create a project to start collecting literature and drafting in LaTeX.
                  </p>
                  <div className="mt-6 flex items-center gap-2.5">
                    <button
                      type="button"
                      onClick={() => setModalOpen(true)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-4 py-2 text-xs font-medium text-white transition-colors hover:bg-stone-800"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      New Project
                    </button>
                    <button
                      type="button"
                      onClick={() => setActiveView("settings")}
                      className="surface-card inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-medium text-ink transition-colors hover:bg-white"
                    >
                      Settings
                    </button>
                  </div>
                </div>
              ) : activeView === "overview" ? (
                <div className="mx-auto w-full max-w-5xl space-y-6 p-6">
                  <div className="flex flex-wrap items-end justify-between gap-4 border-b border-black/[0.07] pb-5">
                    <div className="min-w-0 max-w-2xl">
                      <h1 className="font-serif text-2xl font-semibold text-ink">
                        {activeProject.title}
                      </h1>
                      <p className="mt-1 text-sm text-muted">{activeProject.topic}</p>
                      {activeProject.description && (
                        <p className="mt-1 text-xs text-subtle">
                          {activeProject.description}
                        </p>
                      )}
                    </div>
                    <div className="text-right font-mono text-[11px] text-subtle">
                      {activeProject.workspace_path}
                    </div>
                  </div>

                  {/* Unified Workspace Ledger */}
                  <div className="surface-card overflow-hidden rounded-xl">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-black/[0.06] bg-paper/70 text-[11px] font-medium text-muted">
                          <th className="px-4 py-2.5">Stage</th>
                          <th className="px-4 py-2.5">Directory</th>
                          <th className="px-4 py-2.5 text-right">Files</th>
                          <th className="hidden px-4 py-2.5 md:table-cell">Recent</th>
                          <th className="w-10 px-4 py-2.5" />
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-black/[0.05]">
                        {(workspace?.folders ?? []).map((folder) => {
                          const stage = stages.find((s) => s.id === folder.stage_id);
                          const meta = STAGE_META[folder.stage_id];
                          return (
                            <tr
                              key={folder.folder}
                              onClick={() => setActiveView(folder.stage_id)}
                              className="group cursor-pointer transition-colors hover:bg-paper/80"
                            >
                              <td className="px-4 py-3 font-medium text-ink">
                                <span className="inline-flex items-center gap-2">
                                  <span
                                    className={`h-2 w-2 rounded-full ${statusDotClass(
                                      stage?.status ?? "pending"
                                    )}`}
                                  />
                                  {meta.label}
                                </span>
                              </td>
                              <td className="px-4 py-3 font-mono text-[11px] text-muted">
                                {folder.folder}
                              </td>
                              <td className="tabular px-4 py-3 text-right font-mono text-[11px] text-ink">
                                {folder.file_count}
                              </td>
                              <td className="hidden max-w-xs truncate px-4 py-3 font-mono text-[11px] text-subtle md:table-cell">
                                {folder.files.length > 0
                                  ? folder.files
                                      .slice(0, 2)
                                      .map((f) => f.relative_path)
                                      .join(", ")
                                  : "—"}
                              </td>
                              <td className="px-4 py-3 text-right text-subtle transition-transform duration-150 group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-accent">
                                <ArrowUpRight className="inline h-3.5 w-3.5" />
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : activeView === "literature" ? (
                <LiteratureWorkbench
                  project={activeProject}
                  onDataChanged={handleDataChanged}
                />
              ) : activeView === "ocr" ? (
                <OcrWorkbench
                  project={activeProject}
                  onDataChanged={handleDataChanged}
                />
              ) : activeView === "knowledge" ? (
                <KnowledgeWorkbench
                  project={activeProject}
                  onDataChanged={handleDataChanged}
                />
              ) : activeView === "template" ? (
                <TemplateWorkbench
                  project={activeProject}
                  onDataChanged={handleDataChanged}
                  onProceedToWriting={() => setActiveView("writing")}
                />
              ) : activeView === "writing" ? (
                <WritingWorkbench
                  project={activeProject}
                  onDataChanged={handleDataChanged}
                  onOpenTemplateGate={() => setActiveView("template")}
                />
              ) : activeView === "review" ? (
                <ReviewWorkbench
                  project={activeProject}
                  onDataChanged={handleDataChanged}
                />
              ) : activeView === "figures" ? (
                <FiguresWorkbench
                  project={activeProject}
                  onDataChanged={handleDataChanged}
                />
              ) : activeView === "export" ? (
                <ExportWorkbench
                  project={activeProject}
                  onDataChanged={handleDataChanged}
                />
              ) : null}
            </motion.div>
          </main>
        </div>

        <LiveLogDrawer
          events={events}
          connected={sseConnected}
          expanded={logExpanded}
          onExpandedChange={setLogExpanded}
          onPing={activeProject ? handlePingSse : undefined}
          pinging={pinging}
        />

        <NewProjectModal
          open={modalOpen}
          onClose={() => setModalOpen(false)}
          onCreate={handleCreateProject}
        />
      </div>
    </MotionConfig>
  );
}
