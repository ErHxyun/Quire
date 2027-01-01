"use client";

import { useEffect, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { X } from "lucide-react";
import type { ProjectCreatePayload } from "@/lib/types";
import { SPRING } from "./FluidPrimitives";

const VENUE_PRESETS = [
  "Elsevier Journal (elsarticle — Smart Health)",
  "ACM sigconf (acmart)",
  "ACM CHI / SIGGRAPH (acmart)",
  "IEEE Conference (IEEEtran)",
  "IEEE Transactions (IEEEtran)",
  "NeurIPS",
  "ICLR / ICML",
  "CVPR / ICCV",
  "Nature / Springer",
  "Custom Template",
];

interface NewProjectModalProps {
  open: boolean;
  onClose: () => void;
  onCreate: (payload: ProjectCreatePayload) => Promise<void>;
}

export function NewProjectModal({ open, onClose, onCreate }: NewProjectModalProps) {
  const reduced = useReducedMotion();
  const [title, setTitle] = useState("");
  const [topic, setTopic] = useState("");
  const [venueTemplate, setVenueTemplate] = useState(VENUE_PRESETS[0]);
  const [language, setLanguage] = useState<"en" | "zh" | "bilingual">("en");
  const [description, setDescription] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await onCreate({
        title: title.trim(),
        topic: topic.trim(),
        venue_template: venueTemplate,
        language,
        description: description.trim(),
      });
      setTitle("");
      setTopic("");
      setDescription("");
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create project.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          key="new-project-scrim"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={reduced ? { duration: 0.1 } : { duration: 0.18 }}
          onPointerDown={(e) => {
            if (e.target === e.currentTarget) onClose();
          }}
          className="fixed inset-0 z-50 flex items-center justify-center bg-ink/25 p-4 backdrop-blur-[4px]"
        >
          <motion.div
            key="new-project-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="new-project-title"
            initial={
              reduced
                ? { opacity: 0 }
                : { opacity: 0, scale: 0.95, y: 10, filter: "blur(8px)" }
            }
            animate={
              reduced
                ? { opacity: 1 }
                : { opacity: 1, scale: 1, y: 0, filter: "blur(0px)" }
            }
            exit={
              reduced
                ? { opacity: 0 }
                : { opacity: 0, scale: 0.95, y: 10, filter: "blur(8px)" }
            }
            transition={reduced ? { duration: 0.12 } : SPRING.materialize}
            className="w-full max-w-md rounded-2xl bg-white shadow-apple-modal"
          >
            <div className="flex items-center justify-between border-b border-black/[0.06] px-5 py-3.5">
              <h2
                id="new-project-title"
                className="font-serif text-lg font-semibold text-ink"
              >
                New Project
              </h2>
              <button
                type="button"
                onClick={onClose}
                aria-label="Close"
                className="rounded-full p-1 text-muted transition-colors hover:bg-black/[0.05] hover:text-ink"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4 p-5">
              <div>
                <label className="mb-1 block text-xs font-medium text-ink">Title</label>
                <input
                  type="text"
                  required
                  autoFocus
                  minLength={2}
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="Cross-Modal Retrieval for Scientific Figures"
                  className="w-full rounded-lg border border-hairline bg-paper px-3 py-2 text-sm text-ink outline-none transition-colors focus:border-accent focus:bg-white"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-ink">Topic</label>
                <input
                  type="text"
                  required
                  minLength={2}
                  value={topic}
                  onChange={(e) => setTopic(e.target.value)}
                  placeholder="multi-agent review, scientific plotting, LaTeX"
                  className="w-full rounded-lg border border-hairline bg-paper px-3 py-2 text-sm text-ink outline-none transition-colors focus:border-accent focus:bg-white"
                />
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-medium text-ink">Template</label>
                  <select
                    value={venueTemplate}
                    onChange={(e) => setVenueTemplate(e.target.value)}
                    className="w-full rounded-lg border border-hairline bg-paper px-3 py-2 text-xs text-ink outline-none transition-colors focus:border-accent focus:bg-white"
                  >
                    {VENUE_PRESETS.map((v) => (
                      <option key={v} value={v}>
                        {v}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-xs font-medium text-ink">Language</label>
                  <select
                    value={language}
                    onChange={(e) =>
                      setLanguage(e.target.value as "en" | "zh" | "bilingual")
                    }
                    className="w-full rounded-lg border border-hairline bg-paper px-3 py-2 text-xs text-ink outline-none transition-colors focus:border-accent focus:bg-white"
                  >
                    <option value="en">English</option>
                    <option value="zh">Chinese</option>
                    <option value="bilingual">Bilingual</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-ink">Notes</label>
                <textarea
                  rows={2}
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Optional scope or deadline"
                  className="w-full rounded-lg border border-hairline bg-paper px-3 py-2 text-xs text-ink outline-none transition-colors focus:border-accent focus:bg-white"
                />
              </div>

              {error && (
                <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
                  {error}
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-lg border border-hairline px-3.5 py-1.5 text-xs font-medium text-muted transition-colors hover:bg-rail"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submitting}
                  className="rounded-lg bg-ink px-4 py-1.5 text-xs font-medium text-white transition-colors hover:bg-stone-800 disabled:opacity-50"
                >
                  {submitting ? "Creating..." : "Create"}
                </button>
              </div>
            </form>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
