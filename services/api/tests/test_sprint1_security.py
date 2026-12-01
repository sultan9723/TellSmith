import uuid
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app.auth import hash_password, verify_password, require_membership
from app.main import app
from app.config import Settings

client = TestClient(app)

def test_hashing_roundtrip():
    encoded = hash_password("long-dev-passphrase-123!")
    assert encoded != "long-dev-passphrase-123!"
    assert verify_password("long-dev-passphrase-123!", encoded)
    assert not verify_password("incorrect-secret", encoded)

def test_anonymous_organization_creation_blocked():
    response = client.post("/api/v1/organizations", json={"name": "Demo Org", "slug": "demo-org"})
    assert response.status_code == 401

def test_anonymous_projects_blocked():
    response = client.get(f"/api/v1/organizations/{uuid.uuid4()}/projects")
    assert response.status_code == 401

def test_membership_denies_other_tenant():
    class FakeDB:
        def scalar(self, stmt): return None
    with pytest.raises(HTTPException) as error:
        require_membership(FakeDB(), SimpleNamespace(id=uuid.uuid4()), uuid.uuid4())
    assert error.value.status_code == 404

def test_unprivileged_member_cannot_create_project():
    class FakeDB:
        def scalar(self, stmt): return SimpleNamespace(role="client")
    with pytest.raises(HTTPException) as error:
        require_membership(FakeDB(), SimpleNamespace(id=uuid.uuid4()), uuid.uuid4(), {"owner", "admin", "engineer"})
    assert error.value.status_code == 403

def test_cors_wildcard_is_rejected_with_credentials_enabled():
    with pytest.raises(ValueError, match="explicit origins"):
        Settings(cors_origins="*")
