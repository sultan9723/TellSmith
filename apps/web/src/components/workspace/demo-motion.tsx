"use client";

import { motion, useReducedMotion } from "framer-motion";
import { IconPlay } from "@/components/ui/icons";

/** A spoken line that fades in word by word, the way a live transcript arrives. */
export function StreamedText({ text }: { text: string }) {
  const reduce = useReducedMotion();
  if (reduce) return <span>{text}</span>;
  const words = text.split(" ");
  return (
    <span>
      {words.map((word, index) => (
        <motion.span
          key={index}
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: 0.22, delay: Math.min(index * 0.035, 0.7) }}
        >
          {word}{index < words.length - 1 ? " " : ""}
        </motion.span>
      ))}
    </span>
  );
}

const PauseIcon = () => (
  <svg width={14} height={14} viewBox="0 0 24 24" fill="currentColor" aria-hidden><rect x="6" y="5" width="4" height="14" rx="1" /><rect x="14" y="5" width="4" height="14" rx="1" /></svg>
);
const ReplayIcon = () => (
  <svg width={14} height={14} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.2} strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d="M3 12a9 9 0 1 0 3-6.7M3 4v5h5" /></svg>
);

export type PlayerMode = "running" | "paused" | "done" | "manual";

/** Play, pause, replay and skip for the sample call. Shown in the top bar. */
export function PlayerControls({ mode, onPlay, onPause, onReplay, onSkip }: {
  mode: PlayerMode; onPlay: () => void; onPause: () => void; onReplay: () => void; onSkip: () => void;
}) {
  const main =
    mode === "running" ? { label: "Pause", icon: <PauseIcon />, onClick: onPause }
    : mode === "paused" ? { label: "Play", icon: <IconPlay size={13} />, onClick: onPlay }
    : { label: "Replay", icon: <ReplayIcon />, onClick: onReplay };
  return (
    <div role="group" aria-label="Sample call playback" style={{ display: "flex", alignItems: "center", gap: 4 }}>
      {mode === "manual" && <span className="cap" style={{ marginRight: 4 }}>You’re in control</span>}
      <button type="button" className="btn btn-secondary btn-sm" onClick={main.onClick}>{main.icon}{main.label}</button>
      {(mode === "running" || mode === "paused") && <button type="button" className="btn btn-ghost btn-sm" onClick={onSkip}>Skip to end</button>}
    </div>
  );
}

/** A thin line along the bottom of the top bar showing how far the call has played. */
export function ProgressLine({ fraction }: { fraction: number }) {
  return (
    <div aria-hidden style={{ position: "absolute", left: 0, right: 0, bottom: -1, height: 2, background: "transparent", pointerEvents: "none" }}>
      <motion.div
        style={{ height: "100%", background: "var(--accent)", transformOrigin: "left center" }}
        initial={false}
        animate={{ scaleX: Math.max(0, Math.min(1, fraction)) }}
        transition={{ duration: 0.4, ease: "easeOut" }}
      />
    </div>
  );
}
