"use client";

import { useState } from "react";
import { createAutomationPreview, type AutomationBuild, type AutomationPreviewRun, type ScopeItem } from "@/lib/api";

type Props = { scope: ScopeItem[]; selectedBuildItems: string[]; build: AutomationBuild | null; previewRuns: AutomationPreviewRun[]; buildError: string; previewLead?: string; previewBusy?: boolean; previewError?: string; onPreviewLeadChange?: (value: string) => void; onRunPreview?: () => void; onBuild: () => void; buildBusy: boolean };

export function BuildPreviewColumn({ scope, selectedBuildItems, build, previewRuns, buildError, previewLead: controlledLead, previewBusy: controlledBusy, previewError: controlledError, onPreviewLeadChange, onRunPreview, onBuild, buildBusy }: Props) {
  const [localLead, setLocalLead] = useState('{"name":"Ada Lovelace","email":"ada@example.com","region":"NA"}');
  const [localBusy, setLocalBusy] = useState(false);
  const [localError, setLocalError] = useState("");
  const [localRuns, setLocalRuns] = useState<AutomationPreviewRun[]>(previewRuns);
  const previewLead = controlledLead ?? localLead;
  const previewBusy = controlledBusy ?? localBusy;
  const previewError = controlledError ?? localError;
  const runs = controlledLead === undefined ? localRuns : previewRuns;
  const changeLead = (value: string) => onPreviewLeadChange ? onPreviewLeadChange(value) : setLocalLead(value);
  const runPreview = async () => {
    if (onRunPreview) return onRunPreview();
    if (!build) return;
    setLocalBusy(true); setLocalError("");
    try { const run = await createAutomationPreview(build.id, JSON.parse(previewLead) as Record<string, unknown>); setLocalRuns(old => [run, ...old.filter(item => item.id !== run.id)]); }
    catch (reason) { setLocalError(reason instanceof Error ? reason.message : "Automation preview failed."); }
    finally { setLocalBusy(false); }
  };
  const approved = scope.filter(item => item.status === "approved");
  const selectedLocked = scope.filter(item => item.status === "locked" && selectedBuildItems.includes(item.id));
  const compileable = approved.filter(item => {
    const config = item.configuration ?? {};
    const trigger = config.trigger && typeof config.trigger === "object" && !Array.isArray(config.trigger) && Object.keys(config.trigger as Record<string, unknown>).length > 0;
    const hasSystems = Array.isArray(config.systems) && config.systems.length > 0;
    const hasFields = Array.isArray(config.required_fields) && config.required_fields.length > 0;
    const hasRouting = Array.isArray(config.routing_rules) && config.routing_rules.length > 0;
    const hasAction = Array.isArray(config.actions) && config.actions.length > 0;
    const hasFailureBehavior = typeof config.failure_behavior === "string" && config.failure_behavior.trim().length > 0;
    const unresolved = Array.isArray(config.missing_details) && config.missing_details.length > 0;
    return !unresolved && Boolean(trigger && hasSystems && hasFields && hasRouting && hasAction && hasFailureBehavior);
  });
  const readyCount = compileable.length;
  const hasLegacySelection = approved.length === 0 && selectedLocked.length > 0;
  const readiness = readyCount
    ? `${readyCount} approved requirement${readyCount === 1 ? "" : "s"} ready`
    : "Nothing buildable yet";
  return <section className="live-column build-column" aria-labelledby="build-heading">
    <div className="column-heading"><div><p className="eyebrow">Delivery</p><h2 id="build-heading">Build &amp; preview</h2></div><span className={`readiness-dot ${readyCount ? "ready" : ""}`} aria-hidden="true" /></div>
    <div className="readiness-line"><strong>{readiness}</strong><span>{hasLegacySelection ? "Locked scope is selected; approval is still required." : !readyCount ? (approved.length ? "No approved requirement compiles into an automation." : "Approve a requirement to build.") : ""}</span></div>
    <div data-testid="scope-build"><button className="build-button" aria-label="Build and test" disabled={buildBusy || !selectedBuildItems.length || !readyCount} onClick={onBuild} aria-disabled={buildBusy || !selectedBuildItems.length || !readyCount}>{buildBusy ? "Preparing build…" : "Build and test"}</button></div>
    {buildError && <p role="alert" className="error">{buildError}</p>}
    <article className="preview-card" data-testid="working-preview"><div className="preview-card-heading"><h3>Working preview</h3>{build && <span className={`status-pill ${build.status}`}>{build.status}</span>}</div>
      {!build && <div className="empty-state"><strong>No preview yet</strong><p>Approve a requirement to create a reviewed preview.</p></div>}
      {build && ["queued", "importing", "testing"].includes(build.status) && <p role="status">Build in progress. The preview will appear when verification finishes.</p>}
      {build?.status === "failed" && <div role="alert" className="error"><p><strong>Build failed.</strong> Fix the failing check, then click Build and test again.</p><details className="technical-details"><summary>Show failure details</summary><pre>{build.error_message ?? "The build could not be verified."}</pre></details></div>}
      {build?.status === "outdated" && <p role="status" className="error">This preview is outdated. Rebuild from the current approved scope.</p>}
      {build?.status === "succeeded" && <><div className="workflow-preview"><div><span>Trigger</span><strong>{String((build.specification.trigger as Record<string, unknown> | undefined)?.event ?? (build.specification.trigger as Record<string, unknown> | undefined)?.type ?? "Not specified")}</strong></div><div><span>Conditions</span><strong>{Array.isArray(build.specification.routing_rules) ? build.specification.routing_rules.map(rule => String(rule.condition ?? rule.region ?? "Condition")).join("; ") || "None" : "None"}</strong></div><div><span>Actions</span><strong>{Array.isArray(build.specification.actions) ? build.specification.actions.map(action => String(action.type ?? "Action")).join("; ") || "None" : "None"}</strong></div><div><span>Fields</span><strong>{Array.isArray(build.specification.required_fields) ? build.specification.required_fields.join(", ") || "None" : "None"}</strong></div></div><label>Preview lead JSON<textarea aria-label="Preview lead JSON" value={previewLead} onChange={event => changeLead(event.target.value)} /></label><button disabled={previewBusy} onClick={() => void runPreview()}>{previewBusy ? "Running preview…" : "Run automation preview"}</button>{previewError && <p role="alert" className="error">{previewError}</p>}</>}
      {runs.length > 0 && <details className="technical-details"><summary>Technical details</summary><pre>{JSON.stringify(runs[0], null, 2)}</pre></details>}
    </article>
  </section>;
}
