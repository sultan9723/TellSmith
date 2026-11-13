# TellSmith Sprint 0 — Backend + PostgreSQL (Windows PowerShell)

**Merge these files into your existing TellSmith repository.** Do not replace `apps/web`.

## 1. Run local PostgreSQL
From TellSmith repository root:

```powershell
docker compose up -d db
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

Do not use `Base.metadata.create_all()` or create a new revision unless the schema changes. Migration `0001_initial` creates `organizations` and `projects` only; **there are no customer-facing write endpoints until authentication and tenant authorization are implemented**.

## 4. Test and run API
```powershell
python -m pytest -q
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Visit:
- http://127.0.0.1:8000/docs
- http://127.0.0.1:8000/api/v1/health/live
- http://127.0.0.1:8000/api/v1/health/ready

`live` responds when the process is up. `ready` returns HTTP 503 if PostgreSQL isn't reachable. API CORS permits only `http://localhost:3000` by default. No database password is sent to the browser.

## 5. Connect your existing Next.js app (development smoke test)
Add `apps/web/.env.local`:

```
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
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

## Security and engineering notes
- The starter contains **no user authentication, registration, protected project APIs, or customer-facing functionality**. Those are Sprint 1 tasks.
- The database credential is static in this local starter and must be replaced before any shared or hosted environment. Rotate it rather than reusing it.
- Freeze dependency versions and scan dependencies before CI or deployment; ranges here are for environment bootstrapping.
- Don't use `docker compose down -v` unless you intentionally want to destroy local database data.
- Database liveness is not equivalent to the complete application being production-ready.
