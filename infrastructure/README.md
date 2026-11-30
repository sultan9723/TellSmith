# Infrastructure

Local Docker Compose stacks. Each file pins its own Compose project `name:`, so
moving or renaming a file never changes its container or volume names.

| Stack | File | Project name | Start |
|---|---|---|---|
| PostgreSQL: system of record and job queue | `database/docker-compose.yml` | `tellsmith` | `docker compose -f infrastructure/database/docker-compose.yml up -d db` |
| LiveKit media server | `livekit.compose.yml` | `tellsmith-media` | `docker compose -f infrastructure/livekit.compose.yml up -d` |
| Voice agent, Ollama and local inference | `agent.compose.yml` | `tellsmith-agent` | see `docs/ai-worker.md` |
| Isolated n8n and mock CRM for build validation | `n8n-validation.compose.yml` | `tellsmith-n8n-validation` | see `docs/n8n-runtime-validation.md` |
| The same on fresh volumes | `n8n-validation-fresh.compose.yml` | `tellsmith-n8n-validation-fresh` | see `docs/n8n-runtime-validation.md` |

Database migrations are not here. They live with the API that owns the schema,
in `services/api/alembic`, and run from `services/api` with
`python -m alembic upgrade head`.

PostgreSQL is durable local state. Never run `docker compose down -v` against
it: that deletes the volume and every record in it.
