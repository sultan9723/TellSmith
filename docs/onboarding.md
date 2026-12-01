# New-engineer and AI-agent onboarding

## Repository map

| Path | Responsibility |
| --- | --- |
| `services/api/app` | FastAPI auth, tenant authorization, LiveKit lifecycle, artifacts, tasks, text analysis, worker |
| `services/api/alembic/versions` | Additive PostgreSQL migrations; current checked-in head is `0010_text_analysis_runs` |
| `services/api/tests` | Backend unit/integration/authorization tests with PostgreSQL fixtures |
| `services/agent` | Linux-oriented LiveKit voice worker and local/cloud provider adapters |
| `apps/web/src` | Next.js authenticated workspace and API client |
| `apps/web/e2e` | Playwright real-media and gated voice scenarios |
| `infrastructure` | Local LiveKit and agent Compose definitions |
| `docs` | Product, architecture, runbooks, evidence, and decisions |

## First reading and commands

Read the root [AGENTS.md](../AGENTS.md), then this index, architecture, and
current status. On Windows PowerShell:

```powershell
docker compose -f infrastructure/database/docker-compose.yml up -d db
cd services/api
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env   # only when .env is absent
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

Separate terminals:

```powershell
cd services/api; $env:PYTHONPATH='.'; python -m app.analysis_worker
cd apps/web; npm.cmd run dev
```

Do not touch ACDS on port `8000`. Do not reset the database or remove Docker
volumes. Use only placeholder values from `.env.example`; never print `.env`.

## Unfinished work at handoff

- Voice provider-backed spoken acceptance is not verified locally.
- Local Ollama/Faster-Whisper/Piper runtime and process-restart recovery need
  an exercised Linux/Docker environment.
- Playwright real-media assertions have historical passes, but Windows runner
  teardown/channel errors remain an operational gap.
- Approved requirement/task revision workflow, deployment, verification
  ingestion, and client acceptance are not implemented.

When changing code, update the relevant stable document and add a dated entry
to `current-status.md` only when a check was actually executed.
