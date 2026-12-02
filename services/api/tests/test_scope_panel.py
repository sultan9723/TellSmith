import asyncio
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.db import SessionLocal
from app.analysis_worker import process_run, recover_scope_materialization
from app.main import app
from app.live_routes import _withdrawals
from app.models import ScopeExtractionState, ScopeItem, TextAnalysisRun, TranscriptLine

ORIGIN = "http://localhost:3000"
PASSWORD = "correct-horse-battery-staple"


def test_failed_scope_retry_materializes_with_stale_active_pointer(monkeypatch):
    """Reproduce the seeded session's failed-parent pointer through the API."""
    from fastapi import HTTPException

    async def fail(*_args):
        raise HTTPException(502, "Groq evidence semantic validation failed (requirements[0])")

    async def succeed(*_args):
        return {"requirements": [{"title": "Route inbound leads", "statement": "Route inbound leads by region.",
                "item_kind": "requirement", "evidence": [{"excerpt": "Route inbound leads by region."}]}],
                "decisions": [], "clarification_questions": [], "automation_spec": None}

    monkeypatch.setattr("app.live_routes.analyze_text", fail)
    monkeypatch.setattr("app.agent_routes.analyze_text", succeed)
    with TestClient(app) as client:
        headers, session = _account(client, "failed-scope-retry")
        response = client.post(f"/api/v1/live-sessions/{session['id']}/transcript-lines", headers=headers,
            json={"line_id": "retry-1", "speaker_external_participant_id": "client-1",
                  "occurred_at": datetime.now(timezone.utc).isoformat(), "text": "Route inbound leads by region."})
        assert response.status_code == 201
        failed = client.post(f"/api/v1/live-sessions/{session['id']}/scope-extraction", headers=headers).json()
        assert failed["status"] == "failed"
        parent_id = uuid.UUID(failed["run_id"])
        with SessionLocal() as db:
            state = db.get(ScopeExtractionState, uuid.UUID(session["id"]))
            state.active_run_id = parent_id  # Exact historical shape; test session only.
            db.commit()
        retried = client.post(f"/api/v1/text-analysis-runs/{parent_id}/retry", headers=headers)
        assert retried.status_code == 202, retried.text
        assert retried.json()["status"] == "succeeded", retried.text
        items = client.get(f"/api/v1/live-sessions/{session['id']}/scope-items").json()
        assert len(items) == 1
        assert items[0]["status"] == "proposed"
        with SessionLocal() as db:
            assert db.get(TextAnalysisRun, parent_id).status == "failed"
            state = db.get(ScopeExtractionState, uuid.UUID(session["id"]))
            assert state.active_run_id is None
            assert state.last_processed_line_id == "retry-1"


def _account(client: TestClient, prefix: str):
    auth = client.post("/api/v1/auth/register", json={"email": f"{prefix}-{uuid.uuid4().hex}@example.com", "password": PASSWORD}).json()
    headers = {"Origin": ORIGIN, "X-CSRF-Token": auth["csrf_token"]}
    org = client.post("/api/v1/organizations", json={"name": f"Org {prefix}", "slug": f"org-{uuid.uuid4().hex[:12]}"}, headers=headers).json()
    project = client.post(f"/api/v1/organizations/{org['id']}/projects", json={"name": "Scope", "slug": f"scope-{uuid.uuid4().hex[:8]}"}, headers=headers).json()
    session = client.post(f"/api/v1/projects/{project['id']}/live-sessions", headers=headers).json()
    return headers, session


def test_scope_items_preserve_evidence_and_replay_tombstones(monkeypatch):
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(livekit_url="http://livekit", livekit_api_key="test-livekit-key", livekit_api_secret="test-only-livekit-secret-1234567890"))
    monkeypatch.setattr("app.live_routes.call_media", lambda *args, **kwargs: None)
    with TestClient(app) as client:
        headers, session = _account(client, "scope")
        joined = client.post(f"/api/v1/live-sessions/{session['id']}/join", headers={**headers, "X-LiveKit-Device-ID": "device-a"})
        assert joined.status_code == 200, joined.text
        participant_id = joined.json()["participant_id"]
        bound = client.post(f"/api/v1/live-sessions/{session['id']}/engineer-binding", json={"participant_id": participant_id}, headers=headers)
        assert bound.status_code == 200, bound.text
        line = client.post(f"/api/v1/live-sessions/{session['id']}/transcript-lines", json={
            "line_id": "line-1", "speaker_participant_id": participant_id,
            "occurred_at": datetime.now(timezone.utc).isoformat(), "text": "We need regional routing.",
        }, headers=headers)
        assert line.status_code == 201
        duplicate = client.post(f"/api/v1/live-sessions/{session['id']}/transcript-lines", json={
            "line_id": "line-1", "speaker_participant_id": participant_id,
            "occurred_at": datetime.now(timezone.utc).isoformat(), "text": "changed duplicate",
        }, headers=headers)
        assert duplicate.status_code == 201
        assert duplicate.json()["text"] == "We need regional routing."
        item = client.post(f"/api/v1/live-sessions/{session['id']}/scope-items", json={
            "title": "Regional routing", "body": "Route by region", "evidence_line_ids": ["line-1"],
        }, headers=headers)
        assert item.status_code == 201
        assert item.json()["evidence"][0]["excerpt"] == "We need regional routing."
        locked = client.post(f"/api/v1/scope-items/{item.json()['id']}/lock", headers=headers)
        assert locked.status_code == 200
        assert locked.json()["status"] == "locked"
        assert client.post(f"/api/v1/scope-items/{item.json()['id']}/reject", headers=headers).status_code == 409


def test_transcript_line_is_immutable_evidence_after_first_acceptance(monkeypatch):
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(livekit_url=None, livekit_api_key=None, livekit_api_secret=None))
    with TestClient(app) as client:
        headers, session = _account(client, "immutable-transcript")
        first = client.post(f"/api/v1/live-sessions/{session['id']}/transcript-lines", json={
            "line_id": "revised-before-submit", "speaker_external_participant_id": "zoom-user-1",
            "occurred_at": "2026-11-26T12:00:00Z", "text": "The finalized sentence is the evidence.",
            "source": "synthetic-paced-scope-replay",
        }, headers=headers)
        assert first.status_code == 201
        replay = client.post(f"/api/v1/live-sessions/{session['id']}/transcript-lines", json={
            "line_id": "revised-before-submit", "speaker_external_participant_id": "zoom-user-2",
            "occurred_at": "2026-11-26T12:00:01Z", "text": "A later revision must not overwrite it.",
        }, headers=headers)
        assert replay.status_code == 201
        stored = replay.json()
        assert stored["speaker_external_participant_id"] == "zoom-user-1"
        assert stored["text"] == "The finalized sentence is the evidence."
        assert stored["occurred_at"].startswith("2026-11-26T12:00:00")
        rows = client.get(f"/api/v1/live-sessions/{session['id']}/transcript-lines", headers=headers).json()
        assert len(rows) == 1


def test_scope_lock_requires_explicit_bound_engineer(monkeypatch):
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(livekit_url="http://livekit", livekit_api_key="test-livekit-key", livekit_api_secret="test-only-livekit-secret-1234567890"))
    monkeypatch.setattr("app.live_routes.call_media", lambda *args, **kwargs: None)
    with TestClient(app) as engineer, TestClient(app) as other:
        engineer_headers, session = _account(engineer, "engineer")
        other_headers, _ = _account(other, "other")
        joined = engineer.post(f"/api/v1/live-sessions/{session['id']}/join", headers={**engineer_headers, "X-LiveKit-Device-ID": "device-a"})
        participant_id = joined.json()["participant_id"]
        item = engineer.post(f"/api/v1/live-sessions/{session['id']}/scope-items", json={"title": "Proposal", "body": "Do it"}, headers=engineer_headers)
        assert item.status_code == 201
        assert engineer.post(f"/api/v1/scope-items/{item.json()['id']}/lock", headers=engineer_headers).status_code == 403
        assert engineer.post(f"/api/v1/live-sessions/{session['id']}/engineer-binding", json={"participant_id": participant_id}, headers=engineer_headers).status_code == 200
        assert other.post(f"/api/v1/scope-items/{item.json()['id']}/lock", headers=other_headers).status_code == 403
        assert engineer.post(f"/api/v1/scope-items/{item.json()['id']}/lock", headers=engineer_headers).status_code == 200


def test_external_participant_binding_and_cross_session_evidence_rejection(monkeypatch):
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(livekit_url=None, livekit_api_key=None, livekit_api_secret=None))
    with TestClient(app) as client:
        headers, session = _account(client, "external")
        bound = client.post(f"/api/v1/live-sessions/{session['id']}/engineer-binding", json={"external_participant_id": "meet-participant-42"}, headers=headers)
        assert bound.status_code == 200, bound.text
        assert bound.json()["engineer_external_participant_id"] == "meet-participant-42"
        line = client.post(f"/api/v1/live-sessions/{session['id']}/transcript-lines", json={
            "line_id": "external-line", "speaker_external_participant_id": "client-7",
            "occurred_at": datetime.now(timezone.utc).isoformat(), "text": "Support requests are urgent.",
        }, headers=headers)
        assert line.status_code == 201, line.text
        missing = client.post(f"/api/v1/live-sessions/{session['id']}/scope-items", json={
            "title": "Queue", "body": "Create a queue", "evidence_line_ids": ["line-from-another-session"],
        }, headers=headers)
        assert missing.status_code == 422


def test_incremental_scope_extraction_uses_exact_stored_evidence(monkeypatch):
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(groq_model="test-model", groq_api_key="test-key"))

    async def fake_process(run_id, analyzer=None, db=None, **_kwargs):
        run = db.get(__import__("app.models", fromlist=["TextAnalysisRun"]).TextAnalysisRun, run_id)
        run.status = "succeeded"
        run.attempts = 1
        run.result = {"clarification_needed": True, "clarification_questions": ["Which channel should receive alerts?"],
                      "requirements": [{"title": "Urgent queue", "statement": "Create a queue for urgent support requests.",
                                        "evidence": [{"excerpt": "Support requests are urgent."}]}], "decisions": [], "automation_spec": None}
        db.commit()

    monkeypatch.setattr("app.live_routes.process_run", fake_process)
    with TestClient(app) as client:
        headers, session = _account(client, "extract")
        for index, text in enumerate(("Support requests are urgent.", "We need a queue for them."), start=1):
            response = client.post(f"/api/v1/live-sessions/{session['id']}/transcript-lines", json={
                "line_id": f"extract-{index}", "speaker_external_participant_id": "client-1",
                "occurred_at": datetime.now(timezone.utc).isoformat(), "text": text,
            }, headers=headers)
            assert response.status_code == 201
        result = client.post(f"/api/v1/live-sessions/{session['id']}/scope-extraction", headers=headers)
        assert result.status_code == 200, result.text
        assert result.json()["questions"] == ["Which channel should receive alerts?"]
        items = client.get(f"/api/v1/live-sessions/{session['id']}/scope-items").json()
        assert any(item["body"] == "Create a queue for urgent support requests." for item in items)
        assert any(item["kind"] == "question" for item in items)


def test_automation_spec_materializes_as_proposed_solution_and_replays_safely(monkeypatch):
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(groq_model="test-model", groq_api_key="test-key"))

    async def fake_process(run_id, analyzer=None, db=None, **_kwargs):
        run = db.get(TextAnalysisRun, run_id)
        run.status = "succeeded"
        run.attempts = 1
        run.result = {
            "requirements": [], "decisions": [], "clarification_questions": [],
            "automation_spec": {
                "name": "Lead validation and routing",
                "trigger": {"type": "webhook", "method": "POST"},
                "systems": [{"name": "mock-crm", "kind": "crm", "url": "http://mock-crm:8080/v1/updates"}],
                "required_fields": ["name", "email", "region"],
                "field_mappings": [{"source": "name", "target": "name"}, {"source": "email", "target": "email"}, {"source": "region", "target": "region"}],
                "routing_rules": [{"condition": "region == \"NA\"", "action": "route to north-america"}],
                "actions": [{"type": "http_post", "method": "POST", "system": "mock-crm"}],
                "failure_behavior": "Reject unsupported regions before CRM contact.",
                "missing_details": ["Routing rules must use region equality and an explicit route destination."],
                "evidence": [{"excerpt": "We propose NA routing to north-america and reject unsupported regions before any CRM request."}],
            },
        }
        db.commit()

    monkeypatch.setattr("app.live_routes.process_run", fake_process)
    with TestClient(app) as client:
        headers, session = _account(client, "automation-materialize")
        response = client.post(f"/api/v1/live-sessions/{session['id']}/transcript-lines", json={
            "line_id": "automation-line", "speaker_external_participant_id": "engineer-1",
            "occurred_at": datetime.now(timezone.utc).isoformat(),
            "text": "We propose NA routing to north-america and reject unsupported regions before any CRM request.",
        }, headers=headers)
        assert response.status_code == 201
        first = client.post(f"/api/v1/live-sessions/{session['id']}/scope-extraction", headers=headers)
        assert first.status_code == 200, first.text
        second = client.post(f"/api/v1/live-sessions/{session['id']}/scope-extraction", headers=headers)
        assert second.status_code == 200, second.text
        items = client.get(f"/api/v1/live-sessions/{session['id']}/scope-items").json()
        solutions = [item for item in items if item["title"] == "Lead validation and routing"]
        assert len(solutions) == 1
        assert solutions[0]["status"] == "proposed"
        assert solutions[0]["configuration"]["required_fields"] == ["name", "email", "region"]
        assert solutions[0]["configuration"]["missing_details"] == []
        assert solutions[0]["evidence"][0]["line_id"] == "automation-line"


def test_withdrawal_rejects_locked_target_but_not_unrelated_item():
    lines = [SimpleNamespace(text="Skip Slack, email her instead.")]
    slack = SimpleNamespace(status="locked", title="Slack alerts", body="Send urgent alerts to Slack", rejection_reason=None, updated_at=None)
    queue = SimpleNamespace(status="proposed", title="Support queue", body="Create a queue", rejection_reason=None, updated_at=None)
    changed = _withdrawals(lines, [slack, queue])
    assert changed == [slack]
    assert slack.status == "rejected"
    assert slack.rejection_reason == "withdrawn_in_transcript"
    assert queue.status == "proposed"


def test_automatic_extraction_follow_up_merges_lines_arriving_during_run(monkeypatch):
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(groq_model="fixture-model", groq_api_key="fixture-key"))
    calls = []

    async def fixture_analyzer(_settings, data):
        calls.append(data.source_text)
        if len(calls) == 1:
            with SessionLocal() as worker_db:
                session_id = uuid.UUID(data.source_id.split(":", 1)[1])
                worker_db.add(TranscriptLine(
                    id=uuid.uuid4(), live_session_id=session_id, line_id="late-line",
                    speaker_external_participant_id="client-1", speaker_identity="client-1",
                    text="The queue must retain urgent requests.",
                    occurred_at=datetime.now(timezone.utc), source="fixture",
                ))
                worker_db.commit()
            evidence = "Support requests are urgent."
        else:
            evidence = "The queue must retain urgent requests."
        return {"requirements": [{"title": f"Queue evidence {len(calls)}", "statement": evidence,
                                   "evidence": [{"excerpt": evidence}]}],
                "decisions": [], "clarification_questions": [], "automation_spec": None}

    with TestClient(app) as client:
        headers, session = _account(client, "follow-up")
        response = client.post(f"/api/v1/live-sessions/{session['id']}/transcript-lines", json={
            "line_id": "first-line", "speaker_external_participant_id": "client-1",
            "occurred_at": datetime.now(timezone.utc).isoformat(), "text": "Support requests are urgent.",
        }, headers=headers)
        assert response.status_code == 201
        with SessionLocal() as db:
            queued = db.scalar(select(TextAnalysisRun).where(TextAnalysisRun.live_session_id == uuid.UUID(session["id"]), TextAnalysisRun.run_kind == "scope"))
            assert queued and queued.status == "queued"
            first_run_id = queued.id
        asyncio.run(process_run(first_run_id, analyzer=fixture_analyzer))
        with SessionLocal() as db:
            follow_up = db.scalar(select(TextAnalysisRun).where(TextAnalysisRun.live_session_id == uuid.UUID(session["id"]), TextAnalysisRun.run_kind == "scope", TextAnalysisRun.id != first_run_id))
            assert follow_up and follow_up.status == "queued"
            follow_up_id = follow_up.id
        asyncio.run(process_run(follow_up_id, analyzer=fixture_analyzer))
        with SessionLocal() as db:
            state = db.scalar(select(ScopeExtractionState).where(ScopeExtractionState.session_id == uuid.UUID(session["id"])))
            items = db.scalars(select(ScopeItem).where(ScopeItem.live_session_id == uuid.UUID(session["id"]))).all()
            assert len(calls) == 2
            assert state.last_processed_line_id == "late-line"
            assert {item.title for item in items} == {"Queue evidence 1", "Queue evidence 2"}


def test_worker_recovers_successful_scope_result_without_provider_retry(monkeypatch):
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(groq_model="fixture-model", groq_api_key="fixture-key"))

    with TestClient(app) as client:
        headers, session = _account(client, "restart-gap")
        with SessionLocal() as db:
            run = TextAnalysisRun(id=uuid.uuid4(), organization_id=uuid.UUID(session["organization_id"]),
                                  project_id=uuid.UUID(session["project_id"]), live_session_id=uuid.UUID(session["id"]),
                                  requested_by_user_id=uuid.UUID(client.get("/api/v1/auth/me").json()["id"]),
                                  idempotency_key="restart-pending", request_hash="a" * 64,
                                  request_payload={"source_text": "Create a queue", "source_id": "restart", "scope_line_ids": ["restart-line"]},
                                  provider="groq", model="fixture-model", prompt_version="test", schema_version="test",
                                  run_kind="scope", status="succeeded", result={"requirements": [{"title": "Queue", "statement": "Create a queue", "evidence": [{"excerpt": "Create a queue"}]}], "decisions": [], "clarification_questions": []}, updated_at=datetime.now(timezone.utc))
            db.add(run)
            db.flush()
            db.add(TranscriptLine(id=uuid.uuid4(), live_session_id=uuid.UUID(session["id"]), line_id="restart-line",
                                  speaker_external_participant_id="engineer-1", speaker_identity="engineer-1",
                                  text="Create a queue", occurred_at=datetime.now(timezone.utc), source="fixture"))
            db.add(ScopeExtractionState(session_id=uuid.UUID(session["id"]), active_run_id=run.id))
            db.commit()
        assert recover_scope_materialization() >= 1
        assert recover_scope_materialization() == 0
        with SessionLocal() as db:
            state = db.get(ScopeExtractionState, uuid.UUID(session["id"]))
            items = db.scalars(select(ScopeItem).where(ScopeItem.live_session_id == uuid.UUID(session["id"]))).all()
            assert state.last_processed_line_id == "restart-line"
            assert state.active_run_id is None
            assert len(items) == 1


def test_reworded_requirement_is_skipped_as_a_duplicate_and_recorded(monkeypatch):
    """Extraction re-run over a growing transcript restates requirements.

    The dedupe_key hash misses a rewording, and the old code skipped silently.
    """
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(groq_model="test-model", groq_api_key="test-key"))
    titles = iter(["Route inbound leads by region", "Route inbound leads by region."])

    async def fake_process(run_id, analyzer=None, db=None, **_kwargs):
        run = db.get(TextAnalysisRun, run_id)
        run.status = "succeeded"
        run.attempts = 1
        run.result = {"clarification_needed": False, "clarification_questions": [], "decisions": [], "automation_spec": None,
                      "requirements": [{"title": next(titles), "statement": "Route inbound leads to the regional queue.",
                                        "evidence": [{"excerpt": "Route inbound leads to the regional queue."}]}]}
        db.commit()

    monkeypatch.setattr("app.live_routes.process_run", fake_process)
    with TestClient(app) as client:
        headers, session = _account(client, "dedupe-title")
        for index, text in enumerate(("Route inbound leads to the regional queue.", "And reject the rest."), start=1):
            assert client.post(f"/api/v1/live-sessions/{session['id']}/transcript-lines", json={
                "line_id": f"dedupe-{index}", "speaker_external_participant_id": "client-1",
                "occurred_at": datetime.now(timezone.utc).isoformat(), "text": text,
            }, headers=headers).status_code == 201
            assert client.post(f"/api/v1/live-sessions/{session['id']}/scope-extraction", headers=headers).status_code == 200

        items = client.get(f"/api/v1/live-sessions/{session['id']}/scope-items").json()
        proposals = [item for item in items if item["kind"] in {"proposal", "problem"}]
        assert len(proposals) == 1, [item["title"] for item in proposals]
        events = [entry["type"] for entry in client.get(f"/api/v1/live-sessions/{session['id']}/events").json()]
        assert "scope.item.duplicate_skipped" in events


def test_extracted_problem_kind_is_materialized(monkeypatch):
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(groq_model="test-model", groq_api_key="test-key"))

    async def fake_process(run_id, analyzer=None, db=None, **_kwargs):
        run = db.get(TextAnalysisRun, run_id)
        run.status = "succeeded"
        run.attempts = 1
        run.result = {"clarification_needed": False, "clarification_questions": [], "decisions": [], "automation_spec": None,
                      "requirements": [
                          {"title": "Leads are lost before anyone responds", "item_kind": "problem",
                           "statement": "Inbound leads are lost before anyone responds.",
                           "evidence": [{"excerpt": "Inbound leads are lost before anyone responds."}]},
                          {"title": "Validate every inbound lead", "item_kind": "requirement",
                           "statement": "Validate name, email and region on every inbound lead.",
                           "evidence": [{"excerpt": "Validate name, email and region on every inbound lead."}]},
                      ]}
        db.commit()

    monkeypatch.setattr("app.live_routes.process_run", fake_process)
    with TestClient(app) as client:
        headers, session = _account(client, "problem-kind")
        for index, text in enumerate(("Inbound leads are lost before anyone responds.",
                                      "Validate name, email and region on every inbound lead."), start=1):
            assert client.post(f"/api/v1/live-sessions/{session['id']}/transcript-lines", json={
                "line_id": f"kind-{index}", "speaker_external_participant_id": "client-1",
                "occurred_at": datetime.now(timezone.utc).isoformat(), "text": text,
            }, headers=headers).status_code == 201
        assert client.post(f"/api/v1/live-sessions/{session['id']}/scope-extraction", headers=headers).status_code == 200
        kinds = {item["kind"] for item in client.get(f"/api/v1/live-sessions/{session['id']}/scope-items").json()}
        assert "problem" in kinds and "proposal" in kinds


def test_scope_item_response_carries_quote_speaker_and_timestamp(monkeypatch):
    """The workspace renders evidence from these three fields on both paths."""
    monkeypatch.setattr("app.live_routes.get_settings", lambda: Settings(livekit_url="http://livekit", livekit_api_key="test-livekit-key", livekit_api_secret="test-only-livekit-secret-1234567890"))
    monkeypatch.setattr("app.live_routes.call_media", lambda *args, **kwargs: None)
    with TestClient(app) as client:
        headers, session = _account(client, "evidence-shape")
        occurred = datetime.now(timezone.utc)
        assert client.post(f"/api/v1/live-sessions/{session['id']}/transcript-lines", json={
            "line_id": "shape-1", "speaker_external_participant_id": "client-7",
            "occurred_at": occurred.isoformat(), "text": "We need regional routing.",
        }, headers=headers).status_code == 201
        item = client.post(f"/api/v1/live-sessions/{session['id']}/scope-items", json={
            "title": "Regional routing", "body": "Route by region", "evidence_line_ids": ["shape-1"],
        }, headers=headers)
        assert item.status_code == 201, item.text
        evidence = item.json()["evidence"][0]
        assert evidence["excerpt"] == "We need regional routing."
        assert evidence["speaker_id"] == "client-7"
        assert evidence["timestamp"] is not None
        # Same shape as the extraction path, and no "None" string for a null participant.
        assert evidence["line_ids"] == ["shape-1"]
        assert evidence["speaker_participant_id"] is None
