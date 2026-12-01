# TellSmith Sprint 0 — Backend + PostgreSQL (Windows PowerShell)

**Merge these files into your existing TellSmith repository.** Do not replace `apps/web`.

## 1. Run local PostgreSQL
From TellSmith repository root:

```powershell
docker compose -f infrastructure/database/docker-compose.yml up -d db
docker compose ps
```

The database is bound to **127.0.0.1:5432** only. Its password is **for local development only**. Never deploy this Compose file as production configuration.

## 2. Create Python environment
```powershell
cd services/api
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

If PowerShell blocks activation, use `.\.venv\Scripts\python.exe -m pip ...` and `.\.venv\Scripts\python.exe -m uvicorn ...` instead of changing system execution policy.

## 3. Apply checked-in migrations
```powershell
python -m alembic upgrade head
python -m alembic current
```

Do not use `Base.metadata.create_all()` or create a new revision unless the schema changes. Migration `0001_initial` is the preserved foundation; current functionality is provided by the additive migrations through `0010_text_analysis_runs`.

## 4. Test and run API
```powershell
python -m pytest -q
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

Visit:
- http://127.0.0.1:8001/docs
- http://127.0.0.1:8001/api/v1/health/live
- http://127.0.0.1:8001/api/v1/health/ready

`live` responds when the process is up. `ready` returns HTTP 503 if PostgreSQL isn't reachable. API CORS permits only `http://localhost:3000` by default. No database password is sent to the browser.

## 5. Connect your existing Next.js app (development smoke test)
Add `apps/web/.env.local`:

```
NEXT_PUBLIC_API_URL=http://localhost:8001
```

Then call `fetch(`${process.env.NEXT_PUBLIC_API_URL}/api/v1/health/live`)` from a **client** component to verify connectivity. Do not put secrets in `NEXT_PUBLIC_*`.

## 6. Checkpoints
```powershell
# from repository root
docker compose ps
# from services/api with .venv active
python -m pytest -q
python -m alembic current
```

## 7. Durable text-analysis worker

Text analysis runs are persisted in PostgreSQL. The API performs one bounded
run inline for local compatibility with the existing workspace response flow;
it calls the same atomic claim/lease/attempt/deadline/publication function as
the standalone worker. This avoids two execution semantics while keeping the
worker available for queued or recovered work. A future enqueue-only mode can
use the existing frontend run polling without schema changes.

```powershell
cd services/api
$env:PYTHONPATH='.'
python -m app.analysis_worker
```

The worker uses one job at a time, a lease for interruption recovery, and at
most three attempts. It reads the same backend `.env` (`GROQ_API_KEY` and
`GROQ_MODEL`); no provider credentials are sent to the browser.

## Security and engineering notes
- TellSmith currently includes authenticated organizations, projects, LiveKit sessions, text analysis, artifacts, approvals, and development-task handoff. Verify the current code and migration head before extending it.
- The database credential is static in this local starter and must be replaced before any shared or hosted environment. Rotate it rather than reusing it.
- Freeze dependency versions and scan dependencies before CI or deployment; ranges here are for environment bootstrapping.
- Don't use `docker compose down -v` unless you intentionally want to destroy local database data.
- Database liveness is not equivalent to the complete application being production-ready. Browser media, provider credentials, worker restart recovery, and live-provider quality require separate runtime evidence.
