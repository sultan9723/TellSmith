"""Transport-shaped fixtures, not live n8n execution."""
import asyncio
from types import SimpleNamespace
from datetime import datetime, timezone

from app.config import Settings
from app.n8n_client import N8nClient, n8n_import_payload, workflow_content_hash


def test_workflow_hash_covers_canonical_import_content_only():
    workflow = {"name": "w", "nodes": [{"id": "n", "webhookId": "server-only"}],
                "connections": {}, "settings": {"executionOrder": "v1"},
                "active": False, "meta": {"tellsmith_scope_hash": "scope"}, "tags": []}
    assert n8n_import_payload(workflow) == {"name": "w", "nodes": [{"id": "n", "webhookId": "server-only"}],
                                            "connections": {}, "settings": {"executionOrder": "v1"}}
    assert workflow_content_hash(workflow) != workflow_content_hash({**workflow, "name": "changed"})
    assert workflow_content_hash(workflow) == workflow_content_hash({**workflow, "active": True, "meta": {"other": "value"}, "tags": [{"id": 1}]})


def test_workflow_reuse_requires_matching_remote_content(monkeypatch):
    client = N8nClient(Settings(n8n_base_url="http://127.0.0.1:5688", n8n_api_key="fixture"))
    expected = {"name": "w", "nodes": [{"id": "n", "name": "Webhook", "type": "n8n-nodes-base.webhook",
                                           "typeVersion": 2, "position": [0, 0], "parameters": {}}],
                "connections": {}, "settings": {"executionOrder": "v1"}, "active": False,
                "meta": {"tellsmith_scope_hash": "scope"}}
    remote = {**expected, "id": "remote", "active": True,
              "nodes": [{**expected["nodes"][0], "webhookId": "generated-by-n8n"}]}
    async def request(_method, _path, **_kwargs):
        return remote
    monkeypatch.setattr(client, "_request", request)
    assert asyncio.run(client.workflow_matches("remote", expected)) is True
    remote["nodes"][0]["parameters"] = {"path": "different"}
    assert asyncio.run(client.workflow_matches("remote", expected)) is False


def test_execution_lookup_does_not_reuse_old_or_ambiguous_execution(monkeypatch):
    client = N8nClient(Settings(n8n_base_url="http://127.0.0.1:5688", n8n_api_key="fixture"))
    async def request(*_args, **_kwargs):
        return {"data": [{"workflowId": "workflow", "id": "old", "startedAt": "2025-01-01T00:00:00Z"}]}
    monkeypatch.setattr(client, "_request", request)
    result = asyncio.run(client._find_execution("workflow", datetime.now(timezone.utc)))
    assert result["execution_id"] is None


def test_execution_detail_extracts_boundary_not_request_receipt(monkeypatch):
    client = N8nClient(Settings(n8n_base_url="http://127.0.0.1:5688", n8n_api_key="fixture"))
    async def request(_method, path, **_kwargs):
        if path.endswith("/executions"):
            return {"data": [{"workflowId": "workflow", "id": "synthetic", "startedAt": "2026-01-01T00:00:01Z"}]}
        return {"status": "error", "data": {"resultData": {
            "runData": {"Update mock CRM": [{}]},
            "error": {"node": {"name": "Update mock CRM"}, "message": "503"},
        }}}
    monkeypatch.setattr(client, "_request", request)
    result = asyncio.run(client._find_execution("workflow", datetime(2026, 1, 1, tzinfo=timezone.utc)))
    assert result["error_node"] == "Update mock CRM"
    assert result["execution_status"] == "error"
    assert result["crm_node_executed"] is True
    assert result["crm_request_observed"] is None


def test_recovery_preflight_is_read_only_and_blocks_unreconciled_executions(monkeypatch):
    from evaluation.inspect_build_recovery import inspect_remote
    workflow = {"name": "fixture", "nodes": [], "connections": {}, "settings": {}}
    monkeypatch.setattr("evaluation.inspect_build_recovery.n8n_workflow", lambda *_args: workflow)
    build = SimpleNamespace(id="build", scope_hash="scope", workflow_hash=workflow_content_hash(workflow),
        n8n_workflow_id="existing", specification={}, test_results={}, error_code="build_failed",
        agent_observability={"tool_calls": [{"tool": "inspect_locked_build", "mcp_error": False}]})

    class ReadOnlyClient:
        matches = True
        page = {"data": [], "nextCursor": None}

        async def workflow_matches(self, workflow_id, expected):
            assert workflow_id == "existing" and expected == workflow
            return self.matches

        async def workflow_metadata(self, workflow_id):
            assert workflow_id == "existing"
            return {"active": True}

        async def _request(self, method, path, **kwargs):
            assert method == "GET" and path == "/api/v1/executions"
            assert kwargs["params"]["workflowId"] == "existing"
            return self.page

    client = ReadOnlyClient()
    assert asyncio.run(inspect_remote(build, client))["blockers"] == []
    client.page = {"data": [{"id": "execution-1"}], "nextCursor": "more"}
    result = asyncio.run(inspect_remote(build, client))
    assert result["execution_ids"] == ["execution-1"] and result["blockers"]
    client.page = {"data": []}
    build.error_code = "external_outcome_unknown"
    assert asyncio.run(inspect_remote(build, client))["blockers"]
    client.matches = False
    assert asyncio.run(inspect_remote(build, client))["remote_content_matches"] is False
