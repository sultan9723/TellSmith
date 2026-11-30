import uuid

from fastapi.testclient import TestClient

from app.main import app

ORIGIN = "http://localhost:3000"


def unique_email() -> str:
    return f"test-{uuid.uuid4().hex}@example.com"


def register(client: TestClient, password: str = "correct-horse-battery-staple") -> tuple[str, dict]:
    response = client.post("/api/v1/auth/register", json={"email": unique_email(), "password": password})
    assert response.status_code == 201, response.text
    return response.json()["csrf_token"], response.json()["user"]


def test_register_me_logout_and_revocation():
    with TestClient(app) as client:
        csrf, user = register(client)
        assert client.get("/api/v1/auth/me").json()["id"] == user["id"]
        response = client.post("/api/v1/auth/logout", headers={"Origin": ORIGIN, "X-CSRF-Token": csrf})
        assert response.status_code == 204
        assert client.get("/api/v1/auth/me").status_code == 401


def test_mutation_requires_origin_and_csrf():
    with TestClient(app) as client:
        csrf, _ = register(client)
        body = {"name": "Security Test Org", "slug": f"security-{uuid.uuid4().hex[:12]}"}
        assert client.post("/api/v1/organizations", json=body).status_code == 403
        assert client.post("/api/v1/organizations", json=body, headers={"Origin": ORIGIN, "X-CSRF-Token": "bad"}).status_code == 403
        assert client.post("/api/v1/organizations", json=body, headers={"Origin": ORIGIN, "X-CSRF-Token": csrf}).status_code == 201


def test_login_rejects_wrong_password():
    with TestClient(app) as client:
        email = unique_email()
        client.post("/api/v1/auth/register", json={"email": email, "password": "correct-horse-battery-staple"})
        response = client.post("/api/v1/auth/login", json={"email": email, "password": "wrong-password-value"})
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid email or password"
