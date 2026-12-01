"""Isolated PostgreSQL/API retry tests; provider and n8n are controlled fixtures."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from app.analysis_worker import _build_claim, process_automation_build
from app.automation_agent import ProviderRateLimited
from app.automation import n8n_workflow
from app.config import Settings, get_settings
from app.db import Base, engine
from app.main import app
from app.models import AutomationBuild, LiveSessionEvent, Membership, ScopeItem
from app.n8n_client import workflow_content_hash
from test_automation_builds import account, config


@pytest.fixture
def isolated(monkeypatch):
    schema = "test_build_retry_" + uuid.uuid4().hex
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    local = create_engine(get_settings().database_url, connect_args={"options": f"-c search_path={schema}"})
    Base.metadata.create_all(local)
    sessions = sessionmaker(local, expire_on_commit=False, autoflush=False)
    monkeypatch.setattr("app.auth.SessionLocal", sessions)
    monkeypatch.setattr("app.analysis_worker.SessionLocal", sessions)
    monkeypatch.setattr("app.config.get_settings", lambda: Settings(automation_agent_enabled=True))
    try:
        with TestClient(app) as client:
            headers, meeting = account(client, "retry")
            client.post(f"/api/v1/live-sessions/{meeting['id']}/engineer-binding", headers=headers,
                        json={"external_participant_id": "fixture-engineer"}).raise_for_status()
            item = client.post(f"/api/v1/live-sessions/{meeting['id']}/scope-items", headers=headers,
                               json={"title": "Lead routing", "body": "Route NA leads", "configuration": config()}).json()
            client.post(f"/api/v1/scope-items/{item['id']}/lock", headers=headers).raise_for_status()
            # Approval is what selects a requirement for the build.
            client.post(f"/api/v1/scope-items/{item['id']}/approve", headers=headers).raise_for_status()
            response = client.post(f"/api/v1/live-sessions/{meeting['id']}/automation-builds", headers=headers,
                                   json={"scope_item_ids": [item['id']]})
            response.raise_for_status()
            build_id = uuid.UUID(response.json()["id"])
            observed = {"model": "fixture", "tool_calls": [{"id": "original-call", "tool": "inspect_locked_build",
                        "mcp_error": False, "tool_result_included_in_model_request": True}],
                        "stop_reason": "worker_error", "tool_call_count": 1}
            with sessions() as db:
                build = db.get(AutomationBuild, build_id)
                build.status = "failed"
                build.attempt = 1
                build.execution_mode = "agent"
                build.started_at = datetime.now(timezone.utc) - timedelta(seconds=5)
                build.completed_at = datetime.now(timezone.utc)
                build.error_code = "build_failed"
                build.error_message = "Original failure"
                build.n8n_workflow_id = "existing-workflow"
                build.agent_observability = deepcopy(observed)
                db.commit()
            yield client, headers, sessions, build_id, observed
    finally:
        local.dispose()
        # Only this fixture's randomly named schema; never the public schema.
        with engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


def retry(client, headers, build_id, attempt=1):
    return client.post(f"/api/v1/automation-builds/{build_id}/retry", headers=headers,
                       json={"expected_attempt": attempt})


class ReconciledClient:
    def __init__(self, _settings):
        pass

    async def import_workflow(self, *_args):
        pytest.fail("A retry must never import a workflow")

    async def workflow_matches(self, *_args):
        return True

    async def workflow_metadata(self, *_args):
        return {"active": True}

    async def _request(self, method, path, **_kwargs):
        assert method == "GET" and path == "/api/v1/executions"
        return {"data": []}

    async def execute_case(self, *_args):
        pytest.fail("This scenario must not dispatch a test")


class PartialReconciledClient(ReconciledClient):
    async def _request(self, method, path, **_kwargs):
        assert method == "GET" and path == "/api/v1/executions"
        return {"data": [
            {"id": "38", "workflowId": "existing-workflow"},
            {"id": "39", "workflowId": "existing-workflow"},
            {"id": "40", "workflowId": "existing-workflow"},
        ]}


class CompleteReconciledClient(PartialReconciledClient):
    async def _request(self, method, path, **_kwargs):
        assert method == "GET" and path == "/api/v1/executions"
        return {"data": [
            {"id": "38", "workflowId": "existing-workflow"},
            {"id": "39", "workflowId": "existing-workflow"},
            {"id": "40", "workflowId": "existing-workflow"},
            {"id": "41", "workflowId": "existing-workflow"},
            {"id": "42", "workflowId": "existing-workflow"},
        ]}


class Attempt7ReconciledClient(ReconciledClient):
    """Read-only n8n fixture for the persisted attempt-7 partial result."""

    async def _request(self, method, path, **_kwargs):
        assert method == "GET" and path == "/api/v1/executions"
        return {"data": [
            *({"id": str(index), "workflowId": "existing-workflow"} for index in range(117, 123)),
        ]}


class Attempt7WithUnexplainedExecutionClient(Attempt7ReconciledClient):
    async def _request(self, method, path, **kwargs):
        result = await super()._request(method, path, **kwargs)
        result["data"].append({"id": "999", "workflowId": "existing-workflow"})
        return result


def test_concurrent_retry_archives_once_and_retains_original_failure(isolated):
    client, headers, sessions, build_id, observed = isolated
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda _: retry(client, headers, build_id), range(2)))
    assert sorted(r.status_code for r in responses) == [202, 409]
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        assert build.attempt == 1 and build.status == "queued"
        history = build.agent_observability["attempt_history"]
        assert len(history) == 1
        assert history[0]["agent_observability"] == observed
        assert history[0]["error_code"] == "build_failed"
        assert history[0]["error_message"] == "Original failure"
        assert build.n8n_workflow_id == "existing-workflow"
        events = db.scalars(select(LiveSessionEvent).where(LiveSessionEvent.event_type == "automation.build.retry_requested")).all()
        assert len(events) == 1


def test_retry_requires_csrf_bound_engineer_and_organization(isolated):
    client, headers, sessions, build_id, _ = isolated
    assert retry(client, {}, build_id).status_code == 403
    with TestClient(app) as other:
        other_headers, _ = account(other, "other")
        assert retry(other, other_headers, build_id).status_code == 404
        user_id = uuid.UUID(other.get("/api/v1/auth/me").json()["id"])
        with sessions() as db:
            build = db.get(AutomationBuild, build_id)
            db.add(Membership(organization_id=build.organization_id, user_id=user_id, role="admin"))
            db.commit()
        assert retry(other, other_headers, build_id).status_code == 403


@pytest.mark.parametrize("condition", ["cancelled", "stale", "unknown", "attempt", "reset", "dispatched"])
def test_retry_blocks_unsafe_or_early_requests(isolated, condition):
    client, headers, sessions, build_id, _ = isolated
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        if condition == "cancelled":
            build.status = "cancelled"
        elif condition == "stale":
            item = db.get(ScopeItem, uuid.UUID(build.selected_scope_item_ids[0]))
            item.status = "rejected"
        elif condition == "unknown":
            build.error_code = "external_outcome_unknown"
        elif condition == "dispatched":
            build.agent_observability = {"tool_calls": [{"tool": "execute_validation_case", "mcp_error": False}]}
        elif condition == "reset":
            build.agent_observability = {**build.agent_observability, "provider_error": {
                "observed_at": datetime.now(timezone.utc).isoformat(), "headers": {"x-ratelimit-reset-tokens": "2m"}}}
        db.commit()
    response = retry(client, headers, build_id, attempt=2 if condition == "attempt" else 1)
    assert response.status_code == (429 if condition == "reset" else 409)
    if condition == "reset":
        assert int(response.headers["Retry-After"]) > 0


def test_predispatch_connect_error_reconciles_before_queueing(isolated, monkeypatch):
    client, headers, sessions, build_id, _ = isolated
    monkeypatch.setattr("app.build_routes.N8nClient", ReconciledClient)
    monkeypatch.setattr("app.config.get_settings", lambda: Settings(
        automation_agent_enabled=True, n8n_base_url="http://fixture", n8n_api_key="fixture"))
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        workflow = n8n_workflow(build.specification, None,
                                 {"tellsmith_build_id": str(build.id), "tellsmith_scope_hash": build.scope_hash})
        build.workflow_hash = workflow_content_hash(workflow)
        build.attempt = 2
        build.status = "failed"
        build.error_code = "build_failed"
        build.error_message = "Build verification failed; inspect safe server diagnostics."
        build.agent_observability = {"model": "fixture", "tool_calls": [],
                                     "tool_call_count": 0, "stop_reason": "provider_error:ConnectError"}
        db.commit()
    response = retry(client, headers, build_id, attempt=2)
    assert response.status_code == 202
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        assert build.status == "queued" and build.attempt == 2
        assert build.agent_observability["retry_request"]["expected_attempt"] == 2


def test_predispatch_connect_error_with_ambiguous_dispatch_stays_blocked(isolated):
    client, headers, sessions, build_id, _ = isolated
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        build.attempt = 2
        build.status = "failed"
        build.error_code = "build_failed"
        build.agent_observability = {"tool_calls": [{"tool": "execute_validation_case",
                                                      "mcp_error": False}],
                                     "tool_call_count": 1,
                                     "stop_reason": "provider_error:ConnectError"}
        db.commit()
    response = retry(client, headers, build_id, attempt=2)
    assert response.status_code == 409
    assert "reconciliation" in response.json()["detail"].lower()


def test_predispatch_mcp_errors_without_execution_identity_are_not_dispatch(isolated):
    from app.build_recovery import require_no_previous_dispatch
    _client, _headers, sessions, build_id, _observed = isolated
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        build.error_code = "provider_rate_limited"
        build.agent_observability = {
            "stop_reason": "provider_rate_limited",
            "tool_calls": [
                {"tool": "execute_remaining_validation_suite", "mcp_error": True},
                {"tool": "get_execution_evidence", "mcp_error": True},
            ],
        }
        require_no_previous_dispatch(build)


def test_stored_attempt_with_successful_inspection_and_failed_mcp_calls_is_safe(isolated):
    from app.build_recovery import require_no_previous_dispatch
    _client, _headers, sessions, build_id, _observed = isolated
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        build.error_code = "provider_rate_limited"
        build.agent_observability = {
            "stop_reason": "provider_rate_limited",
            "tool_calls": [
                {"tool": "inspect_locked_build", "mcp_error": False},
                {"tool": "execute_remaining_validation_suite", "mcp_error": True},
                {"tool": "execute_validation_case", "mcp_error": True},
                {"tool": "get_execution_evidence", "mcp_error": True},
                {"tool": "finalize_verified_build", "mcp_error": True},
                {"tool": "execute_remaining_validation_suite", "mcp_error": True},
            ],
        }
        require_no_previous_dispatch(build)


def test_mcp_error_with_execution_identity_stays_blocked(isolated):
    from app.build_recovery import require_no_previous_dispatch
    from fastapi import HTTPException
    _client, _headers, sessions, build_id, _observed = isolated
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        build.error_code = "provider_rate_limited"
        build.agent_observability = {
            "stop_reason": "provider_rate_limited",
            "tool_calls": [{"tool": "execute_remaining_validation_suite", "mcp_error": True,
                             "execution_id": "unknown-remote"}],
        }
        with pytest.raises(HTTPException, match="reconciliation"):
            require_no_previous_dispatch(build)


def test_reconciled_partial_results_can_resume_remaining_cases(isolated, monkeypatch):
    client, headers, sessions, build_id, _ = isolated
    monkeypatch.setattr("app.build_routes.N8nClient", PartialReconciledClient)
    monkeypatch.setattr("app.config.get_settings", lambda: Settings(
        automation_agent_enabled=True, n8n_base_url="http://fixture", n8n_api_key="fixture"))
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        workflow = n8n_workflow(build.specification, None,
                                 {"tellsmith_build_id": str(build.id), "tellsmith_scope_hash": build.scope_hash})
        build.workflow_hash = workflow_content_hash(workflow)
        build.attempt = 3
        build.status = "failed"
        build.error_code = "provider_rate_limited"
        build.agent_observability = {
            "model": "fixture", "tool_calls": [], "tool_call_count": 0,
            "stop_reason": "provider_rate_limited",
            "provider_error": {"observed_at": (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(),
                                "retry_after_seconds": 1},
        }
        build.test_results = {
            "valid_na": {"passed": True, "verdict": "passed", "execution_id": "38"},
            "missing_email": {"passed": True, "verdict": "passed", "execution_id": "39"},
            "unsupported_region": {"passed": True, "verdict": "passed", "execution_id": "40"},
        }
        db.commit()
    response = retry(client, headers, build_id, attempt=3)
    assert response.status_code == 202
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        assert build.status == "queued" and build.attempt == 3
        assert set(build.test_results) == {"valid_na", "missing_email", "unsupported_region"}


def test_partial_results_with_unknown_execution_stays_blocked(isolated, monkeypatch):
    client, headers, sessions, build_id, _ = isolated
    monkeypatch.setattr("app.build_routes.N8nClient", PartialReconciledClient)
    monkeypatch.setattr("app.config.get_settings", lambda: Settings(
        automation_agent_enabled=True, n8n_base_url="http://fixture", n8n_api_key="fixture"))
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        build.attempt = 3
        build.status = "failed"
        build.error_code = "provider_rate_limited"
        build.agent_observability = {"tool_calls": [], "stop_reason": "provider_rate_limited"}
        build.test_results = {
            "valid_na": {"passed": True, "execution_id": "38"},
            "missing_email": {"passed": True},
        }
        db.commit()
    response = retry(client, headers, build_id, attempt=3)
    assert response.status_code == 409
    assert "reconciliation" in response.json()["detail"].lower()


def test_evidence_finalization_recalculates_and_preserves_rate_limit(isolated, monkeypatch):
    client, headers, sessions, build_id, _ = isolated
    monkeypatch.setattr("app.build_routes.N8nClient", CompleteReconciledClient)
    monkeypatch.setattr("app.config.get_settings", lambda: Settings(
        automation_agent_enabled=True, n8n_base_url="http://fixture", n8n_api_key="fixture"))
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        workflow = n8n_workflow(build.specification, None,
                                 {"tellsmith_build_id": str(build.id), "tellsmith_scope_hash": build.scope_hash})
        build.workflow_hash = workflow_content_hash(workflow)
        build.attempt = 4
        build.status = "failed"
        build.error_code = "provider_rate_limited"
        build.error_message = "Groq rate limited the automation agent (HTTP 429)."
        build.agent_observability = {"model": "fixture", "tool_calls": [], "tool_call_count": 7,
                                     "stop_reason": "provider_rate_limited", "provider_error": {"http_status": 429}}
        build.test_results = {
            "valid_na": {"passed": True, "execution_status": "success", "execution_id": "38",
                          "response": {"accepted_status": 202, "receipt_id": "receipt"}},
            "missing_email": {"passed": True, "execution_status": "error", "execution_id": "39",
                               "error_node": "Validate required fields", "error_message": "Missing required fields: email"},
            "unsupported_region": {"passed": True, "execution_status": "error", "execution_id": "40",
                                    "error_node": "Reject unsupported region", "error_message": "Unsupported region"},
            "crm_503": {"passed": True, "execution_status": "error", "execution_id": "41",
                        "error_node": "Update mock CRM", "error_description": "synthetic_downstream_failure"},
            "unexpected_201": {"passed": True, "execution_status": "error", "execution_id": "42",
                                "error_node": "Capture CRM receipt", "error_message": "Unexpected CRM response status: 201"},
        }
        db.commit()
    response = client.post(f"/api/v1/automation-builds/{build_id}/finalize-evidence", headers=headers)
    assert response.status_code == 200
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        observed = build.agent_observability
        assert build.status == "succeeded" and build.error_code is None
        assert set(build.test_results) == {"valid_na", "missing_email", "unsupported_region", "crm_503", "unexpected_201"}
        assert observed["finalization"]["mode"] == "backend_evidence_recovery"
        assert observed["finalization"]["model_finalization"] is False
        assert observed["finalization"]["previous_error_code"] == "provider_rate_limited"
        assert observed["provider_error"]["http_status"] == 429
        assert observed["last_provider_stop_reason"] == "provider_rate_limited"
        assert len(observed["attempt_history"]) == 1


def test_evidence_finalization_blocks_missing_case(isolated, monkeypatch):
    client, headers, sessions, build_id, _ = isolated
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        build.attempt = 4
        build.status = "failed"
        build.test_results = {"valid_na": {"passed": True, "execution_id": "38"}}
        db.commit()
    response = client.post(f"/api/v1/automation-builds/{build_id}/finalize-evidence", headers=headers)
    assert response.status_code == 409
    assert "all five" in response.json()["detail"].lower()


def test_worker_reuses_workflow_and_preserves_history_on_another_429(isolated, monkeypatch):
    client, headers, sessions, build_id, observed = isolated
    monkeypatch.setattr("app.n8n_client.N8nClient", ReconciledClient)
    calls = []

    async def completion(*_args):
        calls.append(1)
        raise ProviderRateLimited({"http_status": 429, "retry_not_before": (datetime.now(timezone.utc) + timedelta(seconds=60)).isoformat()})

    monkeypatch.setattr("app.automation_agent._groq_completion", completion)
    assert retry(client, headers, build_id).status_code == 202
    asyncio.run(process_automation_build(build_id, owner="isolated-worker"))
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        assert build.status == "failed" and build.attempt == 2 and build.execution_mode == "agent"
        assert build.error_code == "provider_rate_limited" and build.lease_owner is None
        assert build.n8n_workflow_id == "existing-workflow"
        assert build.agent_observability["attempt_history"][0]["agent_observability"] == observed
        assert build.agent_observability["provider_error"]["http_status"] == 429
        assert build.agent_observability["stop_reason"] == "provider_rate_limited"
    assert len(calls) == 1
    assert retry(client, headers, build_id, attempt=1).status_code == 409
    assert retry(client, headers, build_id, attempt=2).status_code == 429


@pytest.mark.parametrize("changed", ["content", "execution"])
def test_worker_reconciles_before_model_or_dispatch(isolated, monkeypatch, changed):
    client, headers, sessions, build_id, _ = isolated

    class Changed(ReconciledClient):
        async def workflow_matches(self, *_args):
            return changed != "content"

        async def _request(self, *_args, **_kwargs):
            return {"data": [{"id": "unknown", "workflowId": "existing-workflow"}]}

    monkeypatch.setattr("app.n8n_client.N8nClient", Changed)
    async def forbidden(*_args):
        pytest.fail("Provider must not run before reconciliation")
    monkeypatch.setattr("app.automation_agent._groq_completion", forbidden)
    assert retry(client, headers, build_id).status_code == 202
    asyncio.run(process_automation_build(build_id, owner="isolated-worker"))
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        assert build.status == "failed" and build.error_code == "external_outcome_unknown"
        assert len(build.agent_observability["attempt_history"]) == 1


def test_retry_cannot_fall_back_to_deterministic_worker(isolated):
    client, headers, sessions, build_id, _ = isolated
    assert retry(client, headers, build_id).status_code == 202
    with sessions() as db:
        assert _build_claim(build_id, "wrong-worker", db, "deterministic") is None
        build = db.get(AutomationBuild, build_id)
        assert build.error_code == "agent_mode_required" and build.status == "failed"
        assert build.attempt == 1 and build.execution_mode == "agent"
    assert retry(client, headers, build_id).status_code == 409


@pytest.mark.parametrize("interference", [None, "execution", "withdrawal", "cancelled", "timeout"])
def test_reconciliation_immediately_before_dispatch_and_five_case_resume(isolated, monkeypatch, interference):
    from test_automation_agent import FakeClient, CASE_NAMES
    client, headers, sessions, build_id, observed = isolated
    executions = []
    dispatched = []

    class Transport(ReconciledClient):
        async def _request(self, *_args, **_kwargs):
            return {"data": list(executions)}

        async def execute_case(self, workflow, workflow_id, payload):
            result = await FakeClient().execute_case(workflow, workflow_id, payload)
            executions.append({"id": result["execution_id"], "workflowId": workflow_id})
            dispatched.append(payload["tellsmith_test_case"])
            if interference == "timeout":
                raise TimeoutError("Controlled response lost after remote execution")
            return result

    monkeypatch.setattr("app.n8n_client.N8nClient", Transport)
    sequence = [("inspect_locked_build", {}), *[("execute_validation_case", {"case_name": name}) for name in CASE_NAMES],
                ("finalize_verified_build", {})]
    turns = []

    async def completion(*_args):
        import json
        index = len(turns)
        if index == 1 and interference:
            if interference == "execution":
                executions.append({"id": "unrecorded-execution", "workflowId": "existing-workflow"})
            elif interference != "timeout":
                with sessions() as db:
                    build = db.get(AutomationBuild, build_id)
                    if interference == "withdrawal":
                        db.get(ScopeItem, uuid.UUID(build.selected_scope_item_ids[0])).status = "rejected"
                    else:
                        build.status = "cancelled"
                    db.commit()
        if index >= 2 and interference:
            raise RuntimeError("End controlled model scenario")
        name, arguments = sequence[index]
        turns.append(name)
        return {"role": "assistant", "tool_calls": [{"id": f"new-{index}", "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)}}]}

    monkeypatch.setattr("app.automation_agent._groq_completion", completion)
    assert retry(client, headers, build_id).status_code == 202
    asyncio.run(process_automation_build(build_id, owner="isolated-worker"))
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        assert build.agent_observability["attempt_history"][0]["agent_observability"] == observed
        if interference:
            assert dispatched == (["valid_na"] if interference == "timeout" else [])
            assert build.status != "succeeded"
            if interference in {"execution", "timeout"}:
                assert build.error_code == "external_outcome_unknown"
            if interference == "cancelled":
                assert build.status == "cancelled"
        else:
            assert build.status == "succeeded" and build.attempt == 2
            assert len(build.test_results) == 5
            assert all(case["passed"] for case in build.test_results.values())
            assert dispatched == list(CASE_NAMES)
            assert build.n8n_workflow_id == "existing-workflow"
            assert build.agent_observability["stop_reason"] == "verified"
    if interference == "timeout":
        assert retry(client, headers, build_id, attempt=2).status_code == 409


def test_retry_after_and_reset_durations_are_both_enforced():
    from fastapi import HTTPException
    from app.build_recovery import require_provider_reset
    now = datetime.now(timezone.utc)
    observed = {"provider_error": {"observed_at": now.isoformat(), "retry_after_seconds": 2,
                                  "headers": {"x-ratelimit-reset-tokens": "1m2.5s"}}}
    with pytest.raises(HTTPException) as caught:
        require_provider_reset(observed, now + timedelta(seconds=3))
    assert caught.value.status_code == 429
    require_provider_reset(observed, now + timedelta(seconds=63))


def test_evidence_recovery_requires_unique_known_execution_ids(isolated):
    from app.build_recovery import RecoveryBlocked, historical_execution_ids
    _client, _headers, sessions, build_id, _observed = isolated
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        build.test_results = {
            name: {"execution_id": str(index), "passed": index == 1}
            for index, name in enumerate(("valid_na", "missing_email", "unsupported_region", "crm_503", "unexpected_201"), 1)
        }
        assert historical_execution_ids(build) == {"1", "2", "3", "4", "5"}
        build.test_results["crm_503"] = {"execution_id": "5", "external_outcome_unknown": True}
        with pytest.raises(RecoveryBlocked, match="unknown"):
            historical_execution_ids(build)


def test_evidence_recovery_reuses_archived_ids_after_pre_dispatch_attempt_failure(isolated):
    from app.build_recovery import historical_execution_ids
    _client, _headers, sessions, build_id, _observed = isolated
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        build.test_results = {}
        build.agent_observability = {"retry_recovery": {"historical_execution_ids": ["117", "118", "119", "120", "121"]}}
        assert historical_execution_ids(build) == {"117", "118", "119", "120", "121"}


def test_evidence_recovery_reconciliation_uses_historical_execution_ids(isolated, monkeypatch):
    from app.build_recovery import reconcile_dispatch
    client, _headers, sessions, build_id, _observed = isolated
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        build.test_results = {}
        build.n8n_workflow_id = "existing-workflow"
    class HistoricalClient(ReconciledClient):
        async def _request(self, method, path, **_kwargs):
            return {"data": [{"id": "117", "workflowId": "existing-workflow"},
                              {"id": "118", "workflowId": "existing-workflow"}]}
    async def scenario():
        with sessions() as db:
            build = db.get(AutomationBuild, build_id)
            workflow = n8n_workflow(build.specification, None, {"tellsmith_build_id": str(build.id), "tellsmith_scope_hash": build.scope_hash})
            result = await reconcile_dispatch(build, HistoricalClient(None), workflow, {"117", "118"})
            assert result["execution_ids"] == ["117", "118"]
    asyncio.run(scenario())


def test_reconciliation_blocks_unexplained_execution_beyond_archive_and_current(isolated):
    from app.build_recovery import RecoveryBlocked, reconcile_dispatch
    _client, _headers, sessions, build_id, _observed = isolated

    class ExtraExecutionClient(CompleteReconciledClient):
        async def _request(self, method, path, **_kwargs):
            result = await super()._request(method, path, **_kwargs)
            result["data"].append({"id": "999", "workflowId": "existing-workflow"})
            return result

    async def scenario():
        with sessions() as db:
            build = db.get(AutomationBuild, build_id)
            build.n8n_workflow_id = "existing-workflow"
            build.test_results = {"valid_na": {"execution_id": "122", "passed": True}}
            workflow = n8n_workflow(build.specification, None,
                                    {"tellsmith_build_id": str(build.id), "tellsmith_scope_hash": build.scope_hash})
            with pytest.raises(RecoveryBlocked, match="Unmatched"):
                await reconcile_dispatch(build, ExtraExecutionClient(None), workflow,
                                         {"117", "118", "119", "120", "121", "122"})

    asyncio.run(scenario())


def test_evidence_recovery_archives_attempt_and_clears_only_active_results(isolated, monkeypatch):
    client, headers, sessions, build_id, _observed = isolated
    monkeypatch.setattr("app.build_routes.N8nClient", CompleteReconciledClient)
    monkeypatch.setattr("app.config.get_settings", lambda: Settings(
        automation_agent_enabled=True, n8n_base_url="http://fixture", n8n_api_key="fixture"))
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        workflow = n8n_workflow(build.specification, None,
                                 {"tellsmith_build_id": str(build.id), "tellsmith_scope_hash": build.scope_hash})
        build.workflow_hash = workflow_content_hash(workflow)
        build.n8n_workflow_id = "existing-workflow"
        build.attempt = 5
        build.status = "failed"
        build.error_code = "provider_rate_limited"
        build.test_results = {name: {"passed": False, "execution_id": str(38 + index)}
                              for index, name in enumerate(("valid_na", "missing_email", "unsupported_region", "crm_503", "unexpected_201"))}
        build.agent_observability = {"stop_reason": "provider_rate_limited", "tool_calls": [],
                                     "provider_error": {"observed_at": (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(),
                                                         "retry_after_seconds": 1}, "attempt_history": []}
        db.commit()
    response = client.post(f"/api/v1/automation-builds/{build_id}/evidence-recovery", headers=headers,
                           json={"expected_attempt": 5})
    assert response.status_code == 202
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        assert build.status == "queued" and build.test_results == {}
        recovery = build.agent_observability["retry_recovery"]
        assert recovery["historical_execution_ids"] == ["38", "39", "40", "41", "42"]
        assert build.agent_observability["attempt_history"][0]["attempt"] == 5
        assert build.agent_observability["attempt_history"][0]["test_results"]["valid_na"]["execution_id"] == "38"


def test_evidence_recovery_reconciles_archived_and_current_122_and_preserves_saved_case(isolated, monkeypatch):
    """The attempt-7 state accepts 117-122 and queues only the four missing cases."""
    client, headers, sessions, build_id, _observed = isolated
    monkeypatch.setattr("app.build_routes.N8nClient", Attempt7ReconciledClient)
    monkeypatch.setattr("app.config.get_settings", lambda: Settings(
        automation_agent_enabled=True, n8n_base_url="http://fixture", n8n_api_key="fixture"))
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        workflow = n8n_workflow(build.specification, None,
                                 {"tellsmith_build_id": str(build.id), "tellsmith_scope_hash": build.scope_hash})
        build.workflow_hash = workflow_content_hash(workflow)
        build.n8n_workflow_id = "existing-workflow"
        build.attempt = 7
        build.status = "failed"
        build.error_code = "external_outcome_unknown"
        build.error_message = "Historical reconciliation stopped after valid_na."
        build.test_results = {"valid_na": {"passed": True, "execution_id": "122",
                                            "receipt_id": "mock-crm-40af014e8dce"}}
        build.agent_observability = {
            "stop_reason": "external_outcome_unknown",
            "tool_calls": [{"tool": "execute_remaining_validation_suite", "mcp_error": True}],
            "retry_recovery": {"expected_attempt": 6,
                                "historical_execution_ids": ["117", "118", "119", "120", "121"]},
            "retry_request": {"expected_attempt": 6},
        }
        db.commit()

    response = client.post(f"/api/v1/automation-builds/{build_id}/evidence-recovery", headers=headers,
                           json={"expected_attempt": 7})
    assert response.status_code == 202, response.text
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        assert build.status == "queued"
        assert build.test_results["valid_na"]["execution_id"] == "122"
        recovery = build.agent_observability["retry_recovery"]
        assert recovery["historical_execution_ids"] == ["117", "118", "119", "120", "121", "122"]
        assert recovery["reconciliation"]["execution_ids"] == ["117", "118", "119", "120", "121", "122"]
        assert build.agent_observability["attempt_history"][-1]["test_results"]["valid_na"]["execution_id"] == "122"


def test_evidence_recovery_api_blocks_unexplained_execution_after_122(isolated, monkeypatch):
    client, headers, sessions, build_id, _observed = isolated
    monkeypatch.setattr("app.build_routes.N8nClient", Attempt7WithUnexplainedExecutionClient)
    monkeypatch.setattr("app.config.get_settings", lambda: Settings(
        automation_agent_enabled=True, n8n_base_url="http://fixture", n8n_api_key="fixture"))
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        workflow = n8n_workflow(build.specification, None,
                                 {"tellsmith_build_id": str(build.id), "tellsmith_scope_hash": build.scope_hash})
        build.workflow_hash = workflow_content_hash(workflow)
        build.n8n_workflow_id = "existing-workflow"
        build.attempt = 7
        build.status = "failed"
        build.error_code = "external_outcome_unknown"
        build.test_results = {"valid_na": {"passed": True, "execution_id": "122"}}
        build.agent_observability = {"retry_recovery": {"historical_execution_ids": ["117", "118", "119", "120", "121"]}}
        db.commit()
    response = client.post(f"/api/v1/automation-builds/{build_id}/evidence-recovery", headers=headers,
                           json={"expected_attempt": 7})
    assert response.status_code == 409
    assert "Unmatched n8n executions" in response.text
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        assert build.status == "failed" and build.attempt == 7


def test_evidence_recovery_allows_new_attempt_when_marker_belongs_to_prior_attempt(isolated, monkeypatch):
    client, headers, sessions, build_id, _observed = isolated
    monkeypatch.setattr("app.build_routes.N8nClient", CompleteReconciledClient)
    monkeypatch.setattr("app.config.get_settings", lambda: Settings(
        automation_agent_enabled=True, n8n_base_url="http://fixture", n8n_api_key="fixture"))
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        workflow = n8n_workflow(build.specification, None,
                                 {"tellsmith_build_id": str(build.id), "tellsmith_scope_hash": build.scope_hash})
        build.workflow_hash = workflow_content_hash(workflow)
        build.n8n_workflow_id = "existing-workflow"
        build.attempt = 6
        build.status = "failed"
        build.error_code = "provider_rate_limited"
        build.test_results = {}
        build.agent_observability = {
            "stop_reason": "provider_rate_limited", "tool_calls": [
                {"tool": "execute_remaining_validation_suite", "mcp_error": True},
                {"tool": "get_execution_evidence", "mcp_error": True},
            ],
            "retry_recovery": {"expected_attempt": 5,
                                "historical_execution_ids": ["38", "39", "40", "41", "42"]},
            "provider_error": {"observed_at": (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(),
                                "retry_after_seconds": 1},
        }
        db.commit()
    response = client.post(f"/api/v1/automation-builds/{build_id}/evidence-recovery", headers=headers,
                           json={"expected_attempt": 6})
    assert response.status_code == 202
    with sessions() as db:
        build = db.get(AutomationBuild, build_id)
        assert build.status == "queued" and build.attempt == 6
        assert build.agent_observability["retry_recovery"]["expected_attempt"] == 6
