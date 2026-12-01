# Locked-scope verification — 2026-11-24

This report covers the working tree, not a release or live-meeting integration.
No MCP integration was used. No dependencies, schema, credentials, n8n workflows,
or customer records were changed by this verification.

## Runtime blocker

`GET http://127.0.0.1:5688/healthz` returned HTTP 200. Loading API Settings from
`services/api` reported `n8n_base_url=None` and `n8n_api_key_configured=False`.
The key is therefore **missing**, not rejected and not merely untested. The adapter
cannot initialize: `Configure server-side N8N_BASE_URL and N8N_API_KEY.` The only
n8n API operation attempted was the unauthenticated read-only
`GET /api/v1/workflows?limit=1`, which returned HTTP 401. No authenticated import,
activation, webhook, execution-list, or CRM operation was attempted. A separate
read-only probe of `/api/v1/docs/swagger-ui-init.js` timed out; installed API
compatibility remains unverified. Historical manual execution evidence is not
evidence for this build.

In the isolated n8n instance, create a server API key via Settings → n8n API,
then privately configure `services/api/.env`:

```dotenv
N8N_BASE_URL=http://127.0.0.1:5688
N8N_API_KEY=
```

Do not paste the key into chat. `.env` is gitignored. API authentication guidance:
https://docs.n8n.io/connect/n8n-api/authentication.md

## Fixes and coverage

- Rejection verdicts now require an execution ID, failed execution status,
  expected node, and expected error rather than accepting any HTTP error.
- Recheck selected locked content, bound engineer and membership before import,
  each case dispatch, and final publication. Fixture regression withdraws the
  selected scope during the first execution and confirms no second dispatch.
- Do not reuse older executions when no fresh execution is found. Ambiguous
  candidate lists remain unverified. Correct parsing of execution resultData;
  CRM node execution is explicitly not proof of an observed CRM request.
- Non-JSON webhook responses no longer crash parsing. Unexpected internal
  exception text is not returned to users.
- Active leases cannot be reclaimed by the same owner. Expired builds are
  marked failed with `external_outcome_unknown`, not blindly reimported/resubmitted.
  This conservative stop is not automatic remote-outcome reconciliation.
- Added browser configuration → save edit → lock → select → build → results.
  Real auth, persistence, generation and worker function; test-only n8n transport.

## Fixture browser evidence — NOT n8n runtime evidence

`npm.cmd run e2e:mvp`: 5 passed, runner exit 0 (1.1 minutes).
The new journey passed in 12.8 seconds. Repeated submission with a different
request key returned the same build. All five fixture verdicts passed; four
retain execution status `error`, distinct from test verdict `passed`.

- Build: `c42a59c6-899f-4832-a0e5-7bb00434d6a3`
- Scope hash: `a9ce058d218b74f5c65c7065730aa103a677a0f99174e5473f0101ac473c1e56`
- Generated workflow hash: `f66303033726c0d1547beb25769de138e1fb9c48cd368637fedcc99df029511b`
- Fixture workflow identifier: `fixture-c42a59c6-899f-4832-a0e5-7bb00434d6a3`
- Fixture execution IDs: `fixture-valid_na`, `fixture-missing_email`,
  `fixture-unsupported_region`, `fixture-crm_503`, `fixture-unexpected_201`.
- `fixture-receipt` is NOT a persisted mock CRM receipt.
- Trace and attached fixture build JSON: `apps/web/test-results/mvp-locked-configuration-t-dbc3d--fixture-transport-not-n8n-/trace.zip`.

No actual n8n workflow/execution IDs or CRM receipts exist for this verification.

## Actual n8n runtime evidence — 2026-11-25

After configuring the server-side API key, the corrected worker ran a fresh
locked-scope build. The normal API was restored on `127.0.0.1:8001`; the worker
was started with the same `services/api/.env` settings. n8n API reads returned
HTTP 200. No prior `external_outcome_unknown` build was retried.

- Build ID: `76c39d02-8f8d-42b2-b435-baadf4e10968`
- Scope hash: `15734906c08add10a173ee0111535ae08700783f0261347ba4bd85d9218555f5`
- TellSmith generated workflow hash (historical pre-reuse-integrity hash): `f59cf5b83eee3238c1b5cb8f4d1676837ac02f84fbfa22b010aac1e98d6db008`
- n8n workflow ID: `4YoNdyfPwEAQIwah`
- n8n identity check: GET workflow returned HTTP 200, `active=true`, six nodes,
  and a webhook path containing the build ID. The workflow name contains the
  full scope hash. Scope-based builds do not have an artifact ID.

| Case | Execution | Workflow result | Boundary evidence | CRM evidence | Verdict |
| --- | --- | --- | --- | --- | --- |
| Valid NA lead | `12` | success / HTTP 200 | CRM node and receipt node completed | HTTP 202, mapped `name/email/region`, receipt `mock-crm-8ac756ad1100` | passed |
| Missing email | `13` | error / HTTP 500 | `Validate required fields`; `Missing required fields: email` | CRM node absent; no CRM request in execution | passed rejection |
| Unsupported EU region | `14` | error / HTTP 500 | `Reject unsupported region` | CRM node absent; no CRM request in execution | passed rejection |
| Downstream CRM 503 | `15` | error / HTTP 500 | `Update mock CRM`; description `synthetic_downstream_failure` | CRM node executed; no receipt; mock service returned downstream failure | passed rejection |
| Unexpected HTTP 201 | `16` | error / HTTP 500 | `Capture CRM receipt`; `Unexpected CRM response status: 201` | CRM node returned HTTP 201 with synthetic receipt `synthetic-non-202`; capture node rejected it | passed rejection |

Execution details were retrieved through the authenticated n8n API with
`includeData=true`. The valid receipt payload contained the mapped synthetic
lead and `accepted_status=202`. The negative cases were correlated to their
execution node path; absence of a receipt alone was not used as proof of no
request. The isolated mock CRM container is not host-published, so its durable
receipt file was not read from this environment; n8n execution data is the
available correlated evidence. Docker container inspection remains unavailable
to this Codex environment.

Final-code focused rerun: `npm.cmd run e2e:mvp -- --grep "locked configuration" --output test-results-build-final`
passed 1 test in 14.7 seconds, exit 0. Build `95659236-ec84-49e0-91ee-65d32ce23370`;
scope hash `18c1aeaeac05e92a65159645138fc1f2f617cda3b2f0133faddf82ea01496182`;
workflow hash `0bf549a311714bac99894674fc7602c4174631458c0bf914a54fec9c2013a65e`.
The workflow ID is `fixture-95659236-ec84-49e0-91ee-65d32ce23370`; per-case
fixture IDs and verdicts follow the same table above. Trace retained in
`apps/web/test-results-build-final/mvp-locked-configuration-t-dbc3d--fixture-transport-not-n8n-/trace.zip`.
An unauthenticated read of `5688/api/v1/workflows?limit=1` returned HTTP 401,
confirming that authenticated access is required; no response body was logged.

### Reuse and hash integrity

The worker now verifies the complete normalized remote workflow content before
reusing a persisted n8n workflow. It compares the generated `name`, `nodes`,
`connections`, and `settings`; the scope marker in the name is only an
additional identity signal, not the content check. n8n-generated node
`webhookId` values and read-only response metadata are ignored during this
comparison. The canonical workflow hash covers the exact JSON representation
TellSmith submits after removing n8n read-only/server fields (`active`, `id`,
timestamps, `versionId`, `meta`, and `tags`), with JSON keys sorted and compact
separators. It therefore does not include n8n-assigned workflow IDs, execution
IDs, generated webhook IDs, or response-only fields.
For the recorded build's current specification, this canonical digest computes
to `937e02aa38fbe5a5e3a2fbd82bbd0c9280d29048e3cbfb77c60c9637734a2920`;
the persisted historical hash was not rewritten.

The authenticated read-only check confirmed the recorded workflow
`4YoNdyfPwEAQIwah` matches the current generated content. The diagnostic
workflow `NgUHB4IcJxz0kq0g` remains present and active; it was not deleted.

The documented worker command that loaded the configured settings was:

```powershell
cd services/api
$env:PYTHONPATH='.'
python -m app.analysis_worker
```

The earlier reported process exit `-1` was not reproduced as a worker-level
exception or OS termination in the available logs. The observable failure was
the API becoming unreachable (`WinError 10061`) while the service process was
down; its precise process owner/termination cause remains unproven. No retry
was based on that ambiguous state.

## Remaining acceptance gaps

Real import/activation API compatibility and workflow identity are now verified
for the fresh build above. The current timestamp-based execution lookup remains
less robust than an explicit per-case execution correlation key. The adapter
records execution node evidence, but does not yet read the mock CRM's durable
receipt store from outside its isolated network. Do not generalize this evidence
to production CRM integrations.

Concurrent requests, cancellation at every remote-operation boundary and
build-specific process interruption/reconciliation need additional coverage.
If a worker stops after importing a workflow or after dispatching a webhook but
before saving the remote outcome, the build is now conservatively marked
`failed` with `external_outcome_unknown` when its lease expires. It is not
automatically retried, because doing so could duplicate an import or CRM request;
an operator must reconcile the n8n workflow/execution evidence before any retry.
The existing successful-build GET still represents outdated scope by replacing
status; historical outcome/freshness separation is not established.

## Test attempts

Final sequential `python -m pytest -q`: **85 passed**, 3 existing JWT fixture
warnings, exit 0, 125.91 seconds. Ruff passed and Alembic reported no new
upgrade operations after the reuse-integrity correction.
Three warnings concern existing short fixture LiveKit signing keys. Frontend
production build passed, exit 0. `git diff --check` passed (line-ending warnings
only). No migration was added or applied in this task.

Initial backend baseline: 76 passed. Focused final build/evidence regressions:
8 passed; Ruff passed. Frontend lint/typecheck passed. Alembic check reported no
new upgrade operations. An intermediate full backend attempt had 73 passed and
8 setup errors because it overlapped the browser harness on port 8011; rerun
sequentially. Initial browser attempt: 4 passed, 1 locator timeout, exit 1.
The editor removes title text while editing; the corrected test uses the visible
Save edit button. These failed attempts are not passing evidence.

Run the full backend suite and browser harness sequentially, because both own
port 8011. Browser fixtures use an isolated disposable PostgreSQL schema.

## 2026-11-25: agent rate-limit diagnosis and recovery preflight

Build `d405d5fc-5123-407a-93c8-bf32910124b9` remains failed, attempt 1,
execution mode `agent`. Its existing observability and failure record were
not rewritten. The previous worker log establishes a Groq HTTP 429 after the
successful `inspect_locked_build` call; the log does not contain the error
code, Retry-After, rate-limit/reset headers, or token usage. These values
cannot be recovered from the persisted record. No new Groq request was made
to diagnose this historical response, and no plan tier or limiting dimension
was inferred from public example limits.

The updated client captures only known rate-limit codes, numeric quota headers,
reset durations, validated Retry-After, and the limiting unit when explicitly
named in the provider error. It does not store the provider error message/body.
The agent persists `provider_rate_limited` before unwinding MCP, and worker
cleanup preserves that code, stop reason and MCP-call evidence. Numeric
prompt/completion/total token counts from future successful responses are
recorded separately and removed before sending the next model request.
Existing records are not backfilled. There is no new automatic retry.

The model receives the complete locked specification once in the system
message, which is resent with every stateless completion request along with
tools and growing conversation history. For this build the serialized spec
is 2,692 characters, including 1,674 characters of evidence. These are character
counts, not token estimates. Generated n8n workflow JSON is not sent to the
model. Execute and evidence-read tools may return the same evidence again.
This repetition can increase request size, but available evidence does not
identify it as the cause of this particular 429.

Read-only authenticated n8n checks on port 5688 confirmed:

- Workflow `1Gwkl4HhFMa4gW2s` is active and its actual normalized content matches
  the generated immutable build specification.
- Canonical workflow hash:
  `21d296b3410a90151f635bf55da5e11f8a311e62801ae03e450cfa086443ef9b`.
- Scope hash:
  `e349a35409ecdcaf8ed9efab00c144bf384a26919acc331e3cae682312bf3495`.
- Locked scope remains current and authorized. Execution listing is empty,
  with no next cursor; persisted case results are empty and recorded MCP calls
  contain only successful inspection. No validation webhook was issued during
  this inspection. An empty listing alone is not proof of no external effects
  for other interrupted builds.

Repeat the read-only preflight from normal PowerShell:

```powershell
Set-Location C:\Users\DELL\Documents\TellSmith\services\api
$env:PYTHONPATH='.'
python -m evaluation.inspect_build_recovery d405d5fc-5123-407a-93c8-bf32910124b9
```

Exit 0 means the remote preflight found no content/execution blockers. It does
not mean that the provider quota has reset or that a retry is scheduled.
The helper refuses unknown or existing execution history for manual per-case
reconciliation and has no mutation mode.

### Retry boundary and next operator action

An explicit retry is now implemented by
`POST /api/v1/automation-builds/{build_id}/retry` with
`{"expected_attempt": 1}`. It requires the signed-in bound engineer, organization
membership and CSRF. The session/build row locks and expected-attempt check
reject concurrent or repeated requests with HTTP 409. A provider reset still
in the future returns HTTP 429 with Retry-After. Unknown or prior test dispatch,
cancelled/stale scope, missing workflow identity and non-agent attempts are
blocked. Submitting the normal Build action still returns the existing record.

Before queueing, the operation archives the complete failed attempt (original
error, timestamps, MCP observability and case results) in the existing
`agent_observability.attempt_history` and records an audit event. It does not
rewrite immutable scope or workflow identity. Claim/start retain that history.
Each accepted request authorizes one attempt; another 429 fails that attempt
with `provider_rate_limited`, retains safe reset diagnostics and does not retry
automatically. There is no deterministic fallback.

The worker verifies canonical workflow content, active state and execution
listing before the model starts and immediately before each retry test
dispatch. It accepts only executions already recorded by the current attempt;
unknown, incomplete or unexpected listings stop dispatch. A durable pending-case
marker prevents blind repetition after an uncertain remote response. This
bounded operation resumes only failures before any previous test dispatch;
partial prior executions still need operator reconciliation. The scope check
now refreshes ORM objects so a withdrawal during model processing is visible.

After a later authorized restart has loaded the patch into the **single**
worker with `AUTOMATION_AGENT_ENABLED=true`, this command submits the retry
(it is not a dry run and was not executed during implementation):

```powershell
Set-Location C:\Users\DELL\Documents\TellSmith
.\docs\helpers\retry-build.ps1 -BuildId d405d5fc-5123-407a-93c8-bf32910124b9 -ExpectedAttempt 1
```

The helper prompts locally for the bound engineer's email/password, clears
temporary plaintext variables, uses the normal authenticated cookie/CSRF API,
and logs out its separate session. A lost response is not automatically resent.
Use the workspace results or authenticated build GET to inspect progress.
Confirm provider quota availability first because this historical 429 did not
retain a reset time. PID 19968 was kept running and has not loaded the new code;
do not submit while an older worker could claim the retry. No production build
was requeued, imported or executed during this implementation.

Focused retry verification uses isolated PostgreSQL schemas, real API/session
authorization and the real worker/MCP path with controlled provider/n8n
responses. Coverage includes competing requests, historical evidence retention,
CSRF/cross-organization/bound-engineer rejection, stale/cancelled scope, provider
reset waits, another 429, workflow mismatch, unexpected execution evidence,
withdrawal before dispatch and five expected case verdicts. Fixtures do not
establish live Groq or n8n retry success. No migration or dependency was added.

Final retry verification (2026-11-25):

- `python -m pytest -q tests/test_build_retry.py tests/test_automation_agent.py tests/test_n8n_evidence.py`: **31 passed in 28.47s**, exit 0. Retry tests use isolated PostgreSQL schemas and controlled provider/n8n responses; they do not dispatch the real build.
- `python -m ruff check app tests/test_build_retry.py tests/test_automation_agent.py evaluation/inspect_build_recovery.py`: passed.
- `python -m alembic check`: no new upgrade operations detected.
- `git -c core.safecrlf=false diff --check`: passed. The PowerShell helper parsed successfully but was not executed.

The documented API-local `.venv` executable was absent in this checkout; these
checks used the available `python` environment instead. These are not live
provider-quality or live retry results. The earlier n8n checks above were
authenticated read operations. No frontend/browser checks were rerun for this
backend/helper-only change. The full suite was not run against the shared
database while its worker was processing jobs.
