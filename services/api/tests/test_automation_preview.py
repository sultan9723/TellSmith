import uuid

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import AutomationBuild
from app.n8n_client import workflow_content_hash
from app.automation import n8n_workflow

from test_automation_builds import account, config, ORIGIN, PASSWORD


def _ready_build(client: TestClient, monkeypatch):
    headers, session = account(client, "preview")
    client.post(f"/api/v1/live-sessions/{session['id']}/engineer-binding", headers=headers,
                json={"external_participant_id": "preview-engineer"}).raise_for_status()
    item = client.post(f"/api/v1/live-sessions/{session['id']}/scope-items", headers=headers,
                       json={"title": "Lead routing", "body": "Route NA leads.", "configuration": config()}).json()
    client.post(f"/api/v1/scope-items/{item['id']}/lock", headers=headers).raise_for_status()
    # Approval is what selects a requirement for the build.
    client.post(f"/api/v1/scope-items/{item['id']}/approve", headers=headers).raise_for_status()
    build = client.post(f"/api/v1/live-sessions/{session['id']}/automation-builds", headers=headers,
                        json={"scope_item_ids": [item["id"]]}).json()
    workflow = n8n_workflow(build["specification"], None,
                            {"tellsmith_build_id": build["id"], "tellsmith_scope_hash": build["scope_hash"]})
    with SessionLocal() as db:
        row = db.get(AutomationBuild, uuid.UUID(build["id"]))
        row.status = "succeeded"
        row.n8n_workflow_id = "preview-workflow"
        row.workflow_hash = workflow_content_hash(workflow)
        db.commit()

    class Transport:
        def __init__(self, _settings):
            pass

        async def workflow_matches(self, _workflow_id, _workflow):
            return True

        async def execute_case(self, _workflow, _workflow_id, payload):
            return {"execution_id": "preview-execution", "execution_status": "success",
                    "http_status": 200, "response": {"route": payload.get("region"), "receipt_id": "mock-crm-receipt"}}

    monkeypatch.setattr("app.n8n_client.N8nClient", Transport)
    return headers, session, build


def test_preview_persists_execution_and_is_reloaded(monkeypatch):
    with TestClient(app) as client:
        headers, _session, build = _ready_build(client, monkeypatch)
        created = client.post(f"/api/v1/automation-builds/{build['id']}/previews", headers=headers,
                              json={"lead": {"name": "Ada", "email": "ada@example.com", "region": "NA"}})
        assert created.status_code == 202, created.text
        saved = created.json()
        assert saved["status"] == "succeeded"
        assert saved["execution_id"] == "preview-execution"
        listed = client.get(f"/api/v1/automation-builds/{build['id']}/previews", headers=headers)
        assert listed.status_code == 200
        assert listed.json()[0]["result"]["response"]["receipt_id"] == "mock-crm-receipt"


def test_preview_rejects_unauthorized_and_external_payload(monkeypatch):
    with TestClient(app) as client:
        headers, _session, build = _ready_build(client, monkeypatch)
        with TestClient(app) as outsider_client:
            outsider = outsider_client.post("/api/v1/auth/register", json={"email": f"out-{uuid.uuid4().hex}@example.com", "password": PASSWORD}).json()
            outsider_headers = {"Origin": ORIGIN, "X-CSRF-Token": outsider["csrf_token"]}
            denied = outsider_client.post(f"/api/v1/automation-builds/{build['id']}/previews", headers=outsider_headers,
                                         json={"lead": {"name": "Ada"}})
        assert denied.status_code in {403, 404}
        rejected = client.post(f"/api/v1/automation-builds/{build['id']}/previews", headers=headers,
                               json={"lead": {"name": "Ada", "endpoint": "https://real.example"}})
        assert rejected.status_code == 422


def test_preview_rejects_changed_remote_workflow(monkeypatch):
    with TestClient(app) as client:
        headers, _session, build = _ready_build(client, monkeypatch)
        class Changed:
            def __init__(self, _settings):
                pass
            async def workflow_matches(self, _workflow_id, _workflow):
                return False
        monkeypatch.setattr("app.n8n_client.N8nClient", Changed)
        response = client.post(f"/api/v1/automation-builds/{build['id']}/previews", headers=headers,
                               json={"lead": {"name": "Ada", "email": "ada@example.com", "region": "NA"}})
        assert response.status_code == 409
        assert client.get(f"/api/v1/automation-builds/{build['id']}/previews", headers=headers).json()[0]["status"] == "outdated"


def test_preview_allows_exact_mock_crm_action_when_trigger_system_has_no_url():
    from app.build_routes import _preview_mock_only
    from fastapi import HTTPException

    spec = config()
    spec["systems"] = [
        {"name": "Inbound Webhook", "kind": "api", "url": None},
        {"name": "Mock CRM", "kind": "api", "url": "http://mock-crm:8080/v1/updates"},
    ]
    spec["actions"] = [{"type": "http_post", "method": "POST", "system": "Mock CRM"}]
    _preview_mock_only(spec)

    base_only = dict(spec)
    base_only["systems"] = [
        {"name": "Inbound Webhook", "kind": "api", "url": None},
        {"name": "Mock CRM", "kind": "api", "url": "http://mock-crm:8080"},
    ]
    with pytest.raises(HTTPException) as exc:
        _preview_mock_only(base_only)
    assert exc.value.status_code == 409
    assert str(exc.value.detail) == "Preview is restricted to the configured synthetic mock CRM."
