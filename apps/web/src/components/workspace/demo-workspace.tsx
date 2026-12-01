"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { LogoMark, IconCheck, IconList, IconLock, IconScreen, IconX } from "@/components/ui/icons";
import { EmptyState, type ReqStatus } from "@/components/ui/primitives";
import {
  DiagRow, DiagnosticsDrawer, FlowPreview, Readiness, ReqTabs, RequirementCard, TranscriptGroups, revealLine,
  type FlowGroup, type FlowStep, type TranscriptGroupView,
} from "./parts";

/* A recorded sample call. Everything on this screen is local state; nothing is sent anywhere. */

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

type ReqState = { status: ReqStatus | "dropped"; approvedText?: string; flagged?: boolean; prev?: ReqStatus };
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

const lineById = Object.fromEntries(LINES.map(l => [l.id, l]));

export function DemoWorkspace({ still = false }: { still?: boolean }) {
  const [tab, setTab] = useState<ReqStatus>(still ? "approved" : "proposed");
  const [activeLine, setActiveLine] = useState<string | null>(still ? "l5" : "l10");
  const [sample, setSample] = useState<"small" | "large">("large");
  const [reqs, setReqs] = useState(INITIAL);
  const [dropped, setDropped] = useState<string | null>(null);

  const setReq = (id: string, patch: Partial<ReqState>) => setReqs(old => ({ ...old, [id]: { ...old[id], ...patch } }));
  const focusLine = (lineId: string) => { setActiveLine(lineId); if (!still) revealLine(`demo-line-${lineId}`); };

  const groups = useMemo(() => {
    const out: TranscriptGroupView[] = [];
    for (const l of LINES) {
      const view = { key: l.id, time: l.t, text: l.text, domId: `demo-line-${l.id}` };
      const last = out[out.length - 1];
      if (last && last.key.startsWith(`${l.sp}:`)) last.lines.push(view);
      else {
        const p = PEOPLE[l.sp];
        out.push({ key: `${l.sp}:${l.id}`, name: p.name, role: p.role, initials: p.initials, you: p.you, lines: [view] });
      }
    }
    return out;
  }, []);

  const live = REQS.filter(r => reqs[r.id].status !== "dropped");
  const count = (s: ReqStatus) => live.filter(r => reqs[r.id].status === s).length;
  const tabs = (Object.keys(TAB_LABEL) as ReqStatus[]).map(id => ({ id, label: TAB_LABEL[id], count: count(id) }));
  const cards = live.filter(r => reqs[r.id].status === tab);

  const approvedN = count("approved");
  const waitingN = count("proposed") + count("locked");
  const evidenceN = count("evidence");
  const left = live.length - approvedN;
  const segments: ("ok" | "wait" | "warn")[] = [
    ...Array(approvedN).fill("ok"), ...Array(waitingN).fill("wait"), ...Array(evidenceN).fill("warn"),
  ];
  const summaryParts = [waitingN && `${waitingN} waiting for the client`, evidenceN && `${evidenceN} need${evidenceN === 1 ? "s" : ""} evidence`].filter(Boolean);

  const large = sample === "large";
  const step = (reqId: string, label: string, detail: string, branch: "all" | "yes" | "no"): FlowStep | null => {
    const s = reqs[reqId].status;
    if (s === "dropped") return null;
    const r = REQS.find(x => x.id === reqId)!;
    const line = r.line ? lineById[r.line] : null;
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

  const droppedReq = dropped ? REQS.find(r => r.id === dropped) : null;

  return (
    <div className="ws">
      <header className="ws-top">
        <Link href="/" aria-label="TellSmith home" style={{ display: "flex" }}><LogoMark /></Link>
        <nav aria-label="Breadcrumb" className="ws-crumbs">
          <Link href="/">Sample call</Link>
          <span className="sep" aria-hidden>/</span>
          <strong>Northwind Supply · Refund approvals</strong>
        </nav>
        <span className="badge badge-outline"><span className="dot dot-live" />Live · <span className="tnum">12:48</span></span>
        <div className="ws-top-actions">
          <div style={{ display: "flex", alignItems: "center", gap: 4 }} aria-label="3 people on the call" role="img">
            <span className="avatar" title="Dana Ortiz">DO</span>
            <span className="avatar" title="Priya Shah">PS</span>
            <span className="avatar avatar-you" title="Sam Lee (you)">SL</span>
          </div>
          <button type="button" className="btn btn-secondary btn-sm"><IconScreen />Show to client</button>
          <Link href="/" className="btn btn-danger-outline btn-sm">Leave demo</Link>
        </div>
      </header>

      <main className="ws-cols">
        <section className="ws-col" aria-labelledby="demo-transcript">
          <div className="ws-col-head">
            <h2 className="ws-col-title" id="demo-transcript">Transcript</h2>
            <span className="cap tnum">{LINES.length} lines</span>
            <span className="cap" style={{ marginLeft: "auto", display: "inline-flex", alignItems: "center", gap: 6 }}><span className="dot dot-live" />Following live</span>
          </div>
          <div className="ws-col-body" style={{ paddingLeft: 12, paddingRight: 12 }}>
            <TranscriptGroups groups={groups} activeKey={activeLine} />
            <div className="t-group">
              <div className="t-group-head">
                <span className="avatar" aria-hidden>PS</span><span className="t-name">Priya Shah</span><span className="cap">Client · Finance</span>
                <span className="cap" style={{ marginLeft: "auto" }}>Speaking</span>
              </div>
              <div className="t-line"><span className="t-time">12:40</span><span className="muted">Wholesale goes through a separate process, so yes, leave those<span className="caret" aria-hidden /></span></div>
            </div>
          </div>
        </section>

        <section className="ws-col ws-col-reqs" aria-labelledby="demo-reqs">
          <div className="ws-reqs-head">
            <div style={{ display: "flex", alignItems: "center", gap: 10, minHeight: 48 }}>
              <h2 className="ws-col-title" id="demo-reqs">Requirements</h2>
              <span className="cap">Drafted from the call. Each one quotes the client.</span>
            </div>
            <ReqTabs tabs={tabs} value={tab} onChange={setTab} label="Requirement status" panelId="demo-panel" />
          </div>
          <div className="ws-col-body" id="demo-panel" role="tabpanel" aria-labelledby={`tab-demo-panel-${tab}`}>
            <div className="ws-reqs-list">
              {cards.map(r => {
                const s = reqs[r.id];
                const status = s.status as ReqStatus;
                const line = r.line ? lineById[r.line] : null;
                const person = line ? PEOPLE[line.sp] : null;
                return (
                  <RequirementCard
                    key={r.id} status={status} time={line?.t ?? r.time} title={r.title}
                    quote={line && person ? { text: line.text, speaker: person.name, role: person.short, time: line.t, active: activeLine === line.id, onShow: () => focusLine(line.id) } : null}
                    missing={r.missing}
                  >
                    {s.flagged && status !== "approved" && <p className="btn-hint" style={{ color: "var(--warning)" }}>Marked as needs work. Ask the client to say it again in their own words.</p>}
                    {status !== "approved" ? (
                      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                        <div className="card-actions">
                          <button type="button" className="btn btn-primary btn-sm" disabled={!line} aria-describedby={!line ? `why-${r.id}` : undefined}
                            onClick={() => setReq(r.id, { status: "approved", flagged: false, approvedText: "Approved on the call at 12:48" })}>
                            {line ? <IconCheck /> : <IconLock />}Approve
                          </button>
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setReq(r.id, { status: "evidence", flagged: true })}>Needs work</button>
                          <button type="button" className="btn btn-danger btn-sm" style={{ marginLeft: "auto" }}
                            onClick={() => { setReq(r.id, { status: "dropped", prev: status }); setDropped(r.id); }}>Drop</button>
                        </div>
                        {!line && <span className="btn-hint" id={`why-${r.id}`}>Add a supporting quote to approve this.</span>}
                      </div>
                    ) : (
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }} className="btn-hint">
                        <span>{s.approvedText}</span>
                        <button type="button" className="btn btn-ghost btn-sm" style={{ marginLeft: "auto" }} onClick={() => setReq(r.id, { status: "locked" })}>Undo</button>
                      </div>
                    )}
                  </RequirementCard>
                );
              })}
              {cards.length === 0 && <EmptyState icon={<IconList size={18} />} title={EMPTY[tab][0]}>{EMPTY[tab][1]}</EmptyState>}
            </div>
          </div>
          {droppedReq && (
            <div className="toast" role="status">
              <span style={{ flex: "1 1 auto", minWidth: 0, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>Dropped “{droppedReq.title}”</span>
              <button type="button" className="btn btn-sm" style={{ background: "var(--gray-800)" }}
                onClick={() => { setReq(droppedReq.id, { status: reqs[droppedReq.id].prev ?? "proposed" }); setDropped(null); }}>Undo</button>
              <button type="button" className="btn btn-sm" aria-label="Dismiss" onClick={() => setDropped(null)}><IconX /></button>
            </div>
          )}
        </section>

        <section className="ws-col" aria-labelledby="demo-build">
          <div className="ws-col-head"><h2 className="ws-col-title" id="demo-build">Build</h2></div>
          <div className="ws-col-body" style={{ display: "flex", flexDirection: "column", gap: 24 }}>
            <Readiness
              title={left === 0 ? "Ready to build" : "Build readiness"} approved={approvedN} total={live.length} segments={segments}
              summary={left === 0 ? "Every requirement is approved by the client." : summaryParts.join(" · ")}
            >
              <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 4 }}>
                <button type="button" className="btn btn-primary btn-sm" disabled={left !== 0} style={{ alignSelf: "flex-start" }} aria-describedby="demo-send-hint">Send to build</button>
                {left !== 0 && <span className="btn-hint" id="demo-send-hint">Approve or drop the remaining {left} requirement{left === 1 ? "" : "s"} to send this to build.</span>}
              </div>
            </Readiness>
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
  );
}
