# TellSmith Sprint 1 — Backend overlay

This is an **additive update** to Sprint 0. Copy the archive contents into your existing `TellSmith/` root (allow overwrites for `app/main.py`, `app/models.py`, `app/config.py`). **Do not replace `apps/web`, `.env`, or Docker data.**

## Setup (Windows PowerShell)

From `TellSmith/services/api`, with `.venv` activated and PostgreSQL running:

```powershell
python -m pip install -r requirements-sprint1.txt
# Append a fresh local JWT secret to the EXISTING .env (do this once, not on every restart):
$secret = -join ([Security.Cryptography.RandomNumberGenerator]::GetBytes(32) | ForEach-Object { $_.ToString('x2') })
Add-Content -Path .env -Value "`nJWT_SECRET=$secret"
python -m alembic upgrade head
python -m alembic current
python -m pytest -q
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

Run the secret-generation lines **once only**; if `JWT_SECRET` already exists in `.env`, don't append another entry. Restart Uvicorn after adding it. Do not commit `.env` or share access tokens.

## Manual API smoke test

Visit http://127.0.0.1:8001/docs and use:

1. `POST /api/v1/auth/register` with `{"email":"owner@example.com","password":"ReplaceThisWithYourOwnStrongPassword123!"}`.
2. `POST /api/v1/auth/login` with same credentials; copy `access_token`.
3. Click **Authorize** in Swagger and enter the returned token (Swagger's Bearer scheme normally adds `Bearer` for you).
4. `GET /api/v1/auth/me` → returns your account.
5. `POST /api/v1/organizations` with `{"name":"Example Studio","slug":"example-studio"}`.
6. `POST /api/v1/organizations/{org_id}/projects` using returned organization id, body `{"name":"First Project","slug":"first-project"}`.
7. `GET /api/v1/organizations/{org_id}/projects` → returns the new project.

## Scoped delivery and gaps

Implemented: account registration, Argon2 hashed passwords, short-lived signed bearer access tokens, owner membership on organization creation, role-checked project listing/creation. **No invitations, member management UI, email verification, MFA, logout/revocation, refresh tokens, account recovery, or production rate limiting yet.** Do not expose publicly. The initial permissions are coarse and must be expanded before beta.

The 5 included tests check hashing, unauthenticated access, and representative membership-denial rules. Run PostgreSQL-backed multi-user API integration tests before claiming tenant isolation fully verified.
