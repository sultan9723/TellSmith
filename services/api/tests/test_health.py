from fastapi.testclient import TestClient
from app.main import app


def test_liveness():
    response = TestClient(app).get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_is_available():
    response = TestClient(app).get("/openapi.json")
    assert response.status_code == 200
    assert "/api/v1/health/ready" in response.json()["paths"]


def test_untrusted_host_is_rejected():
    response = TestClient(app).get("/api/v1/health/live", headers={"host": "evil.example"})
    assert response.status_code == 400
