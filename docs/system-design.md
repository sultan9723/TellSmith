# TellSmith — system design

Target design for the live-meeting loop. Written 2026-11-30.
Companion to `docs/project-brief.md` (current state) and `AGENTS.md` (boundaries).

Status of each decision is marked: **[built]**, **[partly built]**, **[change]**, **[new]**, **[deferred]**.
Updated 2026-11-30 after D1-D3, the mute fix and the first UX pass were built.

## 1. The loop

```
  client speaks
      |
  [1] tab audio + engineer mic  -->  Deepgram (diarized)
      |
  [2] utterance assembled in browser, posted as ONE transcript line
      |
  [3] on a conversational pause: extraction proposes requirements,
      each carrying the verbatim span it came from
      |
  [4] engineer reviews, edits, locks
      |
  [5] CLIENT APPROVES the locked snapshot, in the call
      |
  [6] clickable preview of the automation, generated from that snapshot
      |
  --- call ends ---
      |
  [7] real build runs against five synthetic cases, evidence recorded
      |
  [8] verified result delivered
```

Steps 1, 2, 4, 7 and 8 exist today. Step 3 exists but fires on the wrong
trigger. Steps 5 and 6 do not exist and are the product promise.

## 2. Settled by the owner (2026-11-30)

| Question | Decision |
|---|---|
| Next milestone | First paid delivery |
| Who approves in the call | Engineer, on the client's spoken word |
| Missing approval | Blocks the build |
| Build first | Transcript + evidence foundation |

## 3. Service architecture

### Verdict: no further microservices before first paid delivery

TellSmith is already split into processes along its natural failure boundaries.
What it is not — and should not yet become — is a set of independently deployed
services each owning its own database.

| Process | Owns | Talks to | Why it is separate |
|---|---|---|---|
| Web (Next.js) | UI only, holds no secrets | API (HTTPS, cookie + CSRF); Deepgram (WSS, 30s JWT); LiveKit (WebRTC) | Runs in the engineer's browser |
| API (FastAPI) | identity, tenancy, transcript ingest, scope, approvals, token minting | PostgreSQL; Deepgram grant; LiveKit admin | Request/response, must stay fast |
| Worker (`app.analysis_worker`) | analysis runs, scope extraction, builds | PostgreSQL (lease queue); Groq; n8n | Long-running and retryable, outlives a request |
| Voice agent (`services/agent`) | optional in-room AI | LiveKit; API internal endpoints (bearer run credential) | Different runtime, optional |
| PostgreSQL | system of record **and** the job queue | — | Transactions are the consistency model |
| LiveKit | media | — | Third-party server |
| n8n (isolated) + mock CRM | automation runtime and test target | — | Validation sandbox |

Why not more services now:
- **The hard problems are consistency problems.** An approval must bind to
  exactly the snapshot that gets built; a build must never run twice. One
  PostgreSQL transaction plus lease fencing gives that today. Split scope and
  build into services with their own stores and those guarantees become
  distributed transactions and sagas — the most common way a small team loses
  correctness.
- **One developer.** Each service adds a deployment, a version contract, a
  failure mode between services, and another place logs must be correlated.
- **Load is not the constraint** (see Latency budget).

Instead, a modular monolith with enforced boundaries:
- Split `live_routes.py` — 700+ lines mixing transcript, scope, evidence,
  artifacts and handoff — into one module per bounded context: identity &
  tenancy, live session & transcript, scope & evidence, analysis, build &
  verification, preview.
- Each module owns its tables. Others read through its functions and never
  write its tables directly.
- Cross-module signals go through the events already emitted
  (`LiveSessionEvent`), not shared mutable state.

Then a split is a deployment change, not a rewrite. Triggers, in the order they
are likely to arrive:
1. **The builder runs generated code** (D9). Move it to its own service with
   **no database credentials**: it receives a snapshot and returns results over a
   narrow API. This is a security boundary, not a scaling one, and the first
   split worth making.
2. **Provider rate limits** need central control across concurrent calls — an
   internal gateway for Groq and Deepgram with quotas and backoff.
3. **Separate teams** own separate domains.

## 4. Decisions

### D1 — A transcript line is an utterance, not a Deepgram segment **[built 2026-11-30]**

Today one `is_final` segment becomes one line: measured at 37 characters
average, 63% ending mid-sentence. That breaks evidence quoting (D2) and makes
extraction work on fragments.

Deepgram's documented pattern: buffer every `is_final: true` segment, flush the
buffer as one line when `speech_final: true` arrives. `speech_final` alone is
not sufficient — a long utterance emits several `is_final` results first.

Client-side rules:
- Buffer per speaker. If diarization reports a different dominant speaker
  mid-buffer, flush what is held before starting the new speaker's buffer.
- Backstop flush: if a buffer exceeds ~25 seconds or ~1000 characters, flush it
  anyway, so a monologue still produces lines.
- Query params: `diarize=true`, `smart_format=true`, `punctuate=true`,
  `endpointing` tuned (start at 300ms, raise if lines still split).
- `utterance_end_ms` is a second boundary signal but requires
  `interim_results=true` and `vad_events=true`; only add it if `speech_final`
  proves unreliable, and keep discarding interims.

`line_id` stays client-generated and the endpoint stays idempotent per
`line_id`, so a retry cannot duplicate an utterance.

### D2 — Evidence resolution is span-based **[built 2026-11-30 — tests written, run pending]**

`_scope_line_evidence` currently requires `line.text == excerpt`: the model must
quote a whole line exactly. Replace with, in order:

1. Whitespace-normalised substring match inside a single line.
2. Failing that, match across up to K consecutive lines (K=3) joined with a
   space, when they are adjacent in time.

Record `line_ids` (plural) plus the character offsets of the matched span.
Keep it strict — no fuzzy or semantic matching at this layer; the existing
token-overlap check in `text_analysis` stays as a second gate.

### D3 — Unresolvable evidence is visible, never fatal and never silent **[built 2026-11-30]**

Two bad behaviours today:
- A single excerpt that does not match raises 502 and fails the entire
  extraction run, discarding the requirements that *were* valid.
- A requirement the model returns with an empty evidence array is dropped by
  `if not evidence: continue`, leaving no event and no log.

Replace both with: persist the candidate with `status = "needs_evidence"`,
emit `scope.item.evidence_unresolved` with the offending excerpt, and show a
count in the UI ("2 proposals need evidence review"). A run fails only on a
provider or schema error, never because one quote missed.

Rationale: the product sells evidence-backed delivery. A requirement that
vanishes without trace is the one defect the pitch cannot survive. Making the
failure visible is worth more than making it impossible.

Two holes closed with it. A `needs_evidence` item cannot be locked (409), so it
cannot reach a build. And `repropose_scope_item` used to create its replacement
without a status — so dropping an unverified item and re-proposing it would have
made it `proposed` and lockable in two clicks. It now keeps `needs_evidence`.
In the UI, flagged items get their own lane listing the quotes that failed, and
the activity feed marks them as a warning.

### D4 — Extraction runs on conversational pauses **[change]**

Today `_schedule_scope_extraction` fires on every ingested line, and the worker
calls `enqueue_scope_work` with no session filter on every idle poll, loading
all sessions and lines each second.

Replace with a per-session dirty flag plus a silence trigger:
- mark the session dirty on line ingest
- run extraction when dirty AND no new line for ~10 seconds
- hard ceiling: run at least every ~45 seconds during continuous speech
- the worker selects only dirty sessions

### D5 — Approval gates the build; the engineer attests, the transcript proves it **[new]**

Decided: the engineer records the client's approval on the client's spoken word,
and a missing approval **blocks** the build.

The weakness to be honest about: the bound engineer already locks scope, so
letting the same person attest that the client agreed adds a checkbox, not a
second party. If the client later disputes scope, the only artefact is the
engineer's own click. For a paid delivery that is not enough.

Mitigation, built from machinery that already exists: the attestation must
carry the transcript span in which the client agreed.

New table `scope_approvals`:

| column | purpose |
|---|---|
| `live_session_id` | which call |
| `scope_hash` | the exact locked snapshot approved |
| `attested_by_user_id` | the engineer who recorded it |
| `consent_line_ids` | transcript line(s) where the client agreed |
| `consent_excerpt` | the resolved verbatim span |
| `consent_speaker_id` | which speaker said it |
| `role_snapshot` | attester's role at the time |
| `attested_at` | when |

Approval is **per snapshot hash**, not per item, so what was agreed is immutable
and re-locking invalidates it.

Build preconditions, all required:
1. every build item locked by the bound engineer;
2. a `scope_approvals` row for the current `scope_hash`;
3. `consent_line_ids` resolving to real transcript lines via the same resolver
   as D2;
4. `consent_speaker_id` is not the engineer's own speaker. If diarization cannot
   separate them, the build records a warning rather than passing silently.

`LiveSessionParticipant` already carries `user_id` and `role_snapshot`, so when
a client is later onboarded as a real member the same table takes their own
approval with `role_snapshot = "client"`. Nothing changes structurally — only
who fills the row. That keeps today's simple path and tomorrow's stronger one on
one mechanism.

Related: `finalize-evidence` currently lets the bound engineer promote a failed
build to succeeded. Under this design that path requires the same approval
chain, or it is removed.

### D6 — The clickable preview is the in-call deliverable **[new]**

- Generated only from the approved snapshot; every step carries the
  `scope_item_id`s it came from, so each step traces to something the client
  agreed to. A step that traces to nothing is a demo, not a preview.
- Labelled plainly as a preview, synthetic data only, no client system touched.
- Shape: trigger, the rules it checks, the end action. The client taps a step
  and sees sample data move through it.
- Builds on the existing generated-preview path and the isolated mock CRM.

### D7 — The real build runs after the call **[built, retimed]**

A build that fails in front of the client costs more trust than a live build
earns, and the client ends up watching a loading screen. Keep the existing
durable worker, leases, retries and five synthetic cases; trigger it on session
end or an explicit engineer action, and deliver the verified result afterwards.

### D8 — One screen, three columns **[partly built 2026-11-30]**

Built so far: the activity feed labels events and collapses runs (80
"transcript.line.added" rows become one), question items carry the question as
their title instead of the literal "Open question", each item shows its first
supporting quote inline, and the engineer binding no longer prints a raw
composite identity. Still to do: the column layout itself.

Transcript left, requirements centre (proposed / locked / approved), build and
result right. Everything else behind a details toggle. The current single
639-line component with 60 `useState` hooks also re-renders in a loop — the
LiveKit client logged "already connected to room" dozens of times in one
minute. Split it while restructuring.

### D9 — Sandbox after the preview, not alongside it **[deferred]**

The isolated n8n instance plus mock CRM already serves the lead-routing case.
A real sandbox matters once TellSmith generates genuinely new code, and it adds
start-up latency that hurts in a live call. Simplest version when the time
comes: one throwaway container or fresh n8n instance per build.

## 5. Exception handling

### Current state (verified 2026-11-30)

The API registers **no exception handlers and uses no logging** — no
`logging.getLogger`, no `exception_handler`, only CORS middleware. An unexpected
error returns FastAPI's default 500, and the only trace is uvicorn's console
output, with nothing to tie it to a user's report.

Good patterns already in the code, worth generalising:
- the worker's `_failure` maps exceptions to safe error codes;
- the n8n client surfaces status codes, never provider bodies;
- `TranscriptionUnavailable` carries a safe message and never echoes the provider;
- interrupted builds become `external_outcome_unknown` and are never repeated
  automatically.

Gaps: `process_run`'s error path lacks a rollback; the browser had an unhandled
promise rejection on logout; capture reduces transcript-save failures to a
generic message.

### Taxonomy

Every error the API returns carries a stable `code`:

| code | HTTP | retryable | example |
|---|---|---|---|
| `validation_error` | 422 | no | malformed transcript line |
| `unauthenticated` | 401 | no | expired session |
| `not_found` | 404 | no | also returned to non-members, so existence is not leaked |
| `forbidden` | 403 | no | role cannot perform the action |
| `conflict` | 409 | no | locking a `needs_evidence` item |
| `rate_limited` | 429 | yes, after `Retry-After` | provider quota |
| `upstream_unavailable` | 502 / 503 | yes | Groq, Deepgram or n8n down |
| `internal_error` | 500 | no | anything unexpected |

### Envelope

Keep FastAPI's `detail` string so the web client's `ApiError` keeps working, and
add the rest:

```json
{ "detail": "Resolve the cited evidence before locking this item",
  "code": "conflict", "retryable": false, "request_id": "req_7f3a..." }
```

### Rules

1. **Nothing is swallowed.** Every `except` re-raises, converts to a typed
   error, or records an event or log line. A bare `except: pass` is a bug — the
   code-level form of "make failure visible".
2. **Provider responses never reach the client or the logs verbatim.** They can
   carry secrets or customer data. Follow `TranscriptionUnavailable`.
3. **A side effect with an unknown outcome is never retried automatically.**
   Generalise `external_outcome_unknown` beyond builds.
4. **Retry only idempotent operations**, bounded, with exponential backoff and
   jitter. Every POST that creates work takes an `Idempotency-Key`; analysis runs
   already do.
5. **Every unit of work rolls back** on any exception before the error is
   recorded.
6. **Batches degrade per item, not per batch.** D3 is the first instance.

### Implementation

- Request-id middleware: accept or generate `X-Request-ID`, attach it to every
  log line and every error body.
- One handler for `HTTPException` that adds the envelope fields; one for
  unhandled exceptions that logs the traceback with the request id and returns
  `internal_error` with a generic message.
- Browser: no unhandled promise rejections — every API call awaited inside a
  handler that sets visible state. An error boundary around each live-workspace
  panel so one failure does not blank the screen mid-call. Error copy says what
  happened and what to do, and shows the request id.

## 6. Observability

- Structured JSON logs carrying `request_id`, `organization_id`,
  `live_session_id`. **Never transcript text** — it is client data and does not
  belong in logs.
- Metrics, in order of importance:
  1. **Evidence resolution rate** — cited excerpts resolved ÷ cited. A direct,
     numeric measure of the product's central claim. Alert when it drops.
  2. `needs_evidence` items per session.
  3. Extraction latency, speaker pause to proposal on screen.
  4. Build success rate and `external_outcome_unknown` count.
  5. Deepgram socket drops per hour.
- The activity feed is for people in the call; logs and metrics are for the
  engineer afterwards. Keep them separate.

## 7. Latency budget — the in-call path

Speaker pauses → proposed requirement on screen. Configured values are read from
the code; provider timings are estimates to be measured.

| Step | Today | After D4 |
|---|---|---|
| Deepgram endpointing (`endpointing=300`) and finalise | ~0.3–0.8s | same |
| Utterance POST to the API | <0.1s local | same |
| Extraction trigger | immediate, then worker pickup ≤1s (`POLL_SECONDS = 1.0`) | waits for ~10s of silence |
| Groq extraction (timeout 20s) | ~2–6s | same |
| UI refresh (`setInterval(poll, 3000)`) | ≤3s | same |
| **Total** | **~4–11s** | **~14–21s** |

D4 deliberately spends about ten seconds to buy coherence: extracting after a
pause means the model sees a complete thought instead of half a sentence, and
makes far fewer provider calls. Right trade for requirements, but a trade, and
tunable. Replacing the 3s poll with server-sent events recovers up to 3s.

The first scaling wall is the provider, not the system: Groq has already
rate-limited one build (`d405d5fc...`). Backoff and a per-organisation quota
matter before any horizontal scaling does.

## 8. Data, privacy and consent

TellSmith records client meetings and sends their content to third parties. For
a product whose pitch is trust, this is design, not paperwork.

- **Consent to transcribe.** Every participant should know transcription is on:
  a persistent indicator while capture runs, and the client's consent to being
  transcribed recorded as the session's first evidence span — D5's consent
  mechanism records it for free. Some jurisdictions require all-party consent.
- **Sub-processors.** Audio goes to Deepgram; transcript text goes to Groq. Both
  must be disclosed to clients and covered by data-processing terms. Deepgram
  exposes an `mip_opt_out` parameter for its model-improvement programme —
  confirm its current effect against their terms, then set it.
- **Residency.** Deepgram offers an EU host (`api.eu.deepgram.com`). For clients
  in regulated sectors — a SAMA-regulated firm in KSA, say — where meeting
  content is processed and stored can be a contractual or regulatory blocker by
  itself. Decide per client before the call, not after.
- **Retention.** Transcripts are kept indefinitely today. Define a retention
  period per organisation and a deletion path that covers derived evidence too.
- **Minimisation.** No transcript text in logs or metrics. The browser never
  holds a provider key, only a 30-second token.

## 9. Testing strategy

| Layer | Covers | Where |
|---|---|---|
| Unit | Pure logic: utterance buffer, evidence resolver, question titles, activity feed | `apps/web/tests/*.test.mjs`, `services/api/tests/test_evidence_resolution.py` |
| Contract | Provider adapters against recorded payloads — Deepgram messages, Groq responses, n8n API | to add: recorded fixtures |
| Integration | API + PostgreSQL: auth, tenancy, the scope state machine, approvals, build preconditions | existing pytest suite |
| Evaluation | Extraction quality on a fixed dataset | `services/api/evaluation/run_text_analysis_eval.py` — offline by default; `--live --allow-live-groq` bounded to 10 cases |
| End to end | The fixture MVP flow | Playwright: `e2e/mvp.spec.ts`, `e2e/live.spec.ts` |
| Manual | Real tab capture — the share picker needs a human click and cannot be automated | per-release checklist |

The two additions that matter most:
1. Extend the evaluation dataset with **recorded discovery calls at utterance
   granularity**, and report evidence resolution rate beside extraction quality.
   That makes D1 and D2 measurable instead of anecdotal.
2. Integration tests on the state-machine edges a security reviewer would probe:
   `needs_evidence` cannot be locked; drop-then-re-propose does not launder it; a
   build refuses without an approval for the current `scope_hash`.

## 10. State

**Live session:** `created -> active -> ended | failed` (unchanged).

**Scope item:** `proposed -> locked -> (approved via snapshot) | rejected`,
plus the new `needs_evidence` from D3.

**Build:** unchanged — `queued -> importing -> testing -> succeeded | failed`,
with `outdated` when the locked scope moves and `external_outcome_unknown`
when a lease expires mid-flight.

## 11. Failure modes and what the user sees

| Failure | Today | Target |
|---|---|---|
| One excerpt does not match | whole run 502s | **built:** that candidate flagged `needs_evidence` |
| Requirement with no evidence | silently dropped | **built:** flagged, own lane in the UI |
| Deepgram socket drops | capture stops, status shows it | same, plus auto-reconnect |
| Mic muted | capture continues | **built:** mic cut from the mix; tab audio continues |
| Drop then re-propose an unverified item | would become lockable | **built:** stays `needs_evidence` |
| Mistranscribed "skip" | can reject a **locked** item | becomes a proposal needing confirmation |
| Build fails | engineer can self-promote it | requires the recorded approval chain |

## 12. Non-goals for now

Writing to a real client CRM; automations beyond the lead-routing shape;
building during the call; mapping `speaker-N` to real names; multi-provider
targets (Zapier, direct CRM).

## 13. What "first paid delivery" adds

The target is a real automation shipped to a paying client, not a demo. That
moves several items from "later" to "before you ship", because they stop being
theoretical the moment a real system is on the other end:

- **n8n webhook has no authentication**, and system URLs are not allowlisted.
  Model-proposed URLs can reach the generated workflow. Blocking.
- **Role gaps:** `create_artifact`, `create_preview` and `update_scope_item`
  accept any member, including `client` and `reviewer`. No tests cover this.
- **Speaker identity is client-trusted** — the browser supplies it. Under D5 the
  consent span depends on speaker attribution, so this becomes load-bearing.
- **`TrustedHostMiddleware`** is configured but never registered.
- **No login rate limiting**, and register returns 409 on an existing email,
  which enumerates accounts.
- **Unbounded JSON** on `ArtifactInput.body` and `ScopeItemInput.configuration`.
- **`*.log` is not gitignored** and verification logs sit in the repo root.

None of these block the foundation work in D1-D3, which is why that goes first.
They do block invoicing anyone.

## 14. Open decisions

1. If an approval is recorded and the transcript-withdrawal rule then fires,
   which wins? Recommend: approval freezes the snapshot; withdrawal can only propose.
2. `endpointing` and buffer thresholds — needs one real discovery call to tune.
