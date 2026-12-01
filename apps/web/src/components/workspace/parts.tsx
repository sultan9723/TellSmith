"use client";

import { useId, useState, type KeyboardEvent, type ReactNode } from "react";
import { StatusBadge, type ReqStatus } from "@/components/ui/primitives";
import { IconAlert, IconBack, IconBolt, IconBranch, IconChevronUp, IconList, IconPlay, IconPulse } from "@/components/ui/icons";

/* ---------------- Transcript ---------------- */

export type TranscriptLineView = { key: string; time: string; text: string; domId: string };
export type TranscriptGroupView = { key: string; name: string; role: string; initials: string; you?: boolean; lines: TranscriptLineView[] };

export function TranscriptGroups({ groups, activeKey, lineTestId }: { groups: TranscriptGroupView[]; activeKey: string | null; lineTestId?: string }) {
  return (
    <>
      {groups.map(group => (
        <div className="t-group" key={group.key}>
          <div className="t-group-head">
            <span className={group.you ? "avatar avatar-you" : "avatar"} aria-hidden>{group.initials}</span>
            <span className="t-name">{group.name}</span>
            <span className="cap">{group.role}</span>
          </div>
          {group.lines.map(line => (
            <div className="t-line" key={line.key} id={line.domId} data-active={activeKey === line.key} data-testid={lineTestId}>
              <span className="t-time">{line.time}</span>
              <span>{line.text}</span>
            </div>
          ))}
        </div>
      ))}
    </>
  );
}

/** Scroll a transcript line into view after it is marked active. */
export function revealLine(domId: string) {
  window.setTimeout(() => {
    const el = document.getElementById(domId);
    el?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, 30);
}

/* ---------------- Tabs ---------------- */

export type TabDef<T extends string> = { id: T; label: string; count: number };

export function ReqTabs<T extends string>({ tabs, value, onChange, label, panelId }: { tabs: TabDef<T>[]; value: T; onChange: (id: T) => void; label: string; panelId: string }) {
  const onKey = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    event.preventDefault();
    const next = tabs[(index + (event.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
    onChange(next.id);
    document.getElementById(`tab-${panelId}-${next.id}`)?.focus();
  };
  return (
    <div role="tablist" aria-label={label} className="tabs">
      {tabs.map((tab, index) => (
        <button
          key={tab.id} id={`tab-${panelId}-${tab.id}`} type="button" role="tab" className="tab"
          aria-selected={tab.id === value} aria-controls={panelId} tabIndex={tab.id === value ? 0 : -1}
          onClick={() => onChange(tab.id)} onKeyDown={event => onKey(event, index)}
        >
          {tab.label}<span className="count">{tab.count}</span>
        </button>
      ))}
    </div>
  );
}

/* ---------------- Secondary actions ---------------- */

export type OverflowAction = { key: string; label: string; onSelect: () => void; danger?: boolean };

/** Secondary card actions behind a "..." button, so each card has one primary action. */
export function OverflowMenu({ actions, label }: { actions: OverflowAction[]; label: string }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  if (!actions.length) return null;
  return (
    <span className="overflow" style={{ position: "relative", display: "inline-flex" }}>
      <button type="button" className="btn btn-ghost btn-sm" aria-haspopup="menu" aria-expanded={open}
        aria-controls={panelId} aria-label={label} onClick={() => setOpen(value => !value)}>&#8230;</button>
      {open && (
        <span id={panelId} role="menu" className="overflow-menu"
          style={{ position: "absolute", top: "100%", right: 0, zIndex: 20, display: "flex", flexDirection: "column",
                   minWidth: 160, padding: 4, borderRadius: 8, background: "var(--surface, #fff)",
                   border: "1px solid var(--gray-300, #d4d4d4)", boxShadow: "0 6px 20px rgba(0,0,0,0.12)" }}
          onMouseLeave={() => setOpen(false)}>
          {actions.map(action => (
            <button key={action.key} type="button" role="menuitem" className="btn btn-ghost btn-sm"
              style={{ justifyContent: "flex-start", color: action.danger ? "var(--danger-text, #b4232a)" : undefined }}
              onClick={() => { setOpen(false); action.onSelect(); }}>{action.label}</button>
          ))}
        </span>
      )}
    </span>
  );
}

/** Count of requirements blocked on evidence. Renders nothing at zero. */
export function NeedsEvidencePill({ count }: { count: number }) {
  if (count <= 0) return null;
  return (
    <span className="badge badge-warning" data-testid="needs-evidence-pill"
      style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
      <IconAlert size={12} />{count} need{count === 1 ? "s" : ""} evidence
    </span>
  );
}

/* ---------------- Requirement card ---------------- */

export type QuoteView = { text: string; speaker: string; role: string; time: string; active: boolean; onShow?: () => void };

export function QuoteBlock({ quote }: { quote: QuoteView }) {
  const meta = (
    <span className="quote-meta">
      <span className="quote-who">{quote.speaker}</span>
      {[quote.role, quote.time].filter(Boolean).map(part => <span key={part}>· {part}</span>)}
      {quote.onShow && (
        <span className="quote-link">{quote.active ? "Shown in transcript" : "Show in transcript"}<IconBack size={12} /></span>
      )}
    </span>
  );
  if (!quote.onShow) {
    return <div className="quote"><p className="quote-text">“{quote.text}”</p>{meta}</div>;
  }
  return (
    <button type="button" className="quote" aria-pressed={quote.active} onClick={quote.onShow}>
      <span className="quote-text">“{quote.text}”</span>
      {meta}
    </button>
  );
}

export function RequirementCard({ status, time, eyebrow, title, body, quote, missing, children, footer }: {
  status: ReqStatus; time?: string; eyebrow?: string; title: ReactNode; body?: string;
  quote?: QuoteView | null; missing?: ReactNode; children?: ReactNode; footer?: ReactNode;
}) {
  return (
    <article className="card">
      <div className="card-row">
        <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
          <StatusBadge status={status} />
          {eyebrow && <span className="cap">{eyebrow}</span>}
        </span>
        {time && <span className="cap tnum">{time}</span>}
      </div>
      <h3 className="card-title">{title}</h3>
      {body && <p className="card-body">{body}</p>}
      {quote && <QuoteBlock quote={quote} />}
      {!quote && missing && (
        <div className="missing">
          <IconAlert size={16} style={{ flexShrink: 0, marginTop: 1, color: "var(--warning)" }} />
          <span>{missing}</span>
        </div>
      )}
      {children}
      {footer}
    </article>
  );
}

/* ---------------- Readiness ---------------- */

export function Readiness({ title, approved, total, segments, summary, children, noun = "approved" }: {
  title: string; approved: number; total: number; segments: ("ok" | "wait" | "warn")[]; summary: string; children?: ReactNode; noun?: string;
}) {
  return (
    <div className="ws-section" style={{ gap: 10 }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
        <span style={{ fontSize: 13, fontWeight: 600 }}>{title}</span>
        <span className="cap tnum" style={{ marginLeft: "auto" }}>{approved} of {total} {noun}</span>
      </div>
      <div className="segbar" role="img" aria-label={`${approved} of ${total} requirements ${noun}`}>
        {segments.length === 0 ? <span /> : segments.map((s, i) => <span key={i} className={s === "ok" ? "seg-ok" : s === "warn" ? "seg-warn" : ""} />)}
      </div>
      <span className="btn-hint">{summary}</span>
      {children}
    </div>
  );
}

/* ---------------- Automation flow ---------------- */

export type FlowStep = {
  key: string; label: string; detail?: string;
  state: "runs" | "on" | "idle" | "pending";
  pendingLabel?: string; pendingTone?: "warning" | "neutral";
  // quote is the verbatim line this step was compiled from. Clicking it jumps to
  // that line in the transcript, so every step in the preview is traceable.
  runsLabel?: string; from?: string; quote?: string; onFrom?: () => void;
};
export type FlowGroup = { key: string; label?: string; active?: boolean; steps: FlowStep[] };

function StepView({ step }: { step: FlowStep }) {
  return (
    <div className="step" data-state={step.state}>
      <div className="step-top">
        <span className="step-label">{step.label}</span>
        {step.state === "runs" && <span className="cap" style={{ marginLeft: "auto", color: "var(--accent-text)" }}>{step.runsLabel ?? "Runs"}</span>}
        {step.state === "pending" && step.pendingLabel && (
          <span className={`badge ${step.pendingTone === "warning" ? "badge-warning" : "badge-neutral"}`} style={{ marginLeft: "auto" }}>{step.pendingLabel}</span>
        )}
      </div>
      {step.detail && <span className="step-detail">{step.detail}</span>}
      {step.quote && step.onFrom && (
        <button type="button" className="step-quote" onClick={step.onFrom} title="Jump to this line in the transcript">
          <span className="step-quote-text">&ldquo;{step.quote}&rdquo;</span>
          <span className="step-from-meta">{step.from ? `Said at ${step.from}` : "Show in transcript"}<IconBack size={12} /></span>
        </button>
      )}
      {step.quote && !step.onFrom && <span className="step-quote"><span className="step-quote-text">&ldquo;{step.quote}&rdquo;</span></span>}
      {!step.quote && step.onFrom && step.from && <button type="button" className="step-from" onClick={step.onFrom}>Said at {step.from}</button>}
      {!step.quote && step.state === "on" && <span className="step-detail muted">No quote recorded for this step.</span>}
    </div>
  );
}

function Stage({ icon, label, rail, children }: { icon: ReactNode; label: string; rail: boolean; children: ReactNode }) {
  return (
    <div className="flow-stage">
      <div className="flow-icon">{icon}</div>
      <span className="flow-label">{label}</span>
      <div className="flow-rail">{rail && <span />}</div>
      <div className="flow-steps">{children}</div>
    </div>
  );
}

function StageEmpty({ text }: { text: string }) {
  return <div className="step" data-state="pending"><span className="step-detail">{text}</span></div>;
}

export function FlowPreview({ trigger, fields, conditions, actions }: { trigger: FlowStep[]; fields?: FlowStep[]; conditions: FlowStep[]; actions: FlowGroup[] }) {
  const actionCount = actions.reduce((n, g) => n + g.steps.length, 0);
  return (
    <div style={{ display: "flex", flexDirection: "column" }}>
      <Stage icon={<IconBolt />} label="Trigger" rail>
        {trigger.length ? trigger.map(s => <StepView key={s.key} step={s} />) : <StageEmpty text="No trigger agreed yet." />}
      </Stage>
      <Stage icon={<IconList />} label="Fields" rail>
        {fields?.length ? fields.map(s => <StepView key={s.key} step={s} />) : <StageEmpty text="No fields agreed yet." />}
      </Stage>
      <Stage icon={<IconBranch />} label="Conditions" rail>
        {conditions.length ? conditions.map(s => <StepView key={s.key} step={s} />) : <StageEmpty text="No conditions. Every request continues." />}
      </Stage>
      <Stage icon={<IconPlay />} label="Actions" rail={false}>
        {actionCount === 0 ? <StageEmpty text="No actions agreed yet." /> : actions.map(group => (
          <div key={group.key} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {group.label && <span className="flow-group-label" data-active={group.active ?? true}>{group.label}</span>}
            {group.steps.map(s => <StepView key={s.key} step={s} />)}
          </div>
        ))}
      </Stage>
    </div>
  );
}

/* ---------------- Diagnostics drawer ---------------- */

export function DiagnosticsDrawer({ summary, tone, children }: { summary: string; tone: "ok" | "warn" | "off"; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  return (
    <>
      {open && <div id={panelId} className="drawer-panel" role="region" aria-label="Diagnostics">{children}</div>}
      <button type="button" className="drawer-bar" aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(v => !v)}>
        <IconPulse size={16} style={{ color: "var(--gray-700)" }} />
        <span style={{ fontWeight: 600 }}>Diagnostics</span>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 6, color: "var(--gray-700)" }}>
          <span className={`dot ${tone === "ok" ? "dot-ok" : tone === "warn" ? "dot-warn" : "dot-off"}`} />{summary}
        </span>
        <span style={{ marginLeft: "auto", display: "inline-flex", alignItems: "center", gap: 6, color: "var(--gray-700)" }}>
          {open ? "Hide" : "Show details"}
          <IconChevronUp style={{ transform: open ? "none" : "rotate(180deg)" }} />
        </span>
      </button>
    </>
  );
}

export function DiagRow({ label, detail, tone, status }: { label: string; detail: ReactNode; tone: "ok" | "warn" | "off"; status: string }) {
  return (
    <div className="drow">
      <span style={{ fontWeight: 500 }}>{label}</span>
      <span className="muted">{detail}</span>
      <span className={`badge ${tone === "ok" ? "badge-success" : tone === "warn" ? "badge-warning" : "badge-neutral"}`}>{status}</span>
    </div>
  );
}
