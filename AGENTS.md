# TellSmith development guidance

## Boundaries

- TellSmith API runs on `127.0.0.1:8001`; the Playwright harness uses `8011`.
- TellSmith web runs on `localhost:3000`; Playwright uses `3011`.
- Do not modify or stop the ACDS project on port `8000`.
- PostgreSQL is durable local state. Never use `docker compose down -v`, reset
  migrations, or delete volumes as a troubleshooting shortcut.
- LiveKit, voice providers, approval policy, and Local Codex handoff are
  separate boundaries. Text analysis must not fabricate a voice agent run.
- Provider secrets stay in `services/api/.env`; never use `NEXT_PUBLIC_*` for
  credentials or print environment files.

## Verified local startup

From the repository root:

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

In a second API terminal, run the durable text-analysis worker:

```powershell
cd services/api
$env:PYTHONPATH='.'
python -m app.analysis_worker
```

In a third terminal:

```powershell
cd apps/web
npm.cmd run dev
```

The browser uses `NEXT_PUBLIC_API_URL=http://localhost:8001` in
`apps/web/.env.local`. LiveKit must be running for real-media acceptance.

## Required checks before completion

Backend:

```powershell
cd services/api
$env:PYTHONPATH='.'
pytest -q
ruff check app
python -m alembic check
```

Frontend:

```powershell
cd apps/web
npm.cmd run lint
npm.cmd run typecheck
npm.cmd run build
```

Browser acceptance (requires PostgreSQL, API, web, and LiveKit):

```powershell
cd apps/web
npm.cmd run e2e:list
npm.cmd run e2e
```

The bounded text/automation prototype can be exercised without LiveKit using
the isolated fake-provider harness:

```powershell
cd apps/web
npm.cmd run e2e:mvp
```

See [docs/prototype-demo.md](docs/prototype-demo.md) for the three-minute
demonstration and its synthetic/mock limitations.

The voice-agent E2E is intentionally skipped unless real provider credentials
and `TELLSMITH_E2E_AGENT=1` are explicitly supplied. A skipped test is not a
passing voice verification.

## Completion and review

Before reporting completion:

1. Inspect `git diff --check` and review the full diff for scope, secrets,
   migrations, authorization, and tenant isolation.
2. Run the relevant backend, frontend, migration, and browser checks above.
3. Distinguish automated tests, mocked provider tests, offline evaluations,
   browser checks, process-restart checks, and live-provider checks.
4. Report exact commands/results and any unverified runtime behavior.
5. Preserve existing artifacts, approvals, task handoffs, migrations, and
   customer data.

## Shared regression check

After any feature, bug fix, or refactor, run the `regression-check` skill
before reporting the work as done.
