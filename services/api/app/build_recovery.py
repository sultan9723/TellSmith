"""Explicit, pre-dispatch agent retry support over existing build metadata."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import math
import re

from fastapi import HTTPException


class RecoveryBlocked(RuntimeError):
    pass


SUPPORTED_CASES = {"valid_na", "missing_email", "unsupported_region", "crm_503", "unexpected_201"}


def is_safe_preimport_failure(build) -> bool:
    """True only for a failed agent attempt proven to stop before import/dispatch.

    Older workers could fail while generating the workflow (before an n8n
    workflow id was persisted).  This narrow recovery is safe only when no
    model/tool/execution evidence exists and the worker recorded its failure
    as a pre-dispatch worker error.
    """
    observed = build.agent_observability or {}
    return (
        build.error_code == "build_failed"
        and observed.get("stop_reason") == "worker_error"
        and not build.n8n_workflow_id
        and not observed.get("tool_calls")
        and not build.test_results
        and not observed.get("pending_case")
        and not observed.get("external_outcome_unknown")
    )


def has_safe_partial_results(build) -> bool:
    """Return true only for complete, bounded evidence for a subset of cases."""
    observed = build.agent_observability or {}
    results = build.test_results or {}
    if not results or len(results) >= len(SUPPORTED_CASES) or observed.get("pending_case") or observed.get("external_outcome_unknown"):
        return False
    if any(name not in SUPPORTED_CASES or not isinstance(row, dict)
           or not row.get("execution_id") or type(row.get("passed")) is not bool
           for name, row in results.items()):
        return False
    return True


def historical_execution_ids(build) -> set[str]:
    """Return archived plus current known execution identities for recovery."""
    results = build.test_results or {}
    prior = (build.agent_observability or {}).get("retry_recovery") or {}
    ids = {str(value) for value in prior.get("historical_execution_ids", [])}
    if ids and len(ids) < len(SUPPORTED_CASES):
        raise RecoveryBlocked("Evidence recovery has an incomplete archived execution set.")
    current_ids: set[str] = set()
    for name, row in results.items():
        if isinstance(row, dict) and (row.get("external_outcome_unknown") or row.get("pending_case")):
            raise RecoveryBlocked("Evidence recovery is blocked by an unknown external outcome.")
        if name not in SUPPORTED_CASES or not isinstance(row, dict) or not row.get("execution_id") \
                or type(row.get("passed")) is not bool:
            raise RecoveryBlocked("Evidence recovery requires known persisted case results.")
        execution_id = str(row["execution_id"])
        if execution_id in current_ids:
            raise RecoveryBlocked("Evidence recovery requires unique execution IDs.")
        current_ids.add(execution_id)
    if not ids and set(results) != SUPPORTED_CASES:
        raise RecoveryBlocked("Evidence recovery requires an archived set or all five persisted results.")
    return ids | current_ids


def retry_metadata(build) -> dict:
    observed = build.agent_observability or {}
    return {key: deepcopy(observed[key]) for key in ("attempt_history", "retry_request", "retry_recovery", "retry_reconciliation") if key in observed}


def archive_attempt(build) -> dict:
    observed = deepcopy(build.agent_observability or {})
    observed.pop("attempt_history", None)
    return {"attempt": build.attempt, "status": build.status, "execution_mode": build.execution_mode,
            "error_code": build.error_code, "error_message": build.error_message,
            "started_at": build.started_at.isoformat() if build.started_at else None,
            "completed_at": build.completed_at.isoformat() if build.completed_at else None,
            "workflow_id": build.n8n_workflow_id, "workflow_hash": build.workflow_hash,
            "scope_hash": build.scope_hash, "test_results": deepcopy(build.test_results or {}),
            "agent_observability": observed}


def require_no_previous_dispatch(build) -> None:
    observed = build.agent_observability or {}
    calls = observed.get("tool_calls") or []
    # A provider connection failure is retryable only when the persisted
    # attempt proves that the model was never reached and no remote case could
    # have been dispatched. The API performs a read-only n8n reconciliation
    # before queueing this narrowly defined recovery path.
    predispatch_connect_error = (
        observed.get("stop_reason") == "provider_error:ConnectError"
        and build.error_code == "build_failed"
        and not calls
        and not build.test_results
        and not observed.get("pending_case")
        and not observed.get("external_outcome_unknown")
    )
    # A bounded MCP failure can occur after the model selected a tool but
    # before any case request reached n8n.  It is safe only when every call
    # failed, no call carries an execution identity, and no pending/unknown
    # marker exists.  The subsequent route still performs a read-only remote
    # reconciliation before it can queue anything.
    predispatch_mcp_failure = (
        observed.get("stop_reason") in {"mcp_error", "provider_rate_limited"}
        and build.error_code == "provider_rate_limited"
        and bool(calls)
        # Inspection may have succeeded, or every MCP call may have failed
        # before dispatch. Every call must carry no execution identity.
        and (all(call.get("mcp_error") is True for call in calls)
             or any(call.get("tool") == "inspect_locked_build" and call.get("mcp_error") is False
                    for call in calls))
        and all(
            (call.get("tool") == "inspect_locked_build" and call.get("mcp_error") is False)
            or (call.get("mcp_error") is True and not call.get("execution_id"))
            for call in calls
        )
        and not build.test_results
        and not observed.get("pending_case")
        and not observed.get("external_outcome_unknown")
    )
    if (predispatch_connect_error or predispatch_mcp_failure
            or is_safe_preimport_failure(build) or has_safe_partial_results(build)):
        return
    if (build.error_code == "external_outcome_unknown" or observed.get("pending_case")
            or build.test_results or any(call.get("tool") != "inspect_locked_build"
                                         or call.get("mcp_error") is not False for call in calls)
            or (not calls and observed.get("stop_reason") != "provider_rate_limited")):
        raise HTTPException(409, "Prior execution outcome requires reconciliation; retry is blocked.")


def require_provider_reset(observed: dict, now: datetime) -> None:
    """Conservatively honor all recorded reset hints; never invent a delay."""
    diagnostics = observed.get("provider_error") or {}
    deadlines = []
    try:
        if diagnostics.get("retry_not_before"):
            deadlines.append(datetime.fromisoformat(diagnostics["retry_not_before"]))
        origin = datetime.fromisoformat(diagnostics["observed_at"]) if diagnostics.get("observed_at") else None
        if origin:
            seconds = diagnostics.get("retry_after_seconds")
            if seconds is not None:
                deadlines.append(origin + timedelta(seconds=float(seconds)))
            headers = diagnostics.get("headers") or {}
            for name in ("x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
                value = headers.get(name)
                if value:
                    if not re.fullmatch(r"(?:\d+(?:\.\d+)?(?:ms|s|m|h|d))+", value):
                        raise ValueError("Invalid reset duration")
                    units = {"ms": .001, "s": 1, "m": 60, "h": 3600, "d": 86400}
                    delay = sum(float(n) * units[u] for n, u in re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h|d)", value))
                    deadlines.append(origin + timedelta(seconds=delay))
        elif diagnostics.get("retry_after_seconds") is not None or diagnostics.get("headers"):
            raise ValueError("Reset origin is missing")
        wait = max([0.0, *((date - now).total_seconds() for date in deadlines)])
    except (ValueError, TypeError, OverflowError):
        raise HTTPException(409, "Provider reset diagnostics need review before retry.") from None
    if wait > 0:
        raise HTTPException(429, "Provider reset time has not elapsed.", headers={"Retry-After": str(math.ceil(wait))})


async def reconcile_dispatch(build, client, workflow: dict, expected_execution_ids: set[str] | None = None) -> dict:
    """No mutations. Fail closed on changed content or unmatched executions."""
    if not build.n8n_workflow_id:
        raise RecoveryBlocked("Retry requires the existing workflow ID; importing is blocked.")
    if not await client.workflow_matches(build.n8n_workflow_id, workflow):
        raise RecoveryBlocked("Existing workflow content differs from the immutable build.")
    metadata = await client.workflow_metadata(build.n8n_workflow_id)
    if metadata.get("active") is not True:
        raise RecoveryBlocked("Existing workflow is inactive; retry will not activate it.")
    page = await client._request("GET", "/api/v1/executions",
                                 params={"workflowId": build.n8n_workflow_id, "limit": 100})
    rows = page.get("data")
    if not isinstance(rows, list) or page.get("nextCursor"):
        raise RecoveryBlocked("Execution listing is incomplete; reconcile before dispatch.")
    expected = expected_execution_ids if expected_execution_ids is not None else {
        str(row["execution_id"]) for row in (build.test_results or {}).values() if row.get("execution_id")
    }
    if expected_execution_ids is None and len(expected) != len(build.test_results or {}):
        raise RecoveryBlocked("A persisted case has an unknown execution outcome.")
    if any(not isinstance(row, dict) or not row.get("id") or str(row.get("workflowId")) != build.n8n_workflow_id for row in rows):
        raise RecoveryBlocked("Execution listing has unverifiable identity.")
    actual = {str(row["id"]) for row in rows}
    if actual != expected or len(rows) != len(actual):
        raise RecoveryBlocked("Unmatched n8n executions require reconciliation before dispatch.")
    if (build.agent_observability or {}).get("pending_case"):
        raise RecoveryBlocked("A prior dispatch has an unknown outcome.")
    return {"checked_at": datetime.now(timezone.utc).isoformat(), "workflow_id": build.n8n_workflow_id,
            "workflow_content_verified": True, "execution_ids": sorted(actual)}
