import { normalizePreviewFields } from "./preview-versions";
import type { ScopeExtractionResult } from "./scope-extraction";

export type User = { id: string; email: string; created_at: string };
export type Organization = { id: string; name: string; slug: string; created_at: string };
export type Project = { id: string; organization_id: string; name: string; slug: string; description: string | null; created_at: string };
export type LiveSession = { id: string; project_id: string; organization_id: string; room_name: string; status: "created" | "active" | "ended" | "failed"; created_by_user_id: string; engineer_user_id: string | null; engineer_participant_id: string | null; engineer_external_participant_id: string | null; created_at: string; started_at: string | null; ended_at: string | null };
export type LiveJoin = { session: LiveSession; livekit_url: string; token: string; participant_identity: string; participant_id: string };
export type TranscriptLine = { id: string; live_session_id: string; line_id: string; speaker_participant_id: string | null; speaker_external_participant_id: string; speaker_identity: string; text: string; occurred_at: string; source: string; created_at: string };
export type ScopeItem = { id: string; organization_id: string; project_id: string; live_session_id: string; kind: "problem" | "proposal" | "question"; title: string; body: string; status: "proposed" | "locked" | "rejected" | "needs_evidence" | "approved"; evidence: Record<string, string>[]; configuration: Record<string, unknown>; supersedes_item_id: string | null; rejection_reason: string | null; created_by_user_id: string | null; locked_by_user_id: string | null; locked_at: string | null; created_at: string; updated_at: string };

// TODO(backend-review-state): enable these calls when the backend branch adds the review endpoints.
export async function approveScopeItem(itemId: string): Promise<ScopeItem> { return request<ScopeItem>(`/scope-items/${itemId}/approve`, { method: "POST" }, true); }
export async function requestScopeItemWork(itemId: string): Promise<ScopeItem> { void itemId; throw new Error("Needs-work review is not available yet."); }
export type AutomationBuild = { id: string; organization_id: string; project_id: string; live_session_id: string; requested_by_user_id: string; selected_scope_item_ids: string[]; scope_snapshot: Record<string, unknown>; scope_hash: string; specification: Record<string, unknown>; workflow_hash: string | null; n8n_workflow_id: string | null; status: "queued" | "importing" | "testing" | "succeeded" | "failed" | "cancelled" | "outdated"; attempt: number; test_results: Record<string, Record<string, unknown>>; error_code: string | null; error_message: string | null; created_at: string; started_at: string | null; completed_at: string | null; updated_at: string };
export type AutomationPreviewRun = { id: string; organization_id: string; project_id: string; live_session_id: string; build_id: string; requested_by_user_id: string; input_payload: Record<string, unknown>; scope_hash: string; workflow_hash: string; n8n_workflow_id: string; status: "queued" | "running" | "succeeded" | "failed" | "outdated"; execution_id: string | null; result: Record<string, unknown>; error_code: string | null; error_message: string | null; created_at: string; started_at: string | null; completed_at: string | null; updated_at: string };
export type AutomationAppPreview = { id: string; organization_id: string; project_id: string; live_session_id: string; build_id: string; version: number; parent_preview_id: string | null; change_request_id: string | null; scope_hash: string; workflow_hash: string; app_hash: string | null; preview_fields: string[]; entrypoint: string; status: "ready" | "failed" | "outdated"; error_code: string | null; error_message: string | null; preview_url: string; created_at: string; updated_at: string };
export type AutomationPreviewChangeRequest = { id: string; organization_id: string; project_id: string; live_session_id: string; build_id: string; preview_id: string; requested_by_user_id: string; request_text: string; status: "open" | "reviewed" | "applied" | "rejected"; reviewed_by_user_id: string | null; reviewed_at: string | null; applied_preview_id: string | null; created_at: string };
export type Artifact = { id: string; project_id: string; live_session_id: string | null; artifact_type: "requirement" | "decision"; title: string; body: Record<string, unknown>; status: "proposed" | "approved"; created_by_user_id: string; approved_by_user_id: string | null; created_at: string; approved_at: string | null };
export type DevelopmentTask = { id: string; organization_id: string; project_id: string; source_artifact_id: string; title: string; objective: string; scope: Record<string, unknown>; requirement_snapshot: Record<string, unknown>; confirmed_acceptance_criteria: string[]; criteria_confirmed_by_user_id: string | null; criteria_confirmed_at: string | null; status: "draft" | "ready"; created_by_user_id: string; created_at: string };
export type AutomationSpec = { name: string; trigger: Record<string, unknown>; systems: Record<string, unknown>[]; required_fields: string[]; field_mappings: Record<string, unknown>[]; routing_rules: Record<string, unknown>[]; actions: Record<string, unknown>[]; failure_behavior: string; missing_details: string[]; evidence: { excerpt: string; source_id: string | null; segment_id?: string | null }[] };
export type TextAnalysis = { clarification_needed: boolean; clarification_questions: string[]; requirements: { title: string; statement: string; suggested_acceptance_criteria: string[]; evidence: { excerpt: string; source_id: string | null }[] }[]; decisions: { title: string; statement: string; kind: "decision" | "exclusion" | "deferred"; evidence: { excerpt: string; source_id: string | null }[] }[]; automation_spec?: AutomationSpec | null };
export type AnalysisRun = { id: string; organization_id: string; project_id: string; live_session_id: string; requested_by_user_id: string; provider: string; model: string; prompt_version: string; schema_version: string; status: "queued" | "running" | "succeeded" | "failed" | "cancelled"; attempts: number; max_attempts: number; created_at: string; updated_at: string; started_at: string | null; completed_at: string | null; error_code: string | null; error_message: string | null; parent_run_id: string | null; result: TextAnalysis | null };

export const apiBaseUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8001";
const baseUrl = apiBaseUrl;
let csrfToken: string | null = null;

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function request<T>(path: string, init: RequestInit = {}, csrf = false): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body) headers.set("Content-Type", "application/json");
  if (csrf) {
    await refreshCsrf();
    if (csrfToken) headers.set("X-CSRF-Token", csrfToken);
  }
  const response = await fetch(`${baseUrl}/api/v1${path}`, { ...init, headers, credentials: "include" });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new ApiError(response.status, typeof body.detail === "string" ? body.detail : "Please check the submitted fields.");
  }
  return response.status === 204 ? (undefined as T) : response.json() as Promise<T>;
}

export async function authenticate(path: "/auth/login" | "/auth/register", email: string, password: string): Promise<User> {
  const result = await request<{ user: User; csrf_token: string }>(path, { method: "POST", body: JSON.stringify({ email, password }) });
  csrfToken = result.csrf_token;
  return result.user;
}

export async function currentUser(): Promise<User> { return request<User>("/auth/me"); }
export async function refreshCsrf(): Promise<void> { csrfToken = (await request<{ csrf_token: string }>("/auth/csrf")).csrf_token; }
export async function logout(): Promise<void> { await request<void>("/auth/logout", { method: "POST" }, true); csrfToken = null; }
export async function organizations(): Promise<Organization[]> { return request<Organization[]>("/organizations"); }
export async function createOrganization(name: string, slug: string): Promise<Organization> { return request<Organization>("/organizations", { method: "POST", body: JSON.stringify({ name, slug }) }, true); }
export type Member = { id: string; user_id: string; email: string; role: "owner" | "admin" | "engineer" | "reviewer" | "client"; created_at: string };
export type MemberRole = Member["role"];
export async function members(orgId: string): Promise<Member[]> { return request<Member[]>(`/organizations/${orgId}/members`); }
export async function addMember(orgId: string, email: string, role: MemberRole): Promise<Member> { return request<Member>(`/organizations/${orgId}/members`, { method: "POST", body: JSON.stringify({ email, role }) }, true); }
export async function projects(orgId: string): Promise<Project[]> { return request<Project[]>(`/organizations/${orgId}/projects`); }
export async function createProject(orgId: string, name: string, slug: string, description: string): Promise<Project> { return request<Project>(`/organizations/${orgId}/projects`, { method: "POST", body: JSON.stringify({ name, slug, description: description || null }) }, true); }
export async function updateProject(orgId: string, projectId: string, values: Partial<Pick<Project, "name" | "slug" | "description">>): Promise<Project> { return request<Project>(`/organizations/${orgId}/projects/${projectId}`, { method: "PATCH", body: JSON.stringify(values) }, true); }
export async function createLiveSession(projectId: string): Promise<LiveSession> { return request<LiveSession>(`/projects/${projectId}/live-sessions`, { method: "POST" }, true); }
function requireDeviceId(deviceId: string | undefined): string {
  if (!deviceId || deviceId === "undefined" || deviceId === "null") throw new Error("A secure meeting device identity is required.");
  return deviceId;
}
export async function joinLiveSession(sessionId: string, deviceId: string): Promise<LiveJoin> { return request<LiveJoin>(`/live-sessions/${sessionId}/join`, { method: "POST", headers: { "X-LiveKit-Device-ID": requireDeviceId(deviceId) } }, true); }
export async function leaveLiveSession(sessionId: string, deviceId: string): Promise<void> { return request<void>(`/live-sessions/${sessionId}/leave`, { method: "POST", headers: { "X-LiveKit-Device-ID": requireDeviceId(deviceId) } }, true); }
export async function bindEngineer(sessionId: string, participantId: string): Promise<LiveSession> { return request<LiveSession>(`/live-sessions/${sessionId}/engineer-binding`, { method: "POST", body: JSON.stringify({ participant_id: participantId }) }, true); }
export async function transcriptLines(sessionId: string): Promise<TranscriptLine[]> { return request<TranscriptLine[]>(`/live-sessions/${sessionId}/transcript-lines`); }
export async function postTranscriptLine(sessionId: string, line: { line_id: string; speaker_external_participant_id: string; occurred_at: string; text: string; source: string }): Promise<TranscriptLine> { return request<TranscriptLine>(`/live-sessions/${sessionId}/transcript-lines`, { method: "POST", body: JSON.stringify(line) }, true); }
export async function scopeItems(sessionId: string): Promise<ScopeItem[]> { return request<ScopeItem[]>(`/live-sessions/${sessionId}/scope-items`); }
export async function createScopeItem(sessionId: string, item: { kind: ScopeItem["kind"]; title: string; body: string; evidence_line_ids?: string[]; configuration?: Record<string, unknown> }): Promise<ScopeItem> { return request<ScopeItem>(`/live-sessions/${sessionId}/scope-items`, { method: "POST", body: JSON.stringify(item) }, true); }
export async function lockScopeItem(itemId: string): Promise<ScopeItem> { return request<ScopeItem>(`/scope-items/${itemId}/lock`, { method: "POST" }, true); }
export async function rejectScopeItem(itemId: string): Promise<ScopeItem> { return request<ScopeItem>(`/scope-items/${itemId}/reject`, { method: "POST" }, true); }
export async function reproposeScopeItem(itemId: string): Promise<ScopeItem> { return request<ScopeItem>(`/scope-items/${itemId}/re-propose`, { method: "POST" }, true); }
export async function updateScopeItem(itemId: string, update: { kind?: ScopeItem["kind"]; title?: string; body?: string; configuration?: Record<string, unknown> }): Promise<ScopeItem> { return request<ScopeItem>(`/scope-items/${itemId}`, { method: "PATCH", body: JSON.stringify(update) }, true); }
export async function updateScopeConfiguration(itemId: string, configuration: Record<string, unknown>): Promise<ScopeItem> { return request<ScopeItem>(`/scope-items/${itemId}`, { method: "PATCH", body: JSON.stringify({ configuration }) }, true); }
export async function extractScope(sessionId: string): Promise<ScopeExtractionResult> { return request(`/live-sessions/${sessionId}/scope-extraction`, { method: "POST" }, true); }
export async function artifacts(sessionId: string): Promise<Artifact[]> { return request<Artifact[]>(`/live-sessions/${sessionId}/artifacts`); }
export async function artifactDetail(artifactId: string): Promise<Artifact> { return request<Artifact>(`/artifacts/${artifactId}`); }
export async function approveArtifact(artifactId: string): Promise<Artifact> { return request<Artifact>(`/artifacts/${artifactId}/approve`, { method: "POST" }, true); }
export async function createDevelopmentTask(artifactId: string): Promise<DevelopmentTask> { return request<DevelopmentTask>(`/artifacts/${artifactId}/development-task`, { method: "POST" }, true); }
export async function developmentTasks(projectId: string): Promise<DevelopmentTask[]> { return request<DevelopmentTask[]>(`/projects/${projectId}/development-tasks`); }
export async function taskDetail(taskId: string): Promise<DevelopmentTask> { return request<DevelopmentTask>(`/development-tasks/${taskId}`); }
export async function confirmTaskCriteria(taskId: string, criteria: string[]): Promise<DevelopmentTask> { return request<DevelopmentTask>(`/development-tasks/${taskId}/acceptance-criteria`, { method: "POST", body: JSON.stringify({ criteria }) }, true); }
export async function taskHandoff(taskId: string): Promise<{ task_id: string; source_artifact_id: string; status: string; markdown: string }> { return request<{ task_id: string; source_artifact_id: string; status: string; markdown: string }>(`/development-tasks/${taskId}/handoff`); }
export async function createArtifact(sessionId: string, artifact_type: "requirement" | "decision", title: string, body: Record<string, unknown> = {}): Promise<Artifact> { return request<Artifact>(`/live-sessions/${sessionId}/artifacts`, { method: "POST", body: JSON.stringify({ artifact_type, title, body }) }, true); }
export async function analyzeText(sessionId: string, source_text: string, source_id?: string, idempotencyKey = crypto.randomUUID()): Promise<AnalysisRun> { return request<AnalysisRun>(`/live-sessions/${sessionId}/text-analysis`, { method: "POST", headers: { "Idempotency-Key": idempotencyKey }, body: JSON.stringify({ source_text, source_id: source_id || null }) }, true); }
export async function analysisRuns(sessionId: string): Promise<AnalysisRun[]> { return request<AnalysisRun[]>(`/live-sessions/${sessionId}/text-analysis-runs`); }
export async function analysisRun(runId: string): Promise<AnalysisRun> { return request<AnalysisRun>(`/text-analysis-runs/${runId}`); }
export async function cancelAnalysisRun(runId: string): Promise<AnalysisRun> { return request<AnalysisRun>(`/text-analysis-runs/${runId}/cancel`, { method: "POST" }, true); }
export async function retryAnalysisRun(runId: string): Promise<AnalysisRun> { return request<AnalysisRun>(`/text-analysis-runs/${runId}/retry`, { method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() } }, true); }
export async function automationExport(artifactId: string): Promise<{ artifact_id: string; platform: string; status: string; synthetic: boolean; workflow: Record<string, unknown> }> { return request(`/artifacts/${artifactId}/automation-export`); }
export async function executeAutomation(artifactId: string, lead: Record<string, unknown>): Promise<Record<string, unknown>> { return request(`/artifacts/${artifactId}/automation-executions`, { method: "POST", body: JSON.stringify({ lead }) }, true); }
export async function createAutomationBuild(sessionId: string, scopeItemIds: string[]): Promise<AutomationBuild> { return request<AutomationBuild>(`/live-sessions/${sessionId}/automation-builds`, { method: "POST", body: JSON.stringify({ scope_item_ids: scopeItemIds }) }, true); }
export type CompiledSpecElement = { source_scope_item_ids: string[]; evidence_line_ids: string[]; [key: string]: unknown };
export type CompiledSpec = { name?: string; trigger: CompiledSpecElement[]; conditions: CompiledSpecElement[]; actions: CompiledSpecElement[]; fields: CompiledSpecElement[]; unmapped: (CompiledSpecElement & { title: string | null; reason: string })[]; [key: string]: unknown };
export type CompiledSpecPreview = { approved_count: number; needs_evidence_count: number; scope_item_ids: string[]; specification: CompiledSpec | null; missing: string[]; unmapped: CompiledSpec["unmapped"]; ready: boolean };
export async function compiledSpec(sessionId: string): Promise<CompiledSpecPreview> { return request<CompiledSpecPreview>(`/live-sessions/${sessionId}/compiled-spec`); }
export async function automationBuild(buildId: string): Promise<AutomationBuild> { return request<AutomationBuild>(`/automation-builds/${buildId}`); }
export async function automationPreviewRuns(buildId: string): Promise<AutomationPreviewRun[]> { return request<AutomationPreviewRun[]>(`/automation-builds/${buildId}/previews`); }
export async function createAutomationPreview(buildId: string, lead: Record<string, unknown>): Promise<AutomationPreviewRun> { return request<AutomationPreviewRun>(`/automation-builds/${buildId}/previews`, { method: "POST", body: JSON.stringify({ lead }) }, true); }
export async function automationAppPreview(buildId: string): Promise<AutomationAppPreview> { return request<AutomationAppPreview>(`/automation-builds/${buildId}/app-preview`); }
export async function automationAppPreviews(buildId: string): Promise<AutomationAppPreview[]> {
  const rows = await request<Array<AutomationAppPreview & { preview_fields?: unknown }>>(`/automation-builds/${buildId}/app-previews`);
  return rows.map(row => ({ ...row, preview_fields: normalizePreviewFields(row.preview_fields) }));
}
export async function previewChangeRequests(previewId: string): Promise<AutomationPreviewChangeRequest[]> { return request<AutomationPreviewChangeRequest[]>(`/automation-app-previews/${previewId}/change-requests`); }
export async function createPreviewChangeRequest(previewId: string, requestText: string): Promise<AutomationPreviewChangeRequest> { return request<AutomationPreviewChangeRequest>(`/automation-app-previews/${previewId}/change-requests`, { method: "POST", body: JSON.stringify({ request_text: requestText }) }, true); }
export async function applyPreviewChange(previewId: string, requestId: string): Promise<AutomationAppPreview> { return request<AutomationAppPreview>(`/automation-app-previews/${previewId}/change-requests/${requestId}/apply`, { method: "POST" }, true); }
