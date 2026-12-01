"""Opt-in worker-local MCP tool loop for the bounded lead-routing build."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Literal

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import AutomationBuild
from app.n8n_client import N8nClient


CASE_NAMES = ("valid_na", "missing_email", "unsupported_region", "crm_503", "unexpected_201")
MAX_AGENT_TOOL_CALLS = 16  # inspect + 5 executions + 5 evidence reads + finalize + 4 recovery turns


class ProviderRateLimited(RuntimeError):
    """Only allowlisted diagnostics; never retain the provider's response body."""

    def __init__(self, diagnostics: dict[str, Any]):
        super().__init__("Groq rate limited the automation agent (HTTP 429).")
        self.diagnostics = diagnostics


def _rate_limit_diagnostics(response: httpx.Response) -> dict[str, Any]:
    observed = _now()
    headers: dict[str, str] = {}
    for name in ("x-ratelimit-limit-requests", "x-ratelimit-limit-tokens",
                 "x-ratelimit-remaining-requests", "x-ratelimit-remaining-tokens"):
        value = response.headers.get(name, "")
        if re.fullmatch(r"\d{1,15}", value):
            headers[name] = value
    for name in ("x-ratelimit-reset-requests", "x-ratelimit-reset-tokens"):
        value = response.headers.get(name, "")
        if len(value) <= 64 and re.fullmatch(r"(?:\d+(?:\.\d+)?(?:ms|s|m|h|d))+", value):
            headers[name] = value
    retry_after = response.headers.get("retry-after", "")
    delay = None
    if re.fullmatch(r"\d{1,8}(?:\.\d{1,6})?", retry_after):
        delay = float(retry_after)
    elif len(retry_after) <= 64:
        try:
            date = parsedate_to_datetime(retry_after)
            if date.tzinfo:
                delay = max(0, (date - observed).total_seconds())
        except (ValueError, TypeError, OverflowError):
            pass
    result: dict[str, Any] = {"http_status": 429, "observed_at": observed.isoformat(),
                              "headers": headers, "provider_code": None, "limit": None}
    if delay is not None and delay <= 31536000:
        headers["retry-after"] = retry_after
        result["retry_after_seconds"] = delay
        result["retry_not_before"] = (observed + timedelta(seconds=delay)).isoformat()
    try:
        body = response.json()
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        # Never persist arbitrary provider fields: a response may echo source
        # text, credentials or identifiers. Extract only known codes/units.
        if isinstance(error.get("code"), str) and error["code"] in {"rate_limit_exceeded", "rate_limit_error", "insufficient_quota"}:
            result["provider_code"] = error["code"]
        message = error.get("message")
        if isinstance(message, str):
            match = re.search(r"\bon\s+(requests per minute|requests per day|tokens per minute|tokens per day|input tokens per minute|output tokens per minute)\b", message, re.IGNORECASE)
            if match:
                result["limit"] = match.group(1).lower()
    return result


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_result(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def _observability(context: "AgentBuildContext", *, stop_reason: str | None = None) -> dict[str, Any]:
    value = dict(context.build.agent_observability or {})
    value.setdefault("model", context.model)
    value.setdefault("tool_calls", [])
    value["tool_call_count"] = len(value["tool_calls"])
    value["elapsed_ms"] = max(0, int((time.monotonic() - context.started_monotonic) * 1000))
    if stop_reason:
        value["stop_reason"] = stop_reason
        value["completed_at"] = _now().isoformat()
    context.build.agent_observability = value
    context.db.commit()
    return value


@dataclass
class AgentBuildContext:
    db: Session
    build: AutomationBuild
    owner: str
    workflow: dict[str, Any]
    workflow_id: str
    client: N8nClient
    deadline: float
    model: str = ""
    started_monotonic: float = field(default_factory=time.monotonic)
    workflow_verified: bool = False
    tool_calls: int = 0
    results: dict[str, dict[str, Any]] = field(default_factory=dict)

    def check_budget(self) -> None:
        if time.monotonic() >= self.deadline:
            raise RuntimeError("Agent deadline exceeded.")
        if self.tool_calls >= MAX_AGENT_TOOL_CALLS:
            raise RuntimeError("Agent tool-call budget exhausted.")
        self.tool_calls += 1

    def check_build(self) -> AutomationBuild:
        current = self.db.scalar(select(AutomationBuild).where(
            AutomationBuild.id == self.build.id,
            AutomationBuild.lease_owner == self.owner,
        ).with_for_update().execution_options(populate_existing=True))
        if not current or current.status == "cancelled":
            raise RuntimeError("Build is cancelled or no longer owned by this worker.")
        if not current.lease_expires_at or current.lease_expires_at <= _now():
            raise RuntimeError("Build lease expired.")
        if current.error_code == "external_outcome_unknown":
            raise RuntimeError("External outcome is unknown; further dispatch is blocked.")
        from app.analysis_worker import build_scope_is_current
        if not build_scope_is_current(self.db, current):
            raise RuntimeError("Locked scope is no longer current.")
        return current


def _finalize_from_persisted_evidence(context: AgentBuildContext) -> dict[str, Any]:
    """Finalize from durable case evidence without another model request."""
    current = context.check_build()
    missing = [name for name in CASE_NAMES if name not in context.results]
    if missing:
        raise RuntimeError("Evidence is incomplete; missing cases: " + ", ".join(missing))
    if any(not isinstance(row, dict) or not row.get("execution_id")
           or type(row.get("passed")) is not bool for row in context.results.values()):
        raise RuntimeError("Evidence is incomplete or has an unknown execution outcome.")
    if any(not row.get("passed") for row in context.results.values()):
        current.status = "failed"
        current.error_code = "agent_verification_failed"
        current.error_message = "One or more evidence-backed validation verdicts failed."
    else:
        current.status = "succeeded"
        current.error_code = None
        current.error_message = None
    current.completed_at = _now()
    current.test_results = context.results
    current.lease_owner = None
    current.lease_expires_at = None
    current.updated_at = _now()
    context.db.commit()
    return {"verified": current.status == "succeeded", "status": current.status,
            "case_count": len(context.results)}


def create_agent_mcp_server(context: AgentBuildContext) -> FastMCP:
    """Create an in-memory MCP server whose tools close over trusted context."""
    server = FastMCP("TellSmith locked-scope build agent")

    @server.tool()
    async def inspect_locked_build() -> dict[str, Any]:
        """Verify the immutable locked build and its remote workflow content."""
        context.check_budget()
        context.check_build()
        context.workflow_verified = await context.client.workflow_matches(context.workflow_id, context.workflow)
        if not context.workflow_verified:
            raise RuntimeError("Remote workflow content does not match the locked build.")
        return {"verified": True, "scope_hash": context.build.scope_hash, "workflow_verified": True}

    async def _execute_case(case_name: str) -> dict[str, Any]:
        """Run one case; the caller has already consumed the MCP budget."""
        current = context.check_build()
        if not context.workflow_verified:
            raise RuntimeError("Inspect and verify the workflow before execution.")
        if case_name in context.results:
            return {"deduplicated": True, **context.results[case_name]}
        # Every new dispatch rechecks the immutable remote workflow. This is
        # intentionally separate from the initial inspect call so a changed or
        # replaced workflow cannot receive a later case.
        if not await context.client.workflow_matches(context.workflow_id, context.workflow):
            raise RuntimeError("Remote workflow content does not match the locked build.")
        retrying = bool((current.agent_observability or {}).get("retry_request"))
        if retrying:
            from app.build_recovery import reconcile_dispatch
            context.db.commit()
            try:
                archived_ids = set((current.agent_observability.get("retry_recovery") or {}).get("historical_execution_ids") or [])
                current_result_ids = {
                    str(row.get("execution_id")) for row in (current.test_results or {}).values()
                    if isinstance(row, dict) and row.get("execution_id")
                }
                # Recovery may have already persisted one or more newly
                # dispatched cases. Reconcile the immutable archive plus
                # those current-attempt IDs, so verified cases are skipped
                # without allowing unexplained remote executions.
                expected_ids = archived_ids | current_result_ids
                reconciled = await reconcile_dispatch(current, context.client, context.workflow, expected_ids or None)
            except Exception:
                current.error_code = "external_outcome_unknown"
                current.error_message = "Reconciliation failed; test dispatch is blocked."
                _observability(context, stop_reason="external_outcome_unknown")
                raise RuntimeError("Reconciliation failed; test dispatch is blocked.") from None
            current = context.check_build()
            if time.monotonic() >= context.deadline:
                raise RuntimeError("Agent deadline exceeded before dispatch.")
            current.agent_observability = {**current.agent_observability,
                                           "retry_reconciliation": reconciled, "pending_case": case_name}
            context.db.commit()
        from app.automation import synthetic_validation_cases
        payloads = {name: payload for name, payload, _ in synthetic_validation_cases(context.build.specification)}
        from app.analysis_worker import build_case_passed
        observed = dict(current.agent_observability or {})
        observed["pending_case"] = case_name
        current.agent_observability = observed
        current.updated_at = _now()
        context.db.commit()
        try:
            result = await context.client.execute_case(context.workflow, context.workflow_id,
                                                       {**payloads[case_name], "tellsmith_test_case": case_name})
        except Exception:
            # A request may have reached n8n even when the client timed out.
            # Keep the pending marker so recovery remains fail-closed.
            raise
        verdict = build_case_passed(case_name, result)
        record = {"verdict": "passed" if verdict else "failed", "passed": verdict, **result}
        context.results[case_name] = record
        current.test_results = {**(current.test_results or {}), case_name: record}
        if result.get("execution_id"):
            observed = dict(current.agent_observability or {})
            observed.pop("pending_case", None)
            current.agent_observability = observed
        if not result.get("execution_id"):
            current.error_code = "external_outcome_unknown"
            current.error_message = "n8n execution outcome requires reconciliation before retry."
        current.updated_at = _now()
        context.db.commit()
        return record

    def _compact_case(record: dict[str, Any]) -> dict[str, Any]:
        return {key: record.get(key) for key in
                ("verdict", "passed", "execution_id", "execution_status", "http_status", "error_node", "error_message")
                if key in record}

    @server.tool()
    async def execute_validation_case(case_name: Literal["valid_na", "missing_email", "unsupported_region", "crm_503", "unexpected_201"]) -> dict[str, Any]:
        """Execute one fixed lead-routing validation case against the verified workflow."""
        context.check_budget()
        return await _execute_case(case_name)

    @server.tool()
    async def execute_remaining_validation_suite() -> dict[str, Any]:
        """Run each missing fixed validation case once and return compact evidence."""
        context.check_budget()
        context.check_build()
        if not context.workflow_verified:
            raise RuntimeError("Inspect and verify the workflow before execution.")
        remaining = [name for name in CASE_NAMES if name not in context.results]
        summary: list[dict[str, Any]] = []
        for case_name in remaining:
            context.check_build()
            if not await context.client.workflow_matches(context.workflow_id, context.workflow):
                raise RuntimeError("Remote workflow content does not match the locked build.")
            record = await _execute_case(case_name)
            summary.append(_compact_case(record))
            if not record.get("execution_id"):
                raise RuntimeError("Validation outcome is unknown; further dispatch is blocked.")
        return {"executed": summary, "already_verified": sorted(set(CASE_NAMES) - set(remaining)),
                "remaining": [name for name in CASE_NAMES if name not in context.results]}

    @server.tool()
    async def get_execution_evidence(case_name: Literal["valid_na", "missing_email", "unsupported_region", "crm_503", "unexpected_201"]) -> dict[str, Any]:
        """Return persisted evidence for a case; never invents a verdict."""
        context.check_budget()
        context.check_build()
        if case_name not in context.results:
            raise RuntimeError("Execute this validation case before requesting its evidence.")
        return context.results[case_name]

    @server.tool()
    async def finalize_verified_build() -> dict[str, Any]:
        """Finalize only when all five evidence-backed verdicts exist."""
        context.check_budget()
        return _finalize_from_persisted_evidence(context)

    return server


def _tool_schema(tool: Any) -> dict[str, Any]:
    if hasattr(tool, "model_dump"):
        dumped = tool.model_dump(mode="json", by_alias=True)
    else:
        dumped = {"name": tool.name, "description": tool.description, "input_schema": tool.inputSchema}
    return {"type": "function", "function": {
        "name": dumped.get("name"),
        "description": dumped.get("description", ""),
        "parameters": dumped.get("inputSchema") or dumped.get("input_schema") or {"type": "object"},
    }}


async def _groq_completion(settings: Settings, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
    if not settings.groq_api_key:
        raise RuntimeError("Groq is not configured for the automation agent.")
    headers = {"Authorization": f"Bearer {settings.groq_api_key}", "Content-Type": "application/json"}
    payload = {"model": settings.groq_model, "messages": messages, "tools": tools,
               "tool_choice": "auto", "temperature": 0, "max_tokens": 1000}
    timeout = min(settings.groq_timeout_seconds, 30.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post("https://api.groq.com/openai/v1/chat/completions", headers=headers, json=payload)
    if response.status_code == 429:
        raise ProviderRateLimited(_rate_limit_diagnostics(response))
    if response.status_code >= 400:
        raise RuntimeError(f"Groq tool-calling request failed with HTTP {response.status_code}.")
    body = response.json()
    choice = ((body.get("choices") or [{}])[0]).get("message") or {}
    if not isinstance(choice, dict):
        return {}
    usage = body.get("usage") or {}
    safe_usage = {key: usage[key] for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                  if isinstance(usage, dict) and type(usage.get(key)) is int and usage[key] >= 0}
    # Internal envelope removed before adding the assistant message to history.
    return {**choice, "_tellsmith_usage": safe_usage}


async def run_agent_build(build: AutomationBuild, owner: str, db: Session, workflow: dict[str, Any],
                          workflow_id: str, client: N8nClient, settings: Settings) -> None:
    """Run one bounded model-selected MCP session; never falls back silently."""
    context = AgentBuildContext(db=db, build=build, owner=owner, workflow=workflow,
                                workflow_id=workflow_id, client=client,
                                deadline=time.monotonic() + settings.automation_agent_deadline_seconds,
                                model=settings.groq_model)
    # Preserve already persisted case evidence across worker recovery. The
    # agent may inspect and report it, but must not resend an external request.
    context.results = dict(build.test_results or {})
    from app.build_recovery import retry_metadata
    build.agent_observability = {**retry_metadata(build), "model": settings.groq_model, "tool_calls": [], "tool_call_count": 0,
                                 "started_at": _now().isoformat(), "stop_reason": None}
    db.commit()
    server = create_agent_mcp_server(context)
    completed_cases = sorted(context.results)
    remaining_cases = [name for name in CASE_NAMES if name not in context.results]
    system = ("You operate one TellSmith locked lead-routing build. Use only the provided tools. "
              "Inspect first, then choose execute_remaining_validation_suite for the remaining fixed "
              "validation cases when possible; it runs each missing case exactly once and returns "
              "compact evidence. Retrieve individual evidence only when needed, then finalize. "
              "Already completed cases are immutable and must not "
              f"be dispatched again: {completed_cases}. Remaining cases: {remaining_cases}. "
              "Never claim success without tool evidence. "
              f"Immutable locked specification: {_safe_result(build.specification)}")
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    async with create_connected_server_and_client_session(server) as session:
        listed = await session.list_tools()
        tools = [_tool_schema(tool) for tool in listed.tools]
        if not tools:
            raise RuntimeError("Worker-local MCP tools/list returned no tools.")
        for _ in range(settings.automation_agent_max_tool_calls):
            if time.monotonic() >= context.deadline:
                _observability(context, stop_reason="deadline_exceeded")
                raise RuntimeError("Automation agent deadline exceeded.")
            for item in (build.agent_observability or {}).get("tool_calls", []):
                if item.get("tool_result_included_in_model_request") is False:
                    item["tool_result_included_in_model_request"] = True
            _observability(context)
            try:
                message = await _groq_completion(settings, messages, tools)
            except ProviderRateLimited as exc:
                build.error_code = "provider_rate_limited"
                build.error_message = "Groq rate limited the automation agent (HTTP 429). Retry only after checking the provider limits."
                build.agent_observability = {**(build.agent_observability or {}),
                                             "provider_error": exc.diagnostics}
                _observability(context, stop_reason="provider_rate_limited")
                raise
            except Exception as exc:
                _observability(context, stop_reason=f"provider_error:{type(exc).__name__}")
                raise
            usage = message.pop("_tellsmith_usage", {})
            if usage:
                observed = dict(build.agent_observability or {})
                observed["provider_usage"] = [*observed.get("provider_usage", []), usage]
                build.agent_observability = observed
                _observability(context)
            calls = message.get("tool_calls") or []
            if not calls:
                _observability(context, stop_reason="no_tool_call")
                raise RuntimeError("Automation agent returned no tool call before finalization.")
            messages.append(message)
            for call in calls:
                name = ((call.get("function") or {}).get("name"))
                raw_args = ((call.get("function") or {}).get("arguments")) or "{}"
                result = None
                event = {"id": str(call.get("id") or ""), "tool": name,
                         "allowed": name in {"inspect_locked_build", "execute_validation_case",
                                             "execute_remaining_validation_suite", "get_execution_evidence",
                                             "finalize_verified_build"},
                         "tool_result_included_in_model_request": False}
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    result = await session.call_tool(name, args)
                    content = getattr(result, "content", [])
                    text = next((item.text for item in content if hasattr(item, "text")), _safe_result(content))
                    event["mcp_error"] = bool(getattr(result, "isError", False))
                    try:
                        parsed = json.loads(text)
                        if isinstance(parsed, dict):
                            event["execution_id"] = parsed.get("execution_id")
                    except (TypeError, ValueError):
                        pass
                except Exception as exc:
                    text = _safe_result({"error": str(exc)[:200]})
                    event["mcp_error"] = True
                    event["error_type"] = type(exc).__name__
                build.agent_observability.setdefault("tool_calls", []).append(event)
                _observability(context)
                messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": text})
                if event["mcp_error"]:
                    _observability(context, stop_reason="mcp_error")
                    raise RuntimeError("MCP tool call failed; agent loop stopped without another model request.")
                # The suite tool is deliberately the only operation that
                # dispatches the fixed five cases. Once it returns complete,
                # calculate the final status from the persisted evidence and
                # stop without spending a third Groq request on finalization.
                if name == "execute_remaining_validation_suite" and set(context.results) >= set(CASE_NAMES):
                    final = _finalize_from_persisted_evidence(context)
                    event["backend_finalized"] = True
                    event["final_status"] = final["status"]
                    _observability(context, stop_reason="verified" if final["verified"] else "validation_failed")
                    return
                if name == "finalize_verified_build" and not getattr(result, "isError", False):
                    _observability(context, stop_reason="verified")
                    return
        _observability(context, stop_reason="tool_call_budget_exhausted")
        raise RuntimeError("Automation agent exhausted its tool-call budget without finalization.")
