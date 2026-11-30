# TellSmith current status — 2026-11-23

Latest verification (2026-11-24): see [locked-scope verification](locked-scope-verification.md).
The new configuration/lock/select/build/results browser journey passes with a
fixture n8n transport. A fresh locked-scope build was also executed against the
isolated n8n instance: build `76c39d02-8f8d-42b2-b435-baadf4e10968`, workflow
`4YoNdyfPwEAQIwah`, executions `12`–`16`; all five expected verdicts passed.
The valid case produced receipt `mock-crm-8ac756ad1100`. Details and limitations
are recorded in [locked-scope verification](locked-scope-verification.md).

This is a dated working-tree snapshot, not stable product guidance. Baseline
Git commit before the current uncommitted development work is `30a6ba4`
(`chore: preserve verified Sprint 0 baseline`).

## Implemented in code

Authentication, organizations/projects, tenant authorization, LiveKit session
lifecycle and browser media controls, voice-agent dispatch boundary, Groq text
analysis, persisted analysis runs, artifacts/approval, development-task
snapshots, criteria confirmation, manual Markdown handoff, and artifact-save
retry idempotency are present in the working tree.

## Verification evidence

The current backend reliability run passed `56 tests`, including concurrent HTTP
idempotency, tenant isolation, retry/deadline behavior, lease competition,
stale-publication guards, and terminated-worker/restart coverage using isolated
PostgreSQL schemas. Ruff passed; Alembic reports no pending operations and the
current head is `0010_text_analysis_runs`.

Frontend lint, typecheck, and production build passed. The isolated MVP browser
flow passed with a retained Playwright trace and downloaded handoff artifact:
register, create organization/project/session, submit text with voice disabled,
poll a queued run, reload and reopen the result, save and approve a requirement,
create a task, confirm criteria, preview/copy/download Markdown, and verify the
immutable task snapshot. The fake provider is available only through the
`TELLSMITH_TEST_HARNESS=1` evaluation entry point.

The offline text-analysis evaluation is fixture-only. A bounded live Groq smoke
check for the synthetic lead-routing input succeeded after correcting the
automation object prompt; no broad live Groq quality evaluation is claimed. The
latest extraction contract (`text-analysis-v3` / `text-analysis-v2`) now uses
server-resolved, source-bound segment IDs for evidence. Three fresh bounded live
requests (including one browser submission) succeeded with semantic checks for
automation, routing, CRM mapping, and resolved evidence.
real-media Playwright path remains separate from this text MVP;
Windows teardown/data-channel limitations and spoken-AI/provider quality are
not claimed as passing evidence.

The automation prototype adds a structured automation specification, an
experimental n8n-shaped JSON export, and a controlled execution simulation with
persisted mock-CRM evidence. Export and simulation use the same approved
artifact specification and record an `approved_spec_hash`; the simulation does
not execute the exported JSON. A separate isolated n8n@2.48.7 validation
run has now imported and executed the same approved export against the
synthetic mock CRM; its execution IDs and hashes are recorded in
[n8n-runtime-validation.md](n8n-runtime-validation.md). No real CRM
credentials or calls were used.

The MVP harness now uses `e2e/run-mvp.mjs` to own the API and web child trees,
wait for readiness, forward the Playwright exit code, preserve artifacts, and
taskkill only those owned trees in `finally`. The two MVP tests completed with
exit code 0, and a no-tests/failure-path invocation returned exit code 1.

The isolated n8n runtime validation is complete for the bounded lead-routing
scenario only. It does not establish broad n8n compatibility, production
deployment readiness, or real CRM integration.

User-observed manual validation was also completed on the fresh isolated n8n
instance at `http://127.0.0.1:5688` for workflow
`9EQvAX8gQKDNcsmB`, using approved artifact
`1de8ea59-ad30-4f10-bf35-5816e05ae1df` and approved specification hash
`f4b96bbbe3696165c7e52d54710f8132a076f9a272f6f536da4f908972c29ed4`.
The five reported outcomes were correct: valid NA/HTTP 202 with receipt
`mock-crm-04523ea71897`, missing email rejection, unsupported EU-region
rejection, downstream failure, and rejection of unexpected HTTP 201. These
are user-observed manual runtime results, separate from the prior recorded
execution IDs and TellSmith simulation evidence. No execution IDs or export
JSON hash were supplied or recoverable from the current unauthenticated n8n
session, so this revision is not tied to an export hash in the record.

## Known documentation discrepancies resolved

- Sprint 0/Sprint 1 starter text incorrectly described the repository as having
  no authentication or customer-facing APIs; setup guidance now reflects the
  implemented systems.
- Historical Sprint 2 evidence cited older migration heads/test counts; this
  status document points to the current migration head and labels historical
  evidence separately.
- Product intent for reviewer/client approval is separated from current
  owner/admin-only approval.
- Text analysis is explicitly separated from LiveKit voice/AgentRun behavior.

## Open questions

Confirm the missing Engineering Baseline v1.1 source documents and IDs; decide
whether to adopt queue-only analysis; define approved-artifact revisioning,
reviewer/client approval, retention, backups, deployment, and verification
ingestion before calling those capabilities complete. The current API retains
the inline compatibility path and exposes durable run polling for a later
enqueue-only deployment.

The live workspace now also contains a bounded locked-scope automation build
path. A bound engineer selects locked items, reviews structured lead-routing
configuration, and queues a durable build. The worker stores an immutable
scope snapshot/hash, uses the server-side n8n API-key adapter, and records
execution status separately from expected test verdicts. The recorded
port-5688 runtime build passed all five expected cases. Reuse now verifies the
normalized generated workflow content (`name`, `nodes`, `connections`, and
`settings`) in addition to scope identity; the workflow hash is over the
canonical JSON sent after removing n8n read-only/server fields. The diagnostic
workflow `NgUHB4IcJxz0kq0g` remains active. The worker startup command is
`$env:PYTHONPATH='.'; python -m app.analysis_worker` from `services/api`.
The earlier `-1` report was not conclusively diagnosed; only an API connection
refusal while the service was down was observed.

The deterministic locked-scope path is still the default. An opt-in
`AUTOMATION_AGENT_ENABLED=true` profile now runs a worker-local MCP session
(`mcp==1.28.0`) with model-selected, allowlisted tools over the existing n8n
REST client. Fixture coverage proves the full inspect/execute/evidence/finalize
loop and its prerequisite guards. Live model/MCP probing is separate from
those tests; it must not be described as a general autonomous builder or as a
replacement for the accepted deterministic runtime evidence.

Migration `0018_build_agent_observability` adds safe per-build execution mode
and bounded agent evidence. New claims record deterministic versus agent mode;
agent runs record model, tool IDs/names, MCP outcomes, associated n8n execution
IDs, returned-to-model flags, count, duration, and stop reason. Historical
builds are not backfilled. Prompts, responses, credentials, and chain-of-thought
are excluded.

2026-11-25 rate-limit follow-up: build
`d405d5fc-5123-407a-93c8-bf32910124b9` remains failed after one agent claim
and one successful MCP inspection. Historical Groq 429 headers, reset time
and usage were not recorded and cannot be reconstructed. A tested patch now
preserves `provider_rate_limited` through worker cleanup and captures safe
future quota diagnostics/token counts. The existing worker was kept running;
it has not reloaded this patch. No historical build data was rewritten.
Authenticated read-only checks verified workflow `1Gwkl4HhFMa4gW2s` matches
the immutable build and has an empty execution listing. A repeatable read-only
preflight is available. An explicit bound-engineer/CSRF retry endpoint now
archives failed-attempt history in existing metadata, checks expected-attempt
and reset timing, and queues one agent-only attempt. The worker rechecks
content and execution evidence before dispatch; unknown or prior test dispatch
remains blocked. Isolated PostgreSQL and mocked provider/n8n tests exercise
this path; no retry of the actual failed build has been requested. The running
worker must load the patch in a later authorized restart before retrying.
See [rate-limit recovery evidence and command](locked-scope-verification.md#retry-boundary-and-next-operator-action).

The bounded generated-app preview is implemented for successful lead-routing
builds. It persists an authenticated, credential-free `index.html`, `app.js`,
and `styles.css` bundle with scope, workflow, and app hashes, renders it in
Working preview, and records engineer change requests without auto-regeneration.
Local browser verification against the patched API on port 8012 exercised a
synthetic NA lead, displayed the actual mock-CRM receipt, and recovered the
same evidence after reload. This proves only the local preview path; it is not
hosting, general code generation, or a real CRM integration.

Generated previews now have immutable versions. The bound engineer can apply
the first supported client-requested change (adding a company or priority
lead field), producing a new app hash/version while retaining the prior files,
request, and provenance. Unsupported change requests are rejected; n8n workflow
identity and execution behavior remain tied to the original locked build.
