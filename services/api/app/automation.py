"""Bounded automation-spec validation, n8n export, and mock execution."""

from __future__ import annotations

import uuid
import hashlib
import json
import re
from typing import Any

from fastapi import HTTPException


REQUIRED_SPEC_KEYS = ("trigger", "required_fields", "routing_rules", "actions", "failure_behavior")
_CONDITION_RE = re.compile(r'^\s*([A-Za-z_][A-Za-z0-9_]*)\s*==\s*["\']([^"\']+)["\']\s*$')
_ROUTE_ACTION_RE = re.compile(r"^\s*route\s+to\s+(.+?)\s*$", re.IGNORECASE)
# A rejection guard listing the supported regions. More than one region is the
# normal case -- a two-region routing policy cannot name its exclusions otherwise.
_REJECT_REGION_RE = re.compile(
    r"""region \s+ not \s+ in \s* \[ \s*
        ["'][^"']+["'] (?: \s*,\s* ["'][^"']+["'] )*
        \s* ,? \s* \]""",
    re.IGNORECASE | re.VERBOSE)
# The same guard stated as a fallback clause rather than an exclusion list, which
# is how a client actually says it: "any other region is rejected".
_REJECT_FALLBACK_RE = re.compile(
    r"""(?: any | all | every ) \s+ other \s+ regions? (?: \s+ (?:is|are) \s+ rejected )?
      | otherwise
      | (?: reject \s+ )? (?: any \s+ )? unsupported \s+ regions?""",
    re.IGNORECASE | re.VERBOSE)
_ROUTING_RULE_GAP = "Routing rules must use region equality and an explicit route destination."


def synthetic_validation_cases(spec: dict[str, Any]) -> list[tuple[str, dict[str, Any], bool]]:
    """Return fixed synthetic cases derived from the locked required fields."""
    required = [str(field) for field in (spec.get("required_fields") or [])
                if isinstance(field, str) and field]
    defaults = {"name": "Ada", "email": "ada@example.com", "region": "NA", "priority": "high"}

    def base() -> dict[str, Any]:
        return {field: defaults.get(field, f"synthetic-{field}") for field in required}

    valid = base()
    missing_email = base()
    missing_email.pop("email", None)
    unsupported = base()
    if "region" in required:
        unsupported["region"] = "EU"
    crm_503 = base()
    crm_503["simulate_crm_failure"] = True
    unexpected_201 = base()
    unexpected_201["simulate_crm_status"] = 201
    return [("valid_na", valid, True), ("missing_email", missing_email, False),
            ("unsupported_region", unsupported, False), ("crm_503", crm_503, False),
            ("unexpected_201", unexpected_201, False)]


def spec_hash(spec: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def locked_scope_spec(items: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[str]]:
    """Combine only engineer-locked configuration into the supported pattern."""
    configs = [item.get("configuration") for item in items if isinstance(item.get("configuration"), dict) and item.get("configuration")]
    if not configs:
        return None, ["Create a new proposed solution item, add the supported lead-validation configuration while it is proposed, then lock that item. Locked scope items are immutable."]
    merged: dict[str, Any] = {}
    for config in configs:
        if config.get("automation_pattern") and config["automation_pattern"] != "lead_validation_routing":
            return None, ["Only the lead_validation_routing automation pattern is supported in this milestone."]
        for key, value in config.items():
            if key in merged and merged[key] != value:
                return None, [f"Locked configuration is contradictory for '{key}'."]
            merged[key] = value
    merged.setdefault("name", "TellSmith locked lead routing")
    missing = validate_spec(merged)
    missing.extend(evidence_coverage_gaps(merged))
    return merged, list(dict.fromkeys(missing))


def resolve_system(spec: dict[str, Any], system_ref: Any) -> dict[str, Any] | None:
    """Resolve an action's system reference without interpreting model text."""
    if not isinstance(system_ref, str) or not system_ref.strip():
        return None
    wanted = system_ref.strip().casefold()
    for system in spec.get("systems", []) or []:
        if not isinstance(system, dict):
            continue
        name = system.get("name")
        if isinstance(name, str) and name.strip().casefold() == wanted:
            return system
    return None


def parse_routing_rule(rule: Any) -> tuple[str, str] | None:
    """Parse the supported equality rule grammar; never evaluate it as code."""
    if not isinstance(rule, dict):
        return None
    region = rule.get("region")
    queue = rule.get("queue")
    if isinstance(region, str) and region.strip() and isinstance(queue, str) and queue.strip():
        return region.strip(), queue.strip()
    condition = rule.get("condition")
    action = rule.get("action")
    if not isinstance(condition, str) or not isinstance(action, str):
        return None
    condition_match = _CONDITION_RE.fullmatch(condition)
    action_match = _ROUTE_ACTION_RE.fullmatch(action)
    if not condition_match or not action_match or condition_match.group(1).casefold() != "region":
        return None
    return condition_match.group(2).strip(), action_match.group(1).strip()


def is_supported_rejection_rule(rule: Any) -> bool:
    """Recognize the bounded unsupported-region guard without evaluating text as code.

    Two spellings of the same guard are accepted: an exclusion list naming the
    supported regions, and a fallback clause such as "any other region is
    rejected". Either way the action must state a rejection, so a clause whose
    destination is anything other than a refusal stays ambiguous and is refused.

    The guard never routes. It contributes no route value to the export, which
    already appends its own reject branch, so recognizing it changes nothing
    about the generated workflow beyond letting the build proceed.
    """
    if not isinstance(rule, dict):
        return False
    condition = rule.get("condition")
    action = rule.get("action")
    if not isinstance(condition, str) or not isinstance(action, str):
        return False
    stated = condition.strip()
    if _REJECT_REGION_RE.fullmatch(stated) is None and _REJECT_FALLBACK_RE.fullmatch(stated) is None:
        return False
    return bool(re.search(r"\b(reject|unsupported|unroutable)\b", action, re.IGNORECASE))


def resolve_action_endpoint(spec: dict[str, Any], action: Any) -> tuple[dict[str, Any], dict[str, Any]] | None:
    if not isinstance(action, dict):
        return None
    system = resolve_system(spec, action.get("system"))
    if system is None:
        return None
    url = system.get("url")
    method = action.get("method")
    if not isinstance(url, str) or not url.strip() or not isinstance(method, str) or method.upper() != "POST":
        return None
    return system, {**action, "method": method.upper(), "url": url.strip()}


def validate_spec(spec: dict[str, Any]) -> list[str]:
    missing = [key for key in REQUIRED_SPEC_KEYS if not spec.get(key)]
    declared = [str(item) for item in (spec.get("missing_details") or []) if str(item).strip()]
    systems = spec.get("systems") or []
    if not systems:
        missing.append("A destination system is not specified.")
    if spec.get("routing_rules"):
        if any(parse_routing_rule(rule) is None and not is_supported_rejection_rule(rule) for rule in spec.get("routing_rules", [])):
            missing.append(_ROUTING_RULE_GAP)
    actions = spec.get("actions") or []
    if actions and not any(resolve_action_endpoint(spec, action) for action in actions):
        missing.append("An HTTP POST action must resolve to a configured system endpoint.")
    # Provider-supplied missing_details are advisory, but older responses may
    # retain the routing warning even after the server parser accepts the
    # supported single- or double-quoted equality grammar. Do not let that
    # stale warning block an otherwise valid specification.
    if _ROUTING_RULE_GAP in declared and spec.get("routing_rules") and all(parse_routing_rule(rule) is not None or is_supported_rejection_rule(rule) for rule in spec.get("routing_rules", [])):
        declared.remove(_ROUTING_RULE_GAP)
    missing.extend(declared)
    return list(dict.fromkeys(missing))


def evidence_coverage_gaps(spec: dict[str, Any]) -> list[str]:
    """Return review blockers when the string-rule contract lacks source support."""
    evidence_text = " ".join(
        item.get("excerpt", "")
        for item in spec.get("evidence", []) or []
        if isinstance(item, dict) and isinstance(item.get("excerpt"), str)
    ).casefold()
    gaps: list[str] = []
    string_rules = [rule for rule in spec.get("routing_rules", []) or [] if isinstance(rule, dict) and "condition" in rule]
    for rule in string_rules:
        parsed = parse_routing_rule(rule)
        if parsed and (parsed[0].casefold() not in evidence_text or parsed[1].casefold() not in evidence_text):
            gaps.append(f"Evidence must support the {parsed[0]} routing rule.")
    if string_rules and not re.search(r"unsupported|unroutable|reject|no approved route|other region|without contacting|do not contact", evidence_text):
        gaps.append("Evidence must cover rejection of unsupported regions before CRM contact.")
    return gaps


def n8n_workflow(spec: dict[str, Any], artifact_id: str | None, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    missing = validate_spec(spec)
    if missing:
        raise HTTPException(409, "Resolve automation details before export: " + " ".join(missing))
    name = str(spec.get("name") or "TellSmith automation")
    action_endpoint = next((resolve_action_endpoint(spec, action) for action in spec.get("actions", []) or []), None)
    if action_endpoint is None:
        raise HTTPException(409, "The approved automation must specify an HTTP POST action with a configured system endpoint")
    _, action = action_endpoint
    parsed_rules = [parse_routing_rule(rule) for rule in spec.get("routing_rules", [])]
    if any(rule is None and not is_supported_rejection_rule(original) for rule, original in zip(parsed_rules, spec.get("routing_rules", []))):
        raise HTTPException(409, "Routing rules must use region equality and an explicit route destination")
    route_values = [{"conditions": {"options": {"caseSensitive": False, "leftValue": "", "typeValidation": "strict"}, "conditions": [{"leftValue": "={{$json.region}}", "rightValue": region, "operator": {"type": "string", "operation": "equals"}}], "combinator": "and"}, "renameOutput": True, "outputKey": queue} for parsed in parsed_rules if parsed is not None for region, queue in [parsed]]
    route_outputs = [[{"node": "Update mock CRM", "type": "main", "index": 0}] for _ in route_values]
    route_outputs.append([{"node": "Reject unsupported region", "type": "main", "index": 0}])
    mappings = [mapping for mapping in spec.get("field_mappings", []) if isinstance(mapping, dict)]
    mapping_json = json.dumps(mappings, separators=(",", ":"))
    validation_code = "const lead = $json.body && typeof $json.body === 'object' ? $json.body : $json;\nconst required = " + repr(spec.get("required_fields", [])) + ";\nconst missing = required.filter((field) => lead[field] === undefined || lead[field] === null || lead[field] === '');\nif (missing.length) throw new Error(`Missing required fields: ${missing.join(', ')}`);\nconst mappings = " + mapping_json + ";\nconst mapped = { ...lead };\nfor (const mapping of mappings) { if (mapping.source && mapping.target) { const path = mapping.target.split('.'); let cursor = mapped; for (let i = 0; i < path.length - 1; i += 1) cursor = cursor[path[i]] ??= {}; cursor[path[path.length - 1]] = lead[mapping.source]; } }\nreturn [{ json: mapped }];"
    workflow_meta = {"approved_spec_hash": spec_hash(spec), "credentials_required": False, "experimental_n8n_export": True, "synthetic": True}
    if artifact_id:
        workflow_meta["tellsmith_artifact_id"] = artifact_id
    if metadata:
        workflow_meta.update(metadata)
    path_id = artifact_id or str((metadata or {}).get("tellsmith_build_id") or (metadata or {}).get("tellsmith_scope_hash", "scope"))
    scope_marker = str((metadata or {}).get("tellsmith_scope_hash", ""))
    display_name = f"TellSmith · {name}" + (f" · scope {scope_marker}" if scope_marker else "")
    return {
        "name": display_name,
        "nodes": [
            {"parameters": {"httpMethod": "POST", "path": f"tellsmith-{path_id}", "responseMode": "lastNode"}, "id": "trigger", "name": "Inbound lead", "type": "n8n-nodes-base.webhook", "typeVersion": 2, "position": [0, 0]},
            {"parameters": {"jsCode": validation_code}, "id": "validate", "name": "Validate required fields", "type": "n8n-nodes-base.code", "typeVersion": 2, "position": [220, 0]},
            {"parameters": {"rules": {"values": route_values}, "options": {"fallbackOutput": "extra"}}, "id": "route", "name": "Route by region", "type": "n8n-nodes-base.switch", "typeVersion": 3, "position": [440, 0]},
            {"parameters": {"method": action["method"], "url": action["url"], "sendBody": True, "specifyBody": "json", "jsonBody": "={{ $json }}", "options": {"response": {"response": {"fullResponse": True, "responseFormat": "json", "neverError": False}}}}, "id": "crm", "name": "Update mock CRM", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4, "position": [680, 0]},
            {"parameters": {"jsCode": "const status = $json.statusCode;\nif (status !== 202) throw new Error(`Unexpected CRM response status: ${status}`);\nconst body = $json.body && typeof $json.body === 'object' ? $json.body : {};\nif (!body.receipt_id) throw new Error('CRM response did not include a synthetic receipt.');\nreturn [{ json: { ...body, accepted_status: status } }];"}, "id": "receipt", "name": "Capture CRM receipt", "type": "n8n-nodes-base.code", "typeVersion": 2, "position": [900, 0]},
            {"parameters": {"jsCode": "throw new Error('Unsupported region: no approved route exists for this lead.');"}, "id": "reject", "name": "Reject unsupported region", "type": "n8n-nodes-base.code", "typeVersion": 2, "position": [680, 220]},
        ],
        "connections": {"Inbound lead": {"main": [[{"node": "Validate required fields", "type": "main", "index": 0}]]}, "Validate required fields": {"main": [[{"node": "Route by region", "type": "main", "index": 0}]]}, "Route by region": {"main": route_outputs}, "Update mock CRM": {"main": [[{"node": "Capture CRM receipt", "type": "main", "index": 0}]]}},
        "active": False,
        "settings": {"executionOrder": "v1"},
        "tags": [],
        "meta": workflow_meta,
    }


def execute_mock(spec: dict[str, Any], lead: dict[str, Any]) -> dict[str, Any]:
    action_endpoint = next((resolve_action_endpoint(spec, action) for action in spec.get("actions", []) or []), None)
    if action_endpoint is None:
        return {"status": "failed", "failure_code": "invalid_action_endpoint", "evidence": {"synthetic": True, "mock_crm": True, "input": lead}}
    missing = [field for field in spec.get("required_fields", []) if lead.get(field) in (None, "")]
    evidence: dict[str, Any] = {"synthetic": True, "mock_crm": True, "input": lead, "required_fields": spec.get("required_fields", [])}
    if missing:
        return {"status": "failed", "failure_code": "missing_required_fields", "missing_fields": missing, "evidence": evidence}
    region = lead.get("region")
    parsed_routes = [(parse_routing_rule(item), item) for item in spec.get("routing_rules", []) or []]
    route_match = next(((parsed, original) for parsed, original in parsed_routes if parsed and parsed[0] == region), None)
    if route_match is None:
        return {"status": "failed", "failure_code": "unroutable_region", "region": region, "evidence": evidence}
    (route_region, route_queue), route_source = route_match
    mapped = {}
    for mapping in spec.get("field_mappings", []):
        source, target = mapping.get("source"), mapping.get("target")
        if source and target:
            mapped[target] = lead.get(source)
    route = {"region": route_region, "queue": route_queue, **route_source}
    if lead.get("simulate_crm_failure"):
        return {"status": "failed", "failure_code": "mock_crm_unavailable", "route": route, "evidence": {**evidence, "request": mapped, "endpoint": action_endpoint[1]["url"]}}
    receipt = f"mock-crm-{uuid.uuid4().hex[:12]}"
    return {"status": "succeeded", "route": route, "crm_receipt": receipt, "evidence": {**evidence, "request": mapped, "endpoint": action_endpoint[1]["url"], "response": {"status": 202, "receipt": receipt}}}
