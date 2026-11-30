import uuid

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app

ORIGIN = "http://localhost:3000"


def test_live_session_is_project_scoped_and_unconfigured_livekit_is_explicit(monkeypatch):
    monkeypatch.setattr(
        "app.live_routes.get_settings",
        lambda: Settings(livekit_url=None, livekit_api_key=None, livekit_api_secret=None),
    )
    with TestClient(app) as client, TestClient(app) as outsider:
        email = f"live-owner-{uuid.uuid4().hex}@example.com"
        auth = client.post("/api/v1/auth/register", json={"email": email, "password": "correct-horse-battery-staple"}).json()
        outsider.post("/api/v1/auth/register", json={"email": f"live-outsider-{uuid.uuid4().hex}@example.com", "password": "correct-horse-battery-staple"})
        headers = {"Origin": ORIGIN, "X-CSRF-Token": auth["csrf_token"]}
        org = client.post("/api/v1/organizations", json={"name": "Live Tenant", "slug": f"live-{uuid.uuid4().hex[:12]}"}, headers=headers).json()
        project = client.post(f"/api/v1/organizations/{org['id']}/projects", json={"name": "Live Project", "slug": "live-project"}, headers=headers).json()
        session = client.post(f"/api/v1/projects/{project['id']}/live-sessions", headers=headers)
        assert session.status_code == 201, session.text
        session_id = session.json()["id"]
        assert outsider.get(f"/api/v1/live-sessions/{session_id}").status_code == 404
        join = client.post(f"/api/v1/live-sessions/{session_id}/join", headers=headers)
        assert join.status_code == 503
        assert join.json()["detail"] == "LiveKit is not configured"
