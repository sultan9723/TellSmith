"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { StatusBadge, type ReqStatus } from "@/components/ui/primitives";
import { IconAlert, IconChevronUp, IconPulse, IconX } from "@/components/ui/icons";

/* ---------------- Transcript ---------------- */

export type TranscriptLineView = { key: string; time: string; text: string; domId: string };
export type TranscriptGroupView = { key: string; name: string; role: string; initials: string; you?: boolean; lines: TranscriptLineView[] };

/** Consecutive lines grouped under one speaker name. No avatars: the name is enough. */
export function TranscriptGroups({ groups, activeKey, lineTestId }: { groups: TranscriptGroupView[]; activeKey: string | null; lineTestId?: string }) {
  return (
    <>
      {groups.map(group => (
        <div className="t-group" key={group.key}>
          <div className="t-group-head">
            <span className="t-name" data-you={group.you ? "true" : undefined}>{group.name}</span>
            {group.role && <span className="cap">{group.role}</span>}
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

/* ---------------- Menus ---------------- */

export type OverflowAction = { key: string; label: string; onSelect: () => void; danger?: boolean; className?: string; disabled?: boolean };

/**
 * Secondary actions behind a button ("…" by default). Closes on Escape, on a
 * click outside, and after an item is chosen.
 */
export function OverflowMenu({ actions, label, trigger, triggerClassName = "btn btn-ghost btn-sm", align = "right" }: {
  actions: OverflowAction[]; label: string; trigger?: ReactNode; triggerClassName?: string; align?: "left" | "right";
}) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const rootRef = useRef<HTMLSpanElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => { if (rootRef.current && !rootRef.current.contains(event.target as Node)) setOpen(false); };
    const onKey = (event: globalThis.KeyboardEvent) => { if (event.key === "Escape") { setOpen(false); buttonRef.current?.focus(); } };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);
  if (!actions.length) return null;
  return (
    <span className="overflow" ref={rootRef}>
      <button ref={buttonRef} type="button" className={triggerClassName} aria-haspopup="menu" aria-expanded={open}
        aria-controls={panelId} aria-label={trigger ? undefined : label} title={trigger ? undefined : label}
        onClick={() => setOpen(value => !value)}>{trigger ?? <span aria-hidden>&#8230;</span>}</button>
      {open && (
        <span id={panelId} role="menu" aria-label={label} className="overflow-menu" data-align={align}>
          {actions.map(action => (
            <button key={action.key} type="button" role="menuitem" disabled={action.disabled}
              className={`overflow-item${action.danger ? " overflow-item-danger" : ""}${action.className ? ` ${action.className}` : ""}`}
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

/** A quote with a grey rule on the left, then "Client · 06:15 · Show in transcript". */
export function QuoteBlock({ quote }: { quote: QuoteView }) {
  return (
    <div className="quote" data-active={quote.active ? "true" : undefined}>
      <p className="quote-text">“{quote.text}”</p>
      <span className="quote-meta">
        <span>{[quote.speaker, quote.role, quote.time].filter(Boolean).join(" · ")}</span>
        {quote.onShow && (
          <>
            <span aria-hidden>·</span>
            <button type="button" className="quote-link" aria-pressed={quote.active} onClick={quote.onShow}>
              {quote.active ? "Shown in transcript" : "Show in transcript"}
            </button>
          </>
        )}
      </span>
    </div>
  );
}

/**
 * A requirement. Only exceptions get a chip (needs evidence, open question):
 * the tab already says whether it is to review or approved.
 */
export function RequirementCard({ status, time, eyebrow, title, body, quote, missing, children, footer }: {
  status: ReqStatus; time?: string; eyebrow?: string; title: ReactNode; body?: string;
  quote?: QuoteView | null; missing?: ReactNode; children?: ReactNode; footer?: ReactNode;
}) {
  const chip = status === "evidence" ? <StatusBadge status={status} /> : null;
  // Drafted questions often repeat the title as the body; show it once.
  const plain = (value: string) => value.trim().toLowerCase().replace(/[\s.?!:]+$/, "");
  const repeatsTitle = Boolean(body && typeof title === "string" && plain(body) === plain(title));
  return (
    <article className="card req-card">
      {(chip || eyebrow) && (
        <div className="card-row" style={{ justifyContent: "flex-start" }}>
          {chip}
          {eyebrow && <span className="badge badge-neutral">{eyebrow}</span>}
        </div>
      )}
      <h3 className="card-title">{title}</h3>
      {body && !repeatsTitle && <p className="card-body">{body}</p>}
      {quote && <QuoteBlock quote={quote} />}
      {!quote && missing && <p className="missing">{missing}{time ? ` · ${time}` : ""}</p>}
      {children}
      {footer}
    </article>
  );
}

/* ---------------- Readiness ---------------- */

/** One readiness line, e.g. "3 of 10 approved · Ready to build". No progress bar. */
export function Readiness({ title, approved, total, summary, children, noun = "approved" }: {
  title: string; approved: number; total: number; segments?: ("ok" | "wait" | "warn")[]; summary?: string; children?: ReactNode; noun?: string;
}) {
  const line = total === 0 ? (summary ?? title) : [`${approved} of ${total} ${noun}`, title].filter(Boolean).join(" · ");
  return (
    <div className="ws-section" style={{ gap: 12 }}>
      <p className="readiness tnum">{line}</p>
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
      {step.quote && (
        <span className="step-quote">
          <span className="step-quote-text">“{step.quote}”</span>
          {step.onFrom && <button type="button" className="step-from" onClick={step.onFrom} title="Jump to this line in the transcript">{step.from ?? "Show in transcript"}</button>}
        </span>
      )}
      {!step.quote && step.onFrom && step.from && <button type="button" className="step-from" onClick={step.onFrom}>Said at {step.from}</button>}
    </div>
  );
}

function Stage({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flow-stage">
      <span className="flow-label">{label}</span>
      <div className="flow-steps">{children}</div>
    </div>
  );
}

function StageEmpty({ text }: { text: string }) {
  return <p className="flow-empty">{text}</p>;
}

/** Trigger, Fields, Conditions, Actions in plain words. With nothing at all, one line. */
export function FlowPreview({ trigger, fields, conditions, actions }: { trigger: FlowStep[]; fields?: FlowStep[]; conditions: FlowStep[]; actions: FlowGroup[] }) {
  const actionCount = actions.reduce((n, g) => n + g.steps.length, 0);
  if (trigger.length + (fields?.length ?? 0) + conditions.length + actionCount === 0) {
    return <StageEmpty text="Fills in as requirements are approved." />;
  }
  return (
    <div className="flow">
      <Stage label="Trigger">{trigger.length ? trigger.map(s => <StepView key={s.key} step={s} />) : <StageEmpty text="No trigger yet" />}</Stage>
      <Stage label="Fields">{fields?.length ? fields.map(s => <StepView key={s.key} step={s} />) : <StageEmpty text="No fields yet" />}</Stage>
      <Stage label="Conditions">{conditions.length ? conditions.map(s => <StepView key={s.key} step={s} />) : <StageEmpty text="No conditions yet" />}</Stage>
      <Stage label="Actions">
        {actionCount === 0 ? <StageEmpty text="No actions yet" /> : actions.map(group => (
          <div key={group.key} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {group.label && <span className="flow-group-label" data-active={group.active ?? true}>{group.label}</span>}
            {group.steps.map(s => <StepView key={s.key} step={s} />)}
          </div>
        ))}
      </Stage>
    </div>
  );
}

/* ---------------- Details sheet (live call) ---------------- */

/** Side sheet opened from the top bar's "…" menu. Replaces the always-visible diagnostics bar. */
export function DetailsSheet({ open, onClose, children }: { open: boolean; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: globalThis.KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <>
      <div className="sheet-backdrop" onClick={onClose} />
      <div className="sheet" role="dialog" aria-modal="true" aria-labelledby="h-details">
        <div className="sheet-head">
          <h2 id="h-details" className="t-title">Details</h2>
          <button type="button" className="btn btn-ghost btn-sm" style={{ marginLeft: "auto" }} aria-label="Close" onClick={onClose}><IconX /></button>
        </div>
        <div className="sheet-body" role="region" aria-label="Diagnostics">{children}</div>
      </div>
    </>
  );
}

/* ---------------- Diagnostics drawer (landing-page demo only) ---------------- */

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
