# TellSmith

TellSmith listens to a live client meeting, turns the conversation into
evidence-backed requirements, gets the client to approve them on the spot, and
produces a verified automation. The differentiator is not generation speed: it
is that nothing ships on the model's say-so. A human engineer locks scope before
anything is built, every requirement traces back to a verbatim span of the
transcript that produced it, and a build is only recorded as delivered after it
has run against defined synthetic cases. Where a quote cannot be resolved
against the stored transcript, the requirement is flagged `needs_evidence` and
cannot be locked, rather than being silently dropped.

## Status

Pre-release. The first paid delivery is pending, and it is the next milestone.
Live tab-audio transcription, LiveKit join, scope extraction and the durable
build worker exist and are exercised by the checks in
[Running checks](#running-checks); in-call client approval and the clickable
in-call preview do not exist yet. Several items — absent API exception handling
and logging, an unenforced approval/governance path, and an unauthenticated n8n
webhook — are open and tracked. Read
[docs/project-brief.md](docs/project-brief.md) for the current state and the
full list of open risks, highest first, and
[docs/system-design.md](docs/system-design.md) for the target design and what
each decision's build status is.

## How it works

The eight-step loop, from [docs/system-design.md](docs/system-design.md). Steps
1, 2, 4, 7 and 8 exist today; step 3 exists but fires on every ingested line
rather than on a conversational pause; steps 5 and 6 are not built.

```mermaid
flowchart TD
    S["Client speaks"] --> S1
    S1["1. Tab audio plus engineer mic to Deepgram, diarized"] --> S2
    S2["2. Utterance assembled in the browser, posted as one transcript line"] --> S3
    S3["3. On a conversational pause: extraction proposes requirements, each carrying the verbatim span it came from"] --> S4
    S4["4. Engineer reviews, edits, locks"] --> S5
    S5["5. Client approves the locked snapshot, in the call"] --> S6
    S6["6. Clickable preview of the automation, generated from that snapshot"] --> E
    E{{"Call ends"}} --> S7
    S7["7. Real build runs against five synthetic cases, evidence recorded"] --> S8
    S8["8. Verified result delivered"]

    classDef built fill:#dff0d8,stroke:#4a7a34,color:#1b2e10
    classDef partial fill:#fcf3cf,stroke:#9a7d0a,color:#2e2608
    classDef unbuilt fill:#f2f2f2,stroke:#888888,color:#222222,stroke-dasharray: 4 3
    class S1,S2,S4,S7,S8 built
    class S3 partial
    class S5,S6 unbuilt
```

Green is built, amber is built on the wrong trigger, dashed grey is not built.

## Architecture

Processes and their dependencies, from the "Service architecture" table in
[docs/system-design.md](docs/system-design.md). TellSmith is a modular monolith
split along its failure boundaries, not a set of independently deployed
services: PostgreSQL is both the system of record and the job queue, which is
what makes "an approval binds to exactly the snapshot that gets built" a single
transaction. See also
[docs/architecture.md](docs/architecture.md) for trust boundaries.

```mermaid
flowchart LR
    subgraph browser["Engineer's browser"]
        WEB["Web<br/>Next.js<br/>holds no secrets"]
    end

    subgraph own["TellSmith processes"]
        API["API<br/>FastAPI<br/>identity, tenancy, transcript ingest,<br/>scope, approvals, token minting"]
        WORKER["Worker<br/>app.analysis_worker<br/>analysis runs, scope extraction, builds"]
        AGENT["Voice agent<br/>services/agent<br/>optional in-room AI"]
    end

    PG[("PostgreSQL<br/>system of record<br/>and lease job queue")]

    subgraph ext["Third-party and sandbox"]
        LK["LiveKit<br/>media server"]
        DG["Deepgram<br/>speech to text"]
        GROQ["Groq<br/>text analysis"]
        N8N["n8n isolated<br/>plus mock CRM"]
    end

    WEB -->|"HTTPS, session cookie + CSRF"| API
    WEB -->|"WSS, 30s JWT minted server-side"| DG
    WEB -->|"WebRTC, scoped participant token"| LK

    API --> PG
    API -->|"grant exchange, server-side key"| DG
    API -->|"admin, room tokens"| LK

    WORKER -->|"lease queue"| PG
    WORKER -->|"server-side key"| GROQ
    WORKER -->|"REST, server-side key"| N8N

    API -.->|"server dispatch"| AGENT
    AGENT -->|"bearer run credential"| API
    AGENT --> LK
```

Dependencies are directed: the web tier never holds a provider secret, and only
the API and the worker talk to PostgreSQL.

## Repository layout

| Path | Contents |
| --- | --- |
| `apps/web` | Next.js authenticated workspace, LiveKit client, browser capture, unit tests and Playwright specs |
| `services/api` | FastAPI application, SQLAlchemy models, Alembic migrations, pytest suite and the offline evaluation harness |
| `services/agent` | Optional LiveKit voice worker with cloud and local provider adapters |
| `infrastructure` | Local Docker Compose stacks: PostgreSQL, LiveKit, voice agent, and the isolated n8n validation environment |
| `docs` | Product, architecture, operations, testing, decisions and dated evidence records |
| `AGENTS.md` | Hard boundaries and the verified local startup; shared by every coding agent. `CLAUDE.md` only imports it |

## Tech stack

Versions are the constraints declared in `apps/web/package.json`,
`services/api/requirements.txt` and `services/agent/requirements.txt`.

Web (`apps/web`):

| Package | Version |
| --- | --- |
| `next` | 16.4.6 |
| `react` / `react-dom` | 19.3.0 |
| `tailwindcss` / `@tailwindcss/turbopack` | 4.3.3 |
| `livekit-client` | ^2.17.0 |
| `@livekit/components-react` | ^2.9.18 |
| `typescript` | ^5 |
| `eslint` / `eslint-config-next` | ^9 / 16.4.6 |
| `@playwright/test` | ^1.65.0 |

API (`services/api`):

| Package | Version |
| --- | --- |
| `fastapi` | >=0.115,<1 |
| `uvicorn[standard]` | >=0.30,<1 |
| `SQLAlchemy` | >=2.0,<3 |
| `alembic` | >=1.13,<2 |
| `psycopg[binary]` | >=3.2,<4 |
| `pydantic-settings` | >=2.5,<3 |
| `argon2-cffi` | >=23.1,<26 |
| `email-validator` | >=2.2,<3 |
| `livekit-api` | >=1.0,<2 |
| `httpx` | >=0.27,<1 |
| `mcp` | ==1.28.0 |
| `pytest` | >=8,<10 |
| `ruff` | >=0.8,<1 |

Groq and Deepgram are called over `httpx` directly; there is no vendor SDK for
either in the API. Alembic migrations `0001`–`0023` are checked in;
`0023_scope_item_needs_evidence` is the head.

Voice agent (`services/agent`, optional):

| Package | Version |
| --- | --- |
| `livekit-agents` and the `deepgram`, `openai`, `cartesia`, `silero` plugins | >=1.6,<2 |
| `faster-whisper` | >=1.1,<2 |
| `piper-tts` | >=1.2,<2 |
| `fastapi` / `uvicorn` | >=0.115,<1 / >=0.34,<1 |

Database: `postgres:17-alpine`, per
`infrastructure/database/docker-compose.yml`. Media: `livekit/livekit-server`.
Automation runtime for validation: `n8nio/n8n`.

## Getting started

### Prerequisites

- Windows with PowerShell. The commands below are the ones in
  [AGENTS.md](AGENTS.md) and are PowerShell, not bash.
- Docker Desktop, for PostgreSQL and the optional LiveKit and n8n stacks.
- Python 3.12, reachable as `py -3` (the Python launcher for Windows, included
  with the python.org installer).
- Node.js 20 or newer and npm. Verified on Node 24.16.0 / npm 11.13.0.
- A Deepgram API key with the **Member** role or higher for live transcription.
  The default role cannot mint tokens and `/v1/auth/grant` returns `FORBIDDEN`.
- LiveKit running, for real-media acceptance only.

### Startup

From the repository root. This is the verified startup from
[AGENTS.md](AGENTS.md); the database stack lives at
`infrastructure/database/docker-compose.yml`.

```powershell
docker compose -f infrastructure/database/docker-compose.yml up -d db
cd services/api
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env   # only if .env does not exist
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

In a second API terminal, the durable text-analysis and build worker:

```powershell
cd services/api
$env:PYTHONPATH='.'
python -m app.analysis_worker
```

In a third terminal, the web app:

```powershell
cd apps/web
npm.cmd run dev
```

Optional stacks, when the work needs them:

```powershell
docker compose -f infrastructure/livekit.compose.yml up -d
```

The voice agent and the isolated n8n validation environment have their own
procedures — see [docs/ai-worker.md](docs/ai-worker.md) and
[docs/n8n-runtime-validation.md](docs/n8n-runtime-validation.md), and
[infrastructure/README.md](infrastructure/README.md) for the stack-to-file map.

PostgreSQL holds durable local state. Never run `docker compose down -v`
against it, and never reset migrations or delete volumes as a troubleshooting
shortcut: the volume is every record in the system.

### Environment setup

Copy `services/api/.env.example` to `services/api/.env` and fill in the values
you need. Never read, print or commit a `.env` file; `.env.example` is the only
place keys are documented. **All provider keys — Deepgram, Groq, LiveKit, n8n,
and the voice agent's OpenAI and Cartesia keys — are server-side only.** They
live in `services/api/.env` or `services/agent/.env` and are never exposed to
the browser: `NEXT_PUBLIC_*` must never carry a credential. For live
transcription the API exchanges the Deepgram key for a 30-second JWT that the
browser passes as the `bearer` WebSocket subprotocol, so the key itself never
leaves the server.

`services/api/.env.example` — API and worker:

| Key | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL DSN for the API, worker and Alembic |
| `CORS_ORIGINS` | Comma-separated browser origins allowed to call the API |
| `APP_ENV` | Environment name, e.g. `development` |
| `TRUSTED_HOSTS` | Host allowlist for `TrustedHostMiddleware` (configured but see [Security model](#security-model)) |
| `SESSION_COOKIE_NAME` | Name of the opaque HttpOnly session cookie |
| `SESSION_IDLE_MINUTES` | Idle expiry for a database-backed session |
| `SESSION_ABSOLUTE_DAYS` | Absolute lifetime of a session regardless of activity |
| `LIVEKIT_URL` | LiveKit server URL the API mints grants against |
| `LIVEKIT_API_KEY` | LiveKit API key, server-side only |
| `LIVEKIT_API_SECRET` | LiveKit API secret, server-side only |
| `LIVEKIT_TOKEN_MINUTES` | Lifetime of a participant room token |
| `AGENT_ENABLED` | Whether the API dispatches the optional voice agent |
| `AGENT_NAME` | Agent identity used for LiveKit dispatch |
| `GROQ_API_KEY` | Groq key for text analysis, server-side only; absent means no analysis, never a silent fallback |
| `GROQ_MODEL` | Groq model used for extraction |
| `GROQ_TIMEOUT_SECONDS` | Per-request timeout for Groq calls |
| `N8N_BASE_URL` | Base URL of the n8n instance used for isolated build validation |
| `N8N_API_KEY` | n8n REST API key, server-side only |
| `N8N_TIMEOUT_SECONDS` | Per-request timeout for n8n calls |
| `AUTOMATION_AGENT_ENABLED` | Opt-in worker-local model-selected automation agent; deterministic builds remain the default |
| `AUTOMATION_AGENT_MAX_TOOL_CALLS` | Tool-call ceiling for that agent |
| `AUTOMATION_AGENT_DEADLINE_SECONDS` | Wall-clock deadline for that agent |
| `DEEPGRAM_API_KEY` | Deepgram key the API exchanges for a short-lived token; needs the Member role or higher |
| `DEEPGRAM_STT_MODEL` | Deepgram speech-to-text model |

`services/agent/.env.example` — optional voice worker:

| Key | Purpose |
| --- | --- |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | LiveKit connection for the worker |
| `DEEPGRAM_API_KEY` | Speech-to-text in cloud provider mode |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | Language model in cloud provider mode |
| `CARTESIA_API_KEY`, `CARTESIA_VOICE_ID` | Text-to-speech in cloud provider mode |
| `DEEPGRAM_MODEL` | Deepgram model for the worker |
| `TELLSMITH_API_URL` | TellSmith API the worker calls back into |
| `AGENT_NAME` | Agent identity, matched to the API's `AGENT_NAME` |
| `AI_PROVIDER_MODE` | `local` for the zero-cost pipeline, `cloud` for the Deepgram/OpenAI/Cartesia adapters |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | Local language-model endpoint and model |
| `LOCAL_VOICE_URL` | Local inference service for speech in `local` mode |
| `FASTER_WHISPER_MODEL` | Local speech-to-text model |
| `PIPER_MODEL` | Local text-to-speech voice model path |

The web app has no `.env.example`. It reads one variable, set in
`apps/web/.env.local`:

| Key | Purpose |
| --- | --- |
| `NEXT_PUBLIC_API_URL` | API base URL for the browser client, e.g. `http://localhost:8001`. Public by definition — never put a secret behind a `NEXT_PUBLIC_` prefix |

### Ports

| Service | Port |
| --- | --- |
| API | 8001 |
| Web | 3000 |
| Playwright harness API / web | 8011 / 3011 |
| PostgreSQL | 5432 |
| LiveKit | 7880, 7881 (TCP), 7882 (UDP) |
| n8n validation / fresh-volume validation | 5687 / 5688 |
| **ACDS — a different project. Never use, modify or stop it** | **8000** |

Port 8000 does not belong to TellSmith. Nothing in this repository should bind
it, and the ACDS process on it must not be stopped.

## Running checks

Backend, from `services/api` in the activated virtualenv:

```powershell
cd services/api
$env:PYTHONPATH='.'
pytest -q
ruff check app
python -m alembic check
```

Web unit tests, typecheck, lint and build, from `apps/web`:

```powershell
cd apps/web
npm.cmd run test:unit
npm.cmd run lint
npm.cmd run typecheck
npm.cmd run build
```

Browser acceptance with Playwright. This requires PostgreSQL, the API, the web
app and LiveKit to be running:

```powershell
cd apps/web
npm.cmd run e2e:list
npm.cmd run e2e
```

The bounded text and automation flow can be exercised without LiveKit through
the isolated fake-provider harness, which starts its own API and web servers on
8011 and 3011:

```powershell
cd apps/web
npm.cmd run e2e:mvp
```

The offline evaluation harness for extraction quality, from `services/api`:

```powershell
cd services/api
$env:PYTHONPATH='.'
python evaluation/run_text_analysis_eval.py
```

Live Groq evaluation is opt-in, requires `GROQ_API_KEY`, is bounded to the
first ten cases, and never runs as part of the normal tests:

```powershell
python evaluation/run_text_analysis_eval.py --live --allow-live-groq
```

Two things not to misread as verification. The voice-agent end-to-end spec is
intentionally skipped unless real provider credentials and
`TELLSMITH_E2E_AGENT=1` are supplied — a skipped test is not a passing voice
verification. And real tab capture needs a human click on the share picker, so
it cannot be automated; it stays on a manual per-release checklist. See
[docs/testing.md](docs/testing.md) for the evidence classes and
[docs/prototype-demo.md](docs/prototype-demo.md) for the demonstration script
and its synthetic limitations.

## Security model

### Implemented

- **Authentication.** Argon2id password hashing, database-backed opaque session
  tokens delivered as an HttpOnly cookie, with both idle and absolute expiry.
- **CSRF.** Mutating browser requests require an `X-CSRF-Token` header and pass
  an Origin check.
- **Multi-tenancy.** `organizations` is the tenant boundary. Organization
  membership is checked on every scoped endpoint, with roles `owner`, `admin`,
  `engineer`, `reviewer` and `client`. Non-members receive `404`, so the
  existence of a resource is not leaked.
- **No provider secrets in the browser.** The browser receives only the session
  cookie, a CSRF token, the public LiveKit URL, a session-scoped participant
  token, and a 30-second Deepgram JWT. Every provider key stays server-side.
- **Evidence validation.** The Groq model cites server-issued segment IDs; the
  API re-resolves each excerpt against the stored transcript and requires an
  exact whitespace-normalised substring match plus a source-ID and
  token-overlap check before accepting it. Matching is never fuzzy or semantic.
  Quoted source material is treated as evidence, never as instructions.
- **Build integrity.** A locked scope produces an immutable snapshot and hash.
  The build worker uses lease-based fencing with a maximum of three attempts and
  compare-and-swap retry, so a build cannot silently run twice. Generated n8n
  workflows are credential-free, and an interrupted build becomes
  `external_outcome_unknown` rather than being retried automatically.
- **Fail closed.** A missing or invalid Groq configuration records a safe
  configuration or provider failure; there is no silent provider fallback.
  Provider response bodies are never echoed to the client.

Trust boundaries are enumerated in
[docs/architecture.md](docs/architecture.md#trust-boundaries).

### Known gaps

These are open, not fixed. The full ordered list is in
[docs/project-brief.md](docs/project-brief.md#open-risks-highest-first), and
the subset that blocks invoicing a real client is in
[docs/system-design.md](docs/system-design.md).

- **No exception handling or logging in the API.** No exception handlers, no
  `logging.getLogger`. An unexpected error returns a bare 500 with nothing to
  tie it to a user's report. The designed taxonomy, error envelope and
  request-id middleware are not implemented.
- **Governance gap.** A single bound engineer can lock scope and trigger a
  build with no owner or admin approval, and `finalize-evidence` lets that same
  engineer promote a failed build to succeeded. The documented approval policy
  is not enforced on this path.
- **n8n webhook has no authentication**, system URLs are not allowlisted, and
  model-proposed URLs can reach the generated workflow. Blocking before any
  real CRM is connected.
- **Role gaps.** `create_artifact`, `create_preview` and `update_scope_item`
  accept any member, including `client` and `reviewer`. No tests cover this.
- **Speaker identity is client-trusted.** The browser supplies it, so an
  engineer can attribute transcript lines to another speaker. Planned in-call
  approval depends on speaker attribution, which makes this load-bearing.
- **Transcript withdrawal acts on locked scope.** A transcript line matching
  skip, drop, remove or withdraw can reject an already-locked item. This is
  deliberate and tested, but a mistranscribed word can undo what the client
  agreed to.
- **Smaller, still open.** `TrustedHostMiddleware` is configured but never
  registered; there is no login rate limiting; register returns 409 on an
  existing email, which enumerates accounts; `ArtifactInput.body` and
  `ScopeItemInput.configuration` accept unbounded JSON; the preview iframe uses
  `allow-scripts` with `allow-same-origin` on the API origin; `*.log` is not
  gitignored and verification logs sit in the repository root.
- **Data handling.** Audio goes to Deepgram and transcript text goes to Groq;
  both are sub-processors that must be disclosed to clients. Transcripts are
  retained indefinitely, with no retention period and no deletion path covering
  derived evidence. Consent, residency and minimisation are covered in
  [docs/system-design.md](docs/system-design.md).

## Documentation

Start with [AGENTS.md](AGENTS.md) for the hard boundaries, then
[docs/README.md](docs/README.md), which is the documentation entry point and
gives a reading order. Code and migrations are the implementation authority;
tests prove only the behaviour they exercise.

Current state and design:

- [docs/project-brief.md](docs/project-brief.md) — current state, what is
  verified, and the open risks in priority order
- [docs/system-design.md](docs/system-design.md) — target design for the live
  loop, with each decision marked built, partly built or deferred
- [docs/architecture.md](docs/architecture.md) — components, trust boundaries,
  and external failure behaviour
- [docs/product.md](docs/product.md) — users, workflow, scope and roles
- [docs/current-status.md](docs/current-status.md) — dated verification
  snapshot; not permanent guidance
- [docs/roadmap.md](docs/roadmap.md) — decisions, risks and next work

Working in the repository:

- [docs/onboarding.md](docs/onboarding.md) — repository map and first commands
- [docs/operations.md](docs/operations.md) — Windows setup, configuration,
  migrations and recovery
- [docs/testing.md](docs/testing.md) — commands, evidence classes and gaps
- [docs/sdlc.md](docs/sdlc.md) — approval, handoff and completion evidence
- [infrastructure/README.md](infrastructure/README.md) — the local Compose
  stacks and which file owns which project name

Subsystems:

- [docs/data-api.md](docs/data-api.md) — entities, migrations, lifecycles and
  endpoints
- [docs/data-model.md](docs/data-model.md) — table-level data-model notes
- [docs/ai-worker.md](docs/ai-worker.md) — analysis durability and the
  voice-worker boundary
- [docs/groq-text-analysis.md](docs/groq-text-analysis.md) — the
  text-to-proposed-requirement flow
- [docs/automation-prototype.md](docs/automation-prototype.md) — the bounded
  automation slice
- [docs/n8n-runtime-validation.md](docs/n8n-runtime-validation.md) — isolated
  n8n and mock-CRM validation
- [docs/prototype-demo.md](docs/prototype-demo.md) — three-minute demo script
  and its synthetic limits
- [docs/helpers/README.md](docs/helpers/README.md) — synthetic transcript and
  replay helper scripts

Decisions, research and history:

- [docs/adr/0001-livekit-native-workspace.md](docs/adr/0001-livekit-native-workspace.md)
  — ADR-0001, LiveKit native workspace
- [docs/competitive-research-brief.md](docs/competitive-research-brief.md) — a
  bounded discovery brief, not completed market research
- [docs/locked-scope-verification.md](docs/locked-scope-verification.md) —
  locked-scope verification report, 2026-11-24
- [docs/sprint2-traceability.md](docs/sprint2-traceability.md) — proposed, not
  approved, baseline identifiers
- Sprint evidence: [2.1](docs/sprint2-1-evidence.md),
  [2.2](docs/sprint2-2-evidence.md), [2.3](docs/sprint2-3-evidence.md)
- History: [Sprint 0](docs/history/sprint-0-backend-setup.md),
  [Sprint 1](docs/history/sprint-1.md)

The sprint evidence files are historical and may contain claims older than the
current code. Use `docs/current-status.md`, `docs/project-brief.md` and freshly
executed commands for present-tense evidence.

## Contributing

Branches:

- `main` — releasable. Nothing lands here that is not shippable.
- `develop` — integration branch. All work merges here first.
- `feature/*`, `docs/*`, `chore/*` — branch from `develop`, one topic each.

Open pull requests into `develop`, never into `main` directly.

Commit messages use conventional prefixes: `feat:`, `fix:`, `docs:`, `chore:`.

Before requesting review, run the checks in [AGENTS.md](AGENTS.md) and report
exact commands and results:

```powershell
cd services/api
$env:PYTHONPATH='.'
pytest -q
ruff check app
python -m alembic check

cd ../../apps/web
npm.cmd run lint
npm.cmd run typecheck
npm.cmd run build
```

Browser acceptance (`npm.cmd run e2e:list`, `npm.cmd run e2e`) requires
PostgreSQL, the API, the web app and LiveKit. Also review the full diff for
scope, secrets, migrations, authorization and tenant isolation, inspect
`git diff --check`, and distinguish automated tests, mocked provider tests,
offline evaluations, browser checks, process-restart checks and live-provider
checks when reporting. Do not claim a check passed without running it; say
which ones were not run.

Two standing rules: never read, print or commit a `.env` file, and never reset
migrations or delete the PostgreSQL volume as a troubleshooting shortcut.

## License

There is no `LICENSE` file in this repository. The code is therefore
unlicensed, and all rights are reserved by default — no permission to use,
copy, modify or distribute it is granted. A license will be chosen before any
external distribution.
