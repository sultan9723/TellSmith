# TellSmith Sprint 1

For current architecture, operations, testing, and status, start at
[`docs/README.md`](../README.md). This file records the Sprint 1 scope only.

Sprint 1 provides Argon2id account passwords, database-backed opaque browser sessions, CSRF protection, organization memberships, and tenant-scoped projects. It is additive to Sprint 0: preserve `0001_initial` and apply migrations with Alembic.

## Local setup

1. Start PostgreSQL with `docker compose -f infrastructure/database/docker-compose.yml up -d db`.
2. In `services/api`, copy `.env.example` to `.env`, install `requirements.txt`, and run `python -m alembic upgrade head`.
3. Start the API at `127.0.0.1:8001`.
4. In `apps/web`, set `NEXT_PUBLIC_API_URL=http://localhost:8001` in `.env.local`, then run `npm.cmd run dev`.

Registration and login set an HttpOnly session cookie. Mutating endpoints require the authenticated CSRF token in `X-CSRF-Token`; the supplied frontend client handles it. Do not add secrets to `NEXT_PUBLIC_*` variables.

Email verification, password recovery, MFA, invitations, SSO, and distributed rate limiting are intentionally deferred. Put rate limiting and HTTPS termination in front of the API before public exposure.
