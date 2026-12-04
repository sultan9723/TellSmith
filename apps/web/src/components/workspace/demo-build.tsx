"use client";

import { AnimatePresence, motion } from "framer-motion";
import { IconCheck, IconCircle, IconSpinner } from "@/components/ui/icons";
import { SAMPLE_CASES, type BuildPhase } from "./demo-story";

type RowState = "pending" | "running" | "done";

function Row({ label, state }: { label: string; state: RowState }) {
  return (
    <li style={{ display: "flex", alignItems: "center", gap: 10, minHeight: 28, fontSize: 13, lineHeight: "20px" }}
      aria-label={`${label}: ${state === "done" ? "passed" : state === "running" ? "running" : "waiting"}`}>
      <span style={{ width: 18, height: 18, display: "inline-flex", alignItems: "center", justifyContent: "center", flexShrink: 0 }}>
        {state === "done" ? (
          <motion.span key="done" initial={{ scale: 0.4, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={{ type: "spring", stiffness: 520, damping: 22 }}
            style={{ display: "inline-flex", width: 18, height: 18, borderRadius: 999, background: "var(--success)", color: "#fff", alignItems: "center", justifyContent: "center" }}>
            <IconCheck size={11} />
          </motion.span>
        ) : state === "running" ? (
          <IconSpinner size={16} style={{ color: "var(--accent)" }} />
        ) : (
          <IconCircle size={16} style={{ color: "var(--gray-300)" }} />
        )}
      </span>
      <span style={{ color: state === "pending" ? "var(--gray-600)" : "var(--gray-900)", transition: "color .2s" }}>{label}</span>
    </li>
  );
}

/**
 * The build and test run shown after "Send to build": compile the approved
 * requirements, then run each sample case. Sample cases only; nothing runs on real data.
 */
export function BuildRun({ phase, cases, requirements }: { phase: BuildPhase; cases: number; requirements: number }) {
  const visible = phase !== "idle" && phase !== "ready";
  const compiled = phase === "testing" || phase === "passed";
  const passed = phase === "passed";
  const title = passed ? "Build passed" : phase === "compiling" ? "Compiling the automation" : "Running sample cases";
  return (
    <AnimatePresence initial={false}>
      {visible && (
        <motion.section
          key="run" aria-label="Build and test run" aria-live="polite"
          initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }}
          transition={{ duration: 0.38, ease: [0.22, 1, 0.36, 1] }} style={{ overflow: "hidden", flexShrink: 0 }}
        >
          <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12, padding: 16, borderColor: passed ? "var(--success)" : undefined, transition: "border-color .3s" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span style={{ fontSize: 13, fontWeight: 600 }}>{title}</span>
              <span className={`badge ${passed ? "badge-success" : "badge-neutral"}`} style={{ marginLeft: "auto" }}>
                {passed ? `${SAMPLE_CASES.length} of ${SAMPLE_CASES.length} passed` : phase === "compiling" ? "Compiling" : `${cases} of ${SAMPLE_CASES.length}`}
              </span>
            </div>
            <div style={{ height: 4, borderRadius: 999, background: "var(--gray-100)", overflow: "hidden" }} aria-hidden>
              <motion.div
                style={{ height: "100%", background: passed ? "var(--success)" : "var(--accent)", transformOrigin: "left center" }}
                initial={false}
                animate={{ scaleX: passed ? 1 : compiled ? 0.1 + (cases / SAMPLE_CASES.length) * 0.9 : 0.06 }}
                transition={{ duration: 0.45, ease: "easeOut" }}
              />
            </div>
            <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column" }}>
              <Row label={`Compile ${requirements} approved requirements`} state={compiled ? "done" : "running"} />
              {SAMPLE_CASES.map((label, index) => (
                <Row key={label} label={label} state={!compiled ? "pending" : index < cases ? "done" : index === cases ? "running" : "pending"} />
              ))}
            </ul>
            <p className="btn-hint">Sample cases for this call. Nothing here runs on real data.</p>
          </div>
        </motion.section>
      )}
    </AnimatePresence>
  );
}
