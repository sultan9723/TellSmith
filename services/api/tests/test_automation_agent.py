import asyncio
import copy
import json
from types import SimpleNamespace

import httpx
import pytest

from app.automation_agent import AgentBuildContext, CASE_NAMES, create_agent_mcp_server, run_agent_build
from app.analysis_worker import _build_claim
from app.config import Settings
from mcp.shared.memory import create_connected_server_and_client_session


class FakeDb:
    def __init__(self, build=None):
        self.build = build

    def scalar(self, _query):
        return self.build

    def commit(self):
        pass


class FakeClient:
    async def workflow_matches(self, _workflow_id, _workflow):
        return True

    async def execute_case(self, _workflow, _workflow_id, payload):
        name = payload["tellsmith_test_case"]
        if name == "valid_na":
            return {"execution_id": "fixture-valid", "execution_status": "success",
                    "response": {"accepted_status": 202, "receipt_id": "fixture-receipt"}}
        node = {"missing_email": ("Validate required fields", "Missing required fields: email"),
                "unsupported_region": ("Reject unsupported region", "Unsupported region"),
                "crm_503": ("Update mock CRM", "503"),
                "unexpected_201": ("Capture CRM receipt", "Unexpected CRM response status: 201")}[name]
        return {"execution_id": f"fixture-{name}", "execution_status": "error",
                "error_node": node[0], "error_message": node[1]}


def _context():
    build = SimpleNamespace(id="build-1", scope_hash="scope", status="testing", lease_owner="owner",
                            lease_expires_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc) + __import__("datetime").timedelta(minutes=10),
                            test_results={}, specification={}, agent_observability={}, error_code=None)
    context = AgentBuildContext(FakeDb(build), build, "owner", {"name": "workflow"}, "workflow",
                                FakeClient(), 10**12)
    context.check_build = lambda: build
    return context


def test_worker_local_mcp_lists_allowlisted_tools_and_enforces_prerequisite():
    async def scenario():
        context = _context()
        server = create_agent_mcp_server(context)
        async with create_connected_server_and_client_session(server) as client:
            listed = await client.list_tools()
            assert {tool.name for tool in listed.tools} == {
                "inspect_locked_build", "execute_validation_case", "execute_remaining_validation_suite",
                "get_execution_evidence", "finalize_verified_build"
            }
            blocked = await client.call_tool("execute_validation_case", {"case_name": "valid_na"})
            assert blocked.isError is True
            inspected = await client.call_tool("inspect_locked_build", {})
            assert inspected.isError is False
    asyncio.run(scenario())


def test_remaining_validation_suite_resumes_only_missing_cases_and_deduplicates():
    class TrackingClient(FakeClient):
        def __init__(self):
            self.executed = []

        async def execute_case(self, workflow, workflow_id, payload):
            self.executed.append(payload["tellsmith_test_case"])
            return await super().execute_case(workflow, workflow_id, payload)

    async def scenario():
        context = _context()
        client = TrackingClient()
        context.client = client
        context.build.test_results = {
            "valid_na": {"passed": True, "verdict": "passed", "execution_id": "fixture-valid"},
            "missing_email": {"passed": True, "verdict": "passed", "execution_id": "fixture-missing"},
        }
        context.results = dict(context.build.test_results)
        context.workflow_verified = True
        server = create_agent_mcp_server(context)
        async with create_connected_server_and_client_session(server) as mcp:
            first = await mcp.call_tool("execute_remaining_validation_suite", {})
            assert first.isError is False
            summary = json.loads(first.content[0].text)
            assert summary["already_verified"] == ["missing_email", "valid_na"]
            assert summary["remaining"] == []
            assert client.executed == ["unsupported_region", "crm_503", "unexpected_201"]
            second = await mcp.call_tool("execute_remaining_validation_suite", {})
            assert second.isError is False
            assert client.executed == ["unsupported_region", "crm_503", "unexpected_201"]
    asyncio.run(scenario())


def test_remaining_suite_stops_with_pending_case_on_interruption():
    class InterruptingClient(FakeClient):
        def __init__(self):
            self.calls = 0

        async def execute_case(self, workflow, workflow_id, payload):
            self.calls += 1
            if self.calls == 2:
                raise httpx.ConnectError("fixture interruption")
            return await super().execute_case(workflow, workflow_id, payload)

    async def scenario():
        context = _context()
        context.client = InterruptingClient()
        context.workflow_verified = True
        server = create_agent_mcp_server(context)
        async with create_connected_server_and_client_session(server) as mcp:
            result = await mcp.call_tool("execute_remaining_validation_suite", {})
            assert result.isError is True
        assert set(context.build.test_results) == {"valid_na"}
        assert context.build.agent_observability["pending_case"] == "missing_email"
    asyncio.run(scenario())


def test_remaining_suite_blocks_unknown_outcome_without_follow_up_dispatch():
    class UnknownClient(FakeClient):
        async def execute_case(self, workflow, workflow_id, payload):
            result = await super().execute_case(workflow, workflow_id, payload)
            if payload["tellsmith_test_case"] == "valid_na":
                result.pop("execution_id", None)
            return result

    async def scenario():
        context = _context()
        context.client = UnknownClient()
        context.workflow_verified = True
        server = create_agent_mcp_server(context)
        async with create_connected_server_and_client_session(server) as mcp:
            result = await mcp.call_tool("execute_remaining_validation_suite", {})
            assert result.isError is True
        assert context.build.test_results["valid_na"]["passed"] is False
        assert context.build.test_results["valid_na"].get("execution_id") is None
        assert context.build.agent_observability["pending_case"] == "valid_na"
    asyncio.run(scenario())


def test_recovery_suite_reconciles_archived_ids_and_dispatches_correct_priority_cases_once():
    class RecoveryClient(FakeClient):
        def __init__(self):
            self.executed = []

        async def workflow_metadata(self, _workflow_id):
            return {"active": True}

        async def _request(self, method, path, **_kwargs):
            assert method == "GET" and path == "/api/v1/executions"
            current = [
                {"id": "fixture-valid" if payload["tellsmith_test_case"] == "valid_na"
                 else f"fixture-{payload['tellsmith_test_case']}", "workflowId": "workflow"}
                for payload in self.executed
            ]
            return {"data": [{"id": str(117 + i), "workflowId": "workflow"} for i in range(5)] + current}

        async def execute_case(self, workflow, workflow_id, payload):
            self.executed.append(payload)
            return await super().execute_case(workflow, workflow_id, payload)

    async def scenario():
        context = _context()
        context.build.specification = {"required_fields": ["name", "email", "region", "priority"]}
        context.build.n8n_workflow_id = "workflow"
        context.build.agent_observability = {"retry_request": {"expected_attempt": 5},
            "retry_recovery": {"historical_execution_ids": ["117", "118", "119", "120", "121"]}}
        client = RecoveryClient()
        context.client = client
        context.workflow_verified = True
        server = create_agent_mcp_server(context)
        async with create_connected_server_and_client_session(server) as mcp:
            result = await mcp.call_tool("execute_remaining_validation_suite", {})
            assert result.isError is False
        assert len(client.executed) == 5
        assert client.executed[0]["priority"] == "high"
        assert "priority" in client.executed[1]
        assert all(payload["tellsmith_test_case"] for payload in client.executed)
        assert set(context.build.test_results) == set(CASE_NAMES)
    asyncio.run(scenario())


def test_recovery_suite_accepts_archived_plus_current_execution_and_skips_saved_case():
    class CurrentRecoveryClient(FakeClient):
        def __init__(self):
            self.executed = []

        async def workflow_metadata(self, _workflow_id):
            return {"active": True}

        async def _request(self, method, path, **_kwargs):
            assert method == "GET" and path == "/api/v1/executions"
            current = [{"id": f"fixture-{case_name}", "workflowId": "workflow"}
                       for case_name in self.executed]
            return {"data": [{"id": str(i), "workflowId": "workflow"} for i in range(117, 123)] + current}

        async def execute_case(self, workflow, workflow_id, payload):
            self.executed.append(payload["tellsmith_test_case"])
            return await super().execute_case(workflow, workflow_id, payload)

    async def scenario():
        context = _context()
        context.build.specification = {"required_fields": ["name", "email", "region", "priority"]}
        context.build.n8n_workflow_id = "workflow"
        context.build.agent_observability = {
            "retry_request": {"expected_attempt": 7},
            "retry_recovery": {"historical_execution_ids": ["117", "118", "119", "120", "121"]},
        }
        context.build.test_results = {
            "valid_na": {"passed": True, "execution_id": "122"}
        }
        context.results = dict(context.build.test_results)
        context.client = CurrentRecoveryClient()
        context.workflow_verified = True
        server = create_agent_mcp_server(context)
        async with create_connected_server_and_client_session(server) as mcp:
            result = await mcp.call_tool("execute_remaining_validation_suite", {})
            if result.isError:
                print("CURRENT_DEBUG2", result.content[0].text, context.client.executed)
            assert result.isError is False
        assert context.client.executed == ["missing_email", "unsupported_region", "crm_503", "unexpected_201"]
        assert set(context.build.test_results) == set(CASE_NAMES)

    asyncio.run(scenario())


def test_agent_stops_after_first_mcp_error_without_another_groq_call(monkeypatch):
    calls = []

    async def fake_completion(_settings, _messages, _tools):
        calls.append(1)
        return {"role": "assistant", "tool_calls": [{"id": "bad-1", "type": "function",
                "function": {"name": "execute_remaining_validation_suite", "arguments": "{}"}}]}

    class FailingClient(FakeClient):
        async def workflow_matches(self, _workflow_id, _workflow):
            return True

        async def execute_case(self, *_args):
            raise RuntimeError("fixture MCP failure")

    async def scenario():
        context = _context()
        context.client = FailingClient()
        monkeypatch.setattr("app.automation_agent._groq_completion", fake_completion)
        settings = Settings(groq_api_key="fixture", automation_agent_enabled=True, automation_agent_max_tool_calls=8)
        with pytest.raises(Exception):
            await run_agent_build(context.build, "owner", context.db, context.workflow,
                                  context.workflow_id, context.client, settings)
        assert len(calls) == 1
        assert context.build.agent_observability["stop_reason"] == "mcp_error"
    asyncio.run(scenario())


def test_mcp_rejects_cancelled_build_after_tool_session_starts():
    async def scenario():
        context = _context()
        context.check_build = AgentBuildContext.check_build.__get__(context, AgentBuildContext)
        context.build.status = "cancelled"
        server = create_agent_mcp_server(context)
        async with create_connected_server_and_client_session(server) as client:
            result = await client.call_tool("inspect_locked_build", {})
            assert result.isError is True

    asyncio.run(scenario())


def test_agent_loop_executes_model_selected_mcp_calls_and_finalizes(monkeypatch):
    calls = []
    sequence = [("inspect_locked_build", {}), *[("execute_validation_case", {"case_name": name}) for name in CASE_NAMES],
                *[("get_execution_evidence", {"case_name": name}) for name in CASE_NAMES], ("finalize_verified_build", {})]

    async def fake_completion(_settings, _messages, _tools):
        if len(calls) >= len(sequence):
            raise AssertionError(f"unexpected extra model turn: {calls}")
        name, args = sequence[len(calls)]
        calls.append(name)
        return {"role": "assistant", "tool_calls": [{"id": f"call-{len(calls)}", "type": "function",
                "function": {"name": name, "arguments": __import__("json").dumps(args)}}]}

    async def scenario():
        context = _context()
        context.build.test_results = {}
        monkeypatch.setattr("app.analysis_worker.build_scope_is_current", lambda *_args: True)
        monkeypatch.setattr("app.automation_agent._groq_completion", fake_completion)
        settings = Settings(groq_api_key="fixture", automation_agent_enabled=True,
                            automation_agent_max_tool_calls=16, automation_agent_deadline_seconds=140)
        await run_agent_build(context.build, "owner", context.db, context.workflow,
                              context.workflow_id, context.client, settings)
        assert calls == [name for name, _ in sequence]
        assert context.build.status == "succeeded"
        assert len(context.build.test_results) == 5
        observability = context.build.agent_observability
        assert observability["model"] == settings.groq_model
        assert observability["tool_call_count"] == 12
        assert observability["stop_reason"] == "verified"
        assert len(observability["tool_calls"]) == 12
        assert all(item["allowed"] for item in observability["tool_calls"])
        assert all(item["tool_result_included_in_model_request"] for item in observability["tool_calls"][:-1])
        assert observability["tool_calls"][-1]["tool_result_included_in_model_request"] is False
        assert observability["tool_calls"][1]["execution_id"] == "fixture-valid"
    asyncio.run(scenario())


def test_agent_loop_can_select_bounded_remaining_suite(monkeypatch):
    calls = []
    sequence = [
        ("inspect_locked_build", {}),
        ("execute_remaining_validation_suite", {}),
    ]

    async def fake_completion(_settings, _messages, _tools):
        name, args = sequence[len(calls)]
        calls.append(name)
        return {"role": "assistant", "tool_calls": [{"id": f"suite-call-{len(calls)}", "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)}}]}

    async def scenario():
        context = _context()
        monkeypatch.setattr("app.analysis_worker.build_scope_is_current", lambda *_args: True)
        monkeypatch.setattr("app.automation_agent._groq_completion", fake_completion)
        settings = Settings(groq_api_key="fixture", automation_agent_enabled=True,
                            automation_agent_max_tool_calls=8, automation_agent_deadline_seconds=140)
        await run_agent_build(context.build, "owner", context.db, context.workflow,
                              context.workflow_id, context.client, settings)
        assert calls == ["inspect_locked_build", "execute_remaining_validation_suite"]
        assert set(context.build.test_results) == set(CASE_NAMES)
        assert context.build.agent_observability["tool_call_count"] == 2
        assert context.build.status == "succeeded"
        assert context.build.agent_observability["stop_reason"] == "verified"
        assert context.build.agent_observability["tool_calls"][-1]["backend_finalized"] is True
    asyncio.run(scenario())


def test_build_claim_records_agent_mode_without_touching_historical_mode():
    build = SimpleNamespace(status="queued", lease_expires_at=None, attempt=0, started_at=None,
                            lease_owner=None, updated_at=None, execution_mode=None, agent_observability={})
    claimed = _build_claim("build-1", "worker-1", FakeDb(build), "agent")
    assert claimed.execution_mode == "agent"
    assert claimed.agent_observability == {}


def test_groq_429_captures_only_safe_rate_limit_diagnostics(monkeypatch):
    from app.automation_agent import ProviderRateLimited, _groq_completion
    client_type = httpx.AsyncClient
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(429, headers={
            "retry-after": "7", "x-ratelimit-limit-tokens": "8000",
            "x-ratelimit-remaining-tokens": "0", "x-ratelimit-reset-tokens": "7.66s",
            "x-ratelimit-limit-requests": "1000", "x-ratelimit-remaining-requests": "999",
            "authorization": "secret-response-header",
        }, json={"error": {"code": "rate_limit_exceeded",
                           "message": "Rate limit reached on tokens per minute (TPM). private source text",
                           "secret": "private-response-value"}})

    monkeypatch.setattr("app.automation_agent.httpx.AsyncClient", lambda **kwargs:
                        client_type(transport=httpx.MockTransport(respond), **kwargs))
    with pytest.raises(ProviderRateLimited) as caught:
        asyncio.run(_groq_completion(Settings(groq_api_key="fixture-key"), [], []))
    diagnostics = caught.value.diagnostics
    assert len(requests) == 1  # No hidden retry.
    assert diagnostics["http_status"] == 429
    assert diagnostics["provider_code"] == "rate_limit_exceeded"
    assert diagnostics["limit"] == "tokens per minute"
    assert diagnostics["retry_after_seconds"] == 7
    assert diagnostics["retry_not_before"]
    assert diagnostics["headers"]["x-ratelimit-reset-tokens"] == "7.66s"
    assert "private" not in json.dumps(diagnostics)
    assert "secret" not in json.dumps(diagnostics)
    assert "fixture-key" not in str(caught.value)


def test_429_without_diagnostics_does_not_invent_limit_or_reset():
    from app.automation_agent import _rate_limit_diagnostics
    diagnostics = _rate_limit_diagnostics(httpx.Response(429, content=b"unstructured response"))
    assert diagnostics["limit"] is None
    assert diagnostics["provider_code"] is None
    assert diagnostics["headers"] == {}
    assert "retry_not_before" not in diagnostics


def test_rate_limit_survives_mcp_unwind_and_worker_cleanup(monkeypatch):
    from app.analysis_worker import _finish_build_error
    from app.automation_agent import ProviderRateLimited
    context = _context()
    context.build.execution_mode = "agent"
    calls = []
    diagnostics = {"http_status": 429, "provider_code": "rate_limit_exceeded", "retry_after_seconds": 7}

    async def completion(_settings, messages, _tools):
        calls.append(copy.deepcopy(messages))
        if len(calls) == 1:
            return {"role": "assistant", "tool_calls": [{"id": "model-inspect-1", "type": "function",
                    "function": {"name": "inspect_locked_build", "arguments": "{}"}}],
                    "_tellsmith_usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}}
        raise ProviderRateLimited(diagnostics)

    monkeypatch.setattr("app.automation_agent._groq_completion", completion)
    monkeypatch.setattr("app.analysis_worker.build_scope_is_current", lambda *_args: True)
    with pytest.raises(Exception) as caught:
        asyncio.run(run_agent_build(context.build, "owner", context.db, context.workflow,
                                   context.workflow_id, context.client, Settings(automation_agent_enabled=True)))
    original_calls = copy.deepcopy(context.build.agent_observability["tool_calls"])
    _finish_build_error(context.build, caught.value)
    assert context.build.error_code == "provider_rate_limited"
    assert context.build.status == "failed"
    assert context.build.lease_owner is None
    assert context.build.lease_expires_at is None
    assert context.build.completed_at
    observed = context.build.agent_observability
    assert observed["stop_reason"] == "provider_rate_limited"
    assert observed["provider_error"] == diagnostics
    assert observed["tool_calls"] == original_calls
    assert observed["tool_call_count"] == 1
    assert observed["tool_calls"][0]["tool_result_included_in_model_request"] is True
    assert observed["provider_usage"] == [{"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}]
    assert "_tellsmith_usage" not in json.dumps(calls[1])
    assert context.build.test_results == {}


def test_provider_failure_after_complete_evidence_finalizes_from_backend(monkeypatch):
    from app.analysis_worker import _finish_build_error
    from app.automation_agent import ProviderRateLimited
    context = _context()
    context.build.execution_mode = "agent"
    context.build.agent_observability = {"stop_reason": "provider_rate_limited",
                                         "provider_error": {"http_status": 429, "provider_code": "rate_limit_exceeded"},
                                         "tool_calls": []}
    context.build.test_results = {
        name: {"passed": True, "verdict": "passed", "execution_id": f"fixture-{name}"}
        for name in CASE_NAMES
    }
    _finish_build_error(context.build, ProviderRateLimited(context.build.agent_observability["provider_error"]))
    assert context.build.status == "succeeded"
    assert context.build.error_code is None
    assert context.build.agent_observability["finalization_mode"] == "backend_evidence_recovery"
    assert context.build.agent_observability["provider_error"]["http_status"] == 429


def test_completion_records_numeric_usage_without_raw_response(monkeypatch):
    from app.automation_agent import _groq_completion
    client_type = httpx.AsyncClient
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, json={
        "choices": [{"message": {"role": "assistant", "content": None, "tool_calls": []}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12, "raw": "private"},
        "other": "private-response",
    }))
    monkeypatch.setattr("app.automation_agent.httpx.AsyncClient", lambda **kwargs:
                        client_type(transport=transport, **kwargs))
    result = asyncio.run(_groq_completion(Settings(groq_api_key="fixture-key"), [], []))
    assert result["_tellsmith_usage"] == {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}
    assert "private" not in json.dumps(result)
