# Data and API design

## Entities and migrations

`Organization` owns `Project`; `Membership` links users to organizations.
`LiveSession` belongs to a project and has participants/events. `ProjectArtifact`
stores proposed or approved requirements/decisions. `DevelopmentTask` stores an
immutable approved-requirement snapshot. `AgentRun` is voice-specific.
`TextAnalysisRun` is separate and must not be represented as a voice run.

Migrations are additive and currently run from `0001_initial` through
`0010_text_analysis_runs`: users/memberships, auth sessions, live workspace,
artifact indexes, voice runs, participant connections/identity normalization,
development tasks, and durable text-analysis runs. Use Alembic; never recreate
tables or destroy volumes.

Important constraints include organization/project foreign keys with `RESTRICT`,
membership uniqueness, organization-scoped project slugs, role checks, artifact
status/type checks, task status checks, analysis status checks, and analysis
idempotency uniqueness by organization/requesting user/key.

## Lifecycles

```mermaid
stateDiagram-v2
  [*] --> proposed: save artifact
  proposed --> approved: owner/admin approval
  approved --> [*]
```

```mermaid
stateDiagram-v2
  [*] --> draft: approved requirement -> task
  draft --> ready: human confirms criteria
  ready --> [*]: manual handoff export
```

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> running: atomic claim
  running --> succeeded: validated result
  running --> queued: eligible transient retry
  running --> failed: exhausted/non-retryable/deadline
  queued --> cancelled: authorized cancellation
  running --> cancelled: authorized cancellation
```

Analysis success means validated analysis only; it does not approve artifacts.
Artifact evidence stores exact excerpts and optional source IDs. Provenance is
stored in artifact bodies. Tasks snapshot the approved artifact, evidence,
approval metadata, and criteria separately so later edits do not rewrite the
approved requirement.

Transcript evidence becomes immutable when the first authenticated
`POST /api/v1/live-sessions/{session_id}/transcript-lines` for a session and
stable `line_id` is committed. A repeated delivery returns the original row,
including its original speaker, timestamp, source, and exact text; a later
payload cannot overwrite it. Providers that revise interim speech must resolve
the revision before submitting the finalized sentence, or use a future
revision-specific contract. The current contract intentionally does not infer
finality from a provider flag.

## API overview

The generated contract is authoritative at `http://127.0.0.1:8001/docs` and
`/openapi.json` when the API is running. Major groups are auth, organizations,
projects, live sessions/media, artifacts/approval, development tasks/handoff,
text-analysis runs, and internal voice-agent context/proposals/status. Do not
copy every schema into documentation; link to generated OpenAPI instead.

Mutations require an authenticated session and CSRF token. Analysis submissions
use `Idempotency-Key`; same key plus different payload is rejected. Artifact
saves use a locked session row and exact-body matching to prevent duplicate
retries, including after approval. Existing duplicate records are preserved.

Known limitations: artifact provenance does not currently include a text-run ID;
approved artifact revisioning is unsupported; API versioning is the `/api/v1`
prefix rather than negotiated schema versions.
## Explicit agent-build retry

`POST /api/v1/automation-builds/{build_id}/retry` accepts
`{"expected_attempt": <reviewed failed attempt number>}` and returns the
existing build with status 202. It requires authentication, CSRF, organization
membership and the bound engineer. HTTP 409 rejects stale/cancelled/non-agent
builds, concurrent/repeated requests and prior/uncertain dispatch. HTTP 429 with
Retry-After blocks a recorded provider reset still in the future. Each request
queues at most one attempt. Previous failure and MCP evidence are preserved in
`agent_observability.attempt_history` and a retry-request audit event.

The worker must be restarted onto the updated code before using this endpoint.
It verifies the existing workflow and execution evidence before dispatch and
never imports a replacement for a retry. Partial prior executions require
manual reconciliation and remain unsupported by this bounded retry operation.
See the generated `/openapi.json` for request/response schemas and
[the operator command](helpers/README.md#explicit-failed-build-retry).
