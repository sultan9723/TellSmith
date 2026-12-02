"""Approval of a locked scope item, and what must not be approvable.

Follows the suite's existing convention: real PostgreSQL from DATABASE_URL, no
rollback wrapper, isolated by uuid-suffixed emails and slugs.
"""

import uuid
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.models import TextAnalysisRun

ORIGIN = "http://localhost:3000"
PASSWORD = "correct-horse-battery-staple"


def _account(client: TestClient, prefix: str):
    auth = client.post("/api/v1/auth/register", json={"email": f"{prefix}-{uuid.uuid4().hex}@example.com", "password": PASSWORD}).json()
    headers = {"Origin": ORIGIN, "X-CSRF-Token": auth["csrf_token"]}
    org = client.post("/api/v1/organizations", json={"name": f"Org {prefix}", "slug": f"org-{uuid.uuid4().hex[:12]}"}, headers=headers).json()
    project = client.post(f"/api/v1/organizations/{org['id']}/projects", json={"name": "Approve", "slug": f"approve-{uuid.uuid4().hex[:8]}"}, headers=headers).json()
    session = client.post(f"/api/v1/projects/{project['id']}/live-sessions", headers=headers).json()
    return headers, org, project, session


def _bind_engineer(client: TestClient, headers: dict, session: dict, device: str = "approve-device") -> str:
    participant = client.post(f"/api/v1/live-sessions/{session['id']}/join", headers={**headers, "X-LiveKit-Device-ID": device}).json()["participant_id"]
    assert client.post(f"/api/v1/live-sessions/{session['id']}/engineer-binding", json={"participant_id": participant}, headers=headers).status_code == 200
    return participant


def _line(client: TestClient, headers: dict, session: dict, line_id: str, text: str) -> None:
    response = client.post(f"/api/v1/live-sessions/{session['id']}/transcript-lines", json={
        "line_id": line_id, "speaker_external_participant_id": "client-1",
        "occurred_at": datetime.now(timezone.utc).isoformat(), "text": text,
    }, headers=headers)
    assert response.status_code == 201, response.text


def _event_types(client: TestClient, session: dict) -> list[str]:
    return [entry["type"] for entry in client.get(f"/api/v1/live-sessions/{session['id']}/events").json()]


def _config():
    return {"automation_pattern": "lead_validation_routing", "name": "Lead routing", "trigger": {"type": "webhook"},
            "systems": [{"name": "mock-crm", "kind": "crm", "url": "http://mock-crm:8080/v1/updates"}],
            "required_fields": ["name", "email", "region"],
            "field_mappings": [{"source": "name", "target": "name"}, {"source": "email", "target": "email"}, {"source": "region", "target": "region"}],
            "routing_rules": [{"condition": 'region == "NA"', "action": "route to north-america"}],
            "actions": [{"type": "http_post", "method": "POST", "system": "mock-crm"}],
            "failure_behavior": "Reject unsupported regions and require HTTP 202.",
            "evidence": [{"excerpt": "Route NA leads to north-america and reject unsupported regions.", "source_id": "scope-1"}], "missing_details": []}


def test_locked_item_approves_once_and_records_the_attestation(monkeypatch):
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(livekit_url="http://livekit", livekit_api_key="test-livekit-key", livekit_api_secret="test-only-livekit-secret-1234567890"))
    monkeypatch.setattr("app.live_routes.call_media", lambda *args, **kwargs: None)
    with TestClient(app) as client:
        headers, _, _, session = _account(client, "approve")
        _bind_engineer(client, headers, session)
        _line(client, headers, session, "approve-1", "Route NA leads to north-america.")
        item = client.post(f"/api/v1/live-sessions/{session['id']}/scope-items", json={
            "title": "Regional routing", "body": "Route NA leads to north-america.", "evidence_line_ids": ["approve-1"], "configuration": _config(),
        }, headers=headers).json()
        me = client.get("/api/v1/auth/me").json()["id"]

        assert client.post(f"/api/v1/scope-items/{item['id']}/lock", headers=headers).status_code == 200
        approved = client.post(f"/api/v1/scope-items/{item['id']}/approve", headers=headers)
        assert approved.status_code == 200, approved.text
        body = approved.json()
        assert body["status"] == "approved"
        assert body["approved_by_user_id"] == me
        assert body["approved_at"] is not None

        # Idempotent: a double click in a live call must not record a second attestation.
        again = client.post(f"/api/v1/scope-items/{item['id']}/approve", headers=headers)
        assert again.status_code == 200
        assert again.json()["approved_at"] == body["approved_at"]
        assert _event_types(client, session).count("scope.item.approved") == 1


def test_approving_a_proposed_item_locks_its_wording_in_one_action(monkeypatch):
    """Approve is the single engineer action: it locks the wording and selects for build.

    This supersedes the earlier locked-then-approved two-step. Locking still
    happens, but it is a consequence of approving rather than a separate click.
    """
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(livekit_url="http://livekit", livekit_api_key="test-livekit-key", livekit_api_secret="test-only-livekit-secret-1234567890"))
    monkeypatch.setattr("app.live_routes.call_media", lambda *args, **kwargs: None)
    with TestClient(app) as client:
        headers, _, _, session = _account(client, "approve-state")
        _bind_engineer(client, headers, session)
        _line(client, headers, session, "state-1", "Route NA leads to north-america.")
        proposed = client.post(f"/api/v1/live-sessions/{session['id']}/scope-items", json={
            "title": "Still proposed", "body": "Route NA leads.", "evidence_line_ids": ["state-1"], "configuration": _config(),
        }, headers=headers).json()
        assert proposed["status"] == "proposed"

        approved = client.post(f"/api/v1/scope-items/{proposed['id']}/approve", headers=headers)
        assert approved.status_code == 200, approved.text
        body = approved.json()
        assert body["status"] == "approved"
        # The wording is still pinned, so the build snapshot has something immutable.
        assert body["locked_at"] is not None and body["locked_by_user_id"] is not None


def test_rejected_items_cannot_be_approved(monkeypatch):
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(livekit_url="http://livekit", livekit_api_key="test-livekit-key", livekit_api_secret="test-only-livekit-secret-1234567890"))
    monkeypatch.setattr("app.live_routes.call_media", lambda *args, **kwargs: None)
    with TestClient(app) as client:
        headers, _, _, session = _account(client, "approve-rejected")
        _bind_engineer(client, headers, session)
        _line(client, headers, session, "rejected-1", "Route NA leads to north-america.")
        item = client.post(f"/api/v1/live-sessions/{session['id']}/scope-items", json={
            "title": "Dropped requirement", "body": "Route NA leads.", "evidence_line_ids": ["rejected-1"],
        }, headers=headers).json()

        assert client.post(f"/api/v1/scope-items/{item['id']}/reject", headers=headers).status_code == 200
        rejected = client.post(f"/api/v1/scope-items/{item['id']}/approve", headers=headers)
        assert rejected.status_code == 409
        assert "re-proposed" in rejected.json()["detail"]
        assert "scope.item.approved" not in _event_types(client, session)


def test_locked_question_item_is_refused_as_not_buildable(monkeypatch):
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(livekit_url="http://livekit", livekit_api_key="test-livekit-key", livekit_api_secret="test-only-livekit-secret-1234567890"))
    monkeypatch.setattr("app.live_routes.call_media", lambda *args, **kwargs: None)
    with TestClient(app) as client:
        headers, _, _, session = _account(client, "approve-question")
        _bind_engineer(client, headers, session, device="question-device")
        item = client.post(f"/api/v1/live-sessions/{session['id']}/scope-items", headers=headers,
                           json={"kind": "question", "title": "Open question", "body": "What are we discussing?"}).json()
        assert client.post(f"/api/v1/scope-items/{item['id']}/lock", headers=headers).status_code == 200
        refused = client.post(f"/api/v1/scope-items/{item['id']}/approve", headers=headers)
        assert refused.status_code == 409
        assert "cannot approve this item" in refused.json()["detail"].lower()


def test_needs_evidence_item_cannot_be_approved(monkeypatch):
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(groq_model="test-model", groq_api_key="test-key"))

    async def fake_process(run_id, analyzer=None, db=None, **_kwargs):
        run = db.get(TextAnalysisRun, run_id)
        run.status = "succeeded"
        run.attempts = 1
        # The cited excerpt is not in the transcript, so it cannot be resolved.
        run.result = {"clarification_needed": False, "clarification_questions": [], "decisions": [], "automation_spec": None,
                      "requirements": [{"title": "Unverifiable routing rule", "statement": "Route leads by a rule nobody said.",
                                        "evidence": [{"excerpt": "A sentence that was never spoken in this call."}]}]}
        db.commit()

    monkeypatch.setattr("app.live_routes.process_run", fake_process)
    with TestClient(app) as client:
        headers, _, _, session = _account(client, "approve-evidence")
        _line(client, headers, session, "evidence-1", "Route NA leads to north-america.")
        assert client.post(f"/api/v1/live-sessions/{session['id']}/scope-extraction", headers=headers).status_code == 200
        items = client.get(f"/api/v1/live-sessions/{session['id']}/scope-items").json()
        flagged = next(item for item in items if item["status"] == "needs_evidence")

        _bind_engineer(client, headers, session, device="evidence-device")
        refused = client.post(f"/api/v1/scope-items/{flagged['id']}/approve", headers=headers)
        assert refused.status_code == 409
        assert "evidence" in refused.json()["detail"].lower()
        assert "scope.item.approved" not in _event_types(client, session)


def test_only_the_bound_engineer_can_approve(monkeypatch):
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(livekit_url="http://livekit", livekit_api_key="test-livekit-key", livekit_api_secret="test-only-livekit-secret-1234567890"))
    monkeypatch.setattr("app.live_routes.call_media", lambda *args, **kwargs: None)
    with TestClient(app) as engineer, TestClient(app) as other:
        headers, org, _, session = _account(engineer, "approve-engineer")
        _bind_engineer(engineer, headers, session)
        _line(engineer, headers, session, "authz-1", "Route NA leads to north-america.")
        item = engineer.post(f"/api/v1/live-sessions/{session['id']}/scope-items", json={
            "title": "Regional routing", "body": "Route NA leads.", "evidence_line_ids": ["authz-1"],
        }, headers=headers).json()
        assert engineer.post(f"/api/v1/scope-items/{item['id']}/lock", headers=headers).status_code == 200

        invited = other.post("/api/v1/auth/register", json={"email": f"other-{uuid.uuid4().hex}@example.com", "password": PASSWORD}).json()
        other_headers = {"Origin": ORIGIN, "X-CSRF-Token": invited["csrf_token"]}
        member = engineer.post(f"/api/v1/organizations/{org['id']}/members", json={"email": invited["user"]["email"], "role": "engineer"}, headers=headers)
        assert member.status_code == 201, member.text

        refused = other.post(f"/api/v1/scope-items/{item['id']}/approve", headers=other_headers)
        assert refused.status_code == 403
        assert engineer.get(f"/api/v1/live-sessions/{session['id']}/scope-items").json()[0]["status"] == "locked"


def test_approved_item_still_authorizes_a_build(monkeypatch):
    """Approval must not drop an item out of the build preconditions."""
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(livekit_url="http://livekit", livekit_api_key="test-livekit-key", livekit_api_secret="test-only-livekit-secret-1234567890"))
    with TestClient(app) as client:
        headers, _, _, session = _account(client, "approve-build")
        # The compiled spec cites server-resolved transcript spans, so a buildable
        # item needs real evidence rather than configuration["evidence"] alone.
        _line(client, headers, session, "build-evidence-1", "Route NA leads to north-america and reject unsupported regions.")
        item = client.post(f"/api/v1/live-sessions/{session['id']}/scope-items", headers=headers,
                           json={"title": "Lead routing", "body": "Route NA leads.",
                                 "evidence_line_ids": ["build-evidence-1"], "configuration": _config()}).json()
        _bind_engineer(client, headers, session, device="approve-build-device")
        assert client.post(f"/api/v1/scope-items/{item['id']}/approve", headers=headers).status_code == 200
        build = client.post(f"/api/v1/live-sessions/{session['id']}/automation-builds", headers=headers, json={"scope_item_ids": [item["id"]]})
        assert build.status_code == 202, build.text


def test_compiled_spec_endpoint_previews_the_build_and_lists_unmapped(monkeypatch):
    """The build column reads this: what compiles, what blocks, what did not map."""
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(livekit_url="http://livekit", livekit_api_key="test-livekit-key", livekit_api_secret="test-only-livekit-secret-1234567890"))
    monkeypatch.setattr("app.live_routes.call_media", lambda *args, **kwargs: None)
    with TestClient(app) as client:
        headers, _, _, session = _account(client, "compiled-spec")
        _bind_engineer(client, headers, session, device="compiled-device")
        _line(client, headers, session, "spec-1", "Route NA leads to north-america and reject unsupported regions.")
        _line(client, headers, session, "spec-2", "Inbound leads are lost before anyone responds.")

        empty = client.get(f"/api/v1/live-sessions/{session['id']}/compiled-spec").json()
        assert empty["approved_count"] == 0 and empty["ready"] is False and empty["specification"] is None

        mapped = client.post(f"/api/v1/live-sessions/{session['id']}/scope-items", headers=headers,
                             json={"title": "Lead routing", "body": "Route NA leads.",
                                   "evidence_line_ids": ["spec-1"], "configuration": _config()}).json()
        plain = client.post(f"/api/v1/live-sessions/{session['id']}/scope-items", headers=headers,
                            json={"title": "Respond the same morning", "body": "Leads are lost.",
                                  "evidence_line_ids": ["spec-2"]}).json()
        for item in (mapped, plain):
            assert client.post(f"/api/v1/scope-items/{item['id']}/approve", headers=headers).status_code == 200

        body = client.get(f"/api/v1/live-sessions/{session['id']}/compiled-spec").json()
        assert body["approved_count"] == 2
        assert body["ready"] is True and body["missing"] == []
        spec = body["specification"]
        # Every typed element traces back to an approved item and a transcript line.
        assert spec["trigger"][0]["source_scope_item_ids"] == [mapped["id"]]
        assert spec["trigger"][0]["evidence_line_ids"] == ["spec-1"]
        assert spec["conditions"][0]["evidence_line_ids"] == ["spec-1"]
        assert {field["name"] for field in spec["fields"]} >= {"name", "email", "region"}
        # The plain requirement is reported, not silently dropped.
        assert [entry["source_scope_item_ids"] for entry in body["unmapped"]] == [[plain["id"]]]
        assert body["unmapped"][0]["title"] == "Respond the same morning"

        # And the build actually queues from that compile.
        build = client.post(f"/api/v1/live-sessions/{session['id']}/automation-builds", headers=headers,
                            json={"scope_item_ids": [mapped["id"], plain["id"]]})
        assert build.status_code == 202, build.text
        assert build.json()["specification"]["unmapped"][0]["title"] == "Respond the same morning"
