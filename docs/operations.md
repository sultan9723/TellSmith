# Development and operations runbook

## Windows development

Use [AGENTS.md](../AGENTS.md) for the canonical startup/check commands.
Normal API port is `8001`, web `3000`, PostgreSQL `5432`, and local LiveKit
`7880`. Playwright starts isolated API/web ports `8011`/`3011`. ACDS owns port
`8000` and must not be modified.

## Configuration reference

API placeholders are in `services/api/.env.example`: `DATABASE_URL`, CORS and
trusted hosts, session policy, `LIVEKIT_URL/API_KEY/API_SECRET`, `AGENT_ENABLED`,
`AGENT_NAME`, `GROQ_API_KEY`, `GROQ_MODEL`, and `GROQ_TIMEOUT_SECONDS`.

Voice placeholders are in `services/agent/.env.example`: LiveKit/API URL and
credentials, cloud Deepgram/OpenAI/Cartesia values, or local
`OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `LOCAL_VOICE_URL`, Faster-Whisper, and Piper
model paths. `.env` files are local/server-only and must not be logged or
committed.

## Migrations and data safety

Run `python -m alembic upgrade head`, inspect `python -m alembic current`, and
run `python -m alembic check`. Add an additive revision for schema changes.
Never use `Base.metadata.create_all()`, reset the migration table, or remove the
PostgreSQL volume. Existing artifacts, approvals, tasks, and sessions are
customer data.

## Worker troubleshooting

Check API readiness, `GROQ_API_KEY`/model configuration, and the analysis-run
row state. Start `python -m app.analysis_worker` with `PYTHONPATH=.`. A stale
running row is lease-recovered; inspect `attempts`, `error_code`, and
`error_message`, not provider response bodies. Text errors do not imply voice
failure.

## Backup, restore, deployment

No checked-in backup/restore automation, hosted deployment, rollback procedure,
or production secret manager is implemented or exercised. `infrastructure/database/docker-compose.yml`
is local development only. Before public deployment add encrypted backups,
restore drills, HTTPS, rate limiting, secret management, migration rollback
policy, and LiveKit webhook/revocation handling.
