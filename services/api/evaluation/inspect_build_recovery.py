"""Read-only recovery preflight. Never enqueue, import, activate or execute.

Run from services/api: python -m evaluation.inspect_build_recovery BUILD_UUID
The failed build is deliberately retained; retry requires an authenticated API request.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import uuid

from app.analysis_worker import build_scope_is_current
from app.automation import n8n_workflow
from app.config import get_settings
from app.db import SessionLocal
from app.models import AutomationBuild
from app.n8n_client import N8nClient, workflow_content_hash


async def inspect_remote(build, client: N8nClient) -> dict:
    workflow = n8n_workflow(build.specification, None, {
        "tellsmith_build_id": str(build.id), "tellsmith_scope_hash": build.scope_hash,
    })
    report = {"build_id": str(build.id), "scope_hash": build.scope_hash,
              "workflow_hash": build.workflow_hash, "workflow_id": build.n8n_workflow_id,
              "generated_hash_matches": workflow_content_hash(workflow) == build.workflow_hash,
              "remote_content_matches": False, "execution_ids": [], "blockers": []}
    if not report["generated_hash_matches"] or not build.n8n_workflow_id:
        report["blockers"].append("A verified persisted workflow identity is required; do not re-import.")
        return report
    report["remote_content_matches"] = await client.workflow_matches(build.n8n_workflow_id, workflow)
    if not report["remote_content_matches"]:
        report["blockers"].append("Remote workflow differs from the immutable build; do not dispatch.")
        return report
    metadata = await client.workflow_metadata(build.n8n_workflow_id)
    report["workflow_active"] = metadata.get("active") is True
    if not report["workflow_active"]:
        report["blockers"].append("Workflow is not active; no activation was attempted.")
    page = await client._request("GET", "/api/v1/executions",
                                 params={"workflowId": build.n8n_workflow_id, "limit": 100})
    rows = page.get("data")
    if not isinstance(rows, list):
        report["blockers"].append("Execution listing was not understood; external state is unknown.")
        return report
    report["execution_ids"] = [str(row["id"]) for row in rows if isinstance(row, dict) and row.get("id")]
    if rows or page.get("nextCursor") or build.test_results:
        report["blockers"].append("Existing execution evidence needs per-case reconciliation before any retry.")
    report["empty_execution_listing"] = not rows and not page.get("nextCursor")
    # An empty listing alone cannot prove that a webhook was never dispatched.
    observed = build.agent_observability or {}
    calls = observed.get("tool_calls") or []
    report["recorded_calls_inspection_only"] = bool(calls) and all(
        call.get("tool") == "inspect_locked_build" and call.get("mcp_error") is False for call in calls)
    if build.error_code == "external_outcome_unknown" or not report["recorded_calls_inspection_only"]:
        report["blockers"].append("Dispatch history is uncertain; inspect logs and CRM requests before retry.")
    return report


async def inspect(build_id: uuid.UUID) -> dict:
    with SessionLocal() as db:
        build = db.get(AutomationBuild, build_id)
        if build is None:
            raise ValueError("Build not found")
        current = build_scope_is_current(db, build)
        report = await inspect_remote(build, N8nClient(get_settings()))
        report.update(status=build.status, attempt=build.attempt, execution_mode=build.execution_mode,
                      scope_current=current, retry_endpoint_available=True,
                      provider_reset_known=bool((build.agent_observability or {}).get("provider_error", {}).get("retry_not_before")))
        if not current or build.status != "failed" or build.execution_mode != "agent" or build.lease_owner:
            report["blockers"].append("A failed, unleased agent build with current locked scope is required.")
        report["action"] = "Read-only preflight. No build was requeued and no workflow was executed."
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build_id", type=uuid.UUID)
    args = parser.parse_args()
    try:
        result = asyncio.run(inspect(args.build_id))
    except Exception as exc:
        # HTTP/DB exceptions can include URLs, headers or payloads.
        print(json.dumps({"error_type": type(exc).__name__, "message": "Recovery inspection failed; no action taken."}))
        raise SystemExit(1) from None
    print(json.dumps(result, indent=2))
    raise SystemExit(1 if result["blockers"] else 0)
