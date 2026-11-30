# Sprint 2.1 implementation evidence

## Implemented

- FastAPI remains the authorization and durable-state authority.
- LiveKit is started locally from `infrastructure/livekit.compose.yml`; development credentials are server-side only.
- Project-scoped meetings persist lifecycle, participants, events, artifacts, and scoped agent runs.
- The browser receives a ten-minute participant token with publish/subscribe media grants only; no room administration or data publishing grant is present.
- The workspace uses the real LiveKit React client for microphone, camera, screen share, remote audio/video, leave, rejoin, and explicit room end.
- AI dispatch uses an expiring, hashed run credential. The worker can read only the authorized project context endpoint and can report status/metrics. It has no artifact approval or code execution tools.

## Evidence

| Check | Result |
| --- | --- |
| PostgreSQL migration head | `0008_normalize_legacy_ids` |
| Alembic autogenerate check | Pass: no new upgrade operations |
| Backend pytest | Pass: 17 tests |
| Backend Ruff | Pass |
| Agent syntax/unit checks | Pass: 2 provider-boundary tests; `py_compile` and `pip check` pass |
| Frontend ESLint | Pass |
| Frontend TypeScript | Pass |
| Production Next build | Pass |
| npm production audit | 0 vulnerabilities in 43 production dependencies |
| Playwright real LiveKit browser scenario | Pass in runner output: two users, remote media, screen share, leave/rejoin, denial, end |

## Blocked or not claimed

- Spoken AI was not run: no Deepgram, OpenAI, or Cartesia credentials were present. The worker fails closed with an explicit missing-configuration error.
- Native Windows import of the installed LiveKit Agents package is blocked by its `livekit.local_inference._native` DLL dependency. Deploy the worker in its supported Linux container/runtime before provider verification.
- Browser media uses Chromium's synthetic capture devices for deterministic CI; physical camera/microphone quality is not validated.
- Local self-hosted LiveKit has no token revocation API. A token already issued can remain usable until expiry; ending a room disconnects current participants but production should add signed LiveKit webhooks/revocation support.
- The baseline v1.1 PRD, SRS, architecture, OpenAPI, AsyncAPI, authorization matrix, security specification, and approved traceability files were not found locally. `docs/sprint2-traceability.md` and ADR-0001 mark this as an explicit documentation gap.

## Local verification

1. Start PostgreSQL and run `python -m alembic upgrade head` from `services/api`.
2. Start LiveKit with `docker compose -f infrastructure/livekit.compose.yml up -d`.
3. Set server-only `LIVEKIT_URL=ws://127.0.0.1:7880`, `LIVEKIT_API_KEY=devkey`, and `LIVEKIT_API_SECRET=secret` in the API process; leave `AGENT_ENABLED=false` unless the worker is configured.
4. Run `python -m pytest -q` and `python -m alembic check` from `services/api`.
5. Run `npm.cmd run lint`, `npx.cmd tsc --noEmit`, and `npm.cmd run build` from `apps/web`.
6. Run `npx.cmd playwright test` from `apps/web`; the test starts isolated API/frontend ports 8011/3011 and uses the local LiveKit server.
7. To enable real voice, configure all variables in `services/agent/.env.example`, run the worker in Linux, and verify the AI participant and provider metrics manually. Never put these values in `NEXT_PUBLIC_*` variables.
