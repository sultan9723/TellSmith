"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, MotionConfig, motion, useReducedMotion } from "framer-motion";
import { LogoMark, IconCheck, IconList, IconLock, IconScreen, IconSpinner, IconX } from "@/components/ui/icons";
import { EmptyState, type ReqStatus } from "@/components/ui/primitives";
import {
  DiagRow, DiagnosticsDrawer, FlowPreview, Readiness, ReqTabs, RequirementCard,
  type FlowGroup, type FlowStep,
} from "./parts";
import { PlayerControls, ProgressLine, StreamedText, type PlayerMode } from "./demo-motion";
import { useStoryPlayer } from "./demo-player";
import { BuildRun } from "./demo-build";
import { buildStepDelay, buildStory, nextBuild, type Build, type StoryState } from "./demo-story";

/*
 * A recorded sample call. Everything on this screen is local state; nothing is sent anywhere.
 * On /demo the call plays by itself (see demo-story.ts). Any click takes over: the call
 * pauses where it is and the visitor drives. On the landing page it is a frame inside the hero:
 * `ambient` plays the story on a loop while it is on screen; `still` is a frozen frame.
 */

type Person = { name: string; role: string; short: string; initials: string; you?: boolean };
const PEOPLE: Record<string, Person> = {
  dana: { name: "Dana Ortiz", role: "Client", short: "Client", initials: "DO" },
  priya: { name: "Priya Shah", role: "Client · Finance", short: "Client", initials: "PS" },
  sam: { name: "Sam Lee", role: "You", short: "You", initials: "SL", you: true },
};

const LINES = [
  { id: "l1", sp: "dana", t: "02:40", text: "Thanks for making time. Refunds are the part that keeps going wrong." },
  { id: "l2", sp: "dana", t: "02:51", text: "They all land in the support inbox, so start there. Hourly is plenty." },
  { id: "l3", sp: "sam", t: "03:30", text: "How are they handled today?" },
  { id: "l4", sp: "dana", t: "04:05", text: "Right now refunds go out the same day. Nobody checks them." },
  { id: "l5", sp: "dana", t: "04:12", text: "Anything over five hundred dollars, someone in finance needs to see it before it goes out." },
  { id: "l6", sp: "sam", t: "04:40", text: "And the smaller ones?" },
  { id: "l7", sp: "dana", t: "05:02", text: "Under five hundred, just let them go through like today." },
  { id: "l8", sp: "priya", t: "07:55", text: "I’m on the finance side, so I’ll be the one reviewing these." },
  { id: "l9", sp: "priya", t: "08:14", text: "One message a day with everything that’s waiting would be ideal. Not twenty pings." },
  { id: "l10", sp: "priya", t: "09:40", text: "If nobody has looked at one in a day, it should come to me directly." },
  { id: "l11", sp: "dana", t: "10:22", text: "We’d still want a record of every held one in the finance sheet." },
  { id: "l12", sp: "sam", t: "10:51", text: "Should customers hear about the delay when a refund is held?" },
  { id: "l13", sp: "dana", t: "11:02", text: "Let me think about that one." },
  { id: "l14", sp: "sam", t: "11:30", text: "I’m assuming wholesale accounts follow different rules?" },
];

/** Said at the very end of the story: the client confirms wholesale accounts are out. */
const FINAL_LINE = { id: "l15", sp: "priya", t: "12:40", text: "Wholesale goes through a separate process, so yes, leave those out." };
const STORY_LINES = [...LINES, FINAL_LINE];
const EVENTS = buildStory(STORY_LINES, FINAL_LINE.id);

type Req = { id: string; title: string; line: string | null; time?: string; missing?: string };
const REQS: Req[] = [
  { id: "r1", title: "Pull new refund requests from the support inbox every hour", line: "l2" },
  { id: "r2", title: "Hold refunds over $500 until finance approves them", line: "l5" },
  { id: "r3", title: "Let refunds of $500 or less go out the same day", line: "l7" },
  { id: "r4", title: "Send finance one daily digest of held refunds", line: "l9" },
  { id: "r5", title: "Escalate to the finance lead after 24 hours without a decision", line: "l10" },
  { id: "r6", title: "Record every held refund in the finance sheet", line: "l11" },
  { id: "r7", title: "Email the customer when their refund is held", line: null, time: "10:51", missing: "You asked about this at 10:51. The client said they’d think about it." },
  { id: "r8", title: "Leave wholesale accounts out of the hold", line: null, time: "11:30", missing: "You raised this at 11:30. Priya is answering now. Approve once she has said it." },
];

type ReqState = { status: ReqStatus | "dropped"; approvedText?: string; withdrawnText?: string; flagged?: boolean; prev?: ReqStatus };
const INITIAL: Record<string, ReqState> = {
  r1: { status: "approved", approvedText: "Dana Ortiz approved at 06:40" },
  r2: { status: "approved", approvedText: "Dana Ortiz approved at 06:52" },
  r3: { status: "approved", approvedText: "Dana Ortiz approved at 07:10" },
  r4: { status: "locked" },
  r5: { status: "proposed" },
  r6: { status: "proposed" },
  r7: { status: "evidence" },
  r8: { status: "evidence" },
};

const TAB_LABEL: Record<ReqStatus, string> = { proposed: "Proposed", evidence: "Needs evidence", locked: "Locked", approved: "Approved" };
const EMPTY: Record<ReqStatus, [string, string]> = {
  proposed: ["Nothing waiting for review", "New requirements appear here as the client describes what they need."],
  evidence: ["Every requirement has a quote", "Anything the client hasn’t clearly said yet lands here."],
  locked: ["Nothing locked", "Locked requirements have agreed wording and are waiting for the client’s yes."],
  approved: ["Nothing approved yet", "Approve a requirement when the client confirms it on the call."],
};

const lineById = Object.fromEntries(STORY_LINES.map(l => [l.id, l]));

/** Everything the screen shows that changes while the call plays. */
type View = {
  lines: number;
  active: string | null;
  tab: ReqStatus;
  reqs: Record<string, ReqState & { line: string | null }>;
  pressing: string | null;
  dropped: string | null;
  build: Build;
};

const STILL_VIEW: View = {
  lines: LINES.length, active: "l5", tab: "approved", pressing: null, dropped: null, build: { phase: "idle", cases: 0 },
  reqs: Object.fromEntries(REQS.map(r => [r.id, { ...INITIAL[r.id], line: r.line }])),
};

function viewFromStory(s: StoryState): View {
  const reqs: View["reqs"] = {};
  for (const [id, r] of Object.entries(s.reqs)) {
    reqs[id] = { status: r.status, line: r.line, approvedText: r.status === "approved" ? "Approved by the client on the call" : undefined };
  }
  return { lines: s.lines, active: s.active, tab: s.tab, reqs, pressing: s.pressing, dropped: s.notice, build: s.build };
}

/**
 * Scroll a column so the element sits in the middle, without moving the page.
 * The landing-page frame is scaled with a CSS transform, so measure in the column's own pixels.
 */
function centerIn(container: HTMLElement, el: HTMLElement) {
  const c = container.getBoundingClientRect();
  const e = el.getBoundingClientRect();
  const k = container.clientHeight ? c.height / container.clientHeight : 1;
  const offset = (e.top - c.top) / k - (container.clientHeight - e.height / k) / 2;
  container.scrollTo({ top: container.scrollTop + offset, behavior: "smooth" });
}

export function DemoWorkspace({ still = false, ambient = false }: { still?: boolean; ambient?: boolean }) {
  const reduce = useReducedMotion() ?? false;
  const rootRef = useRef<HTMLDivElement>(null);
  // Ambient: show the frozen frame until the hero is on screen, then play the call on a loop while it stays visible.
  const [visible, setVisible] = useState(false);
  const [started, setStarted] = useState(false);
  useEffect(() => {
    if (!ambient || !rootRef.current) return;
    const observer = new IntersectionObserver(([entry]) => {
      setVisible(entry.isIntersecting);
      if (entry.isIntersecting) setStarted(true);
    }, { threshold: 0.35 });
    observer.observe(rootRef.current);
    return () => observer.disconnect();
  }, [ambient]);
  const showStill = still || (ambient && (!started || reduce));
  const interactive = !still && !ambient;

  const player = useStoryPlayer(EVENTS, { enabled: !showStill && (!ambient || visible), reducedMotion: reduce && !ambient, loop: ambient });
  // `manual` is the visitor's own copy of the screen once they click anything.
  const [manual, setManual] = useState<View | null>(null);
  const [sample, setSample] = useState<"small" | "large">("large");
  // Client view: hides engineer-only controls while the screen is shared.
  const [presenting, setPresenting] = useState(false);
  const storyView = useMemo(() => viewFromStory(player.state), [player.state]);
  const view = showStill ? STILL_VIEW : manual ?? storyView;
  const driving = !showStill && manual === null;

  const transcriptRef = useRef<HTMLDivElement>(null);
  const reqsRef = useRef<HTMLDivElement>(null);
  const buildRef = useRef<HTMLDivElement>(null);
  const prevLines = useRef(0);
  const prevCards = useRef(0);

  /** Any click pauses the story and hands the screen to the visitor, exactly as it was. */
  const edit = (fn: (v: View) => View) => { player.pause(); setManual(prev => fn(prev ?? storyView)); };
  const setReq = (id: string, patch: Partial<ReqState>) => edit(v => ({ ...v, reqs: { ...v.reqs, [id]: { ...v.reqs[id], ...patch } } }));
  const focusLine = (lineId: string) => edit(v => ({ ...v, active: lineId }));
  const replay = () => { setManual(null); player.replay(); };
  const sendToBuild = () => edit(v => ({ ...v, build: { phase: "compiling", cases: 0 } }));

  // When the visitor starts a build themselves, step it forward on a timer.
  useEffect(() => {
    if (!manual || showStill) return;
    const { phase } = manual.build;
    if (phase !== "compiling" && phase !== "testing") return;
    const timer = window.setTimeout(() => setManual(m => (m ? { ...m, build: nextBuild(m.build) } : m)), buildStepDelay(manual.build));
    return () => window.clearTimeout(timer);
  }, [manual, showStill]);

  const groups = useMemo(() => {
    const out: { key: string; name: string; role: string; you?: boolean; lines: (typeof STORY_LINES)[number][] }[] = [];
    for (const l of STORY_LINES.slice(0, view.lines)) {
      const last = out[out.length - 1];
      if (last && last.key.startsWith(`${l.sp}:`)) last.lines.push(l);
      else {
        const p = PEOPLE[l.sp];
        out.push({ key: `${l.sp}:${l.id}`, name: p.name, role: p.role, you: p.you, lines: [l] });
      }
    }
    return out;
  }, [view.lines]);

  const present = REQS.filter(r => view.reqs[r.id]);
  const live = present.filter(r => view.reqs[r.id].status !== "dropped");
  const count = (s: ReqStatus) => live.filter(r => view.reqs[r.id].status === s).length;
  const tabs = (Object.keys(TAB_LABEL) as ReqStatus[]).map(id => ({ id, label: TAB_LABEL[id], count: count(id) }));
  const cards = live.filter(r => view.reqs[r.id].status === view.tab);
  const tab = view.tab;

  const approvedN = count("approved");
  const waitingN = count("proposed") + count("locked");
  const evidenceN = count("evidence");
  const left = live.length - approvedN;
  const callOver = view.lines >= STORY_LINES.length;
  const canSend = left === 0 && live.length > 0 && callOver;
  const segments: ("ok" | "wait" | "warn")[] = [
    ...Array(approvedN).fill("ok"), ...Array(waitingN).fill("wait"), ...Array(evidenceN).fill("warn"),
  ];
  const summaryParts = [waitingN && `${waitingN} waiting for the client`, evidenceN && `${evidenceN} need${evidenceN === 1 ? "s" : ""} evidence`].filter(Boolean);
  const buildPhase = view.build.phase;
  const building = buildPhase === "compiling" || buildPhase === "testing";
  // A passed build no longer matches scope once any requirement in it loses approval.
  const buildOutdated = buildPhase === "passed" && left > 0;
  const readinessSummary = live.length === 0 ? "Requirements appear here as the call goes on."
    : canSend ? "Every requirement is approved by the client."
    : summaryParts.join(" · ") || "Listening for more requirements.";

  const large = sample === "large";
  const step = (reqId: string, label: string, detail: string, branch: "all" | "yes" | "no"): FlowStep | null => {
    const rs = view.reqs[reqId];
    if (!rs || rs.status === "dropped") return null;
    const s = rs.status;
    const line = rs.line ? lineById[rs.line] : null;
    const on = s === "approved";
    const inBranch = branch === "all" || (branch === "yes" && large) || (branch === "no" && !large);
    return {
      key: `${reqId}-${label}`, label, detail,
      state: !on ? "pending" : inBranch ? "runs" : "idle",
      runsLabel: branch === "all" && reqId === "r2" ? "Checked" : "Runs",
      pendingLabel: s === "evidence" ? "Needs evidence" : "Not approved", pendingTone: s === "evidence" ? "warning" : "neutral",
      from: line?.t, onFrom: line ? () => focusLine(line.id) : undefined,
    };
  };
  const keep = (xs: (FlowStep | null)[]) => xs.filter((x): x is FlowStep => Boolean(x));
  const trigger = keep([step("r1", "New refund request in the support inbox", "Checked every hour", "all")]);
  const conditions = keep([
    step("r2", "Refund is over $500", large ? "This sample is $740, so the hold applies." : "This sample is $320, so it goes out today.", "all"),
    step("r8", "Account is not wholesale", "Wholesale refunds skip the hold", "all"),
  ]);
  const actions: FlowGroup[] = [
    { key: "yes", label: "If over $500", active: large, steps: keep([
      step("r2", "Hold the refund", "Nothing is paid until finance decides", "yes"),
      step("r4", "Add it to finance’s daily digest", "One message a day with everything waiting", "yes"),
      step("r5", "Send to Priya Shah after 24 hours", "Only if no one has decided by then", "yes"),
      step("r6", "Record it in the finance sheet", "One row per held refund", "yes"),
      step("r7", "Email the customer about the delay", "Wording still to be agreed", "yes"),
    ]) },
    { key: "no", label: "Otherwise", active: !large, steps: keep([step("r3", "Issue the refund the same day", "As it works today", "no")]) },
  ];

  const droppedReq = view.dropped ? REQS.find(r => r.id === view.dropped) : null;

  const mode: PlayerMode = !driving ? "manual" : player.done ? "done" : player.running ? "running" : "paused";
  const latestLineId = view.lines > 0 ? STORY_LINES[view.lines - 1].id : null;
  // Call clock follows the transcript instead of a fixed time.
  const clock = view.lines > 0 ? STORY_LINES[view.lines - 1].t : "00:00";

  // Screen-reader announcement for the moments that matter.
  const [verb, reqId] = driving ? player.label.split(" ") : ["", ""];
  const announced = REQS.find(r => r.id === reqId);
  const announcement = announced && verb === "approve" ? `Approved: ${announced.title}`
    : announced && reqId === "r7" && verb === "drop" ? `Dropped: ${announced.title}` : "";

  // Follow the call: new lines scroll into view, and so does the line a requirement quotes.
  useEffect(() => {
    if (showStill || manual) return;
    const el = transcriptRef.current;
    if (el && view.lines > prevLines.current) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
    prevLines.current = view.lines;
  }, [showStill, manual, view.lines]);
  useEffect(() => {
    if (showStill || !view.active) return;
    const container = transcriptRef.current;
    const el = document.getElementById(`demo-line-${view.active}`);
    if (container && el) centerIn(container, el);
  }, [showStill, view.active]);
  useEffect(() => {
    if (showStill || manual) return;
    const el = reqsRef.current;
    if (el && cards.length > prevCards.current) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
    prevCards.current = cards.length;
  }, [showStill, manual, cards.length]);
  // When the build passes, bring the finished workflow into view.
  useEffect(() => {
    if (showStill || buildPhase !== "passed") return;
    const timer = window.setTimeout(() => {
      const container = buildRef.current;
      const el = document.getElementById("demo-workflow");
      if (!container || !el) return;
      const c = container.getBoundingClientRect();
      const k = container.clientHeight ? c.height / container.clientHeight : 1;
      container.scrollTo({ top: container.scrollTop + (el.getBoundingClientRect().top - c.top) / k - 12, behavior: "smooth" });
    }, 900);
    return () => window.clearTimeout(timer);
  }, [showStill, buildPhase]);
  useEffect(() => {
    if (!showStill) reqsRef.current?.scrollTo({ top: 0 });
  }, [showStill, tab]);

  return (
    <MotionConfig reducedMotion="user">
    <div className="ws" ref={rootRef}>
      <header className="ws-top" style={{ position: "relative" }}>
        <Link href="/" aria-label="TellSmith home" style={{ display: "flex" }}><LogoMark /></Link>
        <nav aria-label="Breadcrumb" className="ws-crumbs">
          <Link href="/">Sample call</Link>
          <span className="sep" aria-hidden>/</span>
          <strong>Northwind Supply · Refund approvals</strong>
        </nav>
        <span className="badge badge-outline"><span className="dot dot-live" />Sample call · <span className="tnum">{clock}</span></span>
        <div className="ws-top-actions">
          {interactive && !presenting && <PlayerControls mode={mode} onPlay={player.play} onPause={player.pause} onReplay={replay} onSkip={player.skip} />}
          <div style={{ display: "flex", alignItems: "center", gap: 4 }} aria-label="3 people on the call" role="img">
            <span className="avatar" title="Dana Ortiz">DO</span>
            <span className="avatar" title="Priya Shah">PS</span>
            <span className="avatar avatar-you" title="Sam Lee (you)">SL</span>
          </div>
          <button type="button" className="btn btn-secondary btn-sm" aria-pressed={presenting} onClick={() => setPresenting(p => !p)}><IconScreen />{presenting ? "Exit client view" : "Show to client"}</button>
          <Link href="/" className="btn btn-ghost btn-sm">Leave demo</Link>
        </div>
        {interactive && <ProgressLine fraction={player.total ? player.step / player.total : 0} />}
      </header>
      <p className="sr-only" role="status" aria-live="polite">{announcement}</p>
      {presenting && <p className="notice notice-info" role="status" style={{ borderRadius: 0, flexShrink: 0, borderLeft: 0, borderRight: 0 }}>Client view. Engineer controls are hidden. Everything here is a sample drawn from this call.</p>}

      <main className="ws-cols">
        <section className="ws-col" aria-labelledby="demo-transcript">
          <div className="ws-col-head">
            <h2 className="ws-col-title" id="demo-transcript">Transcript</h2>
            <span className="cap tnum">{view.lines} {view.lines === 1 ? "line" : "lines"}</span>
            <span className="cap" style={{ marginLeft: "auto", display: "inline-flex", alignItems: "center", gap: 6 }}><span className="dot dot-live" />Following live</span>
          </div>
          <div className="ws-col-body" ref={transcriptRef} style={{ paddingLeft: 12, paddingRight: 12 }}>
            {view.lines === 0 && <p className="cap" style={{ padding: "16px 8px" }}>The call is starting…</p>}
            {groups.map(group => (
              <motion.div className="t-group" key={group.key} initial={showStill ? false : { opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}>
                <div className="t-group-head">
                  <span className="t-name" data-you={group.you ? "true" : undefined}>{group.name}</span>
                  {group.role && <span className="cap">{group.role}</span>}
                </div>
                {group.lines.map((line, index) => (
                  <motion.div
                    key={line.id} id={`demo-line-${line.id}`} className="t-line" data-active={view.active === line.id}
                    initial={showStill || index === 0 ? false : { opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
                  >
                    <span className="t-time">{line.t}</span>
                    <span>
                      {showStill ? line.text : <StreamedText text={line.text} />}
                      {driving && player.running && latestLineId === line.id && <span className="caret" aria-hidden />}
                    </span>
                  </motion.div>
                ))}
              </motion.div>
            ))}
            {showStill && (
              <div className="t-group">
                <div className="t-group-head">
                  <span className="t-name">Priya Shah</span><span className="cap">Client · Finance</span>
                  <span className="cap" style={{ marginLeft: "auto" }}>Speaking</span>
                </div>
                <div className="t-line"><span className="t-time">12:40</span><span className="muted">Wholesale goes through a separate process, so yes, leave those<span className="caret" aria-hidden /></span></div>
              </div>
            )}
          </div>
        </section>

        <section className="ws-col ws-col-reqs" aria-labelledby="demo-reqs">
          <div className="ws-reqs-head">
            <div style={{ display: "flex", alignItems: "center", gap: 10, minHeight: 48 }}>
              <h2 className="ws-col-title" id="demo-reqs">Requirements</h2>
              <span className="cap">Drafted from the call. Each one quotes the client.</span>
            </div>
            <ReqTabs tabs={tabs} value={tab} onChange={id => edit(v => ({ ...v, tab: id }))} label="Requirement status" panelId="demo-panel" />
          </div>
          <div className="ws-col-body" ref={reqsRef} id="demo-panel" role="tabpanel" aria-labelledby={`tab-demo-panel-${tab}`}>
            <div className="ws-reqs-list" style={{ position: "relative" }}>
              <AnimatePresence initial={false} mode="popLayout">
                {cards.map((r, index) => {
                  const s = view.reqs[r.id];
                  const status = s.status as ReqStatus;
                  const line = s.line ? lineById[s.line] : null;
                  const person = line ? PEOPLE[line.sp] : null;
                  const pressing = view.pressing === r.id;
                  return (
                    <motion.div
                      key={r.id} layout="position"
                      initial={{ opacity: 0, y: 16, scale: 0.98 }}
                      animate={{ opacity: 1, y: 0, scale: 1, transition: { duration: 0.34, ease: [0.22, 1, 0.36, 1], delay: Math.min(index, 6) * 0.05 } }}
                      exit={{ opacity: 0, x: 32, scale: 0.98, transition: { duration: 0.22, ease: "easeIn" } }}
                    >
                      <RequirementCard
                        status={status} time={line?.t ?? r.time} title={r.title}
                        quote={line && person ? { text: line.text, speaker: person.name, role: person.short, time: line.t, active: view.active === line.id, onShow: () => focusLine(line.id) } : null}
                        missing={r.missing}
                      >
                        {s.flagged && status !== "approved" && <p className="btn-hint" style={{ color: "var(--warning)" }}>Marked as needs work. Ask the client to say it again in their own words.</p>}
                        {s.withdrawnText && status !== "approved" && <p className="btn-hint" role="status" style={{ color: "var(--warning)" }}>{s.withdrawnText}</p>}
                        {status !== "approved" ? (
                          <div style={{ display: presenting ? "none" : "flex", flexDirection: "column", gap: 6 }}>
                            <div className="card-actions">
                              <button type="button" className="btn btn-primary btn-sm" disabled={!line} aria-describedby={!line ? `why-${r.id}` : undefined}
                                style={pressing ? { transform: "scale(0.95)", boxShadow: "0 0 0 4px var(--accent-subtle)", transition: "transform .15s, box-shadow .15s" } : { transition: "transform .15s, box-shadow .15s" }}
                                onClick={() => setReq(r.id, { status: "approved", flagged: false, approvedText: `Approved on the call at ${clock}`, withdrawnText: undefined })}>
                                {line ? <IconCheck /> : <IconLock />}Approve
                              </button>
                              <button type="button" className="btn btn-secondary btn-sm" onClick={() => setReq(r.id, { status: "evidence", flagged: true })}>Needs work</button>
                              <button type="button" className="btn btn-danger btn-sm" style={{ marginLeft: "auto" }}
                                onClick={() => edit(v => ({ ...v, reqs: { ...v.reqs, [r.id]: { ...v.reqs[r.id], status: "dropped", prev: status } }, dropped: r.id }))}>Drop</button>
                            </div>
                            {!line && <span className="btn-hint" id={`why-${r.id}`}>Add a supporting quote to approve this.</span>}
                          </div>
                        ) : (
                          <div style={{ display: "flex", alignItems: "center", gap: 8 }} className="btn-hint">
                            <span>{s.approvedText}</span>
                            {!presenting && <button type="button" className="btn btn-ghost btn-sm" style={{ marginLeft: "auto" }}
                              onClick={() => setReq(r.id, { status: "proposed", approvedText: undefined, withdrawnText: `Client approval withdrawn at ${clock}. Confirm it with the client again before building.` })}>Withdraw approval</button>}
                          </div>
                        )}
                      </RequirementCard>
                    </motion.div>
                  );
                })}
              </AnimatePresence>
              {cards.length === 0 && <EmptyState icon={<IconList size={18} />} title={EMPTY[tab][0]}>{EMPTY[tab][1]}</EmptyState>}
            </div>
          </div>
          <AnimatePresence>
            {droppedReq && (
              <motion.div key="toast" className="toast" role="status"
                initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 16 }} transition={{ duration: 0.22 }}>
                <span style={{ flex: "1 1 auto", minWidth: 0, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>Dropped “{droppedReq.title}”</span>
                <button type="button" className="btn btn-sm" style={{ background: "var(--gray-800)" }}
                  onClick={() => edit(v => {
                    const cur = v.reqs[droppedReq.id];
                    const back = cur.prev ?? (cur.line ? "proposed" : "evidence");
                    return { ...v, reqs: { ...v.reqs, [droppedReq.id]: { ...cur, status: back } }, dropped: null };
                  })}>Undo</button>
                <button type="button" className="btn btn-sm" aria-label="Dismiss" onClick={() => edit(v => ({ ...v, dropped: null }))}><IconX /></button>
              </motion.div>
            )}
          </AnimatePresence>
        </section>

        <section className="ws-col" aria-labelledby="demo-build">
          <div className="ws-col-head"><h2 className="ws-col-title" id="demo-build">Build</h2><span className="badge badge-warning" style={{ marginLeft: "auto" }}>Preview · not live</span></div>
          <div className="ws-col-body" ref={buildRef} style={{ display: "flex", flexDirection: "column", gap: 24 }}>
            <Readiness
              title={buildOutdated ? "Build out of date" : buildPhase === "passed" ? "Build passed" : canSend ? "Ready to build" : "Build readiness"} approved={approvedN} total={live.length} segments={segments}
              summary={readinessSummary}
            >
              <div style={{ display: presenting ? "none" : "flex", flexDirection: "column", gap: 6, marginTop: 4 }}>
                <button type="button" className="btn btn-primary btn-sm" disabled={!canSend || building || buildPhase === "passed"} onClick={sendToBuild}
                  style={{ alignSelf: "flex-start", transition: "transform .15s, box-shadow .15s", ...(buildPhase === "ready" ? { transform: "scale(0.95)", boxShadow: "0 0 0 4px var(--accent-subtle)" } : {}) }}
                  aria-describedby={!canSend ? "demo-send-hint" : undefined}>
                  {building ? <><IconSpinner size={14} />Building…</> : buildPhase === "passed" ? <><IconCheck />Build passed</> : "Send to build"}
                </button>
                {!canSend && (
                  <span className="btn-hint" id="demo-send-hint">
                    {left !== 0 ? `Approve or drop the remaining ${left} requirement${left === 1 ? "" : "s"} to send this to build.` : "Send to build opens once the call has covered everything."}
                  </span>
                )}
              </div>
            </Readiness>
            {buildOutdated && (
              <p role="alert" className="notice notice-error">
                This build is out of date. {left} requirement{left === 1 ? " is" : "s are"} no longer approved. Rebuild after the client confirms {left === 1 ? "it" : "them"}.
              </p>
            )}
            <BuildRun phase={buildPhase} cases={view.build.cases} requirements={approvedN} />
            <div className="ws-divider" />
            <div className="ws-section" style={{ gap: 16 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <span style={{ fontSize: 13, fontWeight: 600 }}>Automation preview</span>
                <div className="segmented" role="group" aria-label="Try a sample refund" style={{ marginLeft: "auto" }}>
                  <span className="cap" style={{ padding: "0 6px 0 4px" }}>Try</span>
                  <button type="button" aria-pressed={!large} onClick={() => setSample("small")}>$320 refund</button>
                  <button type="button" aria-pressed={large} onClick={() => setSample("large")}>$740 refund</button>
                </div>
              </div>
              <FlowPreview trigger={trigger} conditions={conditions} actions={actions} />
              <p className="btn-hint">Dashed steps join the build once their requirement is approved. This is a sample call: nothing here runs on real data.</p>
            </div>
          </div>
        </section>
      </main>

      <DiagnosticsDrawer summary="Everything is working" tone="ok">
        <DiagRow label="Call audio" detail="Receiving from 3 people" tone="ok" status="Normal" />
        <DiagRow label="Transcription" detail="About 1 second behind the call" tone="ok" status="Normal" />
        <DiagRow label="Requirement drafting" detail="Last updated 8 seconds ago" tone="ok" status="Normal" />
        <DiagRow label="Preview" detail={`Built from ${approvedN} approved requirements`} tone="ok" status="Normal" />
      </DiagnosticsDrawer>
    </div>
    </MotionConfig>
  );
}
