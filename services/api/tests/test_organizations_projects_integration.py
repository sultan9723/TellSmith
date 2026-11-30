import uuid

from fastapi.testclient import TestClient

from app.main import app

ORIGIN = "http://localhost:3000"


def test_cross_tenant_project_isolation_and_role_permissions():
    with TestClient(app) as owner, TestClient(app) as outsider:
        owner_email = f"owner-{uuid.uuid4().hex}@example.com"
        outsider_email = f"outsider-{uuid.uuid4().hex}@example.com"
        owner_auth = owner.post("/api/v1/auth/register", json={"email": owner_email, "password": "correct-horse-battery-staple"}).json()
        outsider.post("/api/v1/auth/register", json={"email": outsider_email, "password": "correct-horse-battery-staple"})
        headers = {"Origin": ORIGIN, "X-CSRF-Token": owner_auth["csrf_token"]}
        org = owner.post("/api/v1/organizations", json={"name": "Tenant One", "slug": f"tenant-{uuid.uuid4().hex[:12]}"}, headers=headers).json()
        project = owner.post(f"/api/v1/organizations/{org['id']}/projects", json={"name": "Private Build", "slug": "private-build"}, headers=headers).json()
        assert outsider.get(f"/api/v1/organizations/{org['id']}/projects").status_code == 404
        assert outsider.get(f"/api/v1/organizations/{org['id']}/projects/{project['id']}").status_code == 404
        member = owner.post(f"/api/v1/organizations/{org['id']}/members", json={"email": outsider_email, "role": "reviewer"}, headers=headers)
        assert member.status_code == 201, member.text
        assert outsider.get(f"/api/v1/organizations/{org['id']}/projects").status_code == 200
        outsider_csrf = outsider.get("/api/v1/auth/csrf").json()["csrf_token"]
        denied = outsider.post(f"/api/v1/organizations/{org['id']}/projects", json={"name": "Denied", "slug": "denied"}, headers={"Origin": ORIGIN, "X-CSRF-Token": outsider_csrf})
        assert denied.status_code == 403
