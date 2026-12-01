"""Small server-side adapter for the documented n8n API-key interface."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx

from app.config import Settings


_N8N_READ_ONLY_FIELDS = {"active", "id", "createdAt", "updatedAt", "versionId", "meta", "tags"}
_N8N_IMPORT_FIELDS = {"name", "nodes", "connections", "settings", "staticData", "pinData"}


def n8n_import_payload(workflow: dict[str, Any]) -> dict[str, Any]:
    """Return the canonical content sent to n8n's create-workflow API."""
    return {key: value for key, value in workflow.items()
            if key not in _N8N_READ_ONLY_FIELDS and key in _N8N_IMPORT_FIELDS}


def workflow_content_hash(workflow: dict[str, Any]) -> str:
    """Hash the canonical import representation, not n8n server metadata."""
    import hashlib
    import json
    return hashlib.sha256(json.dumps(n8n_import_payload(workflow), sort_keys=True,
                                     separators=(",", ":"), default=str).encode()).hexdigest()


def _remote_import_payload(workflow: dict[str, Any]) -> dict[str, Any]:
    payload = n8n_import_payload(workflow)
    nodes = payload.get("nodes")
    if isinstance(nodes, list):
        payload["nodes"] = [{key: value for key, value in node.items() if key != "webhookId"}
                             if isinstance(node, dict) else node for node in nodes]
    return payload


class N8nUnavailable(RuntimeError):
    pass


class N8nClient:
    def __init__(self, settings: Settings):
        if not settings.n8n_base_url or not settings.n8n_api_key:
            raise N8nUnavailable("Configure server-side N8N_BASE_URL and N8N_API_KEY.")
        self.base = settings.n8n_base_url.rstrip("/")
        self.headers = {"X-N8N-API-KEY": settings.n8n_api_key, "Content-Type": "application/json"}
        self.timeout = settings.n8n_timeout_seconds

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        async with httpx.AsyncClient(base_url=self.base, headers=self.headers, timeout=self.timeout) as client:
            response = await client.request(method, path, **kwargs)
        if response.status_code >= 400:
            raise N8nUnavailable(f"n8n API returned HTTP {response.status_code}.")
        try:
            body = response.json()
        except ValueError as exc:
            raise N8nUnavailable("n8n API returned a non-JSON response.") from exc
        return body if isinstance(body, dict) else {"data": body}

    async def import_workflow(self, workflow: dict[str, Any]) -> str:
        payload = n8n_import_payload(workflow)
        body = await self._request("POST", "/api/v1/workflows", json=payload)
        workflow_id = body.get("id") or (body.get("data") or {}).get("id")
        if not workflow_id:
            raise N8nUnavailable("n8n import did not return a workflow ID.")
        await self._request("POST", f"/api/v1/workflows/{workflow_id}/activate")
        return str(workflow_id)

    async def workflow_metadata(self, workflow_id: str) -> dict[str, Any]:
        body = await self._request("GET", f"/api/v1/workflows/{workflow_id}")
        data = body.get("data", body)
        return data if isinstance(data, dict) else {}

    async def workflow_matches(self, workflow_id: str, expected: dict[str, Any]) -> bool:
        """Verify remote workflow content, rather than trusting its name/hash marker."""
        remote = await self.workflow_metadata(workflow_id)
        expected_payload = _remote_import_payload(expected)
        remote_payload = _remote_import_payload(remote)
        # n8n adds optional persistence fields on read; compare only the
        # fields that were part of TellSmith's submitted representation.
        return {key: remote_payload.get(key) for key in expected_payload} == expected_payload

    async def execute_case(self, workflow: dict[str, Any], workflow_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        trigger = next((node for node in workflow.get("nodes", []) if node.get("id") == "trigger"), None)
        path = (trigger or {}).get("parameters", {}).get("path")
        if not path:
            raise N8nUnavailable("Generated workflow has no callable webhook path.")
        started = datetime.now(timezone.utc)
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(f"{self.base}/webhook/{path}", json=payload)
        execution = await self._find_execution(workflow_id, started)
        try:
            body = response.json() if response.content else None
        except ValueError:
            body = None
        return {"http_status": response.status_code, "response": body, **execution}

    async def _find_execution(self, workflow_id: str, started: datetime) -> dict[str, Any]:
        body = await self._request("GET", "/api/v1/executions", params={"workflowId": workflow_id, "limit": 10})
        entries = body.get("data", body.get("results", []))
        if not isinstance(entries, list):
            return {"execution_id": None, "crm_request_observed": None}
        candidates = []
        for entry in entries:
            if not isinstance(entry, dict) or str(entry.get("workflowId")) != workflow_id:
                continue
            created = entry.get("startedAt") or entry.get("createdAt")
            candidates.append((created or "", entry.get("id")))
        fresh = []
        for created, identifier in candidates:
            try:
                timestamp = datetime.fromisoformat(str(created).replace("Z", "+00:00"))
                if timestamp >= started:
                    fresh.append((created, identifier))
            except (TypeError, ValueError):
                continue
        candidates = fresh
        if len(candidates) != 1:
            return {"execution_id": None, "crm_request_observed": None}
        execution_id = str(max(candidates)[1]) if max(candidates)[1] else None
        if not execution_id:
            return {"execution_id": None, "crm_request_observed": None}
        try:
            detail = await self._request("GET", f"/api/v1/executions/{execution_id}", params={"includeData": "true"})
            result_data = (detail.get("data") or {}).get("resultData") or {}
            run_data = result_data.get("runData", {})
            error = result_data.get("error") or {}
            error_context = error.get("context") if isinstance(error, dict) else {}
            if not isinstance(error_context, dict):
                error_context = {}
            response_context = error_context.get("response") if isinstance(error_context.get("response"), dict) else {}
            node_name = (error.get("node") or {}).get("name") if isinstance(error, dict) else None
            if not node_name and run_data:
                node_name = list(run_data)[-1]
            return {"execution_id": execution_id, "execution_status": detail.get("status"),
                    "error_node": node_name,
                    "error_message": str(error.get("message", ""))[:300],
                    "error_description": str(error.get("description", ""))[:160],
                    "error_status": response_context.get("statusCode"),
                    "crm_node_executed": "Update mock CRM" in run_data,
                    "crm_request_observed": None}
        except N8nUnavailable:
            return {"execution_id": execution_id, "crm_request_observed": None}


async def execute_n8n_cases(settings: Settings, workflow: dict[str, Any], cases: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    client = N8nClient(settings)
    workflow_id = await client.import_workflow(workflow)
    results = []
    for case in cases:
        results.append({"case": case["name"], **(await client.execute_case(workflow, workflow_id, case["payload"]))})
    return workflow_id, results
