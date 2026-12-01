"use client";

import { use, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { LiveKitRoom, RoomAudioRenderer, VideoTrack, useTracks, useParticipants, useLocalParticipant, useConnectionState } from "@livekit/components-react";
import { Track } from "livekit-client";
import { ApiError, AnalysisRun, Artifact, AutomationAppPreview, AutomationBuild, AutomationPreviewChangeRequest, AutomationPreviewRun, AutomationSpec, DevelopmentTask, LiveJoin, LiveSession, ScopeItem, TranscriptLine, TextAnalysis, apiBaseUrl, request, analysisRun, analysisRuns, artifactDetail, artifacts, analyzeText, approveArtifact, automationExport, executeAutomation, cancelAnalysisRun, confirmTaskCriteria, createArtifact, createDevelopmentTask, createLiveSession, developmentTasks, joinLiveSession, leaveLiveSession, retryAnalysisRun, taskDetail, taskHandoff, bindEngineer, scopeItems, transcriptLines, lockScopeItem, rejectScopeItem, reproposeScopeItem, extractScope, updateScopeItem, createAutomationBuild, automationBuild as getAutomationBuild, automationPreviewRuns, createAutomationPreview, automationAppPreviews, previewChangeRequests, createPreviewChangeRequest, applyPreviewChange } from "@/lib/api";
  import { mergeAnalysisRuns, upsertAnalysisRun } from "@/lib/analysis-history";
import { normalizePreviewFields } from "@/lib/preview-versions";
import { previewOutcome } from "@/lib/preview-outcome";
import { TabTranscriptCapture } from "./tab-transcript-capture";
import { summarizeEvents, unresolvedEvidence } from "@/lib/activity-feed";


function createDeviceId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID().replaceAll("-", "");
  if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
    const bytes = new Uint8Array(16);
    crypto.getRandomValues(bytes);
    return Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
  }
  throw new Error("Secure browser randomness is required to join a meeting.");
}

function snapshotSuggestedCriteria(task: DevelopmentTask): string[] {
  const body = task.requirement_snapshot.body;
  if (!body || typeof body !== "object" || Array.isArray(body)) return [];
  const values = (body as Record<string, unknown>).suggested_acceptance_criteria;
  return Array.isArray(values) ? values.filter((value): value is string => typeof value === "string") : [];
}

function snapshotApprovedScope(task: DevelopmentTask): string | null {
  const body = task.requirement_snapshot.body;
  if (!body || typeof body !== "object" || Array.isArray(body)) return null;
  const statement = (body as Record<string, unknown>).statement;
  return typeof statement === "string" && statement.trim() ? statement : null;
}

function formatAutomationRoute(rule: Record<string, unknown>): string {
  if (typeof rule.condition === "string" && typeof rule.action === "string") return `${rule.condition} → ${rule.action}`;
  const region = typeof rule.region === "string" ? rule.region : "region";
  const queue = typeof rule.queue === "string" ? rule.queue : "route";
  return `${region} → ${queue}`;
}

function resolveAutomationSystem(spec: AutomationSpec, reference: unknown): Record<string, unknown> | undefined {
  if (typeof reference !== "string") return undefined;
  return spec.systems.find(system => typeof system.name === "string" && system.name.toLowerCase() === reference.toLowerCase());
}

function MeetingControls({ leave }: { leave: () => void }) {
  const { localParticipant, isMicrophoneEnabled, isCameraEnabled, isScreenShareEnabled } = useLocalParticipant();
  const participants = useParticipants();
  const tracks = useTracks([Track.Source.Camera, Track.Source.ScreenShare]);
  const connection = useConnectionState();
  const [error, setError] = useState("");
  async function device(action: () => Promise<unknown>) {
    try { setError(""); await action(); } catch (e) { setError(e instanceof Error ? e.message : "Device access failed."); }
  }
  return <>
    <p role="status" data-testid="connection">{connection}</p>
    <RoomAudioRenderer />
    <div className="controls">
      <button onClick={() => device(() => localParticipant.setMicrophoneEnabled(!isMicrophoneEnabled))}>{isMicrophoneEnabled ? "Mute microphone" : "Enable microphone"}</button>
      <button onClick={() => device(() => localParticipant.setCameraEnabled(!isCameraEnabled))}>{isCameraEnabled ? "Stop camera" : "Enable camera"}</button>
      <button onClick={() => device(() => localParticipant.setScreenShareEnabled(!isScreenShareEnabled))}>{isScreenShareEnabled ? "Stop sharing" : "Share screen"}</button>
      <button className="secondary" onClick={leave}>Leave meeting</button>
    </div>
    {error && <p role="alert" className="error">{error}</p>}
    <h3>Participants ({participants.length})</h3>
    <ul data-testid="participants">{participants.map(p => <li key={p.identity}>{p.identity}{p.isLocal ? " (you)" : ""}</li>)}</ul>
    <div className="media-grid">{tracks.map(track => <figure key={`${track.participant.identity}-${track.source}`}><VideoTrack trackRef={track} /><figcaption>{track.participant.identity} · {track.source}</figcaption></figure>)}</div>
  </>;
}

export default function LiveWorkspace({ params }: { params: Promise<{ projectId: string }> }) {
  const { projectId } = use(params);
  const [sessions, setSessions] = useState<LiveSession[]>([]);
  const [selected, setSelected] = useState<LiveSession | null>(null);
  const [join, setJoin] = useState<LiveJoin | null>(null);
  const [closingRoom, setClosingRoom] = useState(false);
  const [deviceId] = useState(createDeviceId);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [events, setEvents] = useState<{ id: string; type: string }[]>([]);
  const [transcript, setTranscript] = useState<TranscriptLine[]>([]);
  const [scope, setScope] = useState<ScopeItem[]>([]);
  const [scopeError, setScopeError] = useState("");
  const [externalParticipantId, setExternalParticipantId] = useState("");
  const [editingScopeId, setEditingScopeId] = useState<string | null>(null);
  const [editingScopeTitle, setEditingScopeTitle] = useState("");
  const [editingScopeBody, setEditingScopeBody] = useState("");
  const [editingScopeKind, setEditingScopeKind] = useState<ScopeItem["kind"]>("proposal");
  const [editingScopeConfiguration, setEditingScopeConfiguration] = useState("{}");
  const [selectedBuildItems, setSelectedBuildItems] = useState<string[]>([]);
  const [automationBuild, setAutomationBuild] = useState<AutomationBuild | null>(null);
  const [previewRuns, setPreviewRuns] = useState<AutomationPreviewRun[]>([]);
  const [previewLead, setPreviewLead] = useState('{"name":"Ada Lovelace","email":"ada@example.com","region":"NA"}');
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [appPreview, setAppPreview] = useState<AutomationAppPreview | null>(null);
  const [appPreviews, setAppPreviews] = useState<AutomationAppPreview[]>([]);
  const [selectedPreviewVersion, setSelectedPreviewVersion] = useState("");
  const [changeRequests, setChangeRequests] = useState<AutomationPreviewChangeRequest[]>([]);
  const [changeRequestText, setChangeRequestText] = useState("");
  const [changeRequestBusy, setChangeRequestBusy] = useState(false);
  const [changeRequestError, setChangeRequestError] = useState("");
  const [buildError, setBuildError] = useState("");
  const [agent, setAgent] = useState("off");
  const [voiceError, setVoiceError] = useState("");
  const agentLabel = agent === "disabled" ? "unavailable" : agent === "queued" ? "connecting" : agent === "running" ? "listening" : agent === "thinking" ? "thinking" : agent === "speaking" ? "speaking" : agent === "failed" ? "failed" : agent === "unavailable" ? "unavailable" : agent === "stopped" ? "off" : agent === "off" ? "off" : "thinking";
  const [items, setItems] = useState<Artifact[]>([]);
  const [selectedArtifact, setSelectedArtifact] = useState<Artifact | null>(null);
  const [artifactError, setArtifactError] = useState("");
  const [artifactBusy, setArtifactBusy] = useState(false);
  const [tasks, setTasks] = useState<DevelopmentTask[]>([]);
  const [selectedTask, setSelectedTask] = useState<DevelopmentTask | null>(null);
  const [taskCriteria, setTaskCriteria] = useState("");
  const [taskHandoffText, setTaskHandoffText] = useState("");
  const [taskError, setTaskError] = useState("");
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState<"requirement" | "decision">("requirement");
  const [sourceText, setSourceText] = useState("");
  const [sourceId, setSourceId] = useState("");
  const [analysis, setAnalysis] = useState<TextAnalysis | null>(null);
  const [analysisRunState, setAnalysisRunState] = useState<AnalysisRun | null>(null);
  const [analysisHistory, setAnalysisHistory] = useState<AnalysisRun[]>([]);
  const [analysisBusy, setAnalysisBusy] = useState(false);
  const [automationExportText, setAutomationExportText] = useState("");
  const [automationExportPayload, setAutomationExportPayload] = useState<Record<string, unknown> | null>(null);
  const [automationLead, setAutomationLead] = useState('{"name":"Ada Lovelace","email":"ada@example.com","region":"NA"}');
  const [automationResult, setAutomationResult] = useState<Record<string, unknown> | null>(null);
  const [automationError, setAutomationError] = useState("");
  const report = (e: unknown) => setError(e instanceof Error ? e.message : "Request failed.");
  const voiceReport = (e: unknown) => setVoiceError(e instanceof Error ? e.message : "Voice connection failed.");
  const handleDisconnected = (reason?: unknown) => {
    const detail = reason instanceof Error ? reason.message : String(reason ?? "");
    if (!closingRoom && detail.toUpperCase().includes("DUPLICATE_IDENTITY")) {
      setVoiceError("This browser connection was replaced by another connection. Rejoin to continue.");
    } else if (!closingRoom && detail) {
      setVoiceError(`Meeting disconnected: ${detail}`);
    }
    setJoin(null);
    setClosingRoom(false);
  };
  const handleSpeechLine = useCallback((line: TranscriptLine) => {
    setTranscript(old => old.some(row => row.id === line.id) ? old : [...old, line]);
  }, []);
  const refresh = useCallback(async () => {
    const rows = await request<LiveSession[]>(`/projects/${projectId}/live-sessions`);
    setSessions(rows);
    const requested = new URLSearchParams(window.location.search).get("session");
    setSelected(old => rows.find(row => row.id === (old?.id ?? requested)) ?? old);
  }, [projectId]);
  useEffect(() => {
    let cancelled = false;
    request<LiveSession[]>(`/projects/${projectId}/live-sessions`).then(rows => {
      if (cancelled) return;
      setSessions(rows);
      const requested = new URLSearchParams(window.location.search).get("session");
      setSelected(rows.find(row => row.id === requested) ?? null);
    }).catch(report);
    return () => { cancelled = true; };
  }, [projectId]);
  const selectedId = selected?.id;
  const selectedIdRef = useRef<string | undefined>(selectedId);
  useEffect(() => { selectedIdRef.current = selectedId; }, [selectedId]);
  useEffect(() => {
    if (!selectedId) return;
    let cancelled = false;
    const isCurrent = () => !cancelled && selectedIdRef.current === selectedId;
    const poll = async () => {
      try {
        const current = await request<LiveSession>(`/live-sessions/${selectedId}`);
        if (!isCurrent()) return;
        setSelected(current);
        if (current.status === "ended" || current.status === "failed") { setClosingRoom(true); setSelected(current); clearInterval(timer); }
        const nextEvents = await request<{ id: string; type: string }[]>(`/live-sessions/${selectedId}/events`);
        if (!isCurrent()) return;
        setEvents(nextEvents);
        const nextTranscript = await transcriptLines(selectedId);
        if (!isCurrent()) return;
        setTranscript(nextTranscript);
        const nextScope = await scopeItems(selectedId);
        if (!isCurrent()) return;
        setScope(nextScope);
        const nextItems = await artifacts(selectedId);
        if (!isCurrent()) return;
        setItems(nextItems);
        const nextTasks = await developmentTasks(projectId);
        if (!isCurrent()) return;
        setTasks(nextTasks);
        const builds = await request<AutomationBuild[]>(`/live-sessions/${selectedId}/automation-builds`);
        if (!isCurrent()) return;
        const latestBuild = builds[0] ?? null;
        setAutomationBuild(latestBuild);
        if (latestBuild) {
          setPreviewRuns(await automationPreviewRuns(latestBuild.id));
          try {
            const generatedVersions = await automationAppPreviews(latestBuild.id);
            if (!isCurrent()) return;
            const generated = generatedVersions[0] ?? null;
            setAppPreviews(generatedVersions);
            setAppPreview(generated);
            setChangeRequests(generated ? await previewChangeRequests(generated.id) : []);
          } catch (appError) {
            if (!(appError instanceof ApiError && appError.status === 404)) throw appError;
            setAppPreview(null);
            setAppPreviews([]);
            setChangeRequests([]);
          }
        } else {
          setAppPreview(null);
          setAppPreviews([]);
          setChangeRequests([]);
        }
        if (!isCurrent()) return;
        const runs = await analysisRuns(selectedId);
        if (!isCurrent()) return;
        setAnalysisHistory(old => mergeAnalysisRuns(old, runs));
        const run = await request<{ status: string }>(`/live-sessions/${selectedId}/ai-agent`);
        if (!isCurrent()) return;
        setAgent(run.status);
      } catch (e) { if (isCurrent()) { if (e instanceof ApiError && [401, 403, 404].includes(e.status)) setJoin(null); report(e); } }
    };
    const timer = setInterval(poll, 3000); void poll(); return () => { cancelled = true; clearInterval(timer); };
  }, [projectId, selectedId]);
  useEffect(() => {
    if (!automationBuild || appPreviews.length === 0) return;
    const storageKey = `tellsmith-preview-version:${automationBuild.id}`;
    const stored = window.localStorage.getItem(storageKey);
    const nextVersion = (previous: string) => {
      if (previous && appPreviews.some(preview => String(preview.version) === previous)) return previous;
      if (stored && appPreviews.some(preview => String(preview.version) === stored)) return stored;
      return String(appPreviews[0].version);
    };
    const timer = window.setTimeout(() => setSelectedPreviewVersion(nextVersion), 0);
    return () => window.clearTimeout(timer);
  }, [automationBuild, appPreviews]);
  const activeAppPreview = (() => {
    const preview = appPreviews.find(item => String(item.version) === selectedPreviewVersion) ?? appPreviews[0] ?? null;
    return preview ? { ...preview, preview_fields: normalizePreviewFields(preview.preview_fields) } : null;
  })();
  const activeRunId = analysisRunState?.id;
  const activeRunStatus = analysisRunState?.status;
  useEffect(() => {
    if (!activeRunId || !["queued", "running"].includes(activeRunStatus ?? "")) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const run = await analysisRun(activeRunId);
        if (cancelled) return;
        setAnalysisRunState(run);
        setAnalysis(run.result);
        if (selectedIdRef.current !== selectedId) return;
        setAnalysisHistory(old => upsertAnalysisRun(old, run));
        if (["queued", "running"].includes(run.status)) timer = setTimeout(poll, 1000);
      } catch (e) {
        if (!cancelled) { report(e); timer = setTimeout(poll, 3000); }
      }
    };
    timer = setTimeout(poll, 500);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [activeRunId, activeRunStatus, selectedId]);
  async function action(fn: () => Promise<void>) { setBusy(true); setError(""); try { await fn(); } catch (e) { report(e); } finally { setBusy(false); } }
  async function voiceAction(fn: () => Promise<void>) { setBusy(true); setVoiceError(""); try { await fn(); } catch (e) { voiceReport(e); } finally { setBusy(false); } }
  async function analyze() {
    if (!selected) return;
    const sessionId = selected.id;
    setAnalysisBusy(true); setError(""); setAnalysis(null);
    try { const run = await analyzeText(sessionId, sourceText, sourceId); if (selectedIdRef.current !== sessionId) return; setAnalysisRunState(run); setAnalysisHistory(old => upsertAnalysisRun(old, run)); if (run.result) setAnalysis(run.result); else if (run.status === "failed") report(run.error_message ?? "Text analysis failed."); }
    catch (e) { report(e); }
    finally { setAnalysisBusy(false); }
  }
  async function updateAnalysisRun(runId: string, operation: (id: string) => Promise<AnalysisRun>) {
    const sessionId = selectedIdRef.current;
    try {
      const updated = await operation(runId);
      if (!sessionId || selectedIdRef.current !== sessionId) return;
      setAnalysisRunState(updated);
      setAnalysis(updated.result);
      setAnalysisHistory(old => upsertAnalysisRun(old, updated));
    } catch (e) { report(e); }
  }
  async function selectArtifact(id: string) {
    setArtifactBusy(true); setArtifactError("");
    try { setSelectedArtifact(await artifactDetail(id)); }
    catch (e) { setArtifactError(e instanceof Error ? e.message : "Could not load artifact details."); }
    finally { setArtifactBusy(false); }
  }
  async function approveSelectedArtifact() {
    if (!selectedArtifact) return;
    setArtifactBusy(true); setArtifactError("");
    try {
      const approved = await approveArtifact(selectedArtifact.id);
      setSelectedArtifact(approved);
      setItems(old => old.map(item => item.id === approved.id ? approved : item));
    } catch (e) { setArtifactError(e instanceof Error ? e.message : "Approval failed."); }
    finally { setArtifactBusy(false); }
  }
  async function createTaskFromArtifact() {
    if (!selectedArtifact) return;
    setArtifactBusy(true); setArtifactError("");
    try { const task = await createDevelopmentTask(selectedArtifact.id); setTasks(old => [task, ...old.filter(item => item.id !== task.id)]); setSelectedTask(task); }
    catch (e) { setArtifactError(e instanceof Error ? e.message : "Could not create development task."); }
    finally { setArtifactBusy(false); }
  }
  async function selectTask(id: string) {
    setTaskError("");
    try { setSelectedTask(await taskDetail(id)); setTaskHandoffText(""); }
    catch (e) { setTaskError(e instanceof Error ? e.message : "Could not load task details."); }
  }
  async function confirmCriteria() {
    if (!selectedTask) return;
    const criteria = taskCriteria.split("\n").map(value => value.trim()).filter(Boolean);
    if (!criteria.length) { setTaskError("Enter at least one confirmed acceptance criterion."); return; }
    try { const task = await confirmTaskCriteria(selectedTask.id, criteria); setSelectedTask(task); setTasks(old => old.map(item => item.id === task.id ? task : item)); setTaskCriteria(""); }
    catch (e) { setTaskError(e instanceof Error ? e.message : "Could not confirm criteria."); }
  }
  async function loadHandoff() {
    if (!selectedTask) return;
    try { setTaskHandoffText((await taskHandoff(selectedTask.id)).markdown); }
    catch (e) { setTaskError(e instanceof Error ? e.message : "Task is not ready for handoff."); }
  }
  async function loadAutomationExport() {
    if (!selectedArtifact) return;
    setAutomationError("");
    try {
      const exported = await automationExport(selectedArtifact.id);
      setAutomationExportPayload(exported.workflow);
      setAutomationExportText(JSON.stringify(exported.workflow, null, 2));
    }
    catch (e) { setAutomationError(e instanceof Error ? e.message : "Automation export is not ready."); }
  }
  async function runAutomation() {
    if (!selectedArtifact) return;
    setAutomationError(""); setAutomationResult(null);
    try {
      const lead = JSON.parse(automationLead) as Record<string, unknown>;
      setAutomationResult(await executeAutomation(selectedArtifact.id, lead));
    } catch (e) { setAutomationError(e instanceof Error ? e.message : "Controlled execution failed."); }
  }
  async function copyHandoff() { if (taskHandoffText) await navigator.clipboard.writeText(taskHandoffText); }
  function downloadHandoff() { if (!taskHandoffText || !selectedTask) return; const url = URL.createObjectURL(new Blob([taskHandoffText], { type: "text/markdown" })); const link = document.createElement("a"); link.href = url; link.download = `tellsmith-task-${selectedTask.id}.md`; link.click(); URL.revokeObjectURL(url); }
  function downloadAutomationExport() {
    if (!automationExportPayload || !selectedArtifact) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(automationExportPayload, null, 2)], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `tellsmith-n8n-${selectedArtifact.id}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }
  const leave = () => voiceAction(async () => { if (selected) await leaveLiveSession(selected.id, deviceId); setClosingRoom(true); });
  async function bindCurrentEngineer() {
    if (!selected) return;
    setScopeError("");
    try {
      if (join) setSelected(await bindEngineer(selected.id, join.participant_id));
      else if (externalParticipantId.trim()) setSelected(await request<LiveSession>(`/live-sessions/${selected.id}/engineer-binding`, { method: "POST", body: JSON.stringify({ external_participant_id: externalParticipantId.trim() }) }, true));
      else throw new Error("Enter the meeting engineer participant ID.");
    }
    catch (e) { setScopeError(e instanceof Error ? e.message : "Could not bind engineer participant."); }
  }
  async function runScopeExtraction() {
    if (!selected) return;
    setScopeError("");
    try { await extractScope(selected.id); setScope(await scopeItems(selected.id)); }
    catch (e) { setScopeError(e instanceof Error ? e.message : "Transcript extraction failed."); }
  }
  async function scopeAction(item: ScopeItem, operation: (id: string) => Promise<ScopeItem>) {
    setScopeError("");
    try { const updated = await operation(item.id); setScope(old => old.map(row => row.id === updated.id ? updated : row)); }
    catch (e) { setScopeError(e instanceof Error ? e.message : "Scope update failed."); }
  }
  async function saveScopeEdit(item: ScopeItem) {
    setScopeError("");
    try {
      let configuration: Record<string, unknown>;
      try { configuration = JSON.parse(editingScopeConfiguration) as Record<string, unknown>; } catch { throw new Error("Configuration must be valid JSON."); }
      const updated = await updateScopeItem(item.id, { kind: editingScopeKind, title: editingScopeTitle.trim(), body: editingScopeBody.trim(), configuration });
      setScope(old => old.map(row => row.id === updated.id ? updated : row));
      setEditingScopeId(null);
    } catch (e) { setScopeError(e instanceof Error ? e.message : "Could not save scope edit."); }
  }
  async function startAutomationBuild() {
    if (!selected || !selectedBuildItems.length) return;
    setBuildError("");
    try {
      const build = await createAutomationBuild(selected.id, selectedBuildItems);
      setAutomationBuild(build);
      setPreviewRuns([]);
      const poll = async () => {
        const next = await getAutomationBuild(build.id); setAutomationBuild(next);
        if (["queued", "importing", "testing"].includes(next.status)) window.setTimeout(() => void poll(), 1500);
      };
      if (["queued", "importing", "testing"].includes(build.status)) window.setTimeout(() => void poll(), 500);
    } catch (e) { setBuildError(e instanceof Error ? e.message : "Could not start build and test."); }
  }
  async function runBuildPreview() {
    if (!automationBuild) return;
    setPreviewBusy(true); setPreviewError("");
    try {
      const lead = JSON.parse(previewLead) as Record<string, unknown>;
      const run = await createAutomationPreview(automationBuild.id, lead);
      setPreviewRuns(old => [run, ...old.filter(item => item.id !== run.id)]);
    } catch (e) { setPreviewError(e instanceof Error ? e.message : "Automation preview failed."); }
    finally { setPreviewBusy(false); }
  }
  async function submitPreviewChangeRequest() {
    if (!appPreview || !changeRequestText.trim()) return;
    setChangeRequestBusy(true); setChangeRequestError("");
    try {
      const created = await createPreviewChangeRequest(appPreview.id, changeRequestText.trim());
      setChangeRequests(old => [created, ...old]);
      setChangeRequestText("");
    } catch (e) { setChangeRequestError(e instanceof Error ? e.message : "Could not submit the change request."); }
    finally { setChangeRequestBusy(false); }
  }
  async function applyPreviewChangeRequest(requestItem: AutomationPreviewChangeRequest) {
    if (!appPreview) return;
    setChangeRequestBusy(true); setChangeRequestError("");
    try {
      await applyPreviewChange(appPreview.id, requestItem.id);
      const versions = await automationAppPreviews(automationBuild!.id);
      setAppPreviews(versions); setAppPreview(versions[0] ?? null);
      if (versions[0]) {
        const nextVersion = String(versions[0].version);
        setSelectedPreviewVersion(nextVersion);
        window.localStorage.setItem(`tellsmith-preview-version:${automationBuild!.id}`, nextVersion);
      }
      if (versions[0]) setChangeRequests(await previewChangeRequests(versions[0].id));
    } catch (e) { setChangeRequestError(e instanceof Error ? e.message : "Could not apply the preview change."); }
    finally { setChangeRequestBusy(false); }
  }
  return <main className="workspace">
    <header><div><Link href="/workspace">TellSmith workspace</Link><h1>Live engineering</h1><p>From Conversation to Verified Delivery.</p></div></header>
    {error && <p role="alert" className="error">{error}</p>}
    <section className="live-grid"><section className="panel stack">
      <h2>Project meetings</h2>
      <div className="controls"><button disabled={busy || !!join} onClick={() => action(async () => { const row = await createLiveSession(projectId); setSelected(row); await refresh(); })}>Start meeting</button><button className="secondary" disabled={busy} onClick={() => action(refresh)}>Refresh meetings</button></div>
      <label>Meeting<select aria-label="Meeting" value={selected?.id ?? ""} disabled={!!join} onChange={e => { setSelected(sessions.find(row => row.id === e.target.value) ?? null); setAnalysisRunState(null); setAnalysis(null); setAnalysisHistory([]); }}><option value="">Select a meeting</option>{sessions.map(row => <option key={row.id} value={row.id}>{new Date(row.created_at).toLocaleString()} · {row.status}</option>)}</select></label>
      {selected && <><p data-testid="meeting-status">Meeting {selected.status}</p><label>Invitation link<input aria-label="Invitation link" readOnly value={typeof window === "undefined" ? "" : `${window.location.origin}/workspace/live/${projectId}?session=${selected.id}`} /></label><p className="muted">Share with a registered organization member. A link alone does not grant access.</p>
        {!join && !["ended", "failed"].includes(selected.status) && <button disabled={busy} onClick={() => voiceAction(async () => { setClosingRoom(false); setJoin(await joinLiveSession(selected.id, deviceId)); })}>Join meeting</button>}
        {join && <LiveKitRoom token={join.token} serverUrl={join.livekit_url} connect={!closingRoom} audio={false} video={false} onError={voiceReport} onDisconnected={handleDisconnected}><MeetingControls leave={leave} />{selected && <TabTranscriptCapture sessionId={selected.id} active={!closingRoom && selected.status === "active"} onLine={handleSpeechLine} />}</LiveKitRoom>
}
        {!["ended", "failed"].includes(selected.status) && <button className="secondary" disabled={busy} onClick={() => action(async () => { await request(`/live-sessions/${selected.id}/end`, { method: "POST" }, true); setClosingRoom(true); await refresh(); })}>End meeting for everyone</button>}
      </>}
    </section><aside className="panel stack"><h2>AI engineer</h2><p role="status" data-testid="ai-state">{agentLabel}</p>{agent === "disabled" ? <p className="muted">Voice AI is unavailable because the worker is disabled. Text analysis below remains available.</p> : <><button disabled={busy || !join || agent === "unavailable"} onClick={() => voiceAction(async () => { const run = await request<{ status: string }>(`/live-sessions/${selected!.id}/ai-agent`, { method: "POST" }, true); setAgent(run.status); })}>Enable voice AI</button><p className="muted">Voice uses the configured LiveKit worker and speech providers. No meeting recording is stored.</p></>}{voiceError && <p role="alert" className="error">{voiceError}</p>}<h2>Engineering activity</h2><ul data-testid="activity-feed">{summarizeEvents(events).map(row => <li key={row.key} className={row.tone === "warning" ? "error" : undefined}>{row.label}{row.count > 1 ? ` \u00d7${row.count}` : ""}</li>)}</ul><section data-testid="working-preview"><h2>Working preview</h2>{!automationBuild && <p className="muted">Complete a successful lead-routing build to enable a synthetic preview.</p>}{automationBuild?.status === "outdated" && <p role="status" className="error">This build is outdated because locked scope changed. Build again from the current locked scope.</p>}{automationBuild && ["queued", "importing", "testing"].includes(automationBuild.status) && <p role="status">Build in progress; preview will be available after verification.</p>}{automationBuild?.status === "failed" && <p role="alert" className="error">Preview unavailable because the build failed: {automationBuild.error_message ?? "unknown build error"}</p>}{automationBuild?.status === "succeeded" && <><p className="muted">Synthetic lead only. Execution uses the isolated mock CRM; no real customer system or credentials are contacted.</p><label>Preview lead JSON<textarea aria-label="Preview lead JSON" value={previewLead} onChange={e => setPreviewLead(e.target.value)} /></label><button disabled={previewBusy} onClick={() => void runBuildPreview()}>{previewBusy ? "Running preview…" : "Run automation preview"}</button>{previewError && <p role="alert" className="error">{previewError}</p>}{previewRuns.length > 0 && <ul data-testid="preview-results">{previewRuns.map(run => <li key={run.id}><strong>{run.status}</strong>{run.execution_id ? ` · n8n execution ${run.execution_id}` : " · no execution recorded"}{run.error_message ? ` · ${run.error_message}` : ""}<details><summary>Preview evidence</summary><pre>{JSON.stringify(run.result, null, 2)}</pre></details></li>)}</ul>}{previewRuns.length === 0 && <p className="muted">No preview runs yet.</p>}</>}</section></aside></section>
    {automationBuild?.status === "succeeded" && appPreviews.length > 0 && <section className="panel stack" data-testid="generated-app-preview"><h2>Generated app previews</h2><p className="muted">Each version is generated from the locked lead-routing requirement. Synthetic data only; no real CRM is contacted.</p><label>Active preview version<select aria-label="Preview version" value={selectedPreviewVersion} onChange={e => { setSelectedPreviewVersion(e.target.value); window.localStorage.setItem(`tellsmith-preview-version:${automationBuild.id}`, e.target.value); }}>{appPreviews.map(version => <option key={version.id} value={version.version}>Version {version.version}{version.version === appPreview?.version ? " · current" : ""}</option>)}</select></label><div className="preview-version-compare"><strong>Selected Version {activeAppPreview?.version}</strong><span> · {activeAppPreview?.version === appPreview?.version ? "current build" : "historical version"}</span><p className="muted">Form fields: {activeAppPreview?.preview_fields.join(", ") || "not recorded"}</p></div>{activeAppPreview && <article className="panel stack"><h3>Version {activeAppPreview.version}{activeAppPreview.version === appPreview?.version ? " · current" : ""}</h3>{activeAppPreview.change_request_id && <p className="muted">Created by engineer-applied change request {activeAppPreview.change_request_id}.</p>}<iframe title={`Generated lead intake preview version ${activeAppPreview.version}`} sandbox="allow-forms allow-scripts allow-same-origin" src={`${apiBaseUrl}${activeAppPreview.preview_url}`} style={{ width: "100%", minHeight: 620, border: "1px solid #dce2ed", borderRadius: 12 }} />{activeAppPreview.version === appPreview?.version && <><details><summary>Technical details</summary><p>App hash: {activeAppPreview.app_hash ?? "not recorded"}</p><p>Scope hash: {activeAppPreview.scope_hash}</p><p>Workflow hash: {activeAppPreview.workflow_hash}</p></details><label>Request a change<textarea aria-label="Preview change request" value={changeRequestText} onChange={e => setChangeRequestText(e.target.value)} placeholder="Describe a supported change, for example: Add a company field to the lead intake form." /></label><button className="secondary" disabled={changeRequestBusy || !changeRequestText.trim()} onClick={() => void submitPreviewChangeRequest()}>{changeRequestBusy ? "Submitting…" : "Request change"}</button>{changeRequestError && <p role="alert" className="error">{changeRequestError}</p>}{changeRequests.length > 0 && <ul data-testid="preview-change-requests">{changeRequests.map(requestItem => <li key={requestItem.id}><strong>{requestItem.status}</strong>: {requestItem.request_text}{requestItem.status === "open" && <button className="secondary" disabled={changeRequestBusy} onClick={() => void applyPreviewChangeRequest(requestItem)}>Apply supported change</button>}</li>)}</ul>}</>}</article>}</section>}
    {automationBuild?.status === "succeeded" && appPreview?.status === "outdated" && <section className="panel stack" data-testid="generated-app-preview"><h2>Generated app preview unavailable</h2><p role="status" className="error">The locked scope or workflow changed. Build again to generate a current preview.</p></section>}
    {automationBuild?.status === "succeeded" && previewRuns.map(run => ({ run, outcome: previewOutcome(automationBuild, run) })).find(entry => entry.outcome) && <section className="panel stack" data-testid="preview-summary"><h2>Latest preview outcome</h2>{previewRuns.map(run => ({ run, outcome: previewOutcome(automationBuild, run) })).filter((entry): entry is { run: AutomationPreviewRun; outcome: { label: string; receipt: string } } => Boolean(entry.outcome)).slice(0, 1).map(({ run, outcome }) => <div key={run.id}><p>{outcome.label}</p><p>Mock CRM receipt: {outcome.receipt}</p></div>)}</section>}
    {selected && <section className="panel stack"><h2>Live scope</h2>
      <p className="muted">Transcript evidence is preserved verbatim. Only the explicitly bound engineer can lock scope; locking never approves, builds, exports, or dispatches work.</p>
      <div className="controls"><span>Engineer: {selected.engineer_user_id ? <span title={selected.engineer_external_participant_id ?? undefined}>bound</span> : "not bound"}</span>{!selected.engineer_user_id && <><input aria-label="External engineer participant ID" placeholder="Meeting participant ID" value={externalParticipantId} onChange={e => setExternalParticipantId(e.target.value)} /><button className="secondary" onClick={() => void bindCurrentEngineer()}>Bind me as engineer</button></>}<button className="secondary" disabled={!transcript.length} onClick={() => void runScopeExtraction()}>Extract scope from transcript</button></div>
      {scopeError && <p role="alert" className="error">{scopeError}</p>}
      <div className="scope-grid">{(["needs_evidence", "problem", "proposal", "question", "locked", "rejected"] as const).map(lane => <section className="panel stack" key={lane}><h3>{lane === "needs_evidence" ? "Needs evidence" : lane === "rejected" ? "Dropped" : lane === "question" ? "Open questions" : lane[0].toUpperCase() + lane.slice(1)}</h3>{scope.filter(item => lane === "needs_evidence" ? item.status === "needs_evidence" : lane === "locked" ? item.status === "locked" : lane === "rejected" ? item.status === "rejected" : item.kind === lane && item.status === "proposed").map(item => <article key={item.id}>{editingScopeId === item.id ? <><select aria-label="Scope label" value={editingScopeKind} onChange={e => setEditingScopeKind(e.target.value as ScopeItem["kind"])}><option value="problem">Problem</option><option value="proposal">Proposed</option><option value="question">Open question</option></select><input value={editingScopeTitle} onChange={e => setEditingScopeTitle(e.target.value)} /><textarea value={editingScopeBody} onChange={e => setEditingScopeBody(e.target.value)} /><label>Structured build configuration (JSON)<textarea value={editingScopeConfiguration} onChange={e => setEditingScopeConfiguration(e.target.value)} /></label><div className="controls"><button className="secondary" onClick={() => void saveScopeEdit(item)}>Save edit</button><button className="secondary" onClick={() => setEditingScopeId(null)}>Cancel</button></div></> : <><strong>{item.title}</strong><p>{item.body}</p>{item.evidence.length > 0 && <blockquote className="muted">“{item.evidence[0].excerpt}” — {item.evidence[0].speaker_id}</blockquote>}{item.status === "needs_evidence" && <p role="alert" className="error">Not verified. {unresolvedEvidence(item.configuration).length > 0 ? `These quotes were not found in the transcript: ${unresolvedEvidence(item.configuration).map(q => `“${q}”`).join(", ")}.` : "No supporting quote was cited."} Drop it, or confirm it with the client so it is said on the record.</p>}{item.evidence.length > 1 && <details><summary>All evidence ({item.evidence.length})</summary><ul>{item.evidence.map((ev, i) => <li key={`${ev.line_id}-${i}`}>“{ev.excerpt}” · {ev.speaker_id} · {ev.timestamp}</li>)}</ul></details>}<div className="controls">{item.status === "proposed" && selected.engineer_user_id && <><button className="secondary" onClick={() => { setEditingScopeId(item.id); setEditingScopeTitle(item.title); setEditingScopeBody(item.body); setEditingScopeKind(item.kind); setEditingScopeConfiguration(JSON.stringify(item.configuration ?? {}, null, 2)); }}>Edit</button><button className="secondary" onClick={() => void scopeAction(item, lockScopeItem)}>Lock scope</button><button className="secondary" onClick={() => void scopeAction(item, rejectScopeItem)}>Drop</button></>}{item.status === "locked" && selected.engineer_user_id && <label><input type="checkbox" checked={selectedBuildItems.includes(item.id)} onChange={e => setSelectedBuildItems(old => e.target.checked ? [...old, item.id] : old.filter(id => id !== item.id))} /> Select for build</label>}{item.status === "rejected" && selected.engineer_user_id && <button className="secondary" onClick={() => void scopeAction(item, reproposeScopeItem)}>Re-propose</button>}{item.status === "needs_evidence" && selected.engineer_user_id && <button className="secondary" onClick={() => void scopeAction(item, rejectScopeItem)}>Drop</button>}</div></>}</article>)}</section>)}</div>
      {selected.engineer_user_id && <section className="panel stack" data-testid="scope-build"><h3>Build and test</h3><p className="muted">Only selected locked scope items are used. Unsupported or incomplete configuration is blocked.</p><button disabled={!selectedBuildItems.length || Boolean(automationBuild && ["queued", "importing", "testing"].includes(automationBuild.status))} onClick={() => void startAutomationBuild()}>Build and test</button>{buildError && <p role="alert" className="error">{buildError}</p>}{automationBuild && <details open><summary>Build {automationBuild.status}</summary><p>Scope hash: {automationBuild.scope_hash}</p><p>Workflow hash: {automationBuild.workflow_hash ?? "not generated"}</p><p>n8n workflow: {automationBuild.n8n_workflow_id ?? "not imported"}</p><pre>{JSON.stringify(automationBuild.test_results, null, 2)}</pre>{automationBuild.error_message && <p role="alert" className="error">{automationBuild.error_message}</p>}</details>}</section>}
<section className="panel stack"><h3>Live transcript</h3>{transcript.length === 0 ? <p className="muted">No transcript lines yet.</p> : <ul>{transcript.map(line => <li key={line.id} data-testid="transcript-line"><strong>{line.speaker_identity}</strong> · {new Date(line.occurred_at).toLocaleTimeString()} — {line.text}</li>)}</ul>}</section>

      <h2>Requirements and decisions</h2>
      <p>Drafts require explicit human approval. No implementation is triggered.</p>
      <h3>Analyze conversation text</h3>
      <p className="muted">Submitted text is source material. Evidence must match it exactly; suggested acceptance criteria are clearly labeled as AI suggestions.</p>
      <label>Source identifier (optional)<input maxLength={128} value={sourceId} onChange={e => setSourceId(e.target.value)} placeholder="e.g. client-notes-01" /></label>
      <label>Conversation text<textarea required maxLength={20000} rows={8} value={sourceText} onChange={e => setSourceText(e.target.value)} placeholder="Paste the client’s requirements or notes." /></label>
      <button disabled={analysisBusy || !sourceText.trim()} onClick={() => void analyze()}>{analysisBusy ? "Analyzing…" : "Analyze with Groq"}</button>
      {analysisRunState && <p role="status">Analysis run {analysisRunState.status} · attempt {analysisRunState.attempts}/{analysisRunState.max_attempts}{analysisRunState.error_message ? ` · ${analysisRunState.error_message}` : ""}</p>}
      {!!analysisHistory.length && <details><summary>Analysis run history</summary><ul>{analysisHistory.map(run => <li key={run.id}>{run.status} · {run.attempts}/{run.max_attempts}{run.error_message ? ` · ${run.error_message}` : ""}{(run.status === "queued" || run.status === "running") && <button className="secondary" onClick={() => void updateAnalysisRun(run.id, cancelAnalysisRun)}>Cancel</button>}{run.status === "failed" && <button className="secondary" onClick={() => void updateAnalysisRun(run.id, retryAnalysisRun)}>Retry</button>}{run.status === "succeeded" && run.result && <button className="secondary" onClick={() => { setAnalysisRunState(run); setAnalysis(run.result); }}>Open result</button>}</li>)}</ul></details>}
      {analysis && <div className="stack" data-testid="text-analysis-result"><h3>{analysis.clarification_needed ? "Clarification needed" : "Draft findings"}</h3>
        {!!analysis.clarification_questions.length && <><p>Questions to resolve:</p><ul>{analysis.clarification_questions.map(question => <li key={question}>{question}</li>)}</ul></>}
        {analysis.automation_spec && <article className="panel stack" data-testid="automation-spec"><h3>Automation specification</h3><p><strong>{analysis.automation_spec.name}</strong> <span className="muted">(synthetic discovery data)</span></p><p>Trigger: {String(analysis.automation_spec.trigger.event ?? analysis.automation_spec.trigger.type ?? "Not specified")}</p><p>Required fields: {analysis.automation_spec.required_fields.join(", ") || "None"}</p><p>Routing: {analysis.automation_spec.routing_rules.map(formatAutomationRoute).join(", ") || "Not specified"}</p><p>Action: {analysis.automation_spec.actions.map(action => { const system = resolveAutomationSystem(analysis.automation_spec!, action.system); const endpoint = typeof system?.url === "string" ? ` → ${system.url}` : " → endpoint missing"; return `${String(action.type ?? "action")} via ${String(action.system ?? "system")}${endpoint}`; }).join(", ") || "Not specified"}</p>{analysis.automation_spec.missing_details.length > 0 && <><p className="error">Resolve before export:</p><ul>{analysis.automation_spec.missing_details.map(item => <li key={item}>{item}</li>)}</ul></>}</article>}
        {analysis.requirements.map(requirement => <article className="panel" key={requirement.title}><h4>{requirement.title}</h4><p>{requirement.statement}</p><p className="muted">Proposed acceptance criteria (AI suggestion): {requirement.suggested_acceptance_criteria.join("; ") || "None"}</p><p className="muted">Evidence: {requirement.evidence.map(evidence => `“${evidence.excerpt}”`).join("; ") || "No cited excerpt"}</p><button disabled={busy} onClick={() => action(async () => { await createArtifact(selected.id, "requirement", requirement.title, { statement: requirement.statement, suggested_acceptance_criteria: requirement.suggested_acceptance_criteria, evidence: requirement.evidence, automation_spec: analysis.automation_spec ?? null, provenance: { source: "text_analysis", source_id: requirement.evidence[0]?.source_id ?? null } }); setItems(await artifacts(selected.id)); })}>Save proposed requirement</button></article>)}
        {analysis.decisions.map(decision => <article className="panel" key={decision.title}><h4>{decision.kind === "exclusion" ? "Scope exclusion" : decision.kind === "deferred" ? "Deferred decision" : "Decision"}: {decision.title}</h4><p>{decision.statement}</p><p className="muted">Evidence: {decision.evidence.map(evidence => `“${evidence.excerpt}”`).join("; ") || "No cited excerpt"}</p><button disabled={busy} onClick={() => action(async () => { await createArtifact(selected.id, "decision", decision.title, { statement: decision.statement, kind: decision.kind, evidence: decision.evidence, provenance: { source: "text_analysis", kind: decision.kind, source_id: decision.evidence[0]?.source_id ?? null } }); setItems(await artifacts(selected.id)); })}>Save proposed decision</button></article>)}
      </div>}
      <form className="stack" onSubmit={e => { e.preventDefault(); void action(async () => { await createArtifact(selected.id, kind, title); setTitle(""); setItems(await artifacts(selected.id)); }); }}>
        <label>Artifact type<select value={kind} onChange={e => setKind(e.target.value as "requirement" | "decision")}><option value="requirement">Requirement</option><option value="decision">Decision</option></select></label>
        <label>Draft title<input required maxLength={200} value={title} onChange={e => setTitle(e.target.value)} /></label>
        <button disabled={busy}>Add draft</button>
      </form>
      {!items.length && <p>No requirements or decisions yet.</p>}
      <ul>{items.map(item => <li key={item.id}><button className="secondary" onClick={() => void selectArtifact(item.id)} disabled={artifactBusy}>{item.artifact_type}: {item.title} — {item.status}</button></li>)}</ul>
      {artifactError && <p role="alert" className="error">{artifactError}</p>}
      {Boolean(selectedArtifact?.body.automation_spec) && <p className="muted" data-testid="automation-label">TellSmith controlled execution is a simulation against a mock CRM. The experimental n8n JSON export contains no credentials; any n8n execution evidence is a separate recorded run for its stated approved artifact and export hash, not proof for a newly generated export.</p>}
      {selectedArtifact?.status === "approved" && selectedArtifact.artifact_type === "requirement" && automationExportPayload && <div className="controls"><button type="button" className="secondary" onClick={downloadAutomationExport}>Download n8n JSON</button></div>}
      {selectedArtifact && <article className="panel stack" data-testid="artifact-detail"><h3>Artifact details</h3><p><strong>{selectedArtifact.title}</strong></p><p>Status: {selectedArtifact.status}</p><p>Type: {selectedArtifact.artifact_type}</p>{selectedArtifact.artifact_type === "decision" && <p>Decision kind: {typeof selectedArtifact.body.kind === "string" ? (selectedArtifact.body.kind === "exclusion" ? "Scope exclusion" : selectedArtifact.body.kind === "deferred" ? "Deferred decision" : "Decision") : "Not recorded in this older artifact"}</p>}<p>Session: {selectedArtifact.live_session_id ?? "No session reference"}</p><details><summary>Technical details</summary><pre>{JSON.stringify(selectedArtifact.body, null, 2)}</pre></details>{Array.isArray(selectedArtifact.body.evidence) ? <><h4>Evidence</h4><ul>{(selectedArtifact.body.evidence as { excerpt?: unknown; source_id?: unknown }[]).map((evidence, index) => <li key={index}>“{typeof evidence.excerpt === "string" ? evidence.excerpt : "Evidence excerpt unavailable"}” · source: {typeof evidence.source_id === "string" ? evidence.source_id : "No source identifier recorded"}</li>)}</ul></> : <p className="muted">No structured evidence metadata was recorded in this artifact.</p>}{selectedArtifact.body.provenance ? <p>Provenance: {JSON.stringify(selectedArtifact.body.provenance)}</p> : <p className="muted">No text-analysis provenance was recorded in this artifact.</p>}{Array.isArray(selectedArtifact.body.suggested_acceptance_criteria) && <p>AI-suggested acceptance criteria: {selectedArtifact.body.suggested_acceptance_criteria.join("; ") || "None"}</p>}{selectedArtifact.status === "proposed" ? <><p className="muted">Approval is limited to organization owners and admins. Approval does not execute code or start an AI worker.</p><button disabled={artifactBusy} onClick={() => void approveSelectedArtifact()}>{artifactBusy ? "Approving…" : "Approve artifact"}</button></> : <p role="status">Approved by {selectedArtifact.approved_by_user_id ?? "an authorized reviewer"} at {selectedArtifact.approved_at ? new Date(selectedArtifact.approved_at).toLocaleString() : "time not recorded"}.</p>}{selectedArtifact.status === "approved" && selectedArtifact.artifact_type === "requirement" && <><button disabled={artifactBusy} onClick={() => void createTaskFromArtifact()}>Create development task</button>{selectedArtifact.body.automation_spec && <div className="panel stack" data-testid="automation-delivery"><h3>Deliver automation</h3><p className="muted">Synthetic workflow only. n8n export contains no credentials; execution uses TellSmith’s controlled mock CRM.</p><button onClick={() => void loadAutomationExport()}>Export n8n workflow JSON</button><button className="secondary" onClick={() => void runAutomation()}>Run controlled mock execution</button><label>Synthetic lead JSON<textarea value={automationLead} onChange={e => setAutomationLead(e.target.value)} /></label>{automationError && <p role="alert" className="error">{automationError}</p>}{automationExportText && <details open><summary>n8n export</summary><pre>{automationExportText}</pre></details>}{automationResult && <details open><summary>Execution evidence</summary><pre>{JSON.stringify(automationResult, null, 2)}</pre></details>}</div>}</>}</article>}
      <section className="panel stack"><h2>Development tasks</h2><p className="muted">Tasks are snapshots of approved requirements. Creating or exporting one does not execute code or launch Codex.</p>{!tasks.length && <p>No development tasks yet.</p>}<ul>{tasks.map(task => <li key={task.id}><button className="secondary" onClick={() => void selectTask(task.id)}>{task.title} — {task.status}</button></li>)}</ul>{taskError && <p role="alert" className="error">{taskError}</p>}{selectedTask && <article className="panel stack" data-testid="task-detail"><h3>{selectedTask.title}</h3><p>Status: {selectedTask.status}</p><p>Objective: {selectedTask.objective}</p><p>Source requirement: <button className="secondary" onClick={() => void selectArtifact(selectedTask.source_artifact_id)}>Open source requirement</button></p><h4>Approved scope</h4><p>{snapshotApprovedScope(selectedTask) ?? "Approved scope is missing from this task snapshot."}</p>{Array.isArray(selectedTask.scope.evidence) && <><h4>Evidence</h4><ul>{(selectedTask.scope.evidence as { excerpt?: string; source_id?: string }[]).map((item, index) => <li key={index}>“{item.excerpt ?? "Evidence unavailable"}” · source: {item.source_id ?? "not recorded"}</li>)}</ul></>}<p>AI-suggested acceptance criteria: {snapshotSuggestedCriteria(selectedTask).length ? snapshotSuggestedCriteria(selectedTask).join("; ") : "None recorded"}</p><details><summary>Technical snapshot</summary><pre>{JSON.stringify(selectedTask.requirement_snapshot, null, 2)}</pre></details><p>{selectedTask.confirmed_acceptance_criteria.length ? "Human-confirmed acceptance criteria:" : "Needs acceptance criteria."}</p>{selectedTask.confirmed_acceptance_criteria.length > 0 && <ul>{selectedTask.confirmed_acceptance_criteria.map(item => <li key={item}>{item}</li>)}</ul>}{selectedTask.status !== "ready" && <><label>Confirm acceptance criteria (one per line)<textarea value={taskCriteria} onChange={e => setTaskCriteria(e.target.value)} /></label><button disabled={artifactBusy} onClick={() => void confirmCriteria()}>Confirm criteria and mark ready</button></>}{selectedTask.status === "ready" && <><button onClick={() => void loadHandoff()}>Preview handoff</button><button className="secondary" disabled={!taskHandoffText} onClick={() => void copyHandoff()}>Copy Markdown</button><button className="secondary" disabled={!taskHandoffText} onClick={downloadHandoff}>Download Markdown</button>{taskHandoffText && <details open><summary>Handoff preview</summary><pre>{taskHandoffText}</pre></details>}</>}</article>}</section>
    </section>}
  </main>;
}
