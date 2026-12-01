"""PostgreSQL integration tests with rolled-back data and mocked media control API.

Real WebRTC is covered separately by Playwright; these tests do not claim media success.
"""
import json
import uuid
from types import SimpleNamespace

import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth import database
from app.config import get_settings
from app.db import engine
from app.main import app
from app.models import DevelopmentTask, TextAnalysisRun
from app.analysis_worker import _claim, process_run, recover_stale_runs, utcnow


@pytest.fixture
def scenario(monkeypatch):
    with engine.connect() as connection:
        transaction = connection.begin()
        db = Session(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
        app.dependency_overrides[database] = lambda: db
        settings = get_settings()
        monkeypatch.setattr(settings, "livekit_url", "ws://127.0.0.1:7880")
        monkeypatch.setattr(settings, "livekit_api_key", "testkey")
        monkeypatch.setattr(settings, "livekit_api_secret", "test-only-secret-" * 3)
        monkeypatch.setattr(settings, "agent_enabled", True)
        calls = []

        def media(service, method, request):
            calls.append((service, method, request))
            return SimpleNamespace(id="dispatch-test")

        monkeypatch.setattr("app.live_routes.call_media", media)
        monkeypatch.setattr("app.agent_routes.call_media", media)
        with TestClient(app) as owner, TestClient(app) as outsider:
            def register(client):
                result = client.post("/api/v1/auth/register", json={"email": f"{uuid.uuid4()}@example.com", "password": "test-only-secure-passphrase"})
                assert result.status_code == 201, result.text
                return {"Origin": "http://localhost:3000", "X-CSRF-Token": result.json()["csrf_token"]}

            headers = register(owner)
            outsider_headers = register(outsider)
            org = owner.post("/api/v1/organizations", headers=headers, json={"name": "Test team", "slug": f"test-{uuid.uuid4()}"}).json()
            project = owner.post(f"/api/v1/organizations/{org['id']}/projects", headers=headers, json={"name": "Private context", "slug": "test"}).json()
            meeting = owner.post(f"/api/v1/projects/{project['id']}/live-sessions", headers=headers).json()
            yield owner, outsider, headers, outsider_headers, meeting, calls, org, project
        app.dependency_overrides.pop(database)
        db.close()
        transaction.rollback()


def test_token_scope_and_real_room_control_contract(scenario):
    owner, _, headers, _, meeting, calls, _, _ = scenario
    route = f"/api/v1/live-sessions/{meeting['id']}"
    response = owner.post(route + "/join", headers={**headers, "X-LiveKit-Device-ID": "device-a"})
    assert response.status_code == 200, response.text
    claims = jwt.decode(response.json()["token"], get_settings().livekit_api_secret, algorithms=["HS256"], issuer="testkey")
    video = claims["video"]
    assert claims["sub"] == "user-" + owner.get("/api/v1/auth/me").json()["id"] + "-device-a"
    assert video["room"] == meeting["room_name"]
    assert video["roomJoin"] and video["canSubscribe"] and video["canPublish"]
    assert not video.get("roomAdmin") and not video["canPublishData"]
    assert set(video["canPublishSources"]) == {"camera", "microphone", "screen_share", "screen_share_audio"}
    assert 0 < claims["exp"] - claims["nbf"] <= 600
    assert owner.post(route + "/leave", headers={**headers, "X-LiveKit-Device-ID": "device-a"}).status_code == 204
    assert owner.post(route + "/join", headers={**headers, "X-LiveKit-Device-ID": "device-a"}).status_code == 200
    assert owner.post(route + "/end", headers=headers).status_code == 204
    assert owner.post(route + "/join", headers=headers).status_code == 409
    assert [call[1] for call in calls] == ["create_room", "remove_participant", "create_room", "delete_room"]


def test_same_user_devices_have_distinct_identities_and_leave_only_its_connection(scenario):
    owner, _, headers, _, meeting, calls, _, _ = scenario
    route = f"/api/v1/live-sessions/{meeting['id']}"
    first = owner.post(route + "/join", headers={**headers, "X-LiveKit-Device-ID": "chrome-a"})
    second = owner.post(route + "/join", headers={**headers, "X-LiveKit-Device-ID": "chrome-b"})
    assert first.status_code == second.status_code == 200
    first_claims = jwt.decode(first.json()["token"], get_settings().livekit_api_secret, algorithms=["HS256"], issuer="testkey")
    second_claims = jwt.decode(second.json()["token"], get_settings().livekit_api_secret, algorithms=["HS256"], issuer="testkey")
    assert first_claims["sub"] != second_claims["sub"]
    assert first.json()["session"]["room_name"] == second.json()["session"]["room_name"] == meeting["room_name"]
    assert owner.post(route + "/leave", headers={**headers, "X-LiveKit-Device-ID": "chrome-a"}).status_code == 204
    removal = calls[-1][2]
    assert removal.identity.endswith("chrome-a")
    assert owner.post(route + "/leave", headers={**headers, "X-LiveKit-Device-ID": "chrome-b"}).status_code == 204


def test_invalid_device_identity_is_rejected(scenario):
    owner, _, headers, _, meeting, _, _, _ = scenario
    response = owner.post(f"/api/v1/live-sessions/{meeting['id']}/join", headers={**headers, "X-LiveKit-Device-ID": "bad value"})
    assert response.status_code == 400
    assert owner.post(f"/api/v1/live-sessions/{meeting['id']}/join", headers={**headers, "X-LiveKit-Device-ID": "undefined"}).status_code == 400


def test_cross_tenant_denials_precede_media_and_csrf_is_required(scenario):
    owner, outsider, headers, other_headers, meeting, calls, _, project = scenario
    route = f"/api/v1/live-sessions/{meeting['id']}"
    for suffix in ("", "/events", "/artifacts", "/ai-agent"):
        assert outsider.get(route + suffix).status_code == 404
    for suffix in ("/join", "/leave", "/end", "/ai-agent"):
        assert outsider.post(route + suffix, headers=other_headers).status_code == 404
        assert owner.post(route + suffix).status_code == 403
    assert outsider.get(f"/api/v1/projects/{project['id']}/live-sessions").status_code == 404
    assert not calls
    # Refreshing CSRF in another tab must not invalidate existing forms.
    assert owner.get("/api/v1/auth/csrf").json()["csrf_token"] == headers["X-CSRF-Token"]


def test_media_failure_is_retryable_not_false_success(scenario, monkeypatch):
    owner, _, headers, _, meeting, _, _, _ = scenario
    route = f"/api/v1/live-sessions/{meeting['id']}"
    assert owner.post(route + "/join", headers=headers).status_code == 200

    def unavailable(*args):
        raise HTTPException(503, "LiveKit service unavailable")

    monkeypatch.setattr("app.live_routes.call_media", unavailable)
    assert owner.post(route + "/end", headers=headers).status_code == 503
    assert owner.get(route).json()["status"] == "active"


def test_agent_dispatch_scoped_context_heartbeat_and_end_revocation(scenario):
    owner, outsider, headers, _, meeting, calls, _, _ = scenario
    route = f"/api/v1/live-sessions/{meeting['id']}"
    assert owner.post(route + "/ai-agent", headers=headers).status_code == 409
    assert owner.post(route + "/join", headers=headers).status_code == 200
    result = owner.post(route + "/ai-agent", headers=headers)
    assert result.status_code == 202, result.text
    run = result.json()
    assert "credential" not in result.text and "credential_hash" not in result.text
    assert owner.post(route + "/ai-agent", headers=headers).json()["id"] == run["id"]
    assert len([c for c in calls if c[1] == "create_dispatch"]) == 1
    metadata = json.loads(calls[-1][2].metadata)
    assert metadata["participant_identity"].startswith("agent-")
    assert metadata["participant_identity"].endswith(run["id"])
    worker = {"Authorization": "Bearer " + metadata["credential"]}
    internal = f"/api/v1/internal/agent-runs/{run['id']}"
    assert outsider.get(internal + "/context").status_code == 401
    assert owner.get(internal + "/context", headers=worker).json()["project"]["name"] == "Private context"
    assert owner.post(internal + "/status", headers=worker, json={"status": "running", "metrics": {"session_seconds": 3}}).status_code == 204
    assert owner.get(route + "/ai-agent").json()["status"] == "running"
    assert owner.post(route + "/end", headers=headers).status_code == 204
    assert owner.get(internal + "/context", headers=worker).status_code == 403


def test_agent_proposal_is_draft_with_provenance_and_cannot_be_reused_after_end(scenario):
    owner, _, headers, _, meeting, calls, _, _ = scenario
    route = f"/api/v1/live-sessions/{meeting['id']}"
    assert owner.post(route + "/join", headers=headers).status_code == 200
    run = owner.post(route + "/ai-agent", headers=headers).json()
    metadata = json.loads(calls[-1][2].metadata)
    worker = {"Authorization": "Bearer " + metadata["credential"]}
    proposal = owner.post(f"/api/v1/internal/agent-runs/{run['id']}/proposals", headers=worker,
                         json={"title": "Support SSO", "rationale": "The client requested enterprise login.", "evidence": "Client statement"})
    assert proposal.status_code == 201, proposal.text
    artifacts = owner.get(route + "/artifacts").json()
    assert artifacts[0]["status"] == "proposed"
    assert artifacts[0]["body"]["provenance"]["source"] == "voice_agent"
    assert artifacts[0]["body"]["provenance"]["agent_run_id"] == run["id"]
    assert owner.post(route + "/end", headers=headers).status_code == 204
    assert owner.post(f"/api/v1/internal/agent-runs/{run['id']}/proposals", headers=worker,
                      json={"title": "Should fail", "rationale": "ended"}).status_code == 403


def test_agent_proposal_retry_is_idempotent(scenario):
    owner, _, headers, _, meeting, calls, _, _ = scenario
    route = f"/api/v1/live-sessions/{meeting['id']}"
    assert owner.post(route + "/join", headers=headers).status_code == 200
    run = owner.post(route + "/ai-agent", headers=headers).json()
    metadata = json.loads(calls[-1][2].metadata)
    worker = {"Authorization": "Bearer " + metadata["credential"]}
    payload = {"title": "Offline export", "rationale": "The client requested exports.", "evidence": "Client statement"}
    first = owner.post(f"/api/v1/internal/agent-runs/{run['id']}/proposals", headers=worker, json=payload)
    second = owner.post(f"/api/v1/internal/agent-runs/{run['id']}/proposals", headers=worker, json=payload)
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    assert len(owner.get(route + "/artifacts").json()) == 1


def test_client_can_join_but_cannot_create_end_or_dispatch(scenario):
    owner, client, headers, client_headers, meeting, _, org, project = scenario
    email = client.get("/api/v1/auth/me").json()["email"]
    assert owner.post(f"/api/v1/organizations/{org['id']}/members", headers=headers, json={"email": email, "role": "client"}).status_code == 201
    route = f"/api/v1/live-sessions/{meeting['id']}"
    assert client.post(route + "/join", headers=client_headers).status_code == 200
    assert client.post(route + "/end", headers=client_headers).status_code == 403
    assert client.post(route + "/ai-agent", headers=client_headers).status_code == 403
    assert client.post(f"/api/v1/projects/{project['id']}/live-sessions", headers=client_headers).status_code == 403


def test_text_analysis_is_session_scoped_and_does_not_create_agent_run(scenario, monkeypatch):
    owner, outsider, headers, outsider_headers, meeting, _, _, _ = scenario
    async def fake_analysis(*_args):
        return {"clarification_needed": True, "clarification_questions": ["Which users?"], "requirements": [], "decisions": []}
    monkeypatch.setattr("app.agent_routes.analyze_text", fake_analysis)
    route = f"/api/v1/live-sessions/{meeting['id']}/text-analysis"
    response = owner.post(route, headers=headers, json={"source_text": "Add access control.", "source_id": "notes-1"})
    assert response.status_code == 200, response.text
    assert response.json()["clarification_needed"] is True
    assert outsider.post(route, headers=outsider_headers, json={"source_text": "Private text"}).status_code == 404
    assert owner.get(f"/api/v1/live-sessions/{meeting['id']}/ai-agent").json()["status"] == "off"


def test_analysis_idempotency_conflict_and_persisted_result_is_authorized(scenario, monkeypatch):
    owner, outsider, headers, outsider_headers, meeting, _, _, _ = scenario
    calls = []
    async def fake_analysis(*_args):
        calls.append(1)
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [], "decisions": []}
    monkeypatch.setattr("app.agent_routes.analyze_text", fake_analysis)
    route = f"/api/v1/live-sessions/{meeting['id']}/text-analysis"
    first = owner.post(route, headers={**headers, "Idempotency-Key": "reliable-key"}, json={"source_text": "Export invoices."})
    repeated = owner.post(route, headers={**headers, "Idempotency-Key": "reliable-key"}, json={"source_text": "Export invoices."})
    conflict = owner.post(route, headers={**headers, "Idempotency-Key": "reliable-key"}, json={"source_text": "Delete invoices."})
    assert first.status_code == repeated.status_code == 200
    assert first.json()["id"] == repeated.json()["id"]
    assert len(calls) == 1
    assert conflict.status_code == 409
    run_id = first.json()["id"]
    assert owner.get(f"/api/v1/text-analysis-runs/{run_id}").json()["status"] == "succeeded"
    assert outsider.get(f"/api/v1/text-analysis-runs/{run_id}", headers=outsider_headers).status_code == 404


def _analysis_run(scenario, db):
    owner, _, _, _, meeting, _, org, project = scenario
    run = TextAnalysisRun(id=uuid.uuid4(), organization_id=uuid.UUID(org["id"]), project_id=uuid.UUID(project["id"]),
        live_session_id=uuid.UUID(meeting["id"]), requested_by_user_id=uuid.UUID(owner.get("/api/v1/auth/me").json()["id"]),
        idempotency_key=uuid.uuid4().hex, request_hash="a" * 64, request_payload={"source_text": "source", "source_id": None},
        provider="groq", model="test", prompt_version="test", schema_version="test", updated_at=utcnow())
    db.add(run); db.flush()
    return run


def test_worker_competing_claims_retry_budget_and_non_retryable_failure(scenario, monkeypatch):
    session = app.dependency_overrides[database]()
    run = _analysis_run(scenario, session)
    first = _claim(run.id, "worker-a", session)
    second = _claim(run.id, "worker-b", session)
    assert first is not None and second is None
    invalid = _analysis_run(scenario, session)
    import asyncio
    async def invalid_output(*_args):
        raise HTTPException(status_code=502, detail="malformed")
    asyncio.run(process_run(invalid.id, owner="worker-a", analyzer=invalid_output, db=session))
    session.refresh(invalid)
    assert invalid.status == "failed" and invalid.attempts == 1 and invalid.error_code == "provider_error"


def test_worker_transient_retry_exhaustion_lease_recovery_and_late_cancelled_result(scenario, monkeypatch):
    session = app.dependency_overrides[database]()
    class BorrowedSession:
        def __init__(self, value): self.value = value
        def __getattr__(self, name): return getattr(self.value, name)
        def close(self): pass
    monkeypatch.setattr("app.analysis_worker.SessionLocal", lambda: BorrowedSession(session))
    run = _analysis_run(scenario, session)
    async def transient(*_args):
        raise HTTPException(status_code=503, detail="temporary")
    import asyncio
    asyncio.run(process_run(run.id, owner="worker-a", analyzer=transient, db=session))
    session.refresh(run); assert run.status == "queued" and run.attempts == 1
    run.retry_after_at = utcnow(); session.commit()
    asyncio.run(process_run(run.id, owner="worker-a", analyzer=transient, db=session))
    session.refresh(run); run.retry_after_at = utcnow(); session.commit()
    asyncio.run(process_run(run.id, owner="worker-a", analyzer=transient, db=session))
    session.refresh(run); assert run.status == "failed" and run.attempts == 3
    recovered = _analysis_run(scenario, session)
    _claim(recovered.id, "crashed-worker", session)
    recovered.lease_expires_at = utcnow().replace(year=utcnow().year - 1)
    session.commit()
    assert recover_stale_runs() == 1
    session.refresh(recovered); assert recovered.status == "queued" and recovered.lease_owner is None
    cancelled = _analysis_run(scenario, session)
    async def late(*_args):
        cancelled.status = "cancelled"; cancelled.updated_at = utcnow(); session.commit()
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [], "decisions": []}
    asyncio.run(process_run(cancelled.id, owner="worker-a", analyzer=late, db=session))
    session.refresh(cancelled); assert cancelled.status == "cancelled" and cancelled.result is None
    session.rollback()




def test_artifact_detail_approval_is_authorized_idempotent_and_audited(scenario):
    owner, outsider, headers, outsider_headers, meeting, calls, org, _ = scenario
    route = f"/api/v1/live-sessions/{meeting['id']}"
    body = {"statement": "Defer vendor selection.", "kind": "deferred", "evidence": [{"excerpt": "We agreed to postpone selecting a vendor.", "source_id": "notes-1"}], "provenance": {"source": "text_analysis", "kind": "deferred", "source_id": "notes-1"}}
    created = owner.post(route + "/artifacts", headers=headers, json={"artifact_type": "decision", "title": "Vendor selection", "body": body})
    assert created.status_code == 201
    artifact_id = created.json()["id"]
    assert owner.get(f"/api/v1/artifacts/{artifact_id}").json()["body"] == body
    assert outsider.get(f"/api/v1/artifacts/{artifact_id}").status_code == 404
    assert outsider.post(f"/api/v1/artifacts/{artifact_id}/approve", headers=outsider_headers).status_code == 404
    approved = owner.post(f"/api/v1/artifacts/{artifact_id}/approve", headers=headers)
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["body"] == body
    events = owner.get(route + "/events").json()
    approval_events = [item for item in events if item["type"] == "artifact.approved"]
    assert len(approval_events) == 1
    repeated = owner.post(f"/api/v1/artifacts/{artifact_id}/approve", headers=headers)
    assert repeated.status_code == 200
    assert len([item for item in owner.get(route + "/events").json() if item["type"] == "artifact.approved"]) == 1
    assert not [call for call in calls if call[1] == "create_dispatch"]


def test_retrying_identical_save_after_approval_returns_original_artifact(scenario):
    owner, _, headers, _, meeting, _, _, _ = scenario
    route = f"/api/v1/live-sessions/{meeting['id']}/artifacts"
    body = {"statement": "Staff must use SSO.", "evidence": [{"excerpt": "Staff must use SSO.", "source_id": None}], "provenance": {"source": "text_analysis", "source_id": None}}
    first = owner.post(route, headers=headers, json={"artifact_type": "requirement", "title": "Staff SSO requirement", "body": body})
    assert first.status_code == 201
    artifact_id = first.json()["id"]
    assert owner.post(f"/api/v1/artifacts/{artifact_id}/approve", headers=headers).status_code == 200
    repeated = owner.post(route, headers=headers, json={"artifact_type": "requirement", "title": "Staff SSO requirement", "body": body})
    assert repeated.status_code == 201
    assert repeated.json()["id"] == artifact_id
    assert repeated.json()["status"] == "approved"
    assert len([item for item in owner.get(route).json() if item["title"] == "Staff SSO requirement"]) == 1


def test_same_org_non_admin_cannot_approve_artifact(scenario):
    owner, client, headers, client_headers, meeting, _, org, _ = scenario
    email = client.get("/api/v1/auth/me").json()["email"]
    assert owner.post(f"/api/v1/organizations/{org['id']}/members", headers=headers, json={"email": email, "role": "engineer"}).status_code == 201
    artifact = owner.post(f"/api/v1/live-sessions/{meeting['id']}/artifacts", headers=headers, json={"artifact_type": "requirement", "title": "Review needed", "body": {}}).json()
    assert client.post(f"/api/v1/artifacts/{artifact['id']}/approve", headers=client_headers).status_code == 403


def test_approved_requirement_creates_reviewable_idempotent_task_and_handoff(scenario):
    owner, _, headers, _, meeting, calls, _, _ = scenario
    route = f"/api/v1/live-sessions/{meeting['id']}"
    body = {"statement": "Support SSO for administrators.", "suggested_acceptance_criteria": ["Admin can sign in with SSO"], "evidence": [{"excerpt": "The client requires SSO.", "source_id": "notes-1"}], "provenance": {"source": "text_analysis", "source_id": "notes-1"}}
    artifact = owner.post(route + "/artifacts", headers=headers, json={"artifact_type": "requirement", "title": "Admin SSO", "body": body}).json()
    assert owner.post(f"/api/v1/artifacts/{artifact['id']}/approve", headers=headers).status_code == 200
    created = owner.post(f"/api/v1/artifacts/{artifact['id']}/development-task", headers=headers)
    assert created.status_code == 201, created.text
    task = created.json()
    assert task["status"] == "draft"
    assert task["requirement_snapshot"]["approved_by_user_id"] == owner.get("/api/v1/auth/me").json()["id"]
    repeated = owner.post(f"/api/v1/artifacts/{artifact['id']}/development-task", headers=headers)
    assert repeated.json()["id"] == task["id"]
    assert owner.get(f"/api/v1/development-tasks/{task['id']}").json()["requirement_snapshot"] == task["requirement_snapshot"]
    assert owner.get(f"/api/v1/projects/{meeting['project_id']}/development-tasks").status_code == 200
    assert owner.get(f"/api/v1/development-tasks/{task['id']}/handoff").status_code == 409
    criteria = owner.post(f"/api/v1/development-tasks/{task['id']}/acceptance-criteria", headers=headers, json={"criteria": ["An authorized admin completes SSO login."]})
    assert criteria.status_code == 200 and criteria.json()["status"] == "ready"
    handoff = owner.get(f"/api/v1/development-tasks/{task['id']}/handoff")
    assert handoff.status_code == 200
    assert str(task["id"]) in handoff.json()["markdown"]
    assert "An authorized admin completes SSO login." in handoff.json()["markdown"]
    assert "The client requires SSO." in handoff.json()["markdown"]
    assert "standard requirement" not in handoff.json()["markdown"]
    assert not [call for call in calls if call[1] == "create_dispatch"]


def test_task_creation_rejects_proposed_and_decision_artifacts(scenario):
    owner, _, headers, _, meeting, _, _, _ = scenario
    route = f"/api/v1/live-sessions/{meeting['id']}"
    proposed = owner.post(route + "/artifacts", headers=headers, json={"artifact_type": "requirement", "title": "Not approved", "body": {}}).json()
    assert owner.post(f"/api/v1/artifacts/{proposed['id']}/development-task", headers=headers).status_code == 409
    decision = owner.post(route + "/artifacts", headers=headers, json={"artifact_type": "decision", "title": "Scope exclusion", "body": {}}).json()
    assert owner.post(f"/api/v1/artifacts/{decision['id']}/approve", headers=headers).status_code == 200
    assert owner.post(f"/api/v1/artifacts/{decision['id']}/development-task", headers=headers).status_code == 409


def test_existing_placeholder_task_uses_snapshot_scope_and_missing_scope_blocks_handoff(scenario):
    owner, _, headers, _, meeting, _, _, _ = scenario
    route = f"/api/v1/live-sessions/{meeting['id']}"
    artifact = owner.post(route + "/artifacts", headers=headers, json={"artifact_type": "requirement", "title": "Snapshot scope", "body": {"statement": "Only export approved records.", "scope_constraints": ["Do not export pending records."], "evidence": []}}).json()
    owner.post(f"/api/v1/artifacts/{artifact['id']}/approve", headers=headers)
    task = owner.post(f"/api/v1/artifacts/{artifact['id']}/development-task", headers=headers).json()
    owner.post(f"/api/v1/development-tasks/{task['id']}/acceptance-criteria", headers=headers, json={"criteria": ["Export is limited to approved records."]})
    db = app.dependency_overrides[database]()
    stored = db.get(DevelopmentTask, uuid.UUID(task["id"]))
    stored.scope = {"decision_kind": "standard requirement"}
    db.commit()
    snapshot_before = stored.requirement_snapshot
    handoff = owner.get(f"/api/v1/development-tasks/{task['id']}/handoff")
    assert handoff.status_code == 200
    assert "Do not export pending records." in handoff.json()["markdown"]
    db.refresh(stored)
    assert stored.scope == {"decision_kind": "standard requirement"}
    assert stored.requirement_snapshot == snapshot_before and stored.status == "ready"
    assert "Only export approved records." in handoff.json()["markdown"]
    assert "standard requirement" not in handoff.json()["markdown"]

    missing = owner.post(route + "/artifacts", headers=headers, json={"artifact_type": "requirement", "title": "Missing statement", "body": {}}).json()
    owner.post(f"/api/v1/artifacts/{missing['id']}/approve", headers=headers)
    missing_task = owner.post(f"/api/v1/artifacts/{missing['id']}/development-task", headers=headers).json()
    owner.post(f"/api/v1/development-tasks/{missing_task['id']}/acceptance-criteria", headers=headers, json={"criteria": ["A reviewer confirms the scope."]})
    blocked = owner.get(f"/api/v1/development-tasks/{missing_task['id']}/handoff")
    assert blocked.status_code == 409
    assert "statement is missing" in blocked.json()["detail"]


def test_voice_status_is_explicitly_disabled_without_blocking_session(scenario, monkeypatch):
    owner, _, _, _, meeting, _, _, _ = scenario
    monkeypatch.setattr(get_settings(), "agent_enabled", False)
    response = owner.get(f"/api/v1/live-sessions/{meeting['id']}/ai-agent")
    assert response.status_code == 200
    assert response.json()["status"] == "disabled"


def test_approved_automation_exports_and_records_controlled_execution(scenario):
    owner, outsider, headers, outsider_headers, meeting, _, _, _ = scenario
    spec = {
        "name": "Inbound lead routing", "trigger": {"type": "webhook", "event": "inbound_lead"},
        "systems": [{"name": "Mock CRM", "kind": "mock_crm", "url": "http://127.0.0.1:8011/api/v1/mock-crm/updates"}],
        "required_fields": ["name", "email", "region"],
        "field_mappings": [{"source": "email", "target": "lead.email"}],
        "routing_rules": [{"region": "NA", "queue": "north-america"}],
        "actions": [{"type": "http_request", "system": "Mock CRM", "method": "POST"}],
        "failure_behavior": "Record the failure and stop.", "missing_details": [],
        "evidence": [{"excerpt": "Inbound lead routing", "source_id": "notes-1"}],
    }
    body = {"statement": "Route inbound leads to the mock CRM.", "automation_spec": spec,
            "evidence": [{"excerpt": "Inbound lead routing", "source_id": "notes-1"}],
            "provenance": {"source": "text_analysis", "source_id": "notes-1"}}
    missing_endpoint = owner.post(f"/api/v1/live-sessions/{meeting['id']}/artifacts", headers=headers,
                                  json={"artifact_type": "requirement", "title": "Missing CRM endpoint", "body": {"statement": "Route leads", "automation_spec": {**spec, "systems": [{"name": "Mock CRM", "kind": "mock_crm"}]}}})
    assert missing_endpoint.status_code == 201
    assert owner.post(f"/api/v1/artifacts/{missing_endpoint.json()['id']}/approve", headers=headers).status_code == 409
    created = owner.post(f"/api/v1/live-sessions/{meeting['id']}/artifacts", headers=headers,
                         json={"artifact_type": "requirement", "title": "Inbound lead automation", "body": body})
    assert created.status_code == 201
    artifact_id = created.json()["id"]
    assert owner.get(f"/api/v1/artifacts/{artifact_id}/automation-export").status_code == 409
    assert owner.post(f"/api/v1/artifacts/{artifact_id}/approve", headers=headers).status_code == 200
    exported = owner.get(f"/api/v1/artifacts/{artifact_id}/automation-export")
    assert exported.status_code == 200 and exported.json()["platform"] == "n8n"
    assert exported.json()["workflow"]["meta"]["credentials_required"] is False
    assert exported.json()["workflow"]["meta"]["experimental_n8n_export"] is True
    # n8n webhook payloads arrive under $json.body; keep this regression
    # alongside the export contract so validation cannot regress to $json.
    validation_code = exported.json()["workflow"]["nodes"][1]["parameters"]["jsCode"]
    assert "$json.body" in validation_code
    assert "typeof $json.body === 'object'" in validation_code
    assert outsider.get(f"/api/v1/artifacts/{artifact_id}/automation-export", headers=outsider_headers).status_code == 404
    valid = owner.post(f"/api/v1/artifacts/{artifact_id}/automation-executions", headers=headers,
                       json={"lead": {"name": "Ada", "email": "ada@example.com", "region": "NA"}})
    assert valid.status_code == 201 and valid.json()["status"] == "succeeded"
    assert valid.json()["approved_spec_hash"] == exported.json()["workflow"]["meta"]["approved_spec_hash"]
    assert owner.get(f"/api/v1/automation-executions/{valid.json()['id']}").json()["mock_crm"] is True
    missing = owner.post(f"/api/v1/artifacts/{artifact_id}/automation-executions", headers=headers,
                         json={"lead": {"name": "Ada", "region": "NA"}})
    assert missing.json()["failure_code"] == "missing_required_fields"
    failed = owner.post(f"/api/v1/artifacts/{artifact_id}/automation-executions", headers=headers,
                        json={"lead": {"name": "Ada", "email": "ada@example.com", "region": "NA", "simulate_crm_failure": True}})
    assert failed.json()["failure_code"] == "mock_crm_unavailable"
