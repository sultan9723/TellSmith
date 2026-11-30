# Sprint 2.2 conversational AI contract

The Engineering Baseline v1.1 documents requested for reconciliation (PRD, SRS, architecture, OpenAPI, AsyncAPI, authorization matrix, security specification, and approved traceability) are not present in this repository. Sprint 2.2 therefore preserves the existing proposed contracts and records this as unresolved rather than inventing baseline IDs.

## Contract changes

- `POST /api/v1/internal/agent-runs/{run_id}/proposals` is server-to-server only and requires the expiring run credential.
- A proposal creates a `requirement` artifact with `status=proposed`; it never approves it.
- Artifact body provenance includes `source=voice_agent`, `agent_run_id`, rationale, and a short evidence paraphrase. Audio recording is not required.
- `agent.requirement.proposed` is emitted into the existing session event stream.
- Ending a room marks active participants left and queued/running agent runs stopped. Worker credentials are rejected after the meeting ends.
- LiveKit identities are scoped to both the authenticated user and a per-browser device identifier. The same session keeps one durable room name while separate tabs/devices get separate participant rows; leave only marks the calling connection left.
- `DUPLICATE_IDENTITY` and other LiveKit disconnect reasons are surfaced to the local browser and cannot clear another participant's connection.
- Migration `0008_normalize_legacy_ids` losslessly suffixes pre-device participant identities with `-legacy`, so existing rows remain addressable without deleting history.

## Runtime

The worker is packaged in `services/agent/Dockerfile` and `infrastructure/agent.compose.yml`. Provider keys, LiveKit credentials, and the API URL are injected only into the container environment. The worker uses Deepgram STT, OpenAI LLM, Cartesia TTS, Silero VAD, interruption-enabled turn handling, and LiveKit usage metrics.

No spoken-AI success is claimed until a configured provider-backed audio input/output test is executed.

## Current verification

- Backend: 20 pytest tests, Ruff, Alembic check, and migration head validation pass.
- Frontend: ESLint, TypeScript, and production build pass.
- Linux image: `docker compose -f infrastructure/agent.compose.yml build voice-agent` passes; running it without credentials fails closed with an explicit missing-configuration error.
- Browser: the real LiveKit scenario has previously passed media, screen sharing, leave/rejoin, authorization denial, and room-end assertions. The current Windows Playwright run reaches the room assertions but the runner still hangs while closing WebRTC/browser resources; this remains an environment/test-runner limitation and is not marked as a clean pass.
