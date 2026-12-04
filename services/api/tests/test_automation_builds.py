import uuid
import asyncio

import pytest
from sqlalchemy import select

from fastapi.testclient import TestClient

from app.main import app
from app.config import Settings

ORIGIN = "http://localhost:3000"
PASSWORD = "correct-horse-battery-staple"


def account(client, label):
    auth = client.post("/api/v1/auth/register", json={"email": f"{label}-{uuid.uuid4().hex}@example.com", "password": PASSWORD}).json()
    headers = {"Origin": ORIGIN, "X-CSRF-Token": auth["csrf_token"]}
    org = client.post("/api/v1/organizations", headers=headers, json={"name": label, "slug": f"{label}-{uuid.uuid4().hex[:8]}"}).json()
    project = client.post(f"/api/v1/organizations/{org['id']}/projects", headers=headers, json={"name": "Build", "slug": f"build-{uuid.uuid4().hex[:8]}"}).json()
    session = client.post(f"/api/v1/projects/{project['id']}/live-sessions", headers=headers).json()
    return headers, session


def config():
    return {"automation_pattern": "lead_validation_routing", "name": "Lead routing", "trigger": {"type": "webhook"},
            "systems": [{"name": "mock-crm", "kind": "crm", "url": "http://mock-crm:8080/v1/updates"}],
            "required_fields": ["name", "email", "region"],
            "field_mappings": [{"source": "name", "target": "name"}, {"source": "email", "target": "email"}, {"source": "region", "target": "region"}],
            "routing_rules": [{"condition": 'region == "NA"', "action": "route to north-america"}],
            "actions": [{"type": "http_post", "method": "POST", "system": "mock-crm"}],
            "failure_behavior": "Reject unsupported regions and require HTTP 202.",
            "evidence": [{"excerpt": "Route NA leads to north-america and reject unsupported regions.", "source_id": "scope-1"}], "missing_details": []}


EVIDENCE_TEXT = "Route NA leads to north-america and reject unsupported regions."


def evidence_line(client, headers, session, line_id="build-evidence-1"):
    """Attach real transcript evidence.

    The compiled spec takes its evidence from the scope item's server-resolved
    spans, not from configuration["evidence"], so a buildable item needs a
    transcript line it can actually cite.
    """
    from datetime import datetime, timezone
    client.post(f"/api/v1/live-sessions/{session['id']}/transcript-lines", headers=headers, json={
        "line_id": line_id, "speaker_external_participant_id": "client-1",
        "occurred_at": datetime.now(timezone.utc).isoformat(), "text": EVIDENCE_TEXT,
    }).raise_for_status()
    return [line_id]


def test_bound_engineer_build_requires_locked_selection_and_deduplicates(monkeypatch):
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(livekit_url="http://livekit", livekit_api_key="test-livekit-key", livekit_api_secret="test-only-livekit-secret-1234567890"))
    with TestClient(app) as client:
        headers, session = account(client, "build")
        lines = evidence_line(client, headers, session)
        item = client.post(f"/api/v1/live-sessions/{session['id']}/scope-items", headers=headers, json={"title": "Lead routing", "body": "Route NA leads.", "evidence_line_ids": lines, "configuration": config()}).json()
        blocked = client.post(f"/api/v1/live-sessions/{session['id']}/automation-builds", headers=headers, json={"scope_item_ids": [item["id"]]})
        assert blocked.status_code == 403
        participant = client.post(f"/api/v1/live-sessions/{session['id']}/join", headers={**headers, "X-LiveKit-Device-ID": "build-device"}).json()["participant_id"]
        assert client.post(f"/api/v1/live-sessions/{session['id']}/engineer-binding", headers=headers, json={"participant_id": participant}).status_code == 200
        assert client.post(f"/api/v1/scope-items/{item['id']}/lock", headers=headers).status_code == 200
        assert client.post(f"/api/v1/scope-items/{item['id']}/approve", headers=headers).status_code == 200
        first = client.post(f"/api/v1/live-sessions/{session['id']}/automation-builds", headers=headers, json={"scope_item_ids": [item["id"]]})
        assert first.status_code == 202, first.text
        second = client.post(f"/api/v1/live-sessions/{session['id']}/automation-builds", headers=headers, json={"scope_item_ids": [item["id"]]})
        assert second.status_code == 202 and second.json()["id"] == first.json()["id"]


def test_second_request_after_failed_build_creates_new_queued_build():
    """A failed record is preserved while a new click gets a fresh queue row."""
    from app.db import SessionLocal
    from app.models import AutomationBuild

    with TestClient(app) as client:
        headers, session = account(client, "requeue-failed")
        participant = client.post(
            f"/api/v1/live-sessions/{session['id']}/join",
            headers={**headers, "X-LiveKit-Device-ID": "requeue-device"},
        ).json()["participant_id"]
        client.post(f"/api/v1/live-sessions/{session['id']}/engineer-binding",
                    headers=headers, json={"participant_id": participant}).raise_for_status()
        lines = evidence_line(client, headers, session, "requeue-evidence-1")
        item = client.post(
            f"/api/v1/live-sessions/{session['id']}/scope-items",
            headers=headers,
            json={"title": "Lead routing", "body": "Route NA leads.",
                  "evidence_line_ids": lines, "configuration": config()},
        ).json()
        client.post(f"/api/v1/scope-items/{item['id']}/lock", headers=headers).raise_for_status()
        client.post(f"/api/v1/scope-items/{item['id']}/approve", headers=headers).raise_for_status()
        first = client.post(f"/api/v1/live-sessions/{session['id']}/automation-builds",
                            headers=headers, json={"scope_item_ids": [item["id"]]})
        assert first.status_code == 202, first.text

        with SessionLocal() as db:
            failed = db.get(AutomationBuild, uuid.UUID(first.json()["id"]))
            failed.status = "failed"
            failed.error_code = "build_failed"
            db.commit()

        second = client.post(f"/api/v1/live-sessions/{session['id']}/automation-builds",
                             headers=headers, json={"scope_item_ids": [item["id"]]})
        assert second.status_code == 202, second.text
        assert second.json()["id"] != first.json()["id"]
        assert second.json()["status"] == "queued"

        with SessionLocal() as db:
            rows = db.scalars(select(AutomationBuild).where(AutomationBuild.live_session_id == uuid.UUID(session["id"]))).all()
            assert len(rows) == 2
            assert {row.status for row in rows} == {"failed", "queued"}


@pytest.mark.parametrize("name,node,message", [
    ("missing_email", "Validate required fields", "Missing required fields: email"),
    ("unsupported_region", "Reject unsupported region", "Unsupported region"),
    ("crm_503", "Update mock CRM", "503"),
    ("unexpected_201", "Capture CRM receipt", "Unexpected CRM response status: 201"),
])
def test_rejection_verdict_requires_execution_and_expected_boundary(name, node, message):
    from app.analysis_worker import build_case_passed
    assert not build_case_passed(name, {"http_status": 503})
    result = {"execution_id": "fixture-execution", "execution_status": "error",
              "error_node": node, "error_message": message}
    assert build_case_passed(name, result)
    assert not build_case_passed(name, {**result, "error_node": "Wrong boundary"})


def test_withdrawal_during_execution_stops_next_dispatch(monkeypatch):
    from app.analysis_worker import process_automation_build
    from app.db import SessionLocal
    from app.models import AutomationBuild, ScopeItem
    calls = []
    with TestClient(app) as client:
        headers, session = account(client, "withdraw-build")
        client.post(f"/api/v1/live-sessions/{session['id']}/engineer-binding", headers=headers,
                    json={"external_participant_id": "synthetic-engineer"}).raise_for_status()
        lines = evidence_line(client, headers, session, "withdraw-evidence-1")
        item = client.post(f"/api/v1/live-sessions/{session['id']}/scope-items", headers=headers,
                           json={"title": "Lead routing", "body": "Route NA leads.", "evidence_line_ids": lines, "configuration": config()}).json()
        client.post(f"/api/v1/scope-items/{item['id']}/lock", headers=headers).raise_for_status()
        client.post(f"/api/v1/scope-items/{item['id']}/approve", headers=headers).raise_for_status()
        run = client.post(f"/api/v1/live-sessions/{session['id']}/automation-builds", headers=headers,
                          json={"scope_item_ids": [item['id']]}).json()

        class Transport:
            def __init__(self, _settings):
                pass

            async def import_workflow(self, _workflow):
                return "fixture-workflow"

            async def execute_case(self, *_args):
                calls.append("dispatched")
                with SessionLocal() as db:
                    scope = db.get(ScopeItem, uuid.UUID(item['id']))
                    scope.status = "rejected"
                    db.commit()
                return {"execution_id": "fixture-1", "execution_status": "success", "http_status": 200,
                        "response": {"accepted_status": 202, "receipt_id": "fixture-receipt"}}

        monkeypatch.setattr("app.n8n_client.N8nClient", Transport)
        asyncio.run(process_automation_build(uuid.UUID(run['id'])))
        assert calls == ["dispatched"]
        with SessionLocal() as db:
            saved = db.get(AutomationBuild, uuid.UUID(run['id']))
            assert saved.status == "outdated"
            assert list(saved.test_results) == ["valid_na"]
