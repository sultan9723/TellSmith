"use client";

import { AnimatePresence, motion } from "framer-motion";
import { IconCheck, IconCircle, IconSpinner } from "@/components/ui/icons";
import { SAMPLE_CASES, type BuildPhase } from "./demo-story";

type RowState = "pending" | "running" | "done";

/** What each sample case fed in and what came out, shown once the build has passed. */
const CASE_RESULTS = [
  { input: "$740 refund, retail account", result: "Held. Nothing is paid. Added to finance’s daily digest." },
  { input: "$320 refund, retail account", result: "Issued the same day. No hold." },
  { input: "$900 refund, wholesale account", result: "Skips the hold and follows the separate wholesale process." },
  { input: "Two refunds held before the digest", result: "One message to finance listing both." },
  { input: "A held refund, no decision after 24 hours", result: "Sent directly to Priya Shah." },
] as const;

function Row({ label, state, detail }: { label: string; state: RowState; detail?: { input: string; result: string } }) {
  return (
    <li style={{ display: "flex", alignItems: detail ? "flex-start" : "center", gap: 10, minHeight: 28, paddingTop: detail ? 4 : 0, fontSize: 13, lineHeight: "20px" }}
      aria-label={`${label}: ${state === "done" ? "passed" : state === "running" ? "running" : "waiting"}`}>
      <span style={{ width: 18, height: 18, display: "inline-flex", alignItems: "center", justifyContent: "center", flexShrink: 0, marginTop: detail ? 1 : 0 }}>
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
      <span style={{ display: "flex", flexDirection: "column", minWidth: 0 }}>
        <span style={{ color: state === "pending" ? "var(--gray-600)" : "var(--gray-900)", transition: "color .2s" }}>{label}</span>
        {detail && state === "done" && (
          <motion.span initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.25 }}
            style={{ fontSize: 12, lineHeight: "18px", color: "var(--gray-700)", paddingBottom: 4 }}>
            {detail.input} → {detail.result}
          </motion.span>
        )}
      </span>
    </li>
  );
}

/* ---------------- The built workflow, drawn like an n8n canvas ---------------- */

type Kind = "trigger" | "logic" | "action";
const KIND_COLOR: Record<Kind, string> = { trigger: "var(--accent)", logic: "var(--warning)", action: "var(--success)" };
type FlowNode = { x: number; y: number; w: number; title: string; sub: string; kind: Kind };

const NODE_H = 48;
const NODES: FlowNode[] = [
  { x: 80, y: 0, w: 200, title: "Every hour", sub: "Schedule trigger", kind: "trigger" },
  { x: 80, y: 72, w: 200, title: "Read support inbox", sub: "New refund requests", kind: "action" },
  { x: 80, y: 144, w: 200, title: "Not a wholesale account?", sub: "IF", kind: "logic" },
  { x: 80, y: 216, w: 200, title: "Amount over $500?", sub: "IF", kind: "logic" },
  { x: 8, y: 308, w: 164, title: "Hold the refund", sub: "Nothing is paid", kind: "action" },
  { x: 8, y: 380, w: 164, title: "Add to daily digest", sub: "One message to finance", kind: "action" },
  { x: 8, y: 452, w: 164, title: "Wait 24 hours", sub: "Then notify finance lead", kind: "action" },
  { x: 8, y: 524, w: 164, title: "Record in finance sheet", sub: "One row per held refund", kind: "action" },
  { x: 188, y: 308, w: 164, title: "Issue refund today", sub: "As it works now", kind: "action" },
];
/** Edges as [from node, to node, path, optional label]. Drawn in order after their source node appears. */
const EDGES: [number, number, string, string?][] = [
  [0, 1, "M180 48 V72"],
  [1, 2, "M180 120 V144"],
  [2, 3, "M180 192 V216"],
  [3, 4, "M180 264 C180 292 90 280 90 308", "true"],
  [3, 8, "M180 264 C180 292 270 280 270 308", "false"],
  [4, 5, "M90 356 V380"],
  [5, 6, "M90 428 V452"],
  [6, 7, "M90 500 V524"],
];
const STEP = 0.16;

/** A sample of the finished automation. Drawn from this call, not a live n8n instance. */
function WorkflowPreview() {
  return (
    <motion.div id="demo-workflow" key="workflow" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35, delay: 0.2 }}
      style={{ display: "flex", flexDirection: "column", gap: 8, paddingTop: 12, borderTop: "1px solid var(--gray-200)" }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <span style={{ fontSize: 13, fontWeight: 600 }}>Planned workflow (preview)</span>
        <span className="badge badge-neutral" style={{ marginLeft: "auto" }}>n8n · Refund approvals</span>
      </div>
      <div style={{ borderRadius: 8, background: "var(--gray-50)", border: "1px solid var(--gray-200)", padding: 12,
        backgroundImage: "radial-gradient(var(--gray-300) 1px, transparent 1px)", backgroundSize: "14px 14px" }}>
        <svg viewBox="0 0 360 580" width="100%" role="img" style={{ display: "block", fontFamily: "inherit" }}
          aria-label="The built workflow. Every hour it reads the support inbox and skips wholesale accounts. Refunds over $500 are held, added to the daily digest, escalated after 24 hours and recorded in the finance sheet. Other refunds are issued the same day.">
          {EDGES.map(([from, , d, label], index) => (
            <g key={d}>
              <motion.path d={d} fill="none" stroke="var(--gray-400)" strokeWidth={1.6} strokeLinecap="round"
                initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.3, delay: 0.5 + from * STEP + 0.1 + (index > 3 ? 0 : 0) }} />
              {label && (
                <motion.text x={label === "true" ? 120 : 240} y={290} fontSize={10} fill="var(--gray-700)" textAnchor="middle"
                  initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.5 + from * STEP + 0.3 }}>{label}</motion.text>
              )}
            </g>
          ))}
          <motion.g initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.5 + 2 * STEP + 0.3 }}>
            <path d="M280 168 H306" stroke="var(--gray-400)" strokeWidth={1.6} strokeLinecap="round" fill="none" strokeDasharray="3 3" />
            <rect x={306} y={156} width={50} height={24} rx={12} fill="var(--surface)" stroke="var(--gray-300)" />
            <text x={331} y={171} fontSize={10} fill="var(--gray-700)" textAnchor="middle">wholesale</text>
          </motion.g>
          {NODES.map((n, index) => (
            <motion.g key={n.title} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.3, delay: 0.5 + index * STEP }}>
              <rect x={n.x} y={n.y} width={n.w} height={NODE_H} rx={8} fill="var(--surface)" stroke="var(--gray-300)" />
              <rect x={n.x} y={n.y + 8} width={4} height={NODE_H - 16} rx={2} fill={KIND_COLOR[n.kind]} />
              <text x={n.x + 16} y={n.y + 21} fontSize={12.5} fontWeight={600} fill="var(--gray-900)">{n.title}</text>
              <text x={n.x + 16} y={n.y + 37} fontSize={11} fill="var(--gray-700)">{n.sub}</text>
            </motion.g>
          ))}
        </svg>
      </div>
      <p className="btn-hint">A sample drawn from this call, in the style of an n8n canvas. It is not a live n8n instance.</p>
    </motion.div>
  );
}

/**
 * The build and test run shown after "Send to build": compile the approved
 * requirements, run each sample case, then show the workflow that was built.
 * Sample cases only; nothing runs on real data.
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
                <Row key={label} label={label} detail={passed ? CASE_RESULTS[index] : undefined}
                  state={!compiled ? "pending" : index < cases ? "done" : index === cases ? "running" : "pending"} />
              ))}
            </ul>
            {passed && <WorkflowPreview />}
            <p className="btn-hint">Sample cases for this call. Nothing here runs on real data.</p>
          </div>
        </motion.section>
      )}
    </AnimatePresence>
  );
}
