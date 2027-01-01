"use client";

import { useEffect, useState } from "react";
import { ChevronDown, Loader2, Play, Save, Trash2 } from "lucide-react";
import {
  getSettings,
  getStoredStudioToken,
  setStoredStudioToken,
  testSettingsKeys,
  updateSettings,
} from "@/lib/api";
import type { KeyTestItem, SettingsData } from "@/lib/types";
import { FluidAlert } from "./FluidPrimitives";

const MODEL_SECRETS = [
  { key: "GEMINI_API_KEY", label: "Gemini" },
  { key: "OPENAI_API_KEY", label: "OpenAI" },
  { key: "ANTHROPIC_API_KEY", label: "Anthropic" },
];

const PIPELINE_SECRETS = [
  { key: "MINERU_API_KEY", label: "MinerU OCR" },
  { key: "MISTRAL_API_KEY", label: "Mistral OCR" },
  { key: "IEEE_XPLORE_API_KEY", label: "IEEE Xplore" },
  { key: "KEIROLABS_API_KEY", label: "KeiroLabs (Scholar)" },
  { key: "SEMANTIC_SCHOLAR_API_KEY", label: "Semantic Scholar" },
  { key: "NCBI_API_KEY", label: "PubMed (NCBI)" },
];

export function SettingsPanel({ onSaved }: { onSaved?: () => void }) {
  const [settings, setSettings] = useState<SettingsData | null>(null);
  const [secretInputs, setSecretInputs] = useState<Record<string, string>>({});
  const [browserToken, setBrowserToken] = useState("");
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResults, setTestResults] = useState<Record<string, KeyTestItem>>({});
  const [savedBanner, setSavedBanner] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setBrowserToken(getStoredStudioToken());
    getSettings()
      .then((data) => setSettings(data))
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load settings."));
  }, []);

  if (!settings) {
    return (
      <div className="p-8 text-xs text-muted">
        {error || "Loading settings..."}
      </div>
    );
  }

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    if (!settings) return;
    setSaving(true);
    setError(null);
    setSavedBanner(false);
    try {
      const secretsToSend: Record<string, string> = {};
      for (const [k, v] of Object.entries(secretInputs)) {
        if (v.trim()) secretsToSend[k] = v.trim();
      }
      const updated = await updateSettings({
        default_language: settings.default_language,
        writer_model: settings.writer_model,
        reviewer_gpt_model: settings.reviewer_gpt_model,
        reviewer_claude_model: settings.reviewer_claude_model,
        r1_terminology_model: settings.r1_terminology_model,
        r2_logic_model: settings.r2_logic_model,
        r3_cohesion_model: settings.r3_cohesion_model,
        r4_de_ai_model: settings.r4_de_ai_model,
        arbitrator_model: settings.arbitrator_model,
        vlm_qa_model: settings.vlm_qa_model,
        gemini_base_url: settings.gemini_base_url,
        openai_base_url: settings.openai_base_url,
        anthropic_base_url: settings.anthropic_base_url,
        ocr_provider: settings.ocr_provider,
        reader_engine: settings.reader_engine,
        unpaywall_email: settings.unpaywall_email,
        agent_figure_gallery_root: settings.agent_figure_gallery_root,
        afg_profile_dir: settings.afg_profile_dir,
        secrets: Object.keys(secretsToSend).length > 0 ? secretsToSend : undefined,
      });
      setSettings(updated);
      setSecretInputs({});
      setStoredStudioToken(browserToken);
      setSavedBanner(true);
      onSaved?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save settings.");
    } finally {
      setSaving(false);
    }
  }

  async function handleClearSecret(secretKey: string) {
    try {
      const updated = await updateSettings({
        secrets: { [secretKey]: "__CLEAR__" },
      });
      setSettings(updated);
      onSaved?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not clear key.");
    }
  }

  async function handleTestKeys() {
    setTesting(true);
    setError(null);
    try {
      const res = await testSettingsKeys();
      const map: Record<string, KeyTestItem> = {};
      for (const item of res.results) map[item.key] = item;
      setTestResults(map);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Key test failed.");
    } finally {
      setTesting(false);
    }
  }

  return (
    <form onSubmit={handleSave} className="mx-auto max-w-3xl space-y-8 p-6">
      <div className="flex items-center justify-between border-b border-hairline pb-4">
        <h1 className="font-serif text-2xl font-semibold text-ink">Settings</h1>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleTestKeys}
            disabled={testing}
            className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-white px-3 py-1.5 text-xs font-medium text-ink hover:bg-rail disabled:opacity-50"
          >
            {testing ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Play className="h-3.5 w-3.5 text-muted" />
            )}
            {testing ? "Testing..." : "Test Keys"}
          </button>
          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-4 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" />
            {saving ? "Saving..." : "Save"}
          </button>
        </div>
      </div>

      <FluidAlert tone="success" message={savedBanner ? "Saved to .env." : null} />
      <FluidAlert tone="error" message={error} />

      {/* Models */}
      <section className="space-y-4">
        <h2 className="font-serif text-base font-semibold text-ink">Models</h2>
        <div className="surface-card space-y-4 rounded-xl p-5">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <label className="mb-1 block text-xs text-muted">Language</label>
              <select
                value={settings.default_language}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    default_language: e.target.value as "en" | "zh" | "bilingual",
                  })
                }
                className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 text-xs text-ink"
              >
                <option value="en">English</option>
                <option value="zh">Chinese</option>
                <option value="bilingual">Bilingual</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs text-muted">Writer</label>
              <input
                type="text"
                value={settings.writer_model}
                onChange={(e) => setSettings({ ...settings, writer_model: e.target.value })}
                className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-muted">Visual QA</label>
              <input
                type="text"
                value={settings.vlm_qa_model}
                onChange={(e) => setSettings({ ...settings, vlm_qa_model: e.target.value })}
                className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs text-muted">OpenAI Reviewer</label>
              <input
                type="text"
                value={settings.reviewer_gpt_model}
                onChange={(e) =>
                  setSettings({ ...settings, reviewer_gpt_model: e.target.value })
                }
                className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-muted">Anthropic Reviewer</label>
              <input
                type="text"
                value={settings.reviewer_claude_model}
                onChange={(e) =>
                  setSettings({ ...settings, reviewer_claude_model: e.target.value })
                }
                className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
          </div>

          {/* Progressive disclosure for per-dimension routing & custom endpoints */}
          <details className="border-t border-hairline pt-3">
            <summary className="flex cursor-pointer list-none items-center gap-1.5 text-xs font-medium text-muted hover:text-ink">
              <ChevronDown className="h-3.5 w-3.5" />
              Per-dimension routing &amp; base URLs
            </summary>
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {(
                [
                  ["r1_terminology_model", "R1 Alignment"],
                  ["r2_logic_model", "R2 Logic"],
                  ["r3_cohesion_model", "R3 Cohesion"],
                  ["r4_de_ai_model", "R4 De-AI"],
                  ["arbitrator_model", "Arbitrator"],
                ] as const
              ).map(([field, label]) => (
                <div key={field}>
                  <label className="mb-1 block text-[11px] text-muted">{label}</label>
                  <input
                    type="text"
                    value={settings[field]}
                    onChange={(e) => setSettings({ ...settings, [field]: e.target.value })}
                    className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
                  />
                </div>
              ))}
            </div>
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-[11px] text-muted">Gemini URL</label>
                <input
                  type="text"
                  placeholder="Default"
                  value={settings.gemini_base_url}
                  onChange={(e) => setSettings({ ...settings, gemini_base_url: e.target.value })}
                  className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-muted">OpenAI URL</label>
                <input
                  type="text"
                  placeholder="https://api.openai.com/v1"
                  value={settings.openai_base_url}
                  onChange={(e) => setSettings({ ...settings, openai_base_url: e.target.value })}
                  className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-muted">Anthropic URL</label>
                <input
                  type="text"
                  placeholder="https://api.anthropic.com"
                  value={settings.anthropic_base_url}
                  onChange={(e) =>
                    setSettings({ ...settings, anthropic_base_url: e.target.value })
                  }
                  className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
                />
              </div>
            </div>
          </details>
        </div>
      </section>

      {/* API Keys */}
      <section className="space-y-3">
        <h2 className="font-serif text-base font-semibold text-ink">API Keys</h2>
        <div className="surface-card divide-y divide-black/[0.06] rounded-xl">
          {[...MODEL_SECRETS, ...PIPELINE_SECRETS].map((spec) => {
            const status = settings.secrets[spec.key];
            const probe = testResults[spec.key];
            return (
              <div key={spec.key} className="px-4 py-2.5">
                <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                  <div className="flex items-center gap-2.5">
                    <span className="text-xs font-medium text-ink">{spec.label}</span>
                    {status?.is_set && (
                      <span className="font-mono text-[11px] text-emerald-800">
                        {status.masked}
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-1.5">
                    <input
                      type="password"
                      value={secretInputs[spec.key] || ""}
                      onChange={(e) =>
                        setSecretInputs({ ...secretInputs, [spec.key]: e.target.value })
                      }
                      placeholder={status?.is_set ? "Replace key" : "Paste key"}
                      className="w-56 rounded-lg border border-hairline bg-paper px-2.5 py-1 font-mono text-xs text-ink focus:border-accent focus:bg-white"
                    />
                    {status?.is_set && (
                      <button
                        type="button"
                        onClick={() => handleClearSecret(spec.key)}
                        aria-label={`Clear ${spec.label} key`}
                        className="rounded-md p-1.5 text-muted hover:bg-red-50 hover:text-red-600"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>
                {probe && probe.status !== "unset" && (
                  <div
                    className={`tabular mt-1 font-mono text-[11px] ${
                      probe.status === "ok" ? "text-emerald-800" : "text-red-700"
                    }`}
                  >
                    {probe.detail} · {probe.latency_ms}ms
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>

      {/* Engines & Paths */}
      <section className="space-y-3">
        <h2 className="font-serif text-base font-semibold text-ink">Engines &amp; Access</h2>
        <div className="surface-card grid grid-cols-1 gap-4 rounded-xl p-5 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs text-muted">OCR Engine</label>
            <select
              value={settings.ocr_provider}
              onChange={(e) => setSettings({ ...settings, ocr_provider: e.target.value })}
              className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 text-xs text-ink"
            >
              <option value="mineru_api">MinerU Cloud v4</option>
              <option value="mistral_ocr">Mistral OCR</option>
              <option value="pymupdf_local">PyMuPDF Local</option>
              <option value="docling_cpu">Docling CPU</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-muted">Reader Engine</label>
            <select
              value={settings.reader_engine}
              onChange={(e) => setSettings({ ...settings, reader_engine: e.target.value })}
              className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 text-xs text-ink"
            >
              <option value="notebooklm_bridge">NotebookLM Bridge</option>
              <option value="cloud_rag">Cloud RAG</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-muted">Unpaywall Email</label>
            <input
              type="email"
              value={settings.unpaywall_email}
              onChange={(e) => setSettings({ ...settings, unpaywall_email: e.target.value })}
              placeholder="you@university.edu"
              className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 text-xs text-ink"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-muted">AgentFigureGallery Path</label>
            <input
              type="text"
              value={settings.agent_figure_gallery_root}
              onChange={(e) =>
                setSettings({ ...settings, agent_figure_gallery_root: e.target.value })
              }
              className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
            />
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-muted">Access Token</label>
            <input
              type="password"
              value={browserToken}
              onChange={(e) => setBrowserToken(e.target.value)}
              placeholder="Only if STUDIO_ACCESS_TOKEN is set on server"
              className="w-full rounded-lg border border-hairline bg-paper px-2.5 py-1.5 font-mono text-xs text-ink"
            />
          </div>
        </div>
      </section>
    </form>
  );
}
