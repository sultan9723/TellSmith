"use client";

import type { ScopeItem } from "@/lib/api";

type Tab = "proposed" | "needs_evidence" | "locked" | "approved";
type Props = {
  scope: ScopeItem[];
  selectedBuildItems: string[];
  engineerBound: boolean;
  activeTab: Tab;
  onTabChange: (tab: Tab) => void;
  onLockAndSelect: (item: ScopeItem) => void;
  onDrop: (item: ScopeItem) => void;
  onEdit: (item: ScopeItem) => void;
  onEvidenceClick: (lineId: string) => void;
  onApprove: (item?: ScopeItem) => void;
};

const tabs: { id: Tab; label: string }[] = [
  { id: "proposed", label: "Proposed" },
  { id: "needs_evidence", label: "Needs evidence" },
  { id: "locked", label: "Locked" },
  { id: "approved", label: "Approved" },
];

function evidence(item: ScopeItem, onEvidenceClick: (lineId: string) => void) {
  const first = item.evidence?.[0];
  if (!first) return <p className="evidence missing">No supporting quote recorded.</p>;
  const lineId = first.line_id ?? first.transcript_line_id;
  return <button className="evidence" onClick={() => typeof lineId === "string" && onEvidenceClick(lineId)} disabled={typeof lineId !== "string"}>
    &quot;{first.excerpt ?? "Evidence unavailable"}&quot; <span>· {first.speaker_id ?? first.speaker ?? "Speaker"} {first.timestamp ?? ""}</span>
  </button>;
}

export function RequirementsColumn({ scope, selectedBuildItems, engineerBound, activeTab, onTabChange, onLockAndSelect, onDrop, onEdit, onEvidenceClick, onApprove }: Props) {
  const counts = {
    proposed: scope.filter(item => item.status === "proposed" && item.kind !== "problem" && item.kind !== "question").length,
    needs_evidence: scope.filter(item => item.status === "needs_evidence").length,
    locked: scope.filter(item => item.status === "locked").length,
    approved: scope.filter(item => item.status === "approved").length,
  };
  const visible = scope.filter(item => activeTab === "needs_evidence" ? item.status === "needs_evidence" : item.status === activeTab);
  return <section className="live-column requirements-column" aria-labelledby="requirements-heading">
    <div className="column-heading"><div><p className="eyebrow">Scope</p><h2 id="requirements-heading">Requirements</h2></div><button className="secondary compact" disabled={!engineerBound || !counts.proposed} title="Approval will be enabled with the backend review endpoint." onClick={() => onApprove()}>Approve all</button></div>
    <div className="requirements-tabs" role="tablist" aria-label="Requirement status">
      {tabs.map(tab => <button key={tab.id} role="tab" aria-selected={activeTab === tab.id} className={activeTab === tab.id ? "tab active" : "tab"} onClick={() => onTabChange(tab.id)}>{tab.label} <span>{counts[tab.id]}</span></button>)}
    </div>
    <div className="requirements-scroll scope-grid">
      {!visible.length && <div className="empty-state"><strong>{activeTab === "proposed" ? "No proposed requirements" : `No ${tabs.find(tab => tab.id === activeTab)?.label.toLowerCase()} items`}</strong><p>{activeTab === "approved" ? "Approve a reviewed requirement when that action is available." : "New evidence-backed scope will appear here."}</p></div>}
      {visible.map(item => <article className="requirement-card" key={item.id}>
        <div className="requirement-card-top"><span className="type-pill">{item.kind === "question" ? "Open question" : item.kind}</span><span className="status-pill">{item.status === "rejected" ? "Dropped" : item.status.replace("_", " ")}</span></div>
        <h3>{item.title}</h3><p>{item.body}</p>{evidence(item, onEvidenceClick)}
        {item.status === "needs_evidence" && <p className="card-warning">Add or confirm supporting evidence before this can move forward.</p>}
        <div className="card-actions">
          {item.status === "proposed" && engineerBound && <><button className="secondary" disabled title="Approval will be enabled with the backend review endpoint.">Approve</button><button aria-label="Lock scope" onClick={() => onLockAndSelect(item)}>Lock &amp; select</button><button className="secondary danger-text" onClick={() => onDrop(item)}>Drop</button><button className="secondary" disabled title="The review endpoint will be enabled by the backend update.">Needs work</button><details className="card-menu"><summary>More</summary><button className="secondary" onClick={() => onEdit(item)}>Edit</button></details></>}
          {item.status === "locked" && <span className="selected-build">{selectedBuildItems.includes(item.id) ? "Selected for build" : "Locked scope"}</span>}
          {item.status === "approved" && <span className="selected-build">Approved for build</span>}
          {item.status === "needs_evidence" && engineerBound && <button className="secondary danger-text" onClick={() => onDrop(item)}>Drop</button>}
        </div>
      </article>)}
    </div>
  </section>;
}
