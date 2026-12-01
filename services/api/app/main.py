from fastapi import FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_settings
from app.db import engine
from app.routes import router
from app.live_routes import router as live_router
from app.agent_routes import router as agent_router
from app.automation_routes import router as automation_router
from app.build_routes import router as build_router

settings = get_settings()
app = FastAPI(title="TellSmith API", version="0.2.0")
# Enforce the configured Host allowlist.  TestClient uses ``testserver``;
# permit it only for non-production local/test runs, never in production.
trusted_hosts = settings.allowed_hosts.copy()
if settings.app_env != "production":
    trusted_hosts.append("testserver")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=trusted_hosts)
app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins, allow_credentials=True,
                   allow_methods=["GET", "POST", "PATCH", "DELETE"],
                   allow_headers=["Content-Type", "X-CSRF-Token", "X-LiveKit-Device-ID", "Idempotency-Key"])
app.include_router(router)
app.include_router(live_router)
app.include_router(agent_router)
app.include_router(automation_router)
app.include_router(build_router)


@app.get("/api/v1/health/live", tags=["health"])
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/health/ready", tags=["health"])
def ready(response: Response) -> dict[str, str]:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ready"}
    except SQLAlchemyError:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "not_ready"}
