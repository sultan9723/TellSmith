import Link from "next/link";
import type { ReactNode } from "react";
import { IconAlert, IconCheck, IconCircle, IconLock, IconSpinner, LogoMark } from "./icons";

export function Logo({ href = "/", label = "TellSmith" }: { href?: string; label?: string }) {
  return (
    <Link href={href} className="logo" aria-label={label === "TellSmith" ? "TellSmith home" : label}>
      <LogoMark />
      <span className="logo-word">TellSmith</span>
    </Link>
  );
}

export type ReqStatus = "proposed" | "evidence" | "locked" | "approved";

const STATUS: Record<ReqStatus, { label: string; tone: string; icon: ReactNode }> = {
  proposed: { label: "Proposed", tone: "badge-neutral", icon: <IconCircle size={12} /> },
  evidence: { label: "Needs evidence", tone: "badge-warning", icon: <IconAlert size={12} /> },
  locked: { label: "Locked", tone: "badge-accent", icon: <IconLock size={12} /> },
  approved: { label: "Approved", tone: "badge-success", icon: <IconCheck size={12} /> },
};

export function StatusBadge({ status }: { status: ReqStatus }) {
  const s = STATUS[status];
  return <span className={`badge ${s.tone}`}>{s.icon}{s.label}</span>;
}

export function EmptyState({ icon, title, children, action, compact }: { icon: ReactNode; title: string; children: ReactNode; action?: ReactNode; compact?: boolean }) {
  return (
    <div className={compact ? "empty empty-compact" : "empty"}>
      <div className="empty-icon">{icon}</div>
      <p className="empty-title">{title}</p>
      <p className="empty-body">{children}</p>
      {action}
    </div>
  );
}

/** Loading keeps the button's colour and adds a spinner; it is never shown as disabled. */
export function BusyLabel({ busy, idle, working }: { busy: boolean; idle: ReactNode; working: ReactNode }) {
  return busy ? <><IconSpinner />{working}</> : <>{idle}</>;
}

export function ErrorNotice({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="notice notice-error">
      <IconAlert size={16} style={{ flexShrink: 0, marginTop: 1 }} />
      <span>{children}</span>
    </p>
  );
}
