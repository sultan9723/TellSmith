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
    r'''region\s+not\s+in\s*[\[(]\s*["'][^"']+["'](?:\s*,\s*["'][^"']+["'])*\s*,?\s*[\])]\s*$''',
    re.IGNORECASE)
# The same guard stated as a fallback clause rather than an exclusion list, which
# is how a client actually says it: "any other region is rejected".
_REJECT_FALLBACK_RE = re.compile(
    r'''(?:any|all|every)\s+other\s+regions?(?:\s+(?:is|are)\s+rejected)?|otherwise|(?:reject\s+)?(?:any\s+)?unsupported\s+regions?''',
    re.IGNORECASE)
_ROUTING_RULE_GAP = "Routing rules must use region equality and an explicit route destination."
_REGION_EVIDENCE_ALIASES = {
    "na": ("na", "north america", "north-america"),
    "eu": ("eu", "europe", "european"),
    "emea": ("emea", "europe", "european"),
}
SYNTHETIC_MOCK_CRM_ENDPOINT = "http://mock-crm:8080/v1/updates"


def synthetic_validation_cases(spec: dict[str, Any]) -> list[tuple[str, dict[str, Any], bool]]:
    """Return synthetic cases derived from the locked required fields and routes.

    The CRM/error cases must reach the CRM branch before their response controls
    are applied.  Derive the accepted value from the compiled equality rules so
    a spec with more than one route cannot accidentally turn the unsupported
    case into a valid lead, and keep the missing-email case otherwise complete.
    """
    required = [str(field) for field in (spec.get("required_fields") or [])
                if isinstance(field, str) and field]
    defaults = {"name": "Ada", "email": "ada@example.com", "region": "NA", "priority": "high"}

    def base() -> dict[str, Any]:
        return {field: defaults.get(field, f"synthetic-{field}") for field in required}

    equality_regions = [
        parsed[0]
        for rule in (spec.get("routing_rules") or [])
        if (parsed := parse_routing_rule(rule)) is not None
    ]
    accepted_region = next((region for region in equality_regions if region.casefold() == "na"), None)
    accepted_region = accepted_region or (equality_regions[0] if equality_regions else "NA")

    valid = base()
    if "region" in required:
        valid["region"] = accepted_region
    missing_email = base()
    if "region" in required:
        missing_email["region"] = accepted_region
    missing_email.pop("email", None)
    unsupported = base()
    if "region" in required:
        candidates = ("APAC", "LATAM", "OTHER", "UNSUPPORTED")
        unsupported["region"] = next(
            candidate for candidate in candidates
            if candidate.casefold() not in {value.casefold() for value in equality_regions}
        )
    crm_503 = base()
    if "region" in required:
        crm_503["region"] = accepted_region
    crm_503["simulate_crm_failure"] = True
    unexpected_201 = base()
    if "region" in required:
        unexpected_201["region"] = accepted_region
    unexpected_201["simulate_crm_status"] = 201
    return [("valid_na", valid, True), ("missing_email", missing_email, False),
            ("unsupported_region", unsupported, False), ("crm_503", crm_503, False),
            ("unexpected_201", unexpected_201, False)]


def spec_hash(spec: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def locked_scope_spec(items: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[str]]:
    """Legacy compatibility helper for callers that still expect the raw spec."""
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


#: Keys copied verbatim from an approved item's configuration. Anything else is
#: either compiled into a typed element below or reported as unmapped; a config
#: key is never passed through silently, because the spec is what gets built.
_PASSTHROUGH_CONFIG_KEYS = ("name", "systems", "failure_behavior")
#: Configuration keys the compiler consumes into the typed spec.
_COMPILED_CONFIG_KEYS = ("automation_pattern", "trigger", "required_fields", "field_mappings",
                         "routing_rules", "actions", "evidence", "missing_details",
                         "unresolved_evidence", "conditions", "fields")


def _provenance(item: dict[str, Any]) -> tuple[str | None, list[str]]:
    """The scope item and transcript lines an element must trace back to."""
    scope_id = str(item.get("id")) if item.get("id") else None
    line_ids: list[str] = []
    for entry in item.get("evidence") or []:
        if not isinstance(entry, dict):
            continue
        # line_ids carries a multi-line span; line_id is the single-line form.
        for value in entry.get("line_ids") or ([entry["line_id"]] if entry.get("line_id") else []):
            if value and str(value) not in line_ids:
                line_ids.append(str(value))
    return scope_id, line_ids


def _compiled_routing_rules(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize approved routing fields into the supported equality contract.

    Older scope items may carry the typed ``conditions`` representation rather
    than the provider-facing ``routing_rules`` list. Only an explicit region,
    equality operator, value, and destination are converted; no route is
    inferred from prose or an incomplete condition.
    """
    raw_rules = config.get("routing_rules")
    if raw_rules is None:
        raw_rules = config.get("conditions") or []
    normalized: list[dict[str, Any]] = []
    for rule in raw_rules:
        if not isinstance(rule, dict):
            normalized.append(rule)
            continue
        if isinstance(rule.get("condition"), str) and isinstance(rule.get("destination"), str) and not rule.get("action"):
            normalized.append({**rule, "action": f"route to {rule['destination']}"})
            continue
        field = rule.get("field") or rule.get("left")
        operator = str(rule.get("operator") or rule.get("operation") or "").casefold()
        value = rule.get("value") or rule.get("right")
        destination = rule.get("destination") or rule.get("queue")
        if (isinstance(field, str) and field.casefold() == "region" and operator in {"equals", "equal", "=="}
                and isinstance(value, str) and value.strip() and isinstance(destination, str) and destination.strip()):
            normalized.append({**rule, "condition": f'region == "{value.strip()}"', "action": f"route to {destination.strip()}"})
            continue
        normalized.append(rule)
    return normalized


def _states(text: str, value: str) -> bool:
    """Whether the text names this exact value as a whole word."""
    return bool(value) and re.search(rf"(?<![\w-]){re.escape(value)}(?![\w-])", text, re.IGNORECASE) is not None


#: Words that mark a requirement as being about field presence rather than
#: merely mentioning field names in passing.
_VALIDATION_WORDS = re.compile('\\b(missing|required|mandatory|must\\s+(?:contain|include|have)|present|reject\\w*)\\b', re.IGNORECASE)


def _stamped(element: dict[str, Any], scope_id: str | None, line_ids: list[str]) -> dict[str, Any]:
    """Attach provenance using lists this element alone owns.

    Spreading one shared stamp gave every element from an item the *same* two
    list objects, so appending to one appended to all of them.
    """
    return {**element, "source_scope_item_ids": [scope_id] if scope_id else [], "evidence_line_ids": list(line_ids)}


def _attribute_prose_requirements(typed: dict[str, list[dict[str, Any]]], unmapped: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Credit approved requirements that restate a step the spec already has.

    Extraction emits one structured automation_spec plus separate prose
    requirements covering the same ground -- "Required lead fields" and
    "Region-based queue routing" describe exactly the validation and routing the
    spec already carries. Reported as unmapped they read as "not automatable",
    which is wrong and alarming: they are built, just not the item the structure
    came from.

    This only ever adds provenance. No step is created from prose, so the
    generated workflow is unchanged; a requirement is credited solely when it
    names values that are already in the compiled spec, matched literally.
    """
    still_unmapped: list[dict[str, Any]] = []
    for entry in unmapped:
        text = entry.pop("_text", "")
        scope_ids = entry.get("source_scope_item_ids") or []
        if not text or not scope_ids:
            still_unmapped.append(entry)
            continue
        credited: list[dict[str, Any]] = []

        # The validation step: every required field named, and named as a rule
        # about presence rather than in passing.
        required = [field for field in typed["fields"] if field.get("required") and field.get("name")]
        names = [str(field["name"]) for field in required]
        if names and _VALIDATION_WORDS.search(text) and all(_states(text, name) for name in names):
            credited.extend(required)

        # The routing step: a rule is credited only when the requirement names
        # both its region and the queue that region goes to.
        routed = [condition for condition in typed["conditions"]
                  if (parsed := parse_routing_rule(condition)) and _states(text, parsed[0]) and _states(text, parsed[1])]
        credited.extend(routed)
        # The reject-unsupported-region branch belongs to a requirement only if
        # that requirement is demonstrably about routing. "Rejected at intake for
        # a missing field" is a different rejection, and crediting it here would
        # claim a trace the transcript does not support.
        if routed:
            credited.extend(condition for condition in typed["conditions"]
                            if parse_routing_rule(condition) is None and is_supported_rejection_rule(condition))

        if not credited:
            still_unmapped.append(entry)
            continue
        for element in credited:
            for scope_id in scope_ids:
                if scope_id not in element["source_scope_item_ids"]:
                    element["source_scope_item_ids"].append(scope_id)
            for line_id in entry.get("evidence_line_ids") or []:
                if line_id not in element["evidence_line_ids"]:
                    element["evidence_line_ids"].append(line_id)
    return still_unmapped


def compile_approved_scope(items: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[str]]:
    """Compile approved scope items into one typed, traceable automation spec.

    Every trigger, condition, action and field carries the scope items and
    transcript lines it came from, so the generated workflow can be traced back
    to what the client approved.

    An approved item the compiler cannot map is never dropped and never aborts
    the compile: it is recorded in ``spec["unmapped"]`` with a reason and
    surfaced to the engineer. Only a compile where *nothing* maps has no
    automation to build, and that is the one case that returns no spec.
    """
    merged: dict[str, Any] = {}
    typed: dict[str, list[dict[str, Any]]] = {"trigger": [], "conditions": [], "actions": [], "fields": []}
    evidence: list[dict[str, Any]] = []
    unmapped: list[dict[str, Any]] = []

    for item in items:
        scope_id, line_ids = _provenance(item)
        # Evidence from every approved item, not just the first: the coverage check
        # below has to see the whole approved set to judge it. Both the resolved
        # transcript spans and the citations carried in the configuration count --
        # an extracted configuration's citations were already resolved against the
        # transcript when the item was proposed, or it could not have been approved.
        config = item.get("configuration")
        cited = (config.get("evidence") or []) if isinstance(config, dict) else []
        for entry in [*(item.get("evidence") or []), *cited]:
            if isinstance(entry, dict) and entry not in evidence:
                evidence.append(entry)

        if not isinstance(config, dict) or not config:
            # A plain requirement with no structured configuration. Expected for
            # most extracted items; it is reported, not treated as an error.
            unmapped.append(_stamped({"title": item.get("title"), "reason": "no automation configuration to compile",
                                      "_text": f"{item.get('title') or ''} {item.get('body') or ''}"}, scope_id, line_ids))
            continue
        pattern = config.get("automation_pattern")
        if pattern and pattern != "lead_validation_routing":
            unmapped.append(_stamped({"title": item.get("title"), "reason": f"unsupported automation pattern '{pattern}'"}, scope_id, line_ids))
            continue

        mapped = False
        if isinstance(config.get("trigger"), dict) and config["trigger"]:
            typed["trigger"].append(_stamped(config["trigger"], scope_id, line_ids))
            mapped = True
        required_fields = [value for value in (config.get("required_fields") or []) if isinstance(value, str)]
        mapping_sources = {mapping.get("source") for mapping in (config.get("field_mappings") or []) if isinstance(mapping, dict)}
        for name in required_fields:
            if name not in mapping_sources:
                typed["fields"].append(_stamped({"name": name, "required": True}, scope_id, line_ids))
                mapped = True
        for mapping in config.get("field_mappings") or []:
            if isinstance(mapping, dict):
                typed["fields"].append(_stamped({**mapping, "name": mapping.get("source"), "required": mapping.get("source") in required_fields}, scope_id, line_ids))
                mapped = True
        for rule in _compiled_routing_rules(config):
            if isinstance(rule, dict):
                typed["conditions"].append(_stamped(rule, scope_id, line_ids))
                mapped = True
        for action in config.get("actions") or []:
            if isinstance(action, dict):
                typed["actions"].append(_stamped(action, scope_id, line_ids))
                mapped = True
        if not mapped:
            unmapped.append(_stamped({"title": item.get("title"), "reason": "no trigger, field, condition or action in its configuration"}, scope_id, line_ids))
            continue

        for key in _PASSTHROUGH_CONFIG_KEYS:
            if key not in config:
                continue
            if key in merged and merged[key] != config[key]:
                return None, [f"Approved items disagree on '{key}'. Re-propose one of them so the build has a single answer."]
            merged[key] = config[key]
        for key in config:
            if key not in _PASSTHROUGH_CONFIG_KEYS and key not in _COMPILED_CONFIG_KEYS:
                unmapped.append(_stamped({"title": item.get("title"), "reason": f"configuration key '{key}' is not compiled into the spec"}, scope_id, line_ids))

    if not any(typed.values()):
        detail = "; ".join(f"{entry.get('title') or entry['source_scope_item_ids']}: {entry['reason']}" for entry in unmapped)
        return None, [f"No approved requirement compiles into an automation. {detail}" if detail else "There are no approved requirements to compile."]

    merged.setdefault("name", "TellSmith approved automation")
    merged["evidence"] = evidence
    merged["unmapped"] = _attribute_prose_requirements(typed, unmapped)
    merged["trigger"] = typed["trigger"]
    merged["conditions"] = typed["conditions"]
    merged["actions"] = typed["actions"]
    merged["fields"] = typed["fields"]
    # Flattened views the n8n generator and validator already consume.
    merged["required_fields"] = list(dict.fromkeys(field["name"] for field in typed["fields"] if field.get("required") and field.get("name")))
    merged["field_mappings"] = [{"source": field["source"], "target": field["target"]} for field in typed["fields"] if field.get("source") and field.get("target")]
    merged["routing_rules"] = [{key: value for key, value in condition.items() if key not in {"source_scope_item_ids", "evidence_line_ids"}}
                               for condition in typed["conditions"] if "condition" in condition]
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
    if (not isinstance(url, str) or not url.strip()) and str(system.get("name", "")).casefold() in {"crm", "mock-crm"}:
        url = SYNTHETIC_MOCK_CRM_ENDPOINT
    method = action.get("method")
    # Extraction writes the method as a phrase -- "POST lead with receipt capture"
    # -- because it is describing the step, not filling in an HTTP verb. Accept it
    # only when POST is the leading token, so a phrase like "do not POST" cannot
    # match. Nothing about the destination is taken from the model: the URL still
    # comes from the resolved system or the server's synthetic endpoint.
    if isinstance(method, str) and method.strip().split(" ")[0].upper() == "POST":
        method = "POST"
    if isinstance(method, str) and method.casefold() in {"createlead", "create_lead"} and str(action.get("type", "")).casefold() in {"post", "http_post"}:
        method = "POST"
    if not isinstance(url, str) or not url.strip() or not isinstance(method, str) or method.upper() != "POST":
        return None
    return system, {**action, "method": method.upper(), "url": url.strip()}


def unresolved_action_reason(spec: dict[str, Any], action: Any) -> str:
    """Say which check one action failed, in the engineer's words."""
    if not isinstance(action, dict):
        return "one action is not an object"
    label = str(action.get("type") or "action")
    reference = action.get("system")
    system = resolve_system(spec, reference)
    if system is None:
        known = [str(entry.get("name")) for entry in (spec.get("systems") or [])
                 if isinstance(entry, dict) and entry.get("name")]
        return (f"{label!r} names the system {str(reference)!r}, which is not one of "
                f"{known or ['no systems at all']}")
    name = str(system.get("name") or "")
    url = system.get("url")
    if not (isinstance(url, str) and url.strip()) and name.casefold() not in {"crm", "mock-crm"}:
        return f"{label!r} targets {name!r}, which has no URL"
    return f"{label!r} on {name!r} has the method {str(action.get('method'))!r} rather than POST"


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
        # Naming the near-miss matters: every action here is one field away from
        # resolving, and the bare sentence told the engineer none of that.
        reasons = "; ".join(unresolved_action_reason(spec, action) for action in actions)
        missing.append("An HTTP POST action must resolve to a configured system endpoint. " + reasons + ".")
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
        def supported_term(value: str) -> bool:
            terms = _REGION_EVIDENCE_ALIASES.get(value.casefold(), (value.casefold(),))
            return any(term in evidence_text for term in terms)
        if parsed and (not supported_term(parsed[0]) or not supported_term(parsed[1])):
            gaps.append(f"Evidence must support the {parsed[0]} routing rule.")
    if string_rules and not re.search(r"unsupported|unroutable|reject|no approved route|other region|without contacting|do not contact", evidence_text):
        gaps.append("Evidence must cover rejection of unsupported regions before CRM contact.")
    return gaps


def n8n_workflow(spec: dict[str, Any], artifact_id: str | None, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    missing = validate_spec(spec)
    if missing:
        raise HTTPException(409, "Resolve automation details before export: " + " ".join(missing))
    name = str(spec.get("name") or "TellSmith automation")
    action_endpoint = next((resolved for action in spec.get("actions", []) or []
                            if (resolved := resolve_action_endpoint(spec, action)) is not None), None)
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
    action_endpoint = next((resolved for action in spec.get("actions", []) or []
                            if (resolved := resolve_action_endpoint(spec, action)) is not None), None)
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
