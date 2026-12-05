# TellSmith

TellSmith listens to a live client meeting, turns the conversation into
requirements that each quote the client, gets those requirements approved, and
builds an automation from only what was approved.

The point is not generation speed. Nothing ships on the model's say-so: scope
is locked by a person, every requirement traces back to a verbatim transcript
quote, and a build runs against defined test cases before it counts.

> **Status: working prototype.** The full loop runs end to end on a sample call
> and on a bounded lead-routing scenario. It has **not** been run on a real
> client call. See [What is and isn't proven](#what-is-and-isnt-proven).

![TellSmith landing page with the sample call playing in the hero](docs/screenshots/01-landing.png)

## How it works

1. **Listen.** The browser shares a meeting tab's audio, mixes in the
   engineer's microphone, and streams it to Deepgram. Each finalized phrase is
   posted to the API as a transcript line.
2. **Propose.** Groq (`openai/gpt-oss-120b`) proposes requirements and cites
   server-issued segment IDs. The server re-resolves every quote and accepts it
   only as an exact substring of the transcript. A quote that cannot be
   resolved marks the item `needs_evidence`, and such an item cannot be locked.
3. **Approve.** The bound engineer locks the wording, then approves each
   requirement to record that the client agreed to it on the call. The item
   stores who approved it and when.
4. **Build.** Locked scope becomes an immutable snapshot with a hash. From it
   the API generates a credential-free n8n workflow and runs five synthetic
   test cases. A durable worker runs the build with leases, at most three
   attempts, and an explicit retry.

The UI is one screen with three columns: transcript, requirements, and
build/result.

## Try the demo

`/demo` replays a recorded sample call: the transcript streams in, requirements
appear with their quotes, they are approved, the build runs five sample cases,
and a workflow preview is drawn. It runs entirely in the browser on built-in
sample data and needs no API. **The workflow shown is a drawing in the style
of an n8n canvas, not a live n8n instance.** The landing page plays the same
story on a loop.

```powershell
cd apps/web
npm.cmd install
npm.cmd run dev
# open http://localhost:3000/demo
```

Screenshots of the demo (sample data, captured from a production build):

| | |
|---|---|
| ![Requirements drafted from the call, each with the client's quote](docs/screenshots/02-call-requirements.png) | ![All seven requirements approved, Send to build enabled](docs/screenshots/03-approved.png) |
| **Propose.** Each requirement quotes the client and links back to the transcript. | **Approve.** Seven of seven approved on the call; the build is now allowed. |
| ![Build passed, five of five sample cases](docs/screenshots/04-build-passed.png) | ![Workflow drawn in the style of an n8n canvas](docs/screenshots/05-workflow.png) |
| **Build.** Five sample cases run against the approved scope. | **Workflow preview.** A drawing, not a live n8n instance. |

## Architecture

```mermaid
flowchart LR
  Browser[Next.js browser] -->|HttpOnly session + CSRF| API[FastAPI API]
  Browser -->|30s token minted by API| DG[Deepgram]
  Browser -->|short-lived token| LK[LiveKit]
  API --> PG[(PostgreSQL)]
  API --> Groq[Groq text analysis]
  API --> Worker[Durable build worker]
  Worker --> N8N[n8n workflow + mock CRM]
  API -.->|optional dispatch| Agent[LiveKit voice worker]
```

- **apps/web**: Next.js 16, React 19, Tailwind 4, LiveKit client, Playwright.
- **services/api**: FastAPI, SQLAlchemy 2, Alembic (25 migrations), PostgreSQL.
  Multi-tenant: organizations and memberships with the roles owner, admin,
  engineer, reviewer and client.
- **Analysis worker**: a separate process that runs text analysis durably.
- **Voice agent**: optional and separately configured. Text analysis does not
  depend on it.

FastAPI is the authority for authentication, membership, authorization, token
issuance and durable state. LiveKit carries media; it is not the tenant or
approval system.

**Trust boundaries**

- The browser gets only an opaque HttpOnly session cookie, a CSRF token and
  short-lived tokens. Provider keys never reach it.
- Passwords use Argon2id, sessions are opaque database rows, and mutating
  requests need a CSRF token and an Origin check.
- Every scoped endpoint checks organization membership.
- Quoted transcript text is evidence, never instructions.

Design details: [docs/system-design.md](docs/system-design.md) and
[docs/architecture.md](docs/architecture.md).

## Run it locally

Ports: API `8001`, web `3000`, Playwright `8011`/`3011`.
Port `8000` belongs to a different project; do not touch it.

The verified startup (database, API, analysis worker, web) is in
[AGENTS.md](AGENTS.md). Copy `services/api/.env.example` to `.env` and fill in
your own keys. Never commit `.env`, and never put a secret in `NEXT_PUBLIC_*`.

```powershell
cd apps/web
npm.cmd run lint
npm.cmd run typecheck
npm.cmd run e2e:regression
```

Backend checks (`pytest -q`, `ruff check app`, `python -m alembic check`) are
listed in [AGENTS.md](AGENTS.md).

## What is and isn't proven

**Verified** (details and dates in [docs/project-brief.md](docs/project-brief.md)
and [docs/current-status.md](docs/current-status.md)):

- Live tab-audio transcription in real Chrome, with speaker diarization.
- The bounded lead-routing scenario: an approved spec exported to n8n and run
  against a mock CRM, with five expected verdicts correct.
- Tenant isolation, retry and lease behavior in the backend test suite.

**Not proven**

- A real client call, start to finish.
- The voice agent. Its end-to-end test is skipped without provider credentials,
  and a skipped test is not a pass.
- Any real CRM. Builds use a mock CRM and synthetic cases.
- Client sign-off captured from the client. Approval is the engineer's
  attestation that the client agreed, so the client's own confirmation is not
  yet a separate, enforced step.

**Known gaps before real use:** the n8n webhook has no authentication, some
roles can edit what they should not, and the API has no centralized error
logging. The full, ranked list is in [docs/project-brief.md](docs/project-brief.md).
That file is dated 2026-11-30 and some items may have been fixed since; the code
is the authority.

## Documentation

Start at [docs/README.md](docs/README.md). Code wins over docs: if they
disagree, the docs are stale.
