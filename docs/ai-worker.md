# AI worker design

## Text-analysis runs

`POST /api/v1/live-sessions/{session_id}/text-analysis` authorizes membership,
persists a Groq run with provider/model and prompt/schema versions, then uses the
same `process_run()` claim path as the standalone worker for local compatibility.
The provider request happens after the claim commit, not inside the claim
transaction. The frontend can list, reopen, cancel, and retry runs.

The standalone worker is `python -m app.analysis_worker`. It polls PostgreSQL,
claims one queued run with a row lock, increments attempts, sets a lease and
deadline, releases the transaction, calls Groq, and publishes only if status,
lease owner, and attempt still match. Expired leases are recovered. Default
maximum attempts is three. Retryable failures are bounded transient provider
failures/rate limits/timeouts; invalid credentials, invalid output, and missing
configuration are not blindly retried. Retry-After is honored where available.

Cancellation clears the lease and prevents late publication, although an
already-sent provider request may finish remotely. Manual retry creates a linked
run and retains history. No run automatically creates or approves an artifact.

## Opt-in model-selected automation agent

The locked-scope build remains deterministic by default. Setting
`AUTOMATION_AGENT_ENABLED=true` opts the durable worker into a worker-local
MCP session using the pinned official Python MCP SDK (`mcp==1.28.0`). The
worker initializes an in-memory server/client session, performs `tools/list`,
and routes model-selected `tools/call` requests through four allowlisted
operations: inspect the locked build, execute one of the five fixed validation
cases, retrieve its evidence, and finalize the verified build.

The trusted build row, lease owner, locked scope hash, workflow ID, and
generated workflow are closed over by the server. Model arguments can select
only a case name; they cannot supply tenant, project, scope, workflow, or
execution identifiers. Every tool rechecks the lease, cancellation, and
scope freshness. Execution requires prior workflow-content verification;
finalization requires evidence for all five cases. Persisted per-case results
are reused on recovery, so an uncertain external outcome is never blindly
redispatched. The call budget is 16 (1 inspect + 5 executions + 5 evidence
reads + 1 finalize + 4 bounded recovery turns), with a 140-second total
deadline and provider calls capped by the existing timeout policy.

This is model-selected tool use, not a general coding agent: the model cannot
expand scope, lock items, execute code, approve requirements, or claim success
without validated n8n evidence. There is no silent deterministic fallback;
agent failure remains a failed build. Official n8n MCP is not configured; the
worker reuses TellSmith's existing server-side n8n REST client.

New builds persist safe observability in `automation_builds`: execution mode,
model identifier, bounded tool-call IDs/names, MCP outcome, any associated n8n
execution ID, whether a tool result was sent in a later model request,
tool-call count, elapsed time, and final stop reason. Historical builds retain
`null` mode/empty observability rather than being backfilled. Prompts,
responses, credentials, and chain-of-thought are never stored.

## Provider boundaries

Text-only Groq configuration is server-side: `GROQ_API_KEY`, `GROQ_MODEL`, and
`GROQ_TIMEOUT_SECONDS`. The current prompt/schema versions are `text-analysis-v3`
and `text-analysis-v2`. The model receives stable exact source-segment IDs and must
cite those IDs. The API resolves excerpts server-side, rejects unknown IDs, then
validates exact substring, source identity, and conservative semantic support.
Older saved artifacts without segment metadata remain readable.

Voice worker configuration is separate. `AI_PROVIDER_MODE=cloud` uses
Deepgram/OpenAI/Cartesia/Silero; `local` uses Ollama, Faster-Whisper, Piper,
Silero, and private local-inference endpoints. The agent retrieves authorized
project context and exposes only a proposed-requirement tool. It cannot approve,
execute code, create a task, or claim delivery.

## Planned but not implemented

Queue-only API submission, distributed queue infrastructure, durable usage
metering, provider-quality live evaluation, signed LiveKit webhooks, and
artifact/run provenance linking by immutable run ID remain open work.
