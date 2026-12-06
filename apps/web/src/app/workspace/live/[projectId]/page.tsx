"use client";

import { use, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { LiveKitRoom, RoomAudioRenderer, VideoTrack, useTracks, useParticipants, useLocalParticipant, useConnectionState } from "@livekit/components-react";
import { Track } from "livekit-client";
import { ApiError, AnalysisRun, Artifact, AutomationAppPreview, AutomationBuild, AutomationPreviewChangeRequest, AutomationPreviewRun, AutomationSpec, CompiledSpecElement, CompiledSpecPreview, DevelopmentTask, LiveJoin, LiveSession, ScopeItem, TranscriptLine, TextAnalysis, apiBaseUrl, request, compiledSpec, analysisRun, analysisRuns, artifactDetail, artifacts, analyzeText, approveArtifact, approveScopeItem, automationExport, executeAutomation, cancelAnalysisRun, confirmTaskCriteria, createArtifact, createDevelopmentTask, createLiveSession, developmentTasks, joinLiveSession, leaveLiveSession, retryAnalysisRun, taskDetail, taskHandoff, bindEngineer, scopeItems, transcriptLines, rejectScopeItem, reproposeScopeItem, extractScope, updateScopeItem, createAutomationBuild, automationBuild as getAutomationBuild, automationPreviewRuns, createAutomationPreview, automationAppPreviews, previewChangeRequests, createPreviewChangeRequest, applyPreviewChange, organizations, projects } from "@/lib/api";
import { mergeAnalysisRuns, upsertAnalysisRun } from "@/lib/analysis-history";
import { normalizePreviewFields } from "@/lib/preview-versions";
import { scopeExtractionState, type ScopeExtractionResult } from "@/lib/scope-extraction";
import { previewOutcome } from "@/lib/preview-outcome";
import { summarizeEvents, unresolvedEvidence } from "@/lib/activity-feed";
import { TabTranscriptCapture } from "./tab-transcript-capture";
import { BusyLabel, ErrorNotice, StatusBadge } from "@/components/ui/primitives";
import { IconCheck, IconChevronDown, IconX, LogoMark } from "@/components/ui/icons";
import {
  DetailsSheet, DiagRow, FlowPreview, NeedsEvidencePill, OverflowMenu, Readiness, ReqTabs, RequirementCard, TranscriptGroups, revealLine,
  type FlowStep, type QuoteView, type TranscriptGroupView,
} from "@/components/workspace/parts";

function createDeviceId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID().replaceAll("-", "");
  if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") { const bytes = new Uint8Array(16); crypto.getRandomValues(bytes); return Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join(""); }
  throw new Error("Secure browser randomness is required to join a meeting.");
}
function snapshotSuggestedCriteria(task: DevelopmentTask): string[] { const body = task.requirement_snapshot.body; if (!body || typeof body !== "object" || Array.isArray(body)) return []; const values = (body as Record<string, unknown>).suggested_acceptance_criteria; return Array.isArray(values) ? values.filter((value): value is string => typeof value === "string") : []; }
// Words too common in automation steps to tie a step to a quote.
const STEP_STOPWORDS = new Set(["the", "and", "for", "with", "when", "from", "into", "that", "this", "then", "lead", "leads", "queue", "record", "action"]);
/**
 * The evidence quote that mentions a step's own words, or undefined if none does.
 * Matches against the full transcript line (`context`), since a verified excerpt can be
 * as short as "By region." while the line it came from names the regions.
 */
function evidenceForStep(evidence: ScopeItem["evidence"], label: string, context: (ev: ScopeItem["evidence"][number]) => string | undefined): ScopeItem["evidence"][number] | undefined {
  const words = label.toLowerCase().split(/[^a-z0-9]+/).filter(w => w.length >= 3 && !STEP_STOPWORDS.has(w));
  let best: ScopeItem["evidence"][number] | undefined; let bestScore = 0;
  for (const ev of evidence) {
    const text = `${ev.excerpt ?? ""} ${context(ev) ?? ""}`.toLowerCase();
    const score = words.filter(w => text.includes(w)).length;
    if (score > bestScore) { best = ev; bestScore = score; }
  }
  return best;
}
function snapshotApprovedScope(task: DevelopmentTask): string | null { const body = task.requirement_snapshot.body; if (!body || typeof body !== "object" || Array.isArray(body)) return null; const statement = (body as Record<string, unknown>).statement; return typeof statement === "string" && statement.trim() ? statement : null; }
function formatAutomationRoute(rule: Record<string, unknown>): string { if (typeof rule.condition === "string" && typeof rule.action === "string") return `${rule.condition} → ${rule.action}`; return `${String(rule.region ?? "region")} → ${String(rule.queue ?? "route")}`; }
function resolveAutomationSystem(spec: AutomationSpec, reference: unknown): Record<string, unknown> | undefined { if (typeof reference !== "string") return undefined; return spec.systems.find(system => typeof system.name === "string" && system.name.toLowerCase() === reference.toLowerCase()); }

const humanize = (value: string) => {
  const text = value.replace(/[_-]+/g, " ").trim();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : value;
};

/** Plain-language error text. Never shows status codes or internal identifiers. */
function friendlyError(e: unknown, fallback: string): string {
  if (e instanceof ApiError) {
    if (e.status === 401) return "Your session has ended. Log in again to continue.";
    if (e.status === 403 || e.status === 404) return "You don’t have access to this project, or it no longer exists.";
    if (e.status === 409) return e.message || "Someone else changed this at the same time. Refresh and try again.";
    if (e.status >= 500) return "TellSmith couldn’t finish that just now. Try again in a moment.";
    return e.message || fallback;
  }
  if (e instanceof TypeError) return "Can’t reach TellSmith right now. Check your connection.";
  return e instanceof Error ? e.message : fallback;
}

const SESSION_LABEL: Record<LiveSession["status"], string> = { created: "not started", active: "live", ended: "ended", failed: "stopped unexpectedly" };
// The one status chip in the top bar.
const STATUS_CHIP: Record<LiveSession["status"], string> = { created: "Not started", active: "Live", ended: "Ended", failed: "Stopped" };
const LEAD_FIELDS = [["name", "Name"], ["email", "Email"], ["region", "Region"]] as const;
const BUILD_LABEL: Record<AutomationBuild["status"], string> = {
  queued: "Build queued", importing: "Building…", testing: "Testing the build…", succeeded: "Build passed",
  failed: "Build failed", cancelled: "Build cancelled", outdated: "Build out of date",
};
const RUN_LABEL: Record<AutomationPreviewRun["status"], string> = { queued: "Queued", running: "Running", succeeded: "Finished", failed: "Failed", outdated: "Out of date" };
const ANALYSIS_LABEL: Record<AnalysisRun["status"], string> = { queued: "queued", running: "in progress", succeeded: "finished", failed: "failed", cancelled: "cancelled" };
const KIND_LABEL: Record<ScopeItem["kind"], string> = { problem: "Problem", proposal: "Proposal", question: "Open question" };

type Tab = "proposed" | "approved";

function MeetingControls({ leave }: { leave: () => void }) {
  const { localParticipant, isMicrophoneEnabled, isCameraEnabled, isScreenShareEnabled } = useLocalParticipant();
  const participants = useParticipants();
  const tracks = useTracks([Track.Source.Camera, Track.Source.ScreenShare]);
  const connection = useConnectionState();
  const [error, setError] = useState("");
  async function device(action: () => Promise<unknown>) {
    try { setError(""); await action(); } catch (e) { setError(e instanceof Error ? e.message : "Your browser blocked access to that device."); }
  }
  return (
    <div className="stack" style={{ gap: 10 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <span className="cap">Connection</span>
        <span className="badge badge-outline" style={{ textTransform: "capitalize" }}><span className={`dot ${connection === "connected" ? "dot-ok" : "dot-warn"}`} /><span role="status" data-testid="connection">{connection}</span></span>
      </div>
      <RoomAudioRenderer />
      <div className="card-actions">
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => device(() => localParticipant.setMicrophoneEnabled(!isMicrophoneEnabled))}>{isMicrophoneEnabled ? "Mute microphone" : "Enable microphone"}</button>
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => device(() => localParticipant.setCameraEnabled(!isCameraEnabled))}>{isCameraEnabled ? "Stop camera" : "Enable camera"}</button>
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => device(() => localParticipant.setScreenShareEnabled(!isScreenShareEnabled))}>{isScreenShareEnabled ? "Stop sharing" : "Share screen"}</button>
        <button type="button" className="btn btn-ghost btn-sm" onClick={leave}>Leave meeting</button>
      </div>
      {error && <p role="alert" className="inline-error">{error}</p>}
      <div>
        <span className="cap">On the call ({participants.length})</span>
        <ul data-testid="participants" style={{ listStyle: "none", margin: "6px 0 0", padding: 0, display: "flex", flexDirection: "column", gap: 4 }}>
          {participants.map(p => <li key={p.identity} className="t-small">{p.name || (p.isLocal ? "You" : "Guest")}{p.isLocal ? " (you)" : ""}</li>)}
        </ul>
      </div>
      {tracks.length > 0 && (
        <div className="media-grid">
          {tracks.map(track => (
            <figure key={`${track.participant.identity}-${track.source}`}>
              <VideoTrack trackRef={track} />
              <figcaption>{track.participant.name || (track.participant.isLocal ? "You" : "Guest")} · {track.source === Track.Source.ScreenShare ? "Screen" : "Camera"}</figcaption>
            </figure>
          ))}
        </div>
      )}
    </div>
  );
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
  const [scopeRequest, setScopeRequest] = useState<{ sessionId: string; result: ScopeExtractionResult } | null>(null);
  const [scopeStalled, setScopeStalled] = useState(false);
  //: How long to keep waiting on one draft before saying so out loud.
  const SCOPE_WAIT_MS = 120_000;
  const scopeDeadlineRef = useRef(0);
  const [scopeSubmitting, setScopeSubmitting] = useState<string | null>(null);
  const currentScopeResult = scopeRequest && scopeRequest.sessionId === selected?.id ? scopeRequest.result : null;
  const scopeProgress = currentScopeResult ? scopeExtractionState(currentScopeResult) : null;
  const scopeLoading = scopeSubmitting === selected?.id || (Boolean(scopeProgress?.running) && !scopeStalled);

  useEffect(() => {
    if (!scopeRequest || scopeRequest.sessionId !== selected?.id || !scopeExtractionState(scopeRequest.result).running) return;
    if (scopeStalled) return;
    let active = true;
    const { sessionId, result } = scopeRequest;
    const timer = window.setInterval(async () => {
      // A run can sit queued indefinitely when the worker is stopped or busy.
      // Without a bound the button just reads "Drafting…" forever and says
      // nothing, so stop waiting and tell the engineer what is actually true.
      if (Date.now() > scopeDeadlineRef.current) {
        if (active) setScopeStalled(true);
        return;
      }
      try {
        const run = await analysisRun(result.run_id);
        if (!active) return;
        if (run.status === "succeeded") {
          const items = await scopeItems(sessionId);
          if (active) setScope(items);
        }
        if (active) setScopeRequest({ sessionId, result: { run_id: run.id, status: run.status, error: run.error_message } });
      } catch {
        if (active) setScopeError("Could not refresh extraction progress. Please try again.");
      }
    }, 2500);
    return () => { active = false; window.clearInterval(timer); };
  }, [scopeRequest, selected?.id, scopeStalled]);
  const [externalParticipantId, setExternalParticipantId] = useState("");
  const [editingScopeId, setEditingScopeId] = useState<string | null>(null);
  const [editingScopeTitle, setEditingScopeTitle] = useState("");
  const [editingScopeBody, setEditingScopeBody] = useState("");
  const [editingScopeKind, setEditingScopeKind] = useState<ScopeItem["kind"]>("proposal");
  const [automationBuild, setAutomationBuild] = useState<AutomationBuild | null>(null);
  const [compiled, setCompiled] = useState<CompiledSpecPreview | null>(null);
  const [specOpen, setSpecOpen] = useState(false);
  const [diagConfigItemId, setDiagConfigItemId] = useState("");
  const [diagConfigDraft, setDiagConfigDraft] = useState("{}");
  const [diagConfigError, setDiagConfigError] = useState("");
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
  // Presentation state
  const [tab, setTab] = useState<Tab>("proposed");
  const [activeLine, setActiveLine] = useState<string | null>(null);
  const [notesOpen, setNotesOpen] = useState(false);
  const [showDropped, setShowDropped] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const closeDetails = useCallback(() => setDetailsOpen(false), []);
  // Below 768px only one column shows at a time, picked from the bottom tab bar.
  const [mobilePane, setMobilePane] = useState<"transcript" | "reqs" | "build">("reqs");
  const [previewOpenMobile, setPreviewOpenMobile] = useState(false);
  const [inviteCopied, setInviteCopied] = useState(false);
  const [projectName, setProjectName] = useState("");
  const [clientName, setClientName] = useState("");
  const meetingSelectRef = useRef<HTMLSelectElement>(null);

  const report = (e: unknown) => setError(friendlyError(e, "Something went wrong. Try again."));
  const voiceReport = (e: unknown) => setVoiceError(friendlyError(e, "Couldn’t connect to the call."));
  const handleDisconnected = (reason?: unknown) => {
    const detail = reason instanceof Error ? reason.message : String(reason ?? "");
    if (!closingRoom && detail.toUpperCase().includes("DUPLICATE_IDENTITY")) {
      setVoiceError("You joined this call from another tab or device, so this one was disconnected. Rejoin to continue here.");
    } else if (!closingRoom && detail) {
      setVoiceError("You were disconnected from the call. Rejoin to continue.");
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
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        for (const org of await organizations()) {
          const match = (await projects(org.id)).find(row => row.id === projectId);
          if (match) { if (!cancelled) { setProjectName(match.name); setClientName(org.name); } return; }
        }
      } catch { /* The names only label the breadcrumb; the page works without them. */ }
    })();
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
  // Recompile the preview whenever the approved set changes, so the build column
  // shows what would actually be built before anyone commits to building it.
  const approvedKey = scope.filter(item => item.status === "approved").map(item => item.id).join(",");
  useEffect(() => {
    let cancelled = false;
    const sessionId = selectedId;
    void (async () => {
      if (!sessionId) { if (!cancelled) setCompiled(null); return; }
      try {
        const preview = await compiledSpec(sessionId);
        if (!cancelled && selectedIdRef.current === sessionId) setCompiled(preview);
      } catch { if (!cancelled) setCompiled(null); }
    })();
    return () => { cancelled = true; };
  }, [selectedId, approvedKey]);

  useEffect(() => {
    if (!notesOpen) return;
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") setNotesOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [notesOpen]);

  async function action(fn: () => Promise<void>) { setBusy(true); setError(""); try { await fn(); } catch (e) { report(e); } finally { setBusy(false); } }
  async function voiceAction(fn: () => Promise<void>) { setBusy(true); setVoiceError(""); try { await fn(); } catch (e) { voiceReport(e); } finally { setBusy(false); } }
  async function analyze() {
    if (!selected) return;
    const sessionId = selected.id;
    setAnalysisBusy(true); setError(""); setAnalysis(null);
    try { const run = await analyzeText(sessionId, sourceText, sourceId); if (selectedIdRef.current !== sessionId) return; setAnalysisRunState(run); setAnalysisHistory(old => upsertAnalysisRun(old, run)); if (run.result) setAnalysis(run.result); else if (run.status === "failed") report(new Error("Drafting from these notes didn’t finish. Try again.")); }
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
    setArtifactBusy(true); setArtifactError(""); setDetailsOpen(true);
    try { setSelectedArtifact(await artifactDetail(id)); setAutomationExportText(""); setAutomationExportPayload(null); setAutomationResult(null); }
    catch (e) { setArtifactError(friendlyError(e, "Couldn’t open this record.")); }
    finally { setArtifactBusy(false); }
  }
  async function approveSelectedArtifact() {
    if (!selectedArtifact) return;
    setArtifactBusy(true); setArtifactError("");
    try {
      const approved = await approveArtifact(selectedArtifact.id);
      setSelectedArtifact(approved);
      setItems(old => old.map(item => item.id === approved.id ? approved : item));
    } catch (e) { setArtifactError(friendlyError(e, "Approval didn’t go through.")); }
    finally { setArtifactBusy(false); }
  }
  async function createTaskFromArtifact() {
    if (!selectedArtifact) return;
    setArtifactBusy(true); setArtifactError("");
    try { const task = await createDevelopmentTask(selectedArtifact.id); setTasks(old => [task, ...old.filter(item => item.id !== task.id)]); setSelectedTask(task); }
    catch (e) { setArtifactError(friendlyError(e, "Couldn’t create the handoff task.")); }
    finally { setArtifactBusy(false); }
  }
  async function selectTask(id: string) {
    setTaskError("");
    try { setSelectedTask(await taskDetail(id)); setTaskHandoffText(""); }
    catch (e) { setTaskError(friendlyError(e, "Couldn’t open this task.")); }
  }
  async function confirmCriteria() {
    if (!selectedTask) return;
    const criteria = taskCriteria.split("\n").map(value => value.trim()).filter(Boolean);
    if (!criteria.length) { setTaskError("Enter at least one acceptance criterion, one per line."); return; }
    try { const task = await confirmTaskCriteria(selectedTask.id, criteria); setSelectedTask(task); setTasks(old => old.map(item => item.id === task.id ? task : item)); setTaskCriteria(""); }
    catch (e) { setTaskError(friendlyError(e, "Couldn’t save the criteria.")); }
  }
  async function loadHandoff() {
    if (!selectedTask) return;
    try { setTaskHandoffText((await taskHandoff(selectedTask.id)).markdown); }
    catch (e) { setTaskError(friendlyError(e, "This task isn’t ready for handoff yet.")); }
  }
  async function loadAutomationExport() {
    if (!selectedArtifact) return;
    setAutomationError("");
    try {
      const exported = await automationExport(selectedArtifact.id);
      setAutomationExportPayload(exported.workflow);
      setAutomationExportText(JSON.stringify(exported.workflow, null, 2));
    }
    catch (e) { setAutomationError(friendlyError(e, "The workflow file isn’t ready yet.")); }
  }
  async function runAutomation() {
    if (!selectedArtifact) return;
    setAutomationError(""); setAutomationResult(null);
    try {
      const lead = JSON.parse(automationLead) as Record<string, unknown>;
      setAutomationResult(await executeAutomation(selectedArtifact.id, lead));
    } catch (e) { setAutomationError(e instanceof SyntaxError ? "The sample isn’t valid JSON." : friendlyError(e, "The sample run didn’t finish.")); }
  }
  async function copyHandoff() { if (taskHandoffText) await navigator.clipboard.writeText(taskHandoffText); }
  function downloadHandoff() { if (!taskHandoffText || !selectedTask) return; const url = URL.createObjectURL(new Blob([taskHandoffText], { type: "text/markdown" })); const link = document.createElement("a"); link.href = url; link.download = `tellsmith-task-${selectedTask.id}.md`; link.click(); URL.revokeObjectURL(url); }
  function downloadAutomationExport() {
    if (!automationExportPayload || !selectedArtifact) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(automationExportPayload, null, 2)], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `tellsmith-workflow-${selectedArtifact.id}.json`;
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
      else throw new Error("Enter the name you’re using on the call.");
    }
    catch (e) { setScopeError(friendlyError(e, "Couldn’t mark you as the engineer.")); }
  }
  async function runScopeExtraction(retry = false) {
    if (!selected || scopeLoading) return;
    const sessionId = selected.id;
    setScopeSubmitting(sessionId);
    setScopeError("");
    setScopeStalled(false);
    scopeDeadlineRef.current = Date.now() + SCOPE_WAIT_MS;
    try {
      let result: ScopeExtractionResult;
      if (retry && currentScopeResult?.status === "failed") {
        const run = await retryAnalysisRun(currentScopeResult.run_id);
        result = { run_id: run.id, status: run.status, error: run.error_message };
      } else {
        result = await extractScope(sessionId);
      }
      if (selectedIdRef.current !== sessionId) return;
      setScopeRequest({ sessionId, result });
      if (result.status === "succeeded") {
        const items = await scopeItems(sessionId);
        if (selectedIdRef.current === sessionId) {
          setScope(items);
          setTab("proposed");
        }
      }
    }
    catch (e) { if (selectedIdRef.current === sessionId) setScopeError(friendlyError(e, "Drafting from the transcript didn’t finish.")); }
    finally { setScopeSubmitting(current => current === sessionId ? null : current); }
  }
  async function scopeAction(item: ScopeItem, operation: (id: string) => Promise<ScopeItem>) {
    setScopeError("");
    try { const updated = await operation(item.id); setScope(old => old.map(row => row.id === updated.id ? updated : row)); }
    catch (e) { setScopeError(friendlyError(e, "That change didn’t save.")); }
  }
  function startScopeEdit(item: ScopeItem) {
    setEditingScopeId(item.id);
    setEditingScopeTitle(item.title);
    setEditingScopeBody(item.body);
    setEditingScopeKind(item.kind);
  }
  /** Save the structured build configuration on its own, from Diagnostics. */
  async function saveScopeConfiguration(item: ScopeItem, raw: string) {
    setDiagConfigError("");
    try {
      let configuration: Record<string, unknown>;
      try { configuration = JSON.parse(raw) as Record<string, unknown>; } catch { throw new Error("The build configuration isn’t valid JSON."); }
      const updated = await updateScopeItem(item.id, { configuration });
      setScope(old => old.map(row => row.id === updated.id ? updated : row));
    } catch (e) { setDiagConfigError(friendlyError(e, "Couldn’t save the build configuration.")); }
  }
  async function saveScopeEdit(item: ScopeItem) {
    setScopeError("");
    try {
      // Wording only. The structured configuration is edited in Diagnostics, so
      // saving an edit here must not touch it.
      const updated = await updateScopeItem(item.id, { kind: editingScopeKind, title: editingScopeTitle.trim(), body: editingScopeBody.trim() });
      setScope(old => old.map(row => row.id === updated.id ? updated : row));
      setEditingScopeId(null);
    } catch (e) { setScopeError(friendlyError(e, "Couldn’t save your changes.")); }
  }
  async function startAutomationBuild() {
    if (!selected || !scope.some(item => item.status === "approved")) return;
    setBuildError("");
    try {
      const build = await createAutomationBuild(selected.id, scope.filter(item => item.status === "approved").map(item => item.id));
      setAutomationBuild(build);
      setPreviewRuns([]);
      const poll = async () => {
        const next = await getAutomationBuild(build.id); setAutomationBuild(next);
        if (["queued", "importing", "testing"].includes(next.status)) window.setTimeout(() => void poll(), 1500);
      };
      if (["queued", "importing", "testing"].includes(build.status)) window.setTimeout(() => void poll(), 500);
    } catch (e) { setBuildError(friendlyError(e, "The build couldn’t start.")); }
  }
  async function runBuildPreview() {
    if (!automationBuild) return;
    setPreviewBusy(true); setPreviewError("");
    try {
      const lead = JSON.parse(previewLead) as Record<string, unknown>;
      const run = await createAutomationPreview(automationBuild.id, lead);
      setPreviewRuns(old => [run, ...old.filter(item => item.id !== run.id)]);
    } catch (e) { setPreviewError(e instanceof SyntaxError ? "The sample isn’t valid JSON." : friendlyError(e, "The preview didn’t run.")); }
    finally { setPreviewBusy(false); }
  }
  async function submitPreviewChangeRequest() {
    if (!appPreview || !changeRequestText.trim()) return;
    setChangeRequestBusy(true); setChangeRequestError("");
    try {
      const created = await createPreviewChangeRequest(appPreview.id, changeRequestText.trim());
      setChangeRequests(old => [created, ...old]);
      setChangeRequestText("");
    } catch (e) { setChangeRequestError(friendlyError(e, "Couldn’t send the change request.")); }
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
    } catch (e) { setChangeRequestError(friendlyError(e, "Couldn’t apply that change.")); }
    finally { setChangeRequestBusy(false); }
  }

  /* ---------------- Derived view data ---------------- */

  const engineerExternalId = selected?.engineer_external_participant_id ?? null;
  const speakerNames = useMemo(() => {
    const names = new Map<string, { name: string; role: string; initials: string; you: boolean }>();
    let clients = 0;
    for (const line of transcript) {
      const id = line.speaker_external_participant_id;
      if (names.has(id)) continue;
      if (engineerExternalId && id === engineerExternalId) names.set(id, { name: "You", role: "", initials: "", you: true });
      else { clients += 1; names.set(id, { name: clients === 1 ? "Client" : `Client ${clients}`, role: "", initials: clients === 1 ? "CL" : `C${clients}`, you: false }); }
    }
    return names;
  }, [transcript, engineerExternalId]);
  const speakerFor = (id: string | undefined) => (id && speakerNames.get(id)) || (id && engineerExternalId === id ? { name: "You", role: "", initials: "", you: true } : { name: "Client", role: "", initials: "CL", you: false });

  const baseTime = selected?.started_at ?? selected?.created_at ?? null;
  const clock = (iso: string | undefined) => {
    if (!iso) return "";
    const at = new Date(iso).getTime();
    if (Number.isNaN(at)) return "";
    const base = baseTime ? new Date(baseTime).getTime() : NaN;
    const diff = Math.round((at - base) / 1000);
    if (Number.isNaN(diff) || diff < 0 || diff > 36000) return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    return `${String(Math.floor(diff / 60)).padStart(2, "0")}:${String(diff % 60).padStart(2, "0")}`;
  };
  const lineDomId = (lineId: string) => `line-${lineId}`;
  const lineByLineId = new Map(transcript.map(line => [line.line_id, line]));
  const focusLine = (lineId: string) => { setActiveLine(lineId); setMobilePane("transcript"); revealLine(lineDomId(lineId)); };

  const groups: TranscriptGroupView[] = [];
  for (const line of transcript) {
    const view = { key: line.line_id, time: clock(line.occurred_at), text: line.text, domId: lineDomId(line.line_id) };
    const last = groups[groups.length - 1];
    if (last && last.key.startsWith(`${line.speaker_external_participant_id}::`)) last.lines.push(view);
    else {
      const who = speakerFor(line.speaker_external_participant_id);
      groups.push({ key: `${line.speaker_external_participant_id}::${line.id}`, name: who.name, role: who.role, initials: who.initials, you: who.you, lines: [view] });
    }
  }

  const quoteFor = (item: ScopeItem): QuoteView | null => {
    const ev = item.evidence[0];
    if (!ev?.excerpt) return null;
    const line = ev.line_id ? lineByLineId.get(ev.line_id) : undefined;
    const who = speakerFor(ev.speaker_id ?? line?.speaker_external_participant_id);
    return {
      text: ev.excerpt, speaker: who.name, role: "",
      time: line ? clock(line.occurred_at) : clock(ev.timestamp), active: Boolean(line && activeLine === line.line_id),
      onShow: line ? () => focusLine(line.line_id) : undefined,
    };
  };

  const isEngineer = Boolean(selected?.engineer_user_id);
  const proposed = scope.filter(item => item.status === "proposed");
  const needsEvidence = scope.filter(item => item.status === "needs_evidence");
  const approvedScope = scope.filter(item => item.status === "approved");
  const canDraftFromTranscript = Boolean(selected && transcript.length > 0 && proposed.length === 0 && approvedScope.length === 0);
  const dropped = scope.filter(item => item.status === "rejected");
  // needs_evidence items belong in Proposed: they are awaiting review and must stay
  // reachable so they can be edited or dropped. With only two tabs they would
  // otherwise be counted by the pill but visible nowhere. They sort first because
  // they are the ones blocking the build.
  const awaitingReview = [...needsEvidence, ...proposed];
  const tabs = [
    { id: "proposed" as const, label: "To review", count: awaitingReview.length },
    { id: "approved" as const, label: "Approved", count: approvedScope.length },
  ];
  // Open questions are answered, not approved, so they sit in their own group.
  const reviewCards = awaitingReview.filter(item => item.kind !== "question");
  const openQuestions = awaitingReview.filter(item => item.kind === "question");
  const visibleCount = tab === "proposed" ? awaitingReview.length : approvedScope.length;

  const activeScopeTotal = proposed.length + needsEvidence.length + approvedScope.length;
  const readinessTitle = needsEvidence.length
    ? `${needsEvidence.length} need${needsEvidence.length === 1 ? "s" : ""} evidence`
    : approvedScope.length ? "Ready to build" : "Approve a requirement to build";
  const buildRunning = Boolean(automationBuild && ["queued", "importing", "testing"].includes(automationBuild.status));

  // Automation preview: derived from structured configuration on requirements.
  const flow = (() => {
    const trigger: FlowStep[] = []; const fields: FlowStep[] = []; const conditions: FlowStep[] = []; const actions: FlowStep[] = [];
    // Approved steps come from the server's compiled spec, so what is previewed is
    // what would be built, with the provenance the compiler recorded.
    const spec = compiled?.specification;
    const fromCompiled = (element: CompiledSpecElement) => {
      const line = element.evidence_line_ids?.[0] ? lineByLineId.get(element.evidence_line_ids[0]) : undefined;
      return {
        state: "on" as FlowStep["state"], pendingLabel: "Not approved", pendingTone: "neutral" as FlowStep["pendingTone"],
        // Every compiled step shows the line it came from and jumps to it on click.
        quote: line?.text, from: line ? clock(line.occurred_at) : undefined,
        onFrom: line ? () => focusLine(line.line_id) : undefined,
      };
    };
    if (spec) {
      spec.trigger.forEach((element, i) => {
        const what = String(element.event ?? element.type ?? "request");
        trigger.push({ key: `spec-t${i}`, label: `When: ${humanize(what).toLowerCase()}`, detail: typeof spec.name === "string" ? spec.name : undefined, ...fromCompiled(element) });
      });
      const seen = new Set<string>();
      spec.fields.forEach((element, i) => {
        const name = typeof element.name === "string" ? element.name : String(element.source ?? `field ${i + 1}`);
        if (seen.has(name)) return;
        seen.add(name);
        const target = typeof element.target === "string" && element.target !== name ? ` → ${element.target}` : "";
        fields.push({ key: `spec-fd${i}`, label: `${name}${target}`, detail: element.required ? "Required" : "Optional", ...fromCompiled(element) });
      });
      spec.conditions.forEach((element, i) => conditions.push({ key: `spec-r${i}`, label: formatAutomationRoute(element), ...fromCompiled(element) }));
      spec.actions.forEach((element, i) => actions.push({
        key: `spec-a${i}`, label: `${humanize(String(element.type ?? "action"))}${element.system ? ` · ${String(element.system)}` : ""}`,
        detail: i === spec.actions.length - 1 && typeof spec.failure_behavior === "string" ? spec.failure_behavior : undefined, ...fromCompiled(element),
      }));
    }
    // Requirements not yet approved show as pending so the engineer can see what
    // would join the build next. They are not part of the compiled spec.
    for (const item of [...proposed, ...needsEvidence]) {
      const config = item.configuration ?? {};
      // One requirement can carry a whole automation with a quote per step. Show each
      // step the quote that mentions it; never fall back to the item's first quote,
      // which would attribute every step to the wrong line.
      const commonFor = (label: string, detail?: string) => {
        const ev = evidenceForStep(item.evidence, label, e => (e.line_id ? lineByLineId.get(e.line_id)?.text : undefined));
        const line = ev?.line_id ? lineByLineId.get(ev.line_id) : undefined;
        return {
          state: "pending" as FlowStep["state"],
          pendingLabel: item.status === "needs_evidence" ? "Needs evidence" : "Not approved", pendingTone: (item.status === "needs_evidence" ? "warning" : "neutral") as FlowStep["pendingTone"],
          quote: ev ? ev.excerpt ?? line?.text : undefined, from: line ? clock(line.occurred_at) : undefined,
          onFrom: line ? () => focusLine(line.line_id) : undefined,
          detail: ev ? detail : [detail, `No quote in “${item.title}” mentions this step`].filter(Boolean).join(" · "),
        };
      };
      const trig = config.trigger as Record<string, unknown> | undefined;
      if (trig && typeof trig === "object") {
        const what = String(trig.event ?? trig.type ?? "request");
        { const label = `When: ${humanize(what).toLowerCase()}`; trigger.push({ key: `${item.id}-t`, label, ...commonFor(label, typeof config.name === "string" ? config.name : item.title) }); }
      }
      const required = Array.isArray(config.required_fields) ? config.required_fields.filter((f): f is string => typeof f === "string") : [];
      required.forEach((name, i) => fields.push({ key: `${item.id}-fd${i}`, label: name, ...commonFor(name, "Required") }));
      const rules = Array.isArray(config.routing_rules) ? config.routing_rules as Record<string, unknown>[] : [];
      rules.forEach((rule, i) => { const label = formatAutomationRoute(rule); conditions.push({ key: `${item.id}-r${i}`, label, ...commonFor(label) }); });
      const acts = Array.isArray(config.actions) ? config.actions as Record<string, unknown>[] : [];
      acts.forEach((act, i) => {
        const label = `${humanize(String(act.type ?? "action"))}${act.system ? ` · ${String(act.system)}` : ""}`;
        actions.push({ key: `${item.id}-a${i}`, label, ...commonFor(label, i === acts.length - 1 && typeof config.failure_behavior === "string" ? config.failure_behavior : undefined) });
      });
    }
    return { trigger, fields, conditions, actions: [{ key: "all", steps: actions }] };
  })();

  const lastLine = transcript[transcript.length - 1];
  const diagTone: "ok" | "warn" | "off" = error || voiceError || automationBuild?.status === "failed" ? "warn" : selected?.status === "active" ? "ok" : "off";
  const diagSummary = diagTone === "warn" ? "Something needs attention" : selected?.status === "active" ? "Everything is working" : selected ? `Meeting ${SESSION_LABEL[selected.status]}` : "No meeting selected";
  const passedChecks = automationBuild ? Object.values(automationBuild.test_results).filter(result => (result as { verdict?: string }).verdict === "passed").length : 0;
  const totalChecks = automationBuild ? Object.keys(automationBuild.test_results).length : 0;
  const failedChecks = automationBuild ? Object.entries(automationBuild.test_results).filter(([, result]) => (result as { verdict?: string }).verdict !== "passed").map(([name]) => humanize(name)) : [];
  const buildResultText = !automationBuild ? "" : automationBuild.status === "succeeded"
    ? `Build passed${totalChecks ? `, ${passedChecks} of ${totalChecks}` : ""}`
    : automationBuild.status === "failed" ? `Build failed${totalChecks ? `: ${passedChecks} of ${totalChecks} checks passed` : ""}` : BUILD_LABEL[automationBuild.status];
  const isLiveMeeting = Boolean(selected && !["ended", "failed"].includes(selected.status));
  const scopeCount = scope.filter(item => item.status !== "rejected").length;
  const meetingDay = (row: LiveSession) => new Date(row.created_at).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" });
  const meetingLabel = (row: LiveSession) => {
    const minuteOf = (r: LiveSession) => new Date(r.created_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    // Two meetings started in the same minute would read identically; add seconds so they can be told apart.
    const clash = sessions.some(other => other.id !== row.id && meetingDay(other) === meetingDay(row) && minuteOf(other) === minuteOf(row));
    const time = clash ? new Date(row.created_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" }) : minuteOf(row);
    const counts = row.id === selected?.id ? ` · ${transcript.length} line${transcript.length === 1 ? "" : "s"} · ${scopeCount} requirement${scopeCount === 1 ? "" : "s"}` : "";
    return `${time}${counts} · ${STATUS_CHIP[row.status]}`;
  };
  const meetingDays = sessions.reduce<{ day: string; rows: LiveSession[] }[]>((acc, row) => {
    const day = meetingDay(row); const last = acc[acc.length - 1];
    if (last && last.day === day) last.rows.push(row); else acc.push({ day, rows: [row] });
    return acc;
  }, []);
  const startMeeting = () => { if (!busy) void action(async () => { const row = await createLiveSession(projectId); setSelected(row); await refresh(); }); };
  const copyInvite = () => {
    if (!selected) return;
    void navigator.clipboard.writeText(`${window.location.origin}/workspace/live/${projectId}?session=${selected.id}`)
      .then(() => { setInviteCopied(true); window.setTimeout(() => setInviteCopied(false), 2000); })
      .catch(report);
  };
  const parsedLead = (() => { try { const value: unknown = JSON.parse(previewLead); return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null; } catch { return null; } })();
  const leadField = (key: string) => (typeof parsedLead?.[key] === "string" ? parsedLead[key] as string : "");
  const setLeadField = (key: string, value: string) => setPreviewLead(JSON.stringify({ ...(parsedLead ?? {}), [key]: value }));

  const latestOutcome = automationBuild?.status === "succeeded"
    ? previewRuns.map(run => ({ run, outcome: previewOutcome(automationBuild, run) })).find(entry => entry.outcome)
    : undefined;

  const renderScopeCard = (item: ScopeItem) => {
    const quote = quoteFor(item);
    const status = item.status === "needs_evidence" ? "evidence" : item.status === "approved" ? "approved" : item.status === "locked" ? "locked" : "proposed";
    const unresolved = unresolvedEvidence(item.configuration);
    const editing = editingScopeId === item.id;
    return (
      <RequirementCard key={item.id} status={status} eyebrow={item.kind === "question" ? KIND_LABEL.question : undefined} time={quote?.time}
        title={editing ? <span className="sr-only">Editing {item.title}</span> : item.title}
        body={editing ? undefined : item.body}
        quote={editing ? null : quote}
        missing={editing ? undefined : item.status === "needs_evidence"
          ? (unresolved.length ? <>These words weren’t found in the transcript: {unresolved.map(q => `“${q}”`).join(", ")}. Drop it, or ask the client to say it on the call.</> : "No line in the transcript supports this yet. Drop it, or ask the client to confirm it on the call.")
          : "No quote yet"}
      >
        {editing ? (
          <form className="stack" onSubmit={e => { e.preventDefault(); void saveScopeEdit(item); }}>
            <div className="field">
              <label className="field-label" htmlFor={`kind-${item.id}`}>Type</label>
              <select id={`kind-${item.id}`} className="select" aria-label="Scope label" value={editingScopeKind} onChange={e => setEditingScopeKind(e.target.value as ScopeItem["kind"])}>
                <option value="problem">Problem</option><option value="proposal">Proposal</option><option value="question">Open question</option>
              </select>
            </div>
            <div className="field">
              <label className="field-label" htmlFor={`title-${item.id}`}>Requirement</label>
              <input id={`title-${item.id}`} className="input" value={editingScopeTitle} onChange={e => setEditingScopeTitle(e.target.value)} />
            </div>
            <div className="field">
              <label className="field-label" htmlFor={`body-${item.id}`}>Details</label>
              <textarea id={`body-${item.id}`} className="textarea" value={editingScopeBody} onChange={e => setEditingScopeBody(e.target.value)} />
            </div>
            <div className="card-actions">
              <button type="submit" className="btn btn-primary btn-sm">Save edit</button>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditingScopeId(null)}>Cancel</button>
            </div>
          </form>
        ) : (
          <>
            {item.evidence.length > 1 && (
              <details className="disclosure">
                <summary>{item.evidence.length - 1} more quote{item.evidence.length === 2 ? "" : "s"}</summary>
                <ul style={{ margin: "8px 0 0", paddingLeft: 18, display: "flex", flexDirection: "column", gap: 4 }} className="t-small">
                  {item.evidence.slice(1).map((ev, i) => <li key={`${ev.line_id}-${i}`}>“{ev.excerpt}” · {speakerFor(ev.speaker_id).name}{ev.timestamp ? ` · ${clock(ev.timestamp)}` : ""}</li>)}
                </ul>
              </details>
            )}
            {isEngineer && item.status === "proposed" && (
              <div className="card-actions">
                {item.kind === "question" ? (
                  <button type="button" className="btn btn-secondary btn-sm" title="Answer this question by rewording it as a requirement" onClick={() => startScopeEdit(item)}>Answer</button>
                ) : (
                  <button type="button" className="btn btn-secondary btn-sm" title="Approve this requirement for the build" onClick={() => void scopeAction(item, approveScopeItem)}>Approve</button>
                )}
                <span style={{ marginLeft: "auto" }}>
                  <OverflowMenu label={`More actions for ${item.title}`} actions={[
                    { key: "edit", label: "Edit wording", onSelect: () => startScopeEdit(item) },
                    { key: "drop", label: "Drop", danger: true, onSelect: () => void scopeAction(item, rejectScopeItem) },
                  ]} />
                </span>
              </div>
            )}
            {isEngineer && item.status === "needs_evidence" && (
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <div className="card-actions">
                  <button type="button" className="btn btn-secondary btn-sm" disabled aria-describedby={`why-${item.id}`}>Approve</button>
                  <span style={{ marginLeft: "auto" }}>
                    <OverflowMenu label={`More actions for ${item.title}`} actions={[
                      { key: "edit", label: "Edit wording", onSelect: () => startScopeEdit(item) },
                      { key: "drop", label: "Drop", danger: true, onSelect: () => void scopeAction(item, rejectScopeItem) },
                    ]} />
                  </span>
                </div>
                <span className="btn-hint" id={`why-${item.id}`}>Add a supporting quote to approve this.</span>
              </div>
            )}
          </>
        )}
      </RequirementCard>
    );
  };

  /* ---------------- Render ---------------- */

  return (
    <div className="ws">
      <header className="ws-top">
        <Link href="/workspace" aria-label="All clients" className="ws-logo"><LogoMark /></Link>
        <nav aria-label="Breadcrumb" className="ws-crumbs">
          <Link href="/workspace">{clientName || "Clients"}</Link>
          <span className="sep" aria-hidden>/</span>
          <strong>{projectName || "Live call"}</strong>
        </nav>
        {sessions.length > 0 && (
          <>
            <label className="sr-only" htmlFor="meeting-select">Meeting</label>
            <select id="meeting-select" ref={meetingSelectRef} className="select ws-meeting" aria-label="Meeting"
              value={selected?.id ?? ""} disabled={!!join}
              onFocus={() => { if (!busy) void refresh().catch(report); }}
              onChange={e => { setSelected(sessions.find(row => row.id === e.target.value) ?? null); setAnalysisRunState(null); setAnalysis(null); setAnalysisHistory([]); setActiveLine(null); }}>
              <option value="">Choose a meeting</option>
              {meetingDays.map(group => (
                <optgroup key={group.day} label={group.day}>
                  {group.rows.map(row => <option key={row.id} value={row.id}>{meetingLabel(row)}</option>)}
                </optgroup>
              ))}
            </select>
          </>
        )}
        <div className="ws-top-actions">
          {selected && (
            <span className="badge badge-muted ws-status">
              <span className={`dot ${selected.status === "active" ? "dot-live" : selected.status === "failed" ? "dot-error" : "dot-off"}`} />
              <span data-testid="meeting-status">{STATUS_CHIP[selected.status]}</span>
            </span>
          )}
          {isLiveMeeting && (
            <button type="button" className="btn btn-secondary btn-sm hide-mobile" onClick={copyInvite}>{inviteCopied ? "Copied" : "Copy invite link"}</button>
          )}
          {selected && isLiveMeeting && (
            <button type="button" className="btn btn-danger-outline btn-sm"
              onClick={() => { if (!busy) void action(async () => { await request(`/live-sessions/${selected.id}/end`, { method: "POST" }, true); setClosingRoom(true); await refresh(); }); }}>
              End meeting for everyone
            </button>
          )}
          <OverflowMenu label="More" actions={[
            ...(selected && !join ? [{ key: "new", label: "New meeting", onSelect: startMeeting }] : []),
            ...(selected ? [{ key: "details", label: "Details", onSelect: () => setDetailsOpen(true), className: "hide-mobile" }] : []),
          ]} />
        </div>
        {error && <div style={{ flexBasis: "100%" }}><ErrorNotice>{error}</ErrorNotice></div>}
      </header>

      {!selected ? (
        <main className="ws-empty">
          <div className="ws-empty-inner">
            <h1 className="ws-empty-title">No meeting open</h1>
            <p className="muted">Read what the client said, approve the requirements that quote it, then build.</p>
            <div className="ws-empty-actions">
              {!join && <button type="button" className="btn btn-primary" aria-busy={busy} onClick={startMeeting}><BusyLabel busy={busy} idle="Start meeting" working="Starting…" /></button>}
              {sessions.length > 0 && (
                <button type="button" className="btn btn-ghost" onClick={() => {
                  const el = meetingSelectRef.current as (HTMLSelectElement & { showPicker?: () => void }) | null;
                  el?.focus();
                  try { el?.showPicker?.(); } catch { /* Some browsers only open the list on a direct click. */ }
                }}>Open a past meeting</button>
              )}
            </div>
          </div>
        </main>
      ) : (
      <>
      <main className="ws-cols" data-active-pane={mobilePane}>
        {/* ---------------- Left: call + transcript ---------------- */}
        <section className="ws-col" data-pane="transcript" aria-labelledby="h-transcript">
          <div className="ws-col-body" style={{ paddingTop: 16, display: "flex", flexDirection: "column", gap: 16 }}>
            {(join || isLiveMeeting || voiceError) && (
              <div className="live-panel">
                {!join ? (
                  isLiveMeeting && (
                    <button type="button" className="btn btn-primary btn-sm" style={{ alignSelf: "flex-start" }} aria-busy={busy}
                      onClick={() => { if (!busy) void voiceAction(async () => { setClosingRoom(false); setJoin(await joinLiveSession(selected.id, deviceId)); }); }}>
                      <BusyLabel busy={busy} idle="Join meeting" working="Joining…" />
                    </button>
                  )
                ) : (
                  <LiveKitRoom token={join.token} serverUrl={join.livekit_url} connect={!closingRoom} audio={false} video={false} onError={voiceReport} onDisconnected={handleDisconnected}>
                    <MeetingControls leave={leave} />
                    <div style={{ marginTop: 12 }}>
                      <TabTranscriptCapture sessionId={selected.id} active={!closingRoom && selected.status === "active"} onLine={handleSpeechLine} />
                    </div>
                  </LiveKitRoom>
                )}
                {voiceError && <p role="alert" className="inline-error">{voiceError}</p>}
                {isLiveMeeting && agent !== "disabled" && (
                  <aside style={{ display: "flex", flexDirection: "column", gap: 8, paddingTop: 12, borderTop: "1px solid var(--gray-200)" }} aria-label="Voice assistant">
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <span style={{ fontSize: 13, fontWeight: 600 }}>Voice assistant</span>
                      <span className="badge badge-muted" style={{ marginLeft: "auto" }}><span role="status" data-testid="ai-state">{humanize(agentLabel)}</span></span>
                    </div>
                    <button type="button" className="btn btn-secondary btn-sm" style={{ alignSelf: "flex-start" }}
                      disabled={!join || agent === "unavailable"} aria-describedby="voice-hint"
                      onClick={() => voiceAction(async () => { const run = await request<{ status: string }>(`/live-sessions/${selected.id}/ai-agent`, { method: "POST" }, true); setAgent(run.status); })}>
                      Enable voice AI
                    </button>
                    <span className="btn-hint" id="voice-hint">{!join ? "Join the meeting first." : agent === "unavailable" ? "Not available for this meeting." : "Listens along and suggests requirements. Nothing is recorded."}</span>
                  </aside>
                )}
              </div>
            )}

            <div className="ws-col-headline">
              <h2 className="ws-col-title" id="h-transcript">Transcript</h2>
              {selected.status === "active" && <span className="cap" style={{ marginLeft: "auto", display: "inline-flex", alignItems: "center", gap: 6 }}><span className="dot dot-live" />Following live</span>}
            </div>
            {transcript.length === 0 ? (
              <p className="ws-empty-line">{isLiveMeeting ? "Waiting for the first words…" : "No transcript"}</p>
            ) : (
              <div style={{ marginLeft: -8, marginRight: -8 }}>
                <TranscriptGroups groups={groups} activeKey={activeLine} lineTestId="transcript-line" />
              </div>
            )}
          </div>
        </section>

        {/* ---------------- Centre: requirements ---------------- */}
        <section className="ws-col ws-col-reqs" data-pane="reqs" aria-labelledby="h-reqs">
          <div className="ws-reqs-head">
            <div style={{ display: "flex", alignItems: "center", gap: 10, minHeight: 48 }}>
              <h2 className="ws-col-title" id="h-reqs">Requirements</h2>
              <span style={{ marginLeft: "auto", display: "inline-flex", alignItems: "center", gap: 8 }}>
                <NeedsEvidencePill count={needsEvidence.length} />
                <span className="hide-mobile">
                  <OverflowMenu label="Add requirements" triggerClassName="btn btn-secondary btn-sm"
                    trigger={<>Add<IconChevronDown size={14} /></>}
                    actions={[{ key: "notes", label: "Paste notes", onSelect: () => setNotesOpen(true) }]} />
                </span>
              </span>
            </div>
            <ReqTabs tabs={tabs} value={tab} onChange={setTab} label="Requirement status" panelId="req-panel" />
          </div>
          <div className="ws-col-body" id="req-panel" role="tabpanel" aria-labelledby={`tab-req-panel-${tab}`}>
            <div className="ws-reqs-list">
              {scopeError && <p role="alert" className="notice notice-error">{scopeError}</p>}
              {scopeLoading && <p role="status" aria-live="polite">Drafting requirements from the transcript…</p>}
              {canDraftFromTranscript && (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={scopeLoading}
                  aria-busy={scopeLoading}
                  onClick={() => { setTab("proposed"); void runScopeExtraction(false); }}
                >
                  {scopeLoading ? "Drafting…" : "Draft from transcript"}
                </button>
              )}
              {scopeStalled && scopeProgress?.running && (
                <div role="alert" className="notice notice-warning" data-testid="scope-stalled">
                  <span>
                    Still waiting after two minutes. The draft is {currentScopeResult?.status === "running" ? "running" : "queued"} on the
                    server, which usually means the analysis worker is stopped or working through a backlog.
                  </span>
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => { setScopeStalled(false); scopeDeadlineRef.current = Date.now() + SCOPE_WAIT_MS; }}>
                    Keep waiting
                  </button>
                </div>
              )}
              {scopeProgress?.failed && <div role="alert" className="notice notice-error"><span>{scopeProgress.message}</span><button type="button" className="btn btn-secondary btn-sm" disabled={scopeLoading} onClick={() => void runScopeExtraction(true)}>Retry</button></div>}
              {selected && !isEngineer && tab !== "approved" && (
                <div className="notice notice-info" style={{ flexDirection: "column" }}>
                  <span>Only the engineer on this call can approve, change or drop requirements.</span>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                    {!join && (
                      <input className="input" aria-label="Your name on the call" placeholder="Your name on the call" style={{ height: 32, width: 220, fontSize: 13 }}
                        value={externalParticipantId} onChange={e => setExternalParticipantId(e.target.value)} />
                    )}
                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => void bindCurrentEngineer()}>I’m the engineer on this call</button>
                  </div>
                </div>
              )}

              {tab !== "approved" && (
                <div className="scope-grid" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
                  {reviewCards.map(renderScopeCard)}
                  {visibleCount === 0 && <p className="ws-empty-line">{tab === "proposed" ? "Nothing to review yet" : "Nothing approved yet"}</p>}
                  {tab === "proposed" && openQuestions.length > 0 && (
                    <div className="stack" style={{ gap: 8, paddingTop: 8 }}>
                      <h3 className="ws-subhead">Open questions · {openQuestions.length}</h3>
                      {openQuestions.map(renderScopeCard)}
                    </div>
                  )}
                  {tab === "proposed" && dropped.length > 0 && (
                    <div className="stack" style={{ gap: 8 }}>
                      <button type="button" className="btn btn-ghost btn-sm" style={{ alignSelf: "flex-start" }} aria-expanded={showDropped} onClick={() => setShowDropped(v => !v)}>
                        {showDropped ? "Hide dropped" : `Dropped (${dropped.length})`}
                      </button>
                      {showDropped && dropped.map(item => (
                        <article key={item.id} className="card" style={{ background: "transparent", borderStyle: "dashed" }}>
                          <div className="card-row"><span className="badge badge-neutral"><IconX size={12} />Dropped</span><span className="cap">{KIND_LABEL[item.kind]}</span></div>
                          <h3 className="card-title" style={{ color: "var(--gray-700)" }}>{item.title}</h3>
                          {isEngineer && <button type="button" className="btn btn-secondary btn-sm" style={{ alignSelf: "flex-start" }} onClick={() => void scopeAction(item, reproposeScopeItem)}>Re-propose</button>}
                        </article>
                      ))}
                    </div>
                  )}
                </div>
              )}

            </div>
          </div>
        </section>

        {/* ---------------- Right: build ---------------- */}
        <section className="ws-col" data-pane="build" aria-labelledby="h-build">
          <div className="ws-col-head"><h2 className="ws-col-title" id="h-build">Build</h2></div>
          <div className="ws-col-body" style={{ display: "flex", flexDirection: "column", gap: 24 }}>
            <Readiness title={readinessTitle} approved={approvedScope.length} total={activeScopeTotal} summary="Nothing to build yet" noun="approved">
              {isEngineer && (
                <div className="stack" data-testid="scope-build" style={{ gap: 6, marginTop: 4 }}>
                  <button type="button" className="btn btn-primary btn-sm" style={{ alignSelf: "flex-start" }}
                    disabled={!approvedScope.length || needsEvidence.length > 0 || buildRunning} aria-busy={buildRunning} aria-describedby="build-hint"
                    onClick={() => void startAutomationBuild()}>
                    <BusyLabel busy={buildRunning} idle="Build and test" working="Building…" />
                  </button>
                  {!buildRunning && !approvedScope.length && <span className="btn-hint" id="build-hint">Approve a requirement to build.</span>}
                  {approvedScope.length > 0 && compiled?.missing.length ? <p role="alert" className="notice notice-warning">{compiled.missing.join(" ")}</p> : null}
                  {buildError && <p role="alert" className="inline-error">{buildError}</p>}
                  {automationBuild && (
                    <p role="status" className="t-small" style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <span className={`dot ${automationBuild.status === "succeeded" ? "dot-ok" : automationBuild.status === "failed" ? "dot-error" : buildRunning ? "dot-accent" : "dot-off"}`} />
                      <span className={automationBuild.status === "succeeded" ? "result-ok" : automationBuild.status === "failed" ? "result-error" : undefined}>{buildResultText}</span>
                    </p>
                  )}
                  {automationBuild?.status === "failed" && failedChecks.length > 0 && <p className="t-small muted">Failing check{failedChecks.length === 1 ? "" : "s"}: {failedChecks.join(", ")}</p>}
                  {automationBuild?.status === "failed" && automationBuild.error_message && <p className="inline-error">{automationBuild.error_message}</p>}
                  {automationBuild?.status === "outdated" && <p className="btn-hint">Approved requirements changed after this build. Build again to include the latest wording.</p>}
                </div>
              )}
            </Readiness>

            <div className="ws-divider" />

            <div className="ws-section" style={{ gap: 16 }}>
              <div className="ws-section-head">
                <h3 className="ws-subhead">Automation preview</h3>
                <button type="button" className="btn btn-ghost btn-sm show-mobile" aria-expanded={previewOpenMobile} onClick={() => setPreviewOpenMobile(v => !v)}>
                  {previewOpenMobile ? "Hide preview" : "Show preview"}
                </button>
              </div>
              <div className="mobile-collapsible" data-open={previewOpenMobile} style={{ display: "flex", flexDirection: "column", gap: 16 }}>
              <FlowPreview trigger={flow.trigger} fields={flow.fields} conditions={flow.conditions} actions={flow.actions} />
              {compiled?.unmapped.length ? (
                <div role="status" className="notice notice-warning stack" style={{ gap: 6 }} data-testid="unmapped-approved">
                  <strong>{compiled.unmapped.length} approved item{compiled.unmapped.length === 1 ? "" : "s"} not yet automatable</strong>
                  <ul className="stack" style={{ gap: 4, margin: 0, paddingLeft: 18 }}>
                    {compiled.unmapped.map((entry, i) => (
                      <li key={entry.source_scope_item_ids[0] ?? i} className="t-small">
                        {entry.title ?? "Untitled requirement"} — {entry.reason}
                      </li>
                    ))}
                  </ul>
                  <span className="btn-hint">They stay approved and are recorded with the build. They just produce no automation step.</span>
                </div>
              ) : null}
              </div>
            </div>

            <div className="ws-divider hide-mobile" />

            <section className="ws-section hide-mobile" data-testid="working-preview" aria-labelledby="h-try">
              <h3 id="h-try" className="ws-subhead">Test</h3>
              {!automationBuild && <p className="t-small muted">Available once a build passes.</p>}
              {automationBuild?.status === "outdated" && <p role="status" className="t-small muted">This build is out of date because locked requirements changed. Build again to try it.</p>}
              {buildRunning && <p role="status" className="t-small muted">Building and testing. You can try it once the checks pass.</p>}
              {automationBuild?.status === "failed" && <p role="status" className="t-small" style={{ color: "var(--danger)" }}>Not available because the build failed.</p>}
              {automationBuild?.status === "succeeded" && (
                <>
                  <p className="btn-hint">Sample data only. Runs go to a stand-in system, never a real customer one.</p>
                  <div className="test-fields">
                    {LEAD_FIELDS.map(([key, label]) => (
                      <div className="field" key={key}>
                        <label className="field-label" htmlFor={`lead-${key}`}>{label}</label>
                        <input id={`lead-${key}`} className="input" value={leadField(key)} disabled={!parsedLead} onChange={e => setLeadField(key, e.target.value)} />
                      </div>
                    ))}
                  </div>
                  {!parsedLead && <span className="btn-hint">The sample lead under Advanced isn’t valid JSON. Fix it there to use these fields.</span>}
                  <details className="disclosure">
                    <summary>Advanced</summary>
                    <div className="field" style={{ marginTop: 8 }}>
                      <label className="field-label" htmlFor="preview-lead">Sample lead as JSON</label>
                      <textarea id="preview-lead" className="textarea mono" value={previewLead} onChange={e => setPreviewLead(e.target.value)} />
                    </div>
                  </details>
                  <button type="button" className="btn btn-secondary btn-sm" style={{ alignSelf: "flex-start" }} aria-busy={previewBusy} onClick={() => { if (!previewBusy) void runBuildPreview(); }}>
                    <BusyLabel busy={previewBusy} idle="Run test" working="Running…" />
                  </button>
                  {previewError && <p role="alert" className="inline-error">{previewError}</p>}
                  {previewRuns.length > 0 ? (
                    <ul data-testid="preview-results" style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 8 }}>
                      {previewRuns.map(run => (
                        <li key={run.id} className="card" style={{ padding: 12, gap: 6 }}>
                          <span className="t-small" style={{ fontWeight: 600 }}>{RUN_LABEL[run.status]}{run.completed_at ? ` · ${new Date(run.completed_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : ""}</span>
                          {run.error_message && <span className="inline-error">{run.error_message}</span>}
                          <details className="disclosure"><summary>What happened</summary><pre className="code" style={{ marginTop: 8 }}>{JSON.stringify(run.result, null, 2)}</pre></details>
                        </li>
                      ))}
                    </ul>
                  ) : <p className="t-small muted">No runs yet</p>}
                </>
              )}
              {latestOutcome?.outcome && (
                <div className="notice notice-info" data-testid="preview-summary" style={{ flexDirection: "column", gap: 4 }}>
                  <span style={{ fontWeight: 600 }}>Latest result</span>
                  <span>{latestOutcome.outcome.label}</span>
                  <span className="btn-hint">Stand-in system receipt: {latestOutcome.outcome.receipt}</span>
                </div>
              )}
            </section>

            {automationBuild?.status === "succeeded" && appPreviews.length > 0 && (
              <section className="ws-section hide-mobile" data-testid="generated-app-preview">
                <div className="ws-divider" />
                <h3 className="ws-subhead">Test form</h3>
                <p className="btn-hint">Generated from the approved requirements. Sample data only.</p>
                <div className="field">
                  <label className="field-label" htmlFor="preview-version">Version</label>
                  <select id="preview-version" className="select" aria-label="Preview version" value={selectedPreviewVersion}
                    onChange={e => { setSelectedPreviewVersion(e.target.value); window.localStorage.setItem(`tellsmith-preview-version:${automationBuild.id}`, e.target.value); }}>
                    {appPreviews.map(version => <option key={version.id} value={version.version}>Version {version.version}{version.version === appPreview?.version ? " · current" : ""}</option>)}
                  </select>
                </div>
                {activeAppPreview && (
                  <>
                    <p className="btn-hint">Form fields: {activeAppPreview.preview_fields.join(", ") || "not recorded"}{activeAppPreview.change_request_id ? " · made from a change request" : ""}</p>
                    <iframe title={`Generated lead intake preview version ${activeAppPreview.version}`} sandbox="allow-forms allow-scripts allow-same-origin"
                      src={`${apiBaseUrl}${activeAppPreview.preview_url}`} style={{ width: "100%", minHeight: 560, border: "1px solid var(--gray-200)", borderRadius: 10 }} />
                    {activeAppPreview.version === appPreview?.version && (
                      <>
                        <div className="field">
                          <label className="field-label" htmlFor="change-request">Request a change</label>
                          <textarea id="change-request" className="textarea" aria-label="Preview change request" value={changeRequestText} onChange={e => setChangeRequestText(e.target.value)}
                            placeholder="For example: Add a company field to the lead intake form." />
                        </div>
                        <button type="button" className="btn btn-secondary btn-sm" style={{ alignSelf: "flex-start" }} disabled={!changeRequestText.trim()} aria-busy={changeRequestBusy}
                          onClick={() => { if (!changeRequestBusy) void submitPreviewChangeRequest(); }}>
                          <BusyLabel busy={changeRequestBusy} idle="Request change" working="Sending…" />
                        </button>
                        {!changeRequestText.trim() && <span className="btn-hint">Describe the change to send it.</span>}
                        {changeRequestError && <p role="alert" className="inline-error">{changeRequestError}</p>}
                        {changeRequests.length > 0 && (
                          <ul data-testid="preview-change-requests" style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 8 }}>
                            {changeRequests.map(requestItem => (
                              <li key={requestItem.id} className="card" style={{ padding: 12, gap: 8 }}>
                                <span className="t-small"><span className="badge badge-neutral" style={{ marginRight: 8 }}>{humanize(requestItem.status)}</span>{requestItem.request_text}</span>
                                {requestItem.status === "open" && <button type="button" className="btn btn-secondary btn-sm" style={{ alignSelf: "flex-start" }} disabled={changeRequestBusy} onClick={() => void applyPreviewChangeRequest(requestItem)}>Apply supported change</button>}
                              </li>
                            ))}
                          </ul>
                        )}
                      </>
                    )}
                  </>
                )}
              </section>
            )}
            {automationBuild?.status === "succeeded" && appPreview?.status === "outdated" && (
              <section className="ws-section hide-mobile" data-testid="generated-app-preview">
                <p role="status" className="notice notice-warning">The test form is out of date because the locked requirements changed. Build again to refresh it.</p>
              </section>
            )}
          </div>
        </section>
      </main>
      <nav className="ws-mtabs" aria-label="Sections">
        {([["transcript", "Transcript"], ["reqs", "Requirements"], ["build", "Build"]] as const).map(([id, label]) => (
          <button key={id} type="button" aria-current={mobilePane === id ? "page" : undefined} onClick={() => setMobilePane(id)}>{label}</button>
        ))}
      </nav>
      </>
      )}

      <DetailsSheet open={detailsOpen && Boolean(selected)} onClose={closeDetails}>
        <section className="stack" style={{ gap: 0 }} aria-label="Status">
          <h3 className="t-title" style={{ marginBottom: 4 }}>Status · {diagSummary}</h3>
          <DiagRow label="Meeting" detail={selected ? `Meeting ${SESSION_LABEL[selected.status]}${join ? " · you’re connected" : ""}` : "No meeting open"} tone={selected?.status === "active" ? "ok" : "off"} status={selected?.status === "active" ? "Normal" : "Idle"} />
          <DiagRow label="Transcript" detail={lastLine ? `${transcript.length} lines · last at ${new Date(lastLine.occurred_at).toLocaleTimeString()}` : "No lines yet"} tone={transcript.length ? "ok" : "off"} status={transcript.length ? "Normal" : "Waiting"} />
          <DiagRow label="Voice assistant" detail={agent === "disabled" ? "Unavailable on this workspace" : `Currently ${agentLabel}`} tone={agent === "failed" ? "warn" : agent === "disabled" || agent === "off" ? "off" : "ok"} status={agent === "failed" ? "Needs attention" : humanize(agentLabel)} />
          <DiagRow label="Build" detail={automationBuild ? `${BUILD_LABEL[automationBuild.status]}${totalChecks ? ` · ${passedChecks} of ${totalChecks} checks passed` : ""}` : "Not built yet"} tone={automationBuild?.status === "failed" ? "warn" : automationBuild?.status === "succeeded" ? "ok" : "off"} status={automationBuild?.status === "failed" ? "Needs attention" : automationBuild ? "Normal" : "Idle"} />
          {(error || voiceError) && <DiagRow label="Last problem" detail={error || voiceError} tone="warn" status="Needs attention" />}
        </section>
        <details className="disclosure" open>
          <summary>Recent activity</summary>
          {events.length === 0 ? <p className="t-small muted" style={{ marginTop: 8 }}>Nothing has happened in this meeting yet.</p> : (
            <ul data-testid="activity-feed" style={{ margin: "8px 0 0", paddingLeft: 18 }} className="t-small">
              {summarizeEvents(events).map(row => <li key={row.key} style={row.tone === "warning" ? { color: "var(--warning)" } : undefined}>{row.label}{row.count > 1 ? ` ×${row.count}` : ""}</li>)}
            </ul>
          )}
        </details>
        <section className="stack" style={{ gap: 12, paddingTop: 16, borderTop: "1px solid var(--gray-200)" }} aria-labelledby="h-records">
          <h3 className="t-title" id="h-records">Handoff records</h3>
        <div className="stack" style={{ gap: 12 }}>
          <p className="t-small muted">Records saved from pasted notes. Approving one needs a workspace owner or admin, and doesn’t start any work by itself.</p>
          {artifactError && <p role="alert" className="notice notice-error">{artifactError}</p>}
          {items.length === 0 ? (
            <p className="t-small muted">No records yet. Paste notes from the Requirements column to save one.</p>
          ) : (
            <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 8 }}>
              {items.map(item => (
                <li key={item.id}>
                  <button type="button" className="card" disabled={artifactBusy}
                    style={{ width: "100%", textAlign: "left", flexDirection: "row", alignItems: "center", gap: 10, padding: "12px 14px", borderColor: selectedArtifact?.id === item.id ? "var(--accent)" : undefined }}
                    onClick={() => void selectArtifact(item.id)}>
                    {item.status === "approved" ? <StatusBadge status="approved" /> : <span className="badge badge-neutral">Waiting for approval</span>}
                    <span style={{ fontWeight: 600, flex: "1 1 auto", minWidth: 0 }}>{item.title}</span>
                    <span className="cap">{item.artifact_type === "decision" ? "Decision" : "Requirement"}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}

          {selectedArtifact && (
            <article className="card" data-testid="artifact-detail">
              <div className="card-row">
                {selectedArtifact.status === "approved" ? <StatusBadge status="approved" /> : <span className="badge badge-neutral">Waiting for approval</span>}
                <span className="cap">{selectedArtifact.artifact_type === "decision"
                  ? (typeof selectedArtifact.body.kind === "string" ? (selectedArtifact.body.kind === "exclusion" ? "Scope exclusion" : selectedArtifact.body.kind === "deferred" ? "Deferred decision" : "Decision") : "Decision")
                  : "Requirement"}</span>
              </div>
              <h3 className="card-title">{selectedArtifact.title}</h3>
              {typeof selectedArtifact.body.statement === "string" && <p className="card-body">{selectedArtifact.body.statement}</p>}
              {Array.isArray(selectedArtifact.body.evidence) && (selectedArtifact.body.evidence as { excerpt?: unknown; source_id?: unknown }[]).map((evidence, index) => (
                <div key={index} className="quote">
                  <p className="quote-text">“{typeof evidence.excerpt === "string" ? evidence.excerpt : "Quote unavailable"}”</p>
                  {typeof evidence.source_id === "string" && <span className="quote-meta">From notes: {evidence.source_id}</span>}
                </div>
              ))}
              {Array.isArray(selectedArtifact.body.suggested_acceptance_criteria) && selectedArtifact.body.suggested_acceptance_criteria.length > 0 && (
                <div className="t-small"><span className="cap">Suggested acceptance criteria</span>
                  <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>{(selectedArtifact.body.suggested_acceptance_criteria as unknown[]).map((c, i) => <li key={i}>{String(c)}</li>)}</ul>
                </div>
              )}
              {selectedArtifact.status === "proposed" ? (
                <button type="button" className="btn btn-primary btn-sm" style={{ alignSelf: "flex-start" }} aria-busy={artifactBusy} onClick={() => void approveSelectedArtifact()}>
                  <BusyLabel busy={artifactBusy} idle={<><IconCheck />Approve record</>} working="Approving…" />
                </button>
              ) : (
                <p role="status" className="btn-hint">Approved{selectedArtifact.approved_at ? ` ${new Date(selectedArtifact.approved_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}` : ""}.</p>
              )}
              {selectedArtifact.status === "approved" && selectedArtifact.artifact_type === "requirement" && (
                <>
                  <button type="button" className="btn btn-secondary btn-sm" style={{ alignSelf: "flex-start" }} disabled={artifactBusy} onClick={() => void createTaskFromArtifact()}>Create development task</button>
                  {Boolean(selectedArtifact.body.automation_spec) && (
                    <div className="stack" data-testid="automation-delivery" style={{ paddingTop: 12, borderTop: "1px solid var(--gray-200)" }}>
                      <h4 className="t-title">Deliver the automation</h4>
                      <p className="btn-hint" data-testid="automation-label">Sample data only. The workflow file holds no passwords or keys, and test runs go to a stand-in system, never a real customer one.</p>
                      <div className="card-actions">
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => void loadAutomationExport()}>Export workflow file</button>
                        {automationExportPayload && <button type="button" className="btn btn-secondary btn-sm" onClick={downloadAutomationExport}>Download workflow file</button>}
                      </div>
                      <div className="field">
                        <label className="field-label" htmlFor="sample-lead">Sample lead (JSON)</label>
                        <textarea id="sample-lead" className="textarea mono" value={automationLead} onChange={e => setAutomationLead(e.target.value)} />
                      </div>
                      <button type="button" className="btn btn-secondary btn-sm" style={{ alignSelf: "flex-start" }} onClick={() => void runAutomation()}>Run with sample data</button>
                      {automationError && <p role="alert" className="inline-error">{automationError}</p>}
                      {automationExportText && <details className="disclosure" open><summary>Workflow file</summary><pre className="code" style={{ marginTop: 8 }}>{automationExportText}</pre></details>}
                      {automationResult && <details className="disclosure" open><summary>Sample run result</summary><pre className="code" style={{ marginTop: 8 }}>{JSON.stringify(automationResult, null, 2)}</pre></details>}
                    </div>
                  )}
                </>
              )}
            </article>
          )}

          <div className="stack" style={{ gap: 10, paddingTop: 8 }}>
            <h3 className="t-title">Handoff tasks</h3>
            <p className="btn-hint">A task is a snapshot of an approved requirement. Creating or exporting one doesn’t run any code.</p>
            {tasks.length === 0 ? <p className="t-small muted">No handoff tasks yet. Approve a record, then create a development task from it.</p> : (
              <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 6 }}>
                {tasks.map(task => (
                  <li key={task.id}>
                    <button type="button" className="btn btn-ghost btn-sm" style={{ width: "100%", justifyContent: "flex-start" }} onClick={() => void selectTask(task.id)}>
                      <span style={{ flex: "1 1 auto", textAlign: "left", overflow: "hidden", textOverflow: "ellipsis" }}>{task.title}</span>
                      <span className={`badge ${task.status === "ready" ? "badge-success" : "badge-neutral"}`}>{task.status === "ready" ? "Ready" : "Draft"}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {taskError && <p role="alert" className="inline-error">{taskError}</p>}
            {selectedTask && (
              <article className="card" data-testid="task-detail">
                <div className="card-row"><span className={`badge ${selectedTask.status === "ready" ? "badge-success" : "badge-neutral"}`}>{selectedTask.status === "ready" ? "Ready for handoff" : "Needs acceptance criteria"}</span></div>
                <h3 className="card-title">{selectedTask.title}</h3>
                <p className="card-body">{selectedTask.objective}</p>
                <div className="t-small"><span className="cap">Approved scope</span><p>{snapshotApprovedScope(selectedTask) ?? "The approved wording is missing from this task."}</p></div>
                {Array.isArray(selectedTask.scope.evidence) && (selectedTask.scope.evidence as { excerpt?: string; source_id?: string }[]).map((ev, i) => (
                  <div key={i} className="quote"><p className="quote-text">“{ev.excerpt ?? "Quote unavailable"}”</p>{ev.source_id && <span className="quote-meta">From notes: {ev.source_id}</span>}</div>
                ))}
                {snapshotSuggestedCriteria(selectedTask).length > 0 && <p className="btn-hint">Suggested: {snapshotSuggestedCriteria(selectedTask).join("; ")}</p>}
                <button type="button" className="btn btn-ghost btn-sm" style={{ alignSelf: "flex-start" }} onClick={() => void selectArtifact(selectedTask.source_artifact_id)}>Open source requirement</button>
                {selectedTask.confirmed_acceptance_criteria.length > 0 && (
                  <div className="t-small"><span className="cap">Confirmed acceptance criteria</span>
                    <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>{selectedTask.confirmed_acceptance_criteria.map(c => <li key={c}>{c}</li>)}</ul>
                  </div>
                )}
                {selectedTask.status !== "ready" ? (
                  <>
                    <div className="field">
                      <label className="field-label" htmlFor="criteria">Confirm acceptance criteria (one per line)</label>
                      <textarea id="criteria" className="textarea" value={taskCriteria} onChange={e => setTaskCriteria(e.target.value)} />
                    </div>
                    <button type="button" className="btn btn-primary btn-sm" style={{ alignSelf: "flex-start" }} disabled={artifactBusy} onClick={() => void confirmCriteria()}>Confirm criteria and mark ready</button>
                  </>
                ) : (
                  <>
                    <div className="card-actions">
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => void loadHandoff()}>Preview handoff</button>
                      <button type="button" className="btn btn-secondary btn-sm" disabled={!taskHandoffText} onClick={() => void copyHandoff()}>Copy Markdown</button>
                      <button type="button" className="btn btn-secondary btn-sm" disabled={!taskHandoffText} onClick={downloadHandoff}>Download Markdown</button>
                    </div>
                    {!taskHandoffText && <span className="btn-hint">Preview the handoff first to copy or download it.</span>}
                    {taskHandoffText && <details className="disclosure" open><summary>Handoff preview</summary><pre className="code" style={{ marginTop: 8 }}>{taskHandoffText}</pre></details>}
                  </>
                )}
              </article>
            )}
          </div>
        </div>
        </section>
        <details className="disclosure" style={{ paddingTop: 16, borderTop: "1px solid var(--gray-200)" }}>
          <summary>Advanced</summary>
          <div className="stack" style={{ gap: 0, marginTop: 4 }}>
            {compiled?.specification && (
              <details className="disclosure" style={{ paddingTop: 12, borderTop: "1px solid var(--gray-200)" }}
                open={specOpen} onToggle={event => setSpecOpen((event.currentTarget as HTMLDetailsElement).open)}>
                <summary>Compiled specification</summary>
                <pre className="mono t-small" style={{ overflowX: "auto", maxHeight: 320, marginTop: 8 }} data-testid="compiled-spec-json">{JSON.stringify(compiled.specification, null, 2)}</pre>
              </details>
            )}
            {isEngineer && scope.length > 0 && (
              <details className="disclosure" style={{ paddingTop: 12, borderTop: "1px solid var(--gray-200)" }}>
                <summary>Structured build configuration</summary>
                <div className="stack" style={{ gap: 8, marginTop: 8 }} data-testid="diag-config-editor">
                  <p className="t-small muted">Advanced. Describes the trigger, fields, conditions and actions the build compiles. The main view needs none of this.</p>
                  <div className="field">
                    <label className="field-label" htmlFor="diag-config-item">Requirement</label>
                    <select id="diag-config-item" className="select" value={diagConfigItemId}
                      onChange={event => {
                        const next = event.target.value;
                        setDiagConfigItemId(next);
                        setDiagConfigError("");
                        const item = scope.find(row => row.id === next);
                        setDiagConfigDraft(JSON.stringify(item?.configuration ?? {}, null, 2));
                      }}>
                      <option value="">Choose a requirement</option>
                      {scope.filter(item => item.status !== "rejected").map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
                    </select>
                  </div>
                  {diagConfigItemId && (
                    <>
                      <div className="field">
                        <label className="field-label" htmlFor="diag-config-json">Configuration JSON</label>
                        <textarea id="diag-config-json" className="textarea mono" rows={12} value={diagConfigDraft} onChange={event => setDiagConfigDraft(event.target.value)} />
                      </div>
                      {diagConfigError && <p role="alert" className="inline-error">{diagConfigError}</p>}
                      <button type="button" className="btn btn-secondary btn-sm" style={{ alignSelf: "flex-start" }}
                        onClick={() => {
                          const item = scope.find(row => row.id === diagConfigItemId);
                          if (item) void saveScopeConfiguration(item, diagConfigDraft);
                        }}>Save configuration</button>
                    </>
                  )}
                </div>
              </details>
            )}
          </div>
        </details>
      </DetailsSheet>

      {/* ---------------- Notes sheet ---------------- */}
      {notesOpen && selected && (
        <>
          <div className="sheet-backdrop" onClick={() => setNotesOpen(false)} />
          <div className="sheet" role="dialog" aria-modal="true" aria-labelledby="h-notes">
            <div className="sheet-head">
              <h2 id="h-notes" className="t-title">Draft from notes</h2>
              <button type="button" className="btn btn-ghost btn-sm" style={{ marginLeft: "auto" }} aria-label="Close" onClick={() => setNotesOpen(false)}><IconX /></button>
            </div>
            <div className="sheet-body">
              <p className="t-small muted">Paste what the client said. Every drafted requirement must quote this text exactly, and suggested acceptance criteria are marked as suggestions.</p>
              <div className="field">
                <label className="field-label" htmlFor="source-id">Source identifier (optional)</label>
                <input id="source-id" className="input" maxLength={128} value={sourceId} onChange={e => setSourceId(e.target.value)} placeholder="For example: kickoff-notes" />
                <span className="field-hint">A short label so you can tell these notes apart later.</span>
              </div>
              <div className="field">
                <label className="field-label" htmlFor="source-text">Conversation text</label>
                <textarea id="source-text" className="textarea" required maxLength={20000} rows={8} value={sourceText} onChange={e => setSourceText(e.target.value)} placeholder="Paste the client’s requirements or notes." />
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <button type="button" className="btn btn-primary btn-sm" style={{ alignSelf: "flex-start" }} disabled={!sourceText.trim()} aria-busy={analysisBusy}
                  onClick={() => { if (!analysisBusy) void analyze(); }}>
                  <BusyLabel busy={analysisBusy} idle="Draft requirements" working="Drafting…" />
                </button>
                {!sourceText.trim() && <span className="btn-hint">Paste some notes to draft from them.</span>}
              </div>
              {analysisRunState && (
                <p role="status" className="t-small muted">Analysis run {ANALYSIS_LABEL[analysisRunState.status]} · attempt {analysisRunState.attempts} of {analysisRunState.max_attempts}</p>
              )}
              {!!analysisHistory.length && (
                <details className="disclosure">
                  <summary>Analysis run history</summary>
                  <ul style={{ listStyle: "none", margin: "8px 0 0", padding: 0, display: "flex", flexDirection: "column", gap: 6 }}>
                    {analysisHistory.map(run => (
                      <li key={run.id} className="t-small" style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <span style={{ flex: "1 1 auto" }}>{humanize(ANALYSIS_LABEL[run.status])} · {new Date(run.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
                        {(run.status === "queued" || run.status === "running") && <button type="button" className="btn btn-ghost btn-sm" onClick={() => void updateAnalysisRun(run.id, cancelAnalysisRun)}>Cancel</button>}
                        {run.status === "failed" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => void updateAnalysisRun(run.id, retryAnalysisRun)}>Retry</button>}
                        {run.status === "succeeded" && run.result && <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setAnalysisRunState(run); setAnalysis(run.result); }}>Open result</button>}
                      </li>
                    ))}
                  </ul>
                </details>
              )}
              {analysis && (
                <div className="stack" data-testid="text-analysis-result">
                  <h3 className="t-title">{analysis.clarification_needed ? "Questions to settle first" : "Drafted from your notes"}</h3>
                  {!!analysis.clarification_questions.length && <ul className="t-small" style={{ margin: 0, paddingLeft: 18 }}>{analysis.clarification_questions.map(q => <li key={q}>{q}</li>)}</ul>}
                  {analysis.automation_spec && (
                    <article className="card" data-testid="automation-spec">
                      <span className="cap">Automation outline · sample data</span>
                      <h4 className="card-title">{analysis.automation_spec.name}</h4>
                      <dl className="t-small" style={{ margin: 0, display: "grid", gridTemplateColumns: "110px minmax(0,1fr)", gap: "6px 12px" }}>
                        <dt className="muted">Trigger</dt><dd style={{ margin: 0 }}>{String(analysis.automation_spec.trigger.event ?? analysis.automation_spec.trigger.type ?? "Not specified")}</dd>
                        <dt className="muted">Required</dt><dd style={{ margin: 0 }}>{analysis.automation_spec.required_fields.join(", ") || "Nothing"}</dd>
                        <dt className="muted">Routing</dt><dd style={{ margin: 0 }}>{analysis.automation_spec.routing_rules.map(formatAutomationRoute).join(", ") || "Not specified"}</dd>
                        <dt className="muted">Actions</dt><dd style={{ margin: 0 }}>{analysis.automation_spec.actions.map(a => { const system = resolveAutomationSystem(analysis.automation_spec!, a.system); const endpoint = typeof system?.url === "string" ? ` → ${system.url}` : " (no address yet)"; return `${humanize(String(a.type ?? "action"))} via ${String(a.system ?? "a system")}${endpoint}`; }).join(", ") || "Not specified"}</dd>
                      </dl>
                      {analysis.automation_spec.missing_details.length > 0 && (
                        <div className="notice notice-warning" style={{ flexDirection: "column" }}>
                          <span style={{ fontWeight: 600 }}>Settle these before exporting</span>
                          <ul style={{ margin: 0, paddingLeft: 18 }}>{analysis.automation_spec.missing_details.map(d => <li key={d}>{d}</li>)}</ul>
                        </div>
                      )}
                    </article>
                  )}
                  {analysis.requirements.map(requirement => (
                    <article className="card" key={requirement.title}>
                      <span className="cap">Requirement</span>
                      <h4 className="card-title">{requirement.title}</h4>
                      <p className="card-body">{requirement.statement}</p>
                      {requirement.evidence.length ? requirement.evidence.map((ev, i) => <div key={i} className="quote"><p className="quote-text">“{ev.excerpt}”</p></div>) : <div className="missing">No quote from the notes supports this.</div>}
                      {requirement.suggested_acceptance_criteria.length > 0 && <p className="btn-hint">Suggested acceptance criteria: {requirement.suggested_acceptance_criteria.join("; ")}</p>}
                      <button type="button" className="btn btn-secondary btn-sm" style={{ alignSelf: "flex-start" }} disabled={busy} onClick={() => action(async () => {
                        await createArtifact(selected.id, "requirement", requirement.title, { statement: requirement.statement, suggested_acceptance_criteria: requirement.suggested_acceptance_criteria, evidence: requirement.evidence, automation_spec: analysis.automation_spec ?? null, provenance: { source: "text_analysis", source_id: requirement.evidence[0]?.source_id ?? null } });
                        setItems(await artifacts(selected.id)); setNotesOpen(false); setDetailsOpen(true);
                      })}>Save proposed requirement</button>
                    </article>
                  ))}
                  {analysis.decisions.map(decision => (
                    <article className="card" key={decision.title}>
                      <span className="cap">{decision.kind === "exclusion" ? "Scope exclusion" : decision.kind === "deferred" ? "Deferred decision" : "Decision"}</span>
                      <h4 className="card-title">{decision.title}</h4>
                      <p className="card-body">{decision.statement}</p>
                      {decision.evidence.map((ev, i) => <div key={i} className="quote"><p className="quote-text">“{ev.excerpt}”</p></div>)}
                      <button type="button" className="btn btn-secondary btn-sm" style={{ alignSelf: "flex-start" }} disabled={busy} onClick={() => action(async () => {
                        await createArtifact(selected.id, "decision", decision.title, { statement: decision.statement, kind: decision.kind, evidence: decision.evidence, provenance: { source: "text_analysis", kind: decision.kind, source_id: decision.evidence[0]?.source_id ?? null } });
                        setItems(await artifacts(selected.id)); setNotesOpen(false); setDetailsOpen(true);
                      })}>Save proposed decision</button>
                    </article>
                  ))}
                </div>
              )}
              <form className="stack" style={{ paddingTop: 16, borderTop: "1px solid var(--gray-200)" }}
                onSubmit={e => { e.preventDefault(); void action(async () => { await createArtifact(selected.id, kind, title); setTitle(""); setItems(await artifacts(selected.id)); setNotesOpen(false); setDetailsOpen(true); }); }}>
                <h3 className="t-title">Or add one by hand</h3>
                <div className="field">
                  <label className="field-label" htmlFor="draft-type">Type</label>
                  <select id="draft-type" className="select" value={kind} onChange={e => setKind(e.target.value as "requirement" | "decision")}><option value="requirement">Requirement</option><option value="decision">Decision</option></select>
                </div>
                <div className="field">
                  <label className="field-label" htmlFor="draft-title">Draft title</label>
                  <input id="draft-title" className="input" required maxLength={200} value={title} onChange={e => setTitle(e.target.value)} />
                </div>
                <button type="submit" className="btn btn-secondary btn-sm" style={{ alignSelf: "flex-start" }} >Add draft</button>
              </form>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
