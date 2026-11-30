# TellSmith — project brief

Context file for anyone (human or agent) picking up this project.
Last updated: 2026-11-30.
Design: see `docs/system-design.md`.

## What TellSmith is

TellSmith listens to a live client meeting, turns the conversation into
evidence-backed requirements, gets the client to approve them on the spot,
and produces a working automation before the call ends.

The differentiator is not generation speed. It is that nothing ships on the
model's say-so: a human locks scope, builds run against defined cases, and
every requirement traces back to a verbatim transcript quote.

## Source of truth

- `AGENTS.md` — hard boundaries and the verified local startup. Read first.
- `docs/` — design and evidence records.
- This file — current state and open risks.

Code wins over docs. If they disagree, the docs are stale; fix them.

## Architecture in brief

- **services/api** — FastAPI, SQLAlchemy 2, Alembic (0001-0023), PostgreSQL.
  Argon2id passwords, opaque DB sessions, CSRF via `X-CSRF-Token` + Origin check.
  Multi-tenant: organizations, memberships with roles owner/admin/engineer/reviewer/client.
- **Live capture** — browser shares a meeting tab's audio, mixes it with the
  engineer's microphone, streams to Deepgram, posts each finalized phrase to
  `POST /live-sessions/{id}/transcript-lines`.
- **Text analysis** — Groq (`openai/gpt-oss-120b`). The model cites server-issued
  segment IDs; the server re-resolves each excerpt and checks exact substring,
  source ID and token overlap before accepting it as evidence.
- **Scope** — extracted items are proposed, then locked by the bound engineer.
- **Builds** — locked scope produces an immutable snapshot + hash, generates a
  credential-free n8n workflow, and runs five synthetic cases. Lease-based
  durable worker with fencing, max 3 attempts, explicit retry with CAS.
- **apps/web** — Next.js 16, React 19, Tailwind 4, LiveKit client, Playwright.

## Ports (from AGENTS.md — do not drift)

| Service | Port |
|---|---|
| API | 8001 |
| Web | 3000 |
| Playwright API / web | 8011 / 3011 |
| **ACDS — a different project, never touch** | **8000** |

PostgreSQL is durable local state. Never `docker compose down -v`, never reset
migrations or delete volumes as a troubleshooting shortcut.

## Verified working (2026-11-30)

Live tab-audio transcription, tested end to end in real Chrome:

- Deepgram key with the **Member** role (the default role cannot mint tokens).
- `POST /live-sessions/{id}/transcription-token` mints a 30s JWT server-side.
  The API key never reaches the browser.
- The browser passes that JWT as the **`bearer`** WebSocket subprotocol.
  (`token` is for a raw API key and does not work with a JWT.)
- 104 transcript lines captured, 4 distinct speakers via diarization,
  unique line IDs, chronological, no duplicate ingestion, interims filtered.
- LiveKit join, scope extraction and the activity feed all functioning.

Checks passing: 4 backend token tests, 7 web unit tests, `tsc --noEmit`,
ESLint on the touched files, e2e specs free of references to the removed
browser-speech component.

## Built 2026-11-30, not yet proven live

These are in the code and pass the checks listed, but have not been through a
real call yet. Treat them as done-pending-verification, not done.

- **D1 utterance buffering** — Deepgram `is_final` segments are buffered and
  flushed on `speech_final`, on speaker change, and on a 25s / 1000-char
  backstop. 7 unit tests pass. Not yet checked against a live call's line lengths.
- **D2 span-based evidence** — excerpts are matched as a whitespace-normalised
  substring of one line, then across up to 3 adjacent lines. Never fuzzy.
  `tests/test_evidence_resolution.py` is written but **has not been run**.
- **D3 visible failures** — an unresolvable quote now marks the item
  `needs_evidence` and emits `scope.item.evidence_unresolved`, instead of a 502
  that sank the whole run or a silent drop. Needs **migration 0023**.
  `needs_evidence` cannot be locked, and drop-then-re-propose keeps it flagged.
- **Mute** — muting cuts only the microphone from the mix; tab audio continues.
- **UX first pass** — activity feed labelled and collapsed, real titles for
  questions, first quote shown inline, a `needs_evidence` lane, raw engineer
  identity hidden.

Web checks passing: 15 unit tests, `tsc --noEmit`, ESLint on the four touched
files. Backend: compiles; **pytest not run** — the dev VM could not install the
dependencies. Run it in the venv before trusting D2.

## Open risks, highest first

1. **No exception handling or logging in the API.** No handlers, no
   `logging.getLogger`. Unexpected errors return a bare 500 with nothing to tie
   them to a report. See `docs/system-design.md`, Exception handling.
2. **Governance gap.** A single bound engineer can lock scope and trigger an
   n8n build with no owner/admin approval, and `finalize-evidence` lets that
   same engineer promote a failed build. The docs describe an approval policy
   the code does not enforce on this path.
3. **Transcript withdrawal acts on locked scope.** A transcript line matching
   skip/drop/remove/withdraw can reject a *locked* item. This is deliberate and
   tested, but a mistranscribed word can silently undo what the client agreed to.
4. **Before any real CRM:** the n8n webhook has no auth, system URLs are not
   allowlisted, and model-proposed URLs can reach the generated workflow.
5. **Role gaps:** `create_artifact`, `create_preview` and `update_scope_item`
   allow any member, including `client` and `reviewer`. No tests cover this.
6. **Speaker identity is client-trusted** — the browser supplies it, so any
   engineer can attribute lines to another speaker.
7. Smaller: `TrustedHostMiddleware` configured but never registered; no login
   rate limiting; register returns 409 on existing email (enumeration);
   unbounded JSON on `ArtifactInput.body` and `ScopeItemInput.configuration`;
   preview iframe uses `allow-scripts` + `allow-same-origin` on the API origin;
   the worker rescans all sessions every idle poll; `*.log` is not gitignored
   and verification logs sit in the repo root.

## Product direction (decided 2026-11-30)

- **During the call:** capture, clarify, approve, and show a *clickable preview*
  of the planned automation. Label it plainly as a preview.
- **After the call:** run the real build and deliver the verified result.
  A build failing live in front of a client costs more trust than it earns.
- **Extraction cadence:** on conversational pauses, not on every line.
- **UI target:** one screen, three columns — transcript, requirements,
  build/result. Everything else behind a details toggle.
- **Sandbox:** after the clickable preview, not alongside it. The isolated n8n
  instance plus mock CRM already covers the lead-routing case.
- Every preview step must trace to an approved requirement, or it is just a demo.

## Working agreements

- Never read, print or commit `.env`. `.env.example` documents the keys.
- `NEXT_PUBLIC_*` must never carry a secret.
- Do not claim a check passed without running it; say which ones were not run.
- Prefer making a failure visible over making it impossible.
