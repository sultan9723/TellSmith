"use client";

import { useState } from "react";
import type { LiveSession } from "@/lib/api";

type Props = {
  projectName: string;
  sessions: LiveSession[];
  selected: LiveSession | null;
  onSelect: (sessionId: string) => void;
  onJoin: () => void;
  onCopyInvite: () => void;
  onEnd: () => void;
  joined: boolean;
  busy: boolean;
};

export function WorkspaceHeader({ projectName, sessions, selected, onSelect, onJoin, onCopyInvite, onEnd, joined, busy }: Props) {
  const [menuOpen, setMenuOpen] = useState(false);
  const date = selected ? new Date(selected.created_at).toLocaleDateString(undefined, { dateStyle: "medium" }) : "No meeting selected";
  const status = selected?.status ?? "idle";
  return <header className="live-header">
    <div className="live-header-title">
      <a href="/workspace" className="eyebrow">TellSmith</a>
      <h1>{projectName || "Live workspace"} <span className="live-header-separator">—</span> {date}</h1>
      <p className="tagline">Turn client calls into approved, evidence-backed requirements.</p>
    </div>
    <div className="live-header-actions">
      <label className="meeting-picker">Meeting
        <select aria-label="Meeting" value={selected?.id ?? ""} onChange={event => onSelect(event.target.value)} disabled={!sessions.length}>
          <option value="">Select a meeting</option>
          {sessions.map(session => <option key={session.id} value={session.id}>{new Date(session.created_at).toLocaleString()} · {session.status}</option>)}
        </select>
      </label>
      <span className="live-status" aria-label={`Meeting status: ${status}`}><i aria-hidden="true" />{status === "active" ? "Live" : status}</span>
      <button className="secondary" onClick={onCopyInvite} disabled={!selected}>Copy invite</button>
      {!joined && selected && !["ended", "failed"].includes(selected.status) && <button onClick={onJoin} disabled={busy}>Join</button>}
      <details className="header-menu" open={menuOpen} onToggle={event => setMenuOpen((event.currentTarget as HTMLDetailsElement).open)}>
        <summary aria-label="Meeting actions">More</summary>
        <div className="header-menu-popover"><button className="secondary" onClick={onEnd} disabled={!selected || ["ended", "failed"].includes(selected.status)}>End meeting</button></div>
      </details>
    </div>
  </header>;
}
