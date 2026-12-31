"use client";

import { useEffect, useRef, useState } from "react";
import {
  animate,
  motion,
  useMotionValue,
  useReducedMotion,
  type AnimationPlaybackControls,
} from "motion/react";
import { Activity, ChevronDown, ChevronUp, Terminal } from "lucide-react";
import type { PipelineEvent } from "@/lib/types";
import {
  nearestDetent,
  projectMomentum,
  rubberBand,
  SPRING,
} from "./FluidPrimitives";

const DETENT_COLLAPSED = 36;
const DETENT_HALF = 220;
const DETENT_TALL = 420;
const DETENTS = [DETENT_COLLAPSED, DETENT_HALF, DETENT_TALL] as const;
const DRAG_HYSTERESIS_PX = 8;

const DETENT_LABELS: Record<number, string> = {
  [DETENT_COLLAPSED]: "Collapsed",
  [DETENT_HALF]: "Standard",
  [DETENT_TALL]: "Expanded",
};

interface LiveLogDrawerProps {
  events: PipelineEvent[];
  connected: boolean;
  expanded: boolean;
  onExpandedChange: (expanded: boolean) => void;
  onPing?: () => void;
  pinging?: boolean;
}

const LEVEL_STYLES: Record<string, string> = {
  info: "text-accent-ink bg-accent-soft",
  success: "text-emerald-900 bg-emerald-50",
  warning: "text-amber-900 bg-amber-50",
  error: "text-red-800 bg-red-50",
};

export function LiveLogDrawer({
  events,
  connected,
  expanded,
  onExpandedChange,
  onPing,
  pinging,
}: LiveLogDrawerProps) {
  const reduced = useReducedMotion();
  const bottomRef = useRef<HTMLDivElement>(null);
  const height = useMotionValue(expanded ? DETENT_HALF : DETENT_COLLAPSED);
  const animRef = useRef<AnimationPlaybackControls | null>(null);

  const [dragging, setDragging] = useState(false);
  const [projectedDetent, setProjectedDetent] = useState<number>(
    expanded ? DETENT_HALF : DETENT_COLLAPSED
  );

  // Gesture state kept in refs to kill input-path latency
  const gestureRef = useRef<{
    pointerId: number;
    startY: number;
    startHeight: number;
    moved: boolean;
    samples: Array<{ y: number; t: number }>;
  } | null>(null);

  const animateToDetent = (target: number, releaseVelocity = 0) => {
    animRef.current?.stop();
    setProjectedDetent(target);
    onExpandedChange(target > DETENT_COLLAPSED);

    if (reduced) {
      height.set(target);
      return;
    }

    // Critically damped by default; subtle bounce only when gesture carried momentum
    const carriedMomentum = Math.abs(releaseVelocity) > 260;
    animRef.current = animate(height, target, {
      type: "spring",
      bounce: carriedMomentum ? 0.16 : 0,
      visualDuration: carriedMomentum ? SPRING.sheet.visualDuration : 0.3,
      velocity: releaseVelocity,
    });
  };

  // Sync external expanded toggles (e.g. Ping opens drawer)
  useEffect(() => {
    if (gestureRef.current) return;
    const current = height.get();
    if (expanded && current <= DETENT_COLLAPSED + 4) {
      animateToDetent(DETENT_HALF, 0);
    } else if (!expanded && current > DETENT_COLLAPSED + 4) {
      animateToDetent(DETENT_COLLAPSED, 0);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [expanded]);

  useEffect(() => {
    if (expanded) {
      bottomRef.current?.scrollIntoView({ behavior: reduced ? "auto" : "smooth" });
    }
  }, [events.length, expanded, reduced]);

  function handlePointerDown(e: React.PointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return;
    // Interrupt any in-flight spring immediately from its live presentation value
    animRef.current?.stop();
    e.currentTarget.setPointerCapture(e.pointerId);
    const now = performance.now();
    gestureRef.current = {
      pointerId: e.pointerId,
      startY: e.clientY,
      startHeight: height.get(),
      moved: false,
      samples: [{ y: e.clientY, t: now }],
    };
  }

  function handlePointerMove(e: React.PointerEvent<HTMLDivElement>) {
    const g = gestureRef.current;
    if (!g || g.pointerId !== e.pointerId) return;

    const deltaY = g.startY - e.clientY; // dragging up increases sheet height
    if (!g.moved && Math.abs(deltaY) < DRAG_HYSTERESIS_PX) {
      return;
    }

    if (!g.moved) {
      g.moved = true;
      setDragging(true);
    }

    const now = performance.now();
    g.samples.push({ y: e.clientY, t: now });
    // Keep only recent 90ms window for crisp velocity estimation
    while (g.samples.length > 2 && now - g.samples[0].t > 90) {
      g.samples.shift();
    }

    const rawHeight = g.startHeight + deltaY;
    let nextHeight = rawHeight;
    if (rawHeight < DETENT_COLLAPSED) {
      nextHeight =
        DETENT_COLLAPSED + rubberBand(rawHeight - DETENT_COLLAPSED, 110);
    } else if (rawHeight > DETENT_TALL) {
      nextHeight = DETENT_TALL + rubberBand(rawHeight - DETENT_TALL, 140);
    }

    height.set(nextHeight);

    // Mid-flight outcome hint: project velocity to preview target detent
    const first = g.samples[0];
    const dt = Math.max(now - first.t, 16);
    const velocity = ((first.y - e.clientY) / dt) * 1000;
    const projected = nextHeight + projectMomentum(velocity, 0.994);
    setProjectedDetent(nearestDetent(projected, DETENTS));
  }

  function finishGesture(e: React.PointerEvent<HTMLDivElement>) {
    const g = gestureRef.current;
    if (!g || g.pointerId !== e.pointerId) return;
    gestureRef.current = null;
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }
    setDragging(false);

    if (!g.moved) {
      // Pure tap without crossing hysteresis -> crisp toggle
      const next = height.get() > DETENT_COLLAPSED + 20 ? DETENT_COLLAPSED : DETENT_HALF;
      animateToDetent(next, 0);
      return;
    }

    const now = performance.now();
    const first = g.samples[0];
    const dt = Math.max(now - first.t, 16);
    // Upward drag = positive height velocity (px/s)
    const velocity = ((first.y - e.clientY) / dt) * 1000;
    const current = height.get();
    const projected = current + projectMomentum(velocity, 0.995);
    const target = nearestDetent(projected, DETENTS);
    animateToDetent(target, velocity);
  }

  function handleToggleButton() {
    const next = height.get() > DETENT_COLLAPSED + 20 ? DETENT_COLLAPSED : DETENT_HALF;
    animateToDetent(next, 0);
  }

  return (
    <motion.div
      style={{ height }}
      className="material-sheet relative z-20 flex shrink-0 flex-col overflow-hidden shadow-apple-sheet will-change-transform"
    >
      {/* Direct-Manipulation Grip Bar */}
      <div
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={finishGesture}
        onPointerCancel={finishGesture}
        className={`relative flex h-9 shrink-0 select-none items-center justify-between px-4 text-xs ${
          dragging ? "cursor-grabbing" : "cursor-grab"
        }`}
      >
        {/* Center Apple Grab Pill + Mid-Flight Target Hint */}
        <div className="pointer-events-none absolute inset-x-0 top-1 flex flex-col items-center">
          <span
            className={`h-1 w-9 rounded-full transition-colors duration-150 ${
              dragging ? "bg-ink/45" : "bg-ink/18"
            }`}
          />
        </div>

        <div className="flex items-center gap-2 text-muted">
          <Terminal className="h-3.5 w-3.5" />
          <span className="font-medium text-ink">Logs</span>
          <span
            className={`h-1.5 w-1.5 rounded-full ${
              connected ? "bg-emerald-600" : "bg-stone-300"
            }`}
            title={connected ? "Connected" : "Idle"}
          />
          <span className="tabular font-mono text-[11px] text-subtle">
            {events.length}
          </span>
          {dragging && (
            <span className="rounded-full bg-accent-soft px-2 py-0.2 text-[10px] font-medium text-accent-ink">
              {DETENT_LABELS[projectedDetent]}
            </span>
          )}
        </div>

        <div
          className="flex items-center gap-1.5"
          onPointerDown={(e) => e.stopPropagation()}
        >
          {onPing && (
            <button
              type="button"
              onClick={onPing}
              disabled={pinging}
              className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] text-muted transition-colors hover:bg-black/[0.05] hover:text-ink disabled:opacity-50"
            >
              <Activity className="h-3 w-3" />
              {pinging ? "Pinging..." : "Ping"}
            </button>
          )}
          <button
            type="button"
            onClick={handleToggleButton}
            aria-label={expanded ? "Collapse logs" : "Expand logs"}
            className="rounded-md p-1 text-muted transition-colors hover:bg-black/[0.05] hover:text-ink"
          >
            {expanded ? (
              <ChevronDown className="h-3.5 w-3.5" />
            ) : (
              <ChevronUp className="h-3.5 w-3.5" />
            )}
          </button>
        </div>
      </div>

      {/* Scrollable Log Feed */}
      <div className="min-h-0 flex-1 overflow-y-auto border-t border-black/[0.06] bg-paper/75 px-4 py-2 font-mono text-[11px]">
        {events.length === 0 ? (
          <div className="py-6 text-center text-subtle">No events yet.</div>
        ) : (
          <div className="space-y-1">
            {events.map((ev) => (
              <div key={ev.id} className="flex items-start gap-2.5 leading-relaxed">
                <span className="tabular shrink-0 text-subtle">
                  {new Date(ev.timestamp).toLocaleTimeString()}
                </span>
                <span
                  className={`shrink-0 rounded px-1.5 py-0.2 ${
                    LEVEL_STYLES[ev.level] || LEVEL_STYLES.info
                  }`}
                >
                  {ev.stage}
                </span>
                <span className="text-ink">{ev.message}</span>
              </div>
            ))}
            <div ref={bottomRef} />
          </div>
        )}
      </div>
    </motion.div>
  );
}
