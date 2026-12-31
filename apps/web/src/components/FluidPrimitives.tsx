"use client";

import { AnimatePresence, motion, useReducedMotion } from "motion/react";

/**
 * Apple Fluid Interfaces spring presets (web-translated).
 * - move: critically damped (no bounce), response ~0.38s
 * - sheet: slight momentum bounce (~0.82 damping), response ~0.32s
 * - snappy: critically damped fast tracking for tabs / thumbs
 * - materialize: crisp blur + scale entry/exit along same spatial path
 */
export const SPRING = {
  move: { type: "spring" as const, bounce: 0, visualDuration: 0.38 },
  sheet: { type: "spring" as const, bounce: 0.14, visualDuration: 0.32 },
  snappy: { type: "spring" as const, bounce: 0, visualDuration: 0.24 },
  materialize: { type: "spring" as const, bounce: 0.06, visualDuration: 0.28 },
};

/**
 * Authentic iOS UIScrollView rubber-band resistance curve.
 * Prevents hard stops past edges by compressing over-drag asymptotically.
 */
export function rubberBand(
  overshoot: number,
  dimension: number,
  constant = 0.55
): number {
  const abs = Math.abs(overshoot);
  if (abs === 0 || dimension <= 0) return 0;
  const damped = (abs * constant * dimension) / (dimension + constant * abs);
  return overshoot < 0 ? -damped : damped;
}

/**
 * Exponential momentum projection (Apple WWDC18 Designing Fluid Interfaces).
 * Projects resting offset from release velocity (px/s) using decay rate d per ms.
 */
export function projectMomentum(
  velocityPxPerSec: number,
  decelerationRate = 0.996
): number {
  const vPerMs = velocityPxPerSec / 1000;
  return (vPerMs * decelerationRate) / (1 - decelerationRate);
}

/**
 * Picks the detent closest to the projected resting position.
 */
export function nearestDetent(
  projectedValue: number,
  detents: readonly number[]
): number {
  let best = detents[0];
  let bestDist = Math.abs(projectedValue - best);
  for (let i = 1; i < detents.length; i++) {
    const dist = Math.abs(projectedValue - detents[i]);
    if (dist < bestDist) {
      best = detents[i];
      bestDist = dist;
    }
  }
  return best;
}

export interface FluidTabItem<T extends string> {
  id: T;
  label: string;
  count?: number;
}

interface FluidTabsProps<T extends string> {
  layoutId: string;
  items: readonly FluidTabItem<T>[];
  value: T;
  onChange: (value: T) => void;
  className?: string;
}

/**
 * Interruptible underlined tab strip with a shared-element spring hairline.
 * Clicking rapidly across tabs redirects mid-flight from current position & velocity.
 */
export function FluidTabs<T extends string>({
  layoutId,
  items,
  value,
  onChange,
  className = "",
}: FluidTabsProps<T>) {
  const reduced = useReducedMotion();

  return (
    <div role="tablist" className={`flex items-center gap-5 ${className}`}>
      {items.map((item) => {
        const active = item.id === value;
        return (
          <button
            key={item.id}
            role="tab"
            type="button"
            aria-selected={active}
            onClick={() => onChange(item.id)}
            className={`relative pb-2.5 text-xs font-medium transition-colors duration-150 ${
              active ? "text-ink" : "text-muted hover:text-ink"
            }`}
          >
            <span className="inline-flex items-center gap-1.5">
              <span>{item.label}</span>
              {item.count !== undefined && (
                <span className="tabular font-mono text-[10px] text-subtle">
                  {item.count}
                </span>
              )}
            </span>
            {active && (
              <motion.span
                layoutId={layoutId}
                transition={reduced ? { duration: 0 } : SPRING.snappy}
                className="absolute inset-x-0 -bottom-px h-[2px] rounded-full bg-ink"
              />
            )}
          </button>
        );
      })}
    </div>
  );
}

interface FluidSegmentedProps<T extends string> {
  layoutId: string;
  items: readonly { id: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
  className?: string;
}

/**
 * macOS/iOS segmented control with a solid spring-gliding tactile thumb.
 */
export function FluidSegmented<T extends string>({
  layoutId,
  items,
  value,
  onChange,
  className = "",
}: FluidSegmentedProps<T>) {
  const reduced = useReducedMotion();

  return (
    <div
      role="tablist"
      className={`inline-flex items-center rounded-lg bg-rail/90 p-0.5 text-xs ring-1 ring-inset ring-black/[0.05] ${className}`}
    >
      {items.map((item) => {
        const active = item.id === value;
        return (
          <button
            key={item.id}
            role="tab"
            type="button"
            aria-selected={active}
            onClick={() => onChange(item.id)}
            className={`relative rounded-[7px] px-2.5 py-1 text-xs font-medium transition-colors duration-150 ${
              active ? "text-ink" : "text-muted hover:text-ink"
            }`}
          >
            {active && (
              <motion.span
                layoutId={layoutId}
                transition={reduced ? { duration: 0 } : SPRING.snappy}
                className="absolute inset-0 rounded-[7px] bg-white shadow-apple-thumb"
              />
            )}
            <span className="relative z-10">{item.label}</span>
          </button>
        );
      })}
    </div>
  );
}

interface FluidAlertProps {
  tone: "success" | "error";
  message: string | null;
}

/**
 * Materializing status banner (blur + micro-scale + opacity, reversible path).
 */
export function FluidAlert({ tone, message }: FluidAlertProps) {
  const reduced = useReducedMotion();
  const styles =
    tone === "success"
      ? "border-emerald-200/80 bg-emerald-50/90 text-emerald-900"
      : "border-red-200/80 bg-red-50/90 text-red-800";

  return (
    <AnimatePresence initial={false}>
      {message && (
        <motion.div
          key={message}
          initial={
            reduced
              ? { opacity: 0 }
              : { opacity: 0, y: -4, scale: 0.99, filter: "blur(4px)" }
          }
          animate={
            reduced
              ? { opacity: 1 }
              : { opacity: 1, y: 0, scale: 1, filter: "blur(0px)" }
          }
          exit={
            reduced
              ? { opacity: 0 }
              : { opacity: 0, y: -4, scale: 0.99, filter: "blur(4px)" }
          }
          transition={reduced ? { duration: 0.12 } : SPRING.materialize}
          className={`rounded-lg border px-3 py-1.5 text-xs ${styles}`}
        >
          {message}
        </motion.div>
      )}
    </AnimatePresence>
  );
}
