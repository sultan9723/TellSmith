from app.automation import SYNTHETIC_MOCK_CRM_ENDPOINT, compile_approved_scope, evidence_coverage_gaps, execute_mock, is_supported_rejection_rule, locked_scope_spec, n8n_workflow, parse_routing_rule, resolve_action_endpoint, synthetic_validation_cases, validate_spec


def test_synthetic_validation_cases_derive_from_three_and_four_field_specs():
    for required in (["name", "email", "region"], ["name", "email", "region", "priority"]):
        cases = {name: payload for name, payload, _ in synthetic_validation_cases({"required_fields": required})}
        assert set(cases["valid_na"]) == set(required)
        assert set(cases["missing_email"]) == set(required) - {"email"}
        assert set(cases["unsupported_region"]) == set(required)
        assert set(cases["crm_503"]) == set(required) | {"simulate_crm_failure"}
        assert set(cases["unexpected_201"]) == set(required) | {"simulate_crm_status"}
    assert cases["valid_na"]["priority"] == "high"


def test_compiled_five_case_suite_reaches_each_expected_workflow_boundary():
    """Synthetic controls must exercise the intended compiled n8n node.

    This is a deterministic contract test: it does not call n8n, but checks
    that every generated payload reaches the boundary whose persisted result
    is evaluated by the worker.
    """
    from app.analysis_worker import build_case_passed

    spec = saved_lead_ingestion_spec()
    workflow = n8n_workflow(spec, "five-case-contract")
    node_names = {node["name"] for node in workflow["nodes"]}
    cases = {name: payload for name, payload, _ in synthetic_validation_cases(spec)}
    expected = {
        "valid_na": "Capture CRM receipt",
        "missing_email": "Validate required fields",
        "unsupported_region": "Reject unsupported region",
        "crm_503": "Update mock CRM",
        "unexpected_201": "Capture CRM receipt",
    }
    assert set(cases) == set(expected)
    assert set(expected.values()) <= node_names
    assert cases["valid_na"]["region"] == "NA"
    assert cases["missing_email"]["region"] == "NA"
    assert "email" not in cases["missing_email"]
    assert cases["unsupported_region"]["region"] not in {"NA"}
    assert cases["crm_503"]["region"] == "NA"
    assert cases["unexpected_201"]["region"] == "NA"

    results = {
        "valid_na": {"execution_id": "fixture-valid", "execution_status": "success",
                     "response": {"accepted_status": 202, "receipt_id": "receipt"}},
        "missing_email": {"execution_id": "fixture-missing", "execution_status": "error",
                           "error_node": "Validate required fields", "error_message": "Missing required fields: email"},
        "unsupported_region": {"execution_id": "fixture-unsupported", "execution_status": "error",
                                "error_node": "Reject unsupported region", "error_message": "Unsupported region"},
        "crm_503": {"execution_id": "fixture-503", "execution_status": "error",
                    "error_node": "Update mock CRM", "error_status": 503},
        "unexpected_201": {"execution_id": "fixture-201", "execution_status": "error",
                            "error_node": "Capture CRM receipt", "error_message": "Unexpected CRM response status: 201"},
    }
    assert all(build_case_passed(name, result) for name, result in results.items())


def saved_lead_ingestion_spec():
    return {
        "name": "Lead Ingestion Prototype",
        "trigger": {"type": "webhook", "event": "inbound_lead"},
        "systems": [{"name": "mock-crm", "kind": "crm", "url": "http://mock-crm:8080/v1/updates"}],
        "required_fields": ["name", "email", "region"],
        "field_mappings": [
            {"source": "name", "target": "name"},
            {"source": "email", "target": "email"},
            {"source": "region", "target": "region"},
        ],
        "routing_rules": [{"condition": 'region == "NA"', "action": "route to north-america"}, {"condition": 'region not in ["NA"]', "action": "reject unsupported region"}],
        "actions": [{"type": "http_post", "method": "POST", "system": "mock-crm"}],
        "failure_behavior": "Reject unsupported regions and record downstream failures.",
        "missing_details": [],
        "evidence": [
            {"excerpt": 'For region NA, route the lead to north-america.', "source_id": None},
            {"excerpt": "Reject any unsupported region without contacting the CRM.", "source_id": None},
            {"excerpt": "Treat HTTP 202 as acceptance and record the synthetic receipt.", "source_id": None},
        ],
    }


def test_saved_shape_resolves_system_and_rule_without_code_evaluation():
    spec = saved_lead_ingestion_spec()
    assert parse_routing_rule(spec["routing_rules"][0]) == ("NA", "north-america")
    resolved = resolve_action_endpoint(spec, spec["actions"][0])
    assert resolved and resolved[1]["url"] == "http://mock-crm:8080/v1/updates"
    assert not validate_spec(spec)
    assert not evidence_coverage_gaps(spec)


def test_string_rule_requires_evidence_for_unsupported_regions():
    spec = saved_lead_ingestion_spec()
    spec["evidence"] = [spec["evidence"][0]]
    assert any("unsupported" in gap.lower() for gap in evidence_coverage_gaps(spec))


def test_saved_shape_simulation_validates_before_crm_and_handles_routes_and_202():
    spec = saved_lead_ingestion_spec()
    valid = execute_mock(spec, {"name": "Ada", "email": "ada@example.com", "region": "NA"})
    assert valid["status"] == "succeeded"
    assert valid["route"]["queue"] == "north-america"
    assert valid["evidence"]["request"] == {"name": "Ada", "email": "ada@example.com", "region": "NA"}
    assert valid["evidence"]["response"]["status"] == 202
    missing = execute_mock(spec, {"name": "Ada", "region": "NA"})
    assert missing["failure_code"] == "missing_required_fields"
    unsupported = execute_mock(spec, {"name": "Ada", "email": "ada@example.com", "region": "APAC"})
    assert unsupported["failure_code"] == "unroutable_region"
    assert "crm_receipt" not in unsupported
    failure = execute_mock(spec, {"name": "Ada", "email": "ada@example.com", "region": "NA", "simulate_crm_failure": True})
    assert failure["failure_code"] == "mock_crm_unavailable"


def test_saved_shape_export_preserves_mapping_endpoint_and_rejection_branch():
    workflow = n8n_workflow(saved_lead_ingestion_spec(), "artifact-1")
    nodes = {node["id"]: node for node in workflow["nodes"]}
    assert nodes["crm"]["parameters"]["url"] == "http://mock-crm:8080/v1/updates"
    assert nodes["crm"]["parameters"]["method"] == "POST"
    code = nodes["validate"]["parameters"]["jsCode"]
    assert "name" in code and "email" in code and "region" in code
    assert nodes["route"]["parameters"]["options"]["fallbackOutput"] == "extra"
    assert "Reject unsupported region" in workflow["connections"]["Route by region"]["main"][-1][0]["node"]
    assert "throw new Error" in nodes["reject"]["parameters"]["jsCode"]
    assert nodes["crm"]["parameters"]["options"]["response"]["response"]["neverError"] is False
    assert nodes["crm"]["parameters"]["options"]["response"]["response"]["fullResponse"] is True
    assert "receipt_id" in nodes["receipt"]["parameters"]["jsCode"]
    assert "status !== 202" in nodes["receipt"]["parameters"]["jsCode"]
    assert workflow["connections"]["Update mock CRM"]["main"][0][0]["node"] == "Capture CRM receipt"


def test_single_quoted_region_rule_clears_stale_provider_warning():
    spec = saved_lead_ingestion_spec()
    spec["routing_rules"] = [{"condition": "region == 'NA'", "action": "route to north-america"}]
    spec["missing_details"] = ["Routing rules must use region equality and an explicit route destination."]
    assert not validate_spec(spec)


def test_priority_spec_accepts_supported_rejection_guard_and_clears_stale_warning():
    spec = saved_lead_ingestion_spec()
    spec["name"] = "Priority lead intake"
    spec["required_fields"] = ["name", "email", "region", "priority"]
    spec["field_mappings"].append({"source": "priority", "target": "priority"})
    spec["routing_rules"].append({"condition": "region not in ['NA']", "action": "reject unsupported region"})
    spec["missing_details"] = ["Routing rules must use region equality and an explicit route destination."]
    assert not validate_spec(spec)
    workflow = n8n_workflow(spec, "priority-artifact")
    assert workflow["nodes"]


def test_locked_scope_build_metadata_has_no_fake_artifact_id_and_rejects_conflicts():
    spec = saved_lead_ingestion_spec()
    item = {"id": "scope-1", "configuration": spec}
    derived, missing = locked_scope_spec([item])
    assert not missing and derived == spec
    workflow = n8n_workflow(derived, None, {"tellsmith_build_id": "build-1", "tellsmith_scope_hash": "hash-1"})
    assert "tellsmith_artifact_id" not in workflow["meta"]
    assert workflow["meta"]["tellsmith_build_id"] == "build-1"
    second = {"id": "scope-2", "configuration": {**spec, "required_fields": ["name"]}}
    assert locked_scope_spec([item, second])[0] is None


def test_missing_locked_configuration_describes_proposed_item_recovery():
    _, missing = locked_scope_spec([{"id": "scope-1", "configuration": {}}])
    assert missing == [
        "Create a new proposed solution item, add the supported lead-validation configuration while it is proposed, then lock that item. Locked scope items are immutable."
    ]


SPOKEN_ROUTING = (
    "North America goes to the north-america queue, "
    "Europe goes to the eu queue, any other region is rejected"
)


def two_region_routing_item():
    """One approved item for the spoken two-region policy, with cited lines."""
    return {
        "id": "scope-two-region",
        "title": "Route inbound leads by region",
        "configuration": {
            "automation_pattern": "lead_validation_routing",
            "name": "Two region lead routing",
            "trigger": {"type": "webhook", "event": "inbound_lead"},
            "systems": [{"name": "mock-crm", "kind": "crm", "url": "http://mock-crm:8080/v1/updates"}],
            "required_fields": ["name", "email", "region"],
            "field_mappings": [
                {"source": "name", "target": "name"},
                {"source": "email", "target": "email"},
                {"source": "region", "target": "region"},
            ],
            "routing_rules": [
                {"condition": 'region == "North America"', "action": "route to north-america"},
                {"condition": 'region == "Europe"', "action": "route to eu"},
                {"condition": "any other region is rejected", "action": "reject unsupported region"},
            ],
            "actions": [{"type": "http_post", "method": "POST", "system": "mock-crm"}],
            "failure_behavior": "Record the CRM failure and stop.",
            "missing_details": [],
            "evidence": [
                {"line_id": "demo-011", "excerpt": SPOKEN_ROUTING, "source_id": None},
                {"line_id": "demo-013", "excerpt": "Reject it. We only cover those two right now.", "source_id": None},
            ],
        },
    }


def test_spoken_two_region_policy_compiles_with_a_reject_fallback():
    """The reported bug: a two-region policy could not state its exclusion.

    "North America goes to the north-america queue, Europe goes to the eu queue,
    any other region is rejected" must compile to two routing conditions plus one
    reject fallback, each traceable to the transcript line it came from.
    """
    spec, missing = locked_scope_spec([two_region_routing_item()])
    assert missing == [], missing
    assert spec is not None

    rules = spec["routing_rules"]
    assert len(rules) == 3
    routes = [parse_routing_rule(rule) for rule in rules]
    assert routes[:2] == [("North America", "north-america"), ("Europe", "eu")]
    # The fallback is a guard, not a route: it parses as no destination.
    assert routes[2] is None
    assert is_supported_rejection_rule(rules[2])
    assert not validate_spec(spec)

    # Every cited line is carried through to the compiled spec.
    line_ids = [entry["line_id"] for entry in spec["evidence"]]
    assert line_ids == ["demo-011", "demo-013"]
    assert all(entry.get("line_id") for entry in spec["evidence"])

    # Export shape is unchanged: one switch output per route, plus the reject branch.
    workflow = n8n_workflow(spec, None, {"tellsmith_build_id": "two-region"})
    switch = next(node for node in workflow["nodes"] if node["name"] == "Route by region")
    assert [value["outputKey"] for value in switch["parameters"]["rules"]["values"]] == ["north-america", "eu"]
    assert workflow["connections"]["Route by region"]["main"][-1][0]["node"] == "Reject unsupported region"


def test_reject_fallback_still_refuses_an_ambiguous_destination():
    """Only an explicit refusal is new. A fallback that routes stays ambiguous."""
    spec, _ = locked_scope_spec([two_region_routing_item()])
    spec["routing_rules"][2] = {"condition": "any other region is rejected", "action": "route to backlog"}
    assert "Routing rules must use region equality and an explicit route destination." in validate_spec(spec)
    spec["routing_rules"][2] = {"condition": "region is whatever the rep decides", "action": "reject unsupported region"}
    assert "Routing rules must use region equality and an explicit route destination." in validate_spec(spec)


def test_multi_region_exclusion_list_is_accepted():
    """The same guard written as an exclusion list, which only allowed one region."""
    spec, _ = locked_scope_spec([two_region_routing_item()])
    spec["routing_rules"][2] = {"condition": 'region not in ["North America", "Europe"]', "action": "reject unsupported region"}
    assert not validate_spec(spec)


def test_unrouted_region_is_rejected_by_the_mock_execution():
    """The fallback must behave as a refusal when a lead actually runs through it."""
    spec, _ = locked_scope_spec([two_region_routing_item()])
    accepted = execute_mock(spec, {"name": "Ada", "email": "ada@example.com", "region": "Europe"})
    assert accepted["status"] == "succeeded" and accepted["route"]["queue"] == "eu"
    refused = execute_mock(spec, {"name": "Ada", "email": "ada@example.com", "region": "APAC"})
    assert refused["status"] == "failed" and refused["failure_code"] == "unroutable_region"
def test_compile_approved_scope_keeps_typed_provenance():
    spec, missing = compile_approved_scope([{"id": "scope-1", "configuration": {
        "trigger": {"type": "webhook"}, "required_fields": ["email"],
        "routing_rules": [{"condition": 'region == "NA"', "action": "route to north-america"}],
        "actions": [{"type": "http_post", "method": "POST", "system": "mock-crm"}],
        "systems": [{"name": "mock-crm", "url": "http://mock-crm:8080/v1/updates"}],
        "failure_behavior": "stop"}, "evidence": [{"line_id": "line-7", "excerpt": "NA north-america reject unsupported region"}]}])
    assert not missing
    assert spec["trigger"][0]["source_scope_item_ids"] == ["scope-1"]
    assert spec["conditions"][0]["evidence_line_ids"] == ["line-7"]
    assert spec["fields"][0]["name"] == "email"


def test_three_approved_lead_routing_requirements_compile_and_pass_build_check():
    evidence = [{"line_id": "route-line", "excerpt": "North America goes to north-america; Europe goes to europe; unsupported regions are rejected."}]
    items = [
        {"id": "trigger", "configuration": {
            "trigger": {"type": "webhook", "event": "inbound_lead"},
            "required_fields": ["name", "email", "region"],
            "field_mappings": [{"source": field, "target": field} for field in ("name", "email", "region")],
        }, "evidence": [{"line_id": "fields-line", "excerpt": "Require name, email, and region."}]},
        {"id": "routing", "title": "Route leads by region", "configuration": {
            "conditions": [
                {"field": "region", "operator": "equals", "value": "NA", "destination": "north-america"},
                {"field": "region", "operator": "equals", "value": "EU", "destination": "europe"},
                {"condition": "any other region is rejected", "action": "reject unsupported region"},
            ],
        }, "evidence": evidence},
        {"id": "crm", "configuration": {
            "systems": [{"name": "mock-crm", "kind": "crm", "url": "http://mock-crm:8080/v1/updates"}],
            "actions": [{"type": "http_post", "method": "POST", "system": "mock-crm"}],
            "failure_behavior": "Record CRM failures and stop.",
        }, "evidence": [{"line_id": "crm-line", "excerpt": "Post complete leads to the mock CRM."}]},
    ]
    spec, missing = compile_approved_scope(items)
    assert spec is not None, missing
    assert not missing
    assert validate_spec(spec) == []
    assert [(rule["condition"], rule["action"]) for rule in spec["routing_rules"][:2]] == [
        ('region == "NA"', "route to north-america"),
        ('region == "EU"', "route to europe"),
    ]
    resolved = resolve_action_endpoint(spec, spec["actions"][0])
    assert resolved and resolved[1]["url"] == "http://mock-crm:8080/v1/updates"
    workflow = n8n_workflow(spec, None, {"tellsmith_build_id": "three-approved"})
    route = next(node for node in workflow["nodes"] if node["id"] == "route")
    assert [entry["outputKey"] for entry in route["parameters"]["rules"]["values"]] == ["north-america", "europe"]


def test_compile_approved_scope_surfaces_unmapped_item():
    spec, missing = compile_approved_scope([{"id": "scope-unmapped", "configuration": {}, "evidence": []}])
    assert spec is None
    assert "scope-unmapped" in missing[0]


def test_demo6_stored_route_shape_preserves_destinations_and_resolves_legacy_crm():
    stored = {
        "name": "Inbound Lead Intake",
        "actions": [{"type": "post", "method": "createLead", "system": "CRM"}],
        "systems": [{"url": None, "kind": "CRM", "name": "CRM"}],
        "routing_rules": [
            {"action": "route to north-america queue", "condition": "region == 'North America'"},
            {"action": "route to eu queue", "condition": "region == 'Europe'"},
            {"action": "reject lead", "condition": "region not in ('North America', 'Europe')"},
        ],
        "field_mappings": [{"source": "name", "target": "name"}, {"source": "email", "target": "email"}, {"source": "region", "target": "region"}],
        "required_fields": ["name", "email", "region"],
        "failure_behavior": "Record CRM failures and stop processing.",
        "evidence": [{"line_id": "demo-011", "excerpt": "North America goes to the north-america queue, Europe goes to the eu queue."}],
        "missing_details": [],
    }
    spec, missing = compile_approved_scope([{"id": "demo6-item", "title": "Inbound Lead Intake", "configuration": stored, "evidence": stored["evidence"]}])
    assert spec is not None
    assert parse_routing_rule(spec["routing_rules"][0]) == ("North America", "north-america queue")
    assert parse_routing_rule(spec["routing_rules"][1]) == ("Europe", "eu queue")
    assert "Routing rules must use region equality and an explicit route destination." not in missing
    resolved = resolve_action_endpoint(spec, spec["actions"][0])
    assert resolved and resolved[1]["url"] == SYNTHETIC_MOCK_CRM_ENDPOINT and resolved[1]["method"] == "POST"


def _mapped_item(item_id="scope-mapped"):
    return {"id": item_id, "configuration": {
        "automation_pattern": "lead_validation_routing",
        "trigger": {"type": "webhook"}, "required_fields": ["name", "email", "region"],
        "field_mappings": [{"source": "region", "target": "region"}],
        "routing_rules": [{"condition": 'region == "NA"', "action": "route to north-america"}],
        "actions": [{"type": "http_post", "method": "POST", "system": "mock-crm"}],
        "systems": [{"name": "mock-crm", "kind": "crm", "url": "http://mock-crm:8080/v1/updates"}],
        "failure_behavior": "Reject unsupported regions and stop."},
        "evidence": [{"line_id": "line-7", "excerpt": "Route NA leads to north-america and reject unsupported regions."}]}


def test_unmapped_approved_item_is_surfaced_without_blocking_the_build():
    """An approved requirement the compiler cannot map must never be dropped,
    and must not stop the requirements that did compile from building."""
    spec, missing = compile_approved_scope([
        _mapped_item(),
        {"id": "scope-plain", "title": "Respond the same morning", "configuration": {}, "evidence": [{"line_id": "line-9", "excerpt": "We lose it."}]},
    ])
    assert not missing, missing
    assert spec is not None
    assert [entry["source_scope_item_ids"] for entry in spec["unmapped"]] == [["scope-plain"]]
    assert spec["unmapped"][0]["evidence_line_ids"] == ["line-9"]
    assert "no automation configuration" in spec["unmapped"][0]["reason"]
    # The mapped requirement still produced a buildable spec.
    assert spec["trigger"] and spec["actions"] and spec["routing_rules"]


def test_compile_unions_evidence_from_every_approved_item():
    """Coverage is judged against the whole approved set, not just the first item."""
    spec, _ = compile_approved_scope([
        {"id": "scope-a", "configuration": {"trigger": {"type": "webhook"}}, "evidence": [{"line_id": "line-1", "excerpt": "first"}]},
        {"id": "scope-b", "configuration": {"trigger": {"type": "webhook"}}, "evidence": [{"line_id": "line-2", "excerpt": "second"}]},
    ])
    assert [entry["line_id"] for entry in spec["evidence"]] == ["line-1", "line-2"]


def test_compile_records_multi_line_spans_as_evidence_line_ids():
    spec, _ = compile_approved_scope([{"id": "scope-span", "configuration": {"trigger": {"type": "webhook"}},
                                       "evidence": [{"line_id": "line-1", "line_ids": ["line-1", "line-2"], "excerpt": "across two lines"}]}])
    assert spec["trigger"][0]["evidence_line_ids"] == ["line-1", "line-2"]


def test_compile_refuses_contradictory_approved_configuration():
    spec, missing = compile_approved_scope([
        {"id": "scope-a", "configuration": {"trigger": {"type": "webhook"}, "failure_behavior": "stop"}, "evidence": []},
        {"id": "scope-b", "configuration": {"trigger": {"type": "webhook"}, "failure_behavior": "retry forever"}, "evidence": []},
    ])
    assert spec is None
    assert "disagree on 'failure_behavior'" in missing[0]


def test_generated_workflow_comes_from_the_compiled_spec():
    """No hand-written configuration: the workflow is derived from the compile."""
    spec, missing = compile_approved_scope([_mapped_item()])
    assert not missing, missing
    workflow = n8n_workflow(spec, None, {"tellsmith_build_id": "build-1"})
    names = [node["name"] for node in workflow["nodes"]]
    assert "Inbound lead" in names and "Update mock CRM" in names
    assert workflow["meta"]["credentials_required"] is False
    code = next(node["parameters"]["jsCode"] for node in workflow["nodes"] if node["name"] == "Validate required fields")
    for field in ("name", "email", "region"):
        assert field in code


def _prose_action_spec():
    """A spec shaped the way extraction actually writes one.

    The model describes each step rather than filling in an HTTP verb, and it is
    forbidden from inventing endpoints, so system URLs come back null.
    """
    return {
        "name": "Inbound Lead Intake and Routing",
        "trigger": {"type": "webhook", "event": "inbound_lead"},
        "systems": [{"name": "Website Form", "kind": "source", "url": None},
                    {"name": "Queue System", "kind": "queue", "url": None},
                    {"name": "CRM", "kind": "crm", "url": None}],
        "required_fields": ["name", "email", "region"],
        "field_mappings": [{"source": "region", "target": "region"}],
        "routing_rules": [{"condition": 'region == "NA"', "action": "route to north-america"}],
        "actions": [{"type": "validate", "method": "check required fields present", "system": "intake"},
                    {"type": "route", "method": "enqueue by region", "system": "queue"},
                    {"type": "create", "method": "POST lead with receipt capture", "system": "CRM"}],
        "failure_behavior": "Record the CRM failure and stop.",
        "missing_details": [],
        "evidence": [{"excerpt": "NA leads go to north-america; reject any unsupported region.", "source_id": None}],
    }


def test_post_is_recognised_when_it_leads_a_described_action():
    spec = _prose_action_spec()
    resolved = resolve_action_endpoint(spec, spec["actions"][2])
    assert resolved is not None, "the CRM action is one word away from resolving"
    _system, action = resolved
    assert action["method"] == "POST"
    # The destination is the server's, never the model's: the system URL was null.
    assert action["url"] == "http://mock-crm:8080/v1/updates"


def test_a_described_action_that_refuses_to_post_is_not_treated_as_a_post():
    """Only a leading POST counts, so prose that mentions it in passing cannot match."""
    spec = _prose_action_spec()
    for method in ("do not POST to the CRM", "POSTing the lead later", "enqueue by region"):
        assert resolve_action_endpoint(spec, {**spec["actions"][2], "method": method}) is None, method


def test_export_uses_the_first_action_that_resolves_not_the_first_action():
    """next() over the raw results returned None whenever actions[0] did not
    resolve, so a spec whose real POST came third was refused."""
    spec = _prose_action_spec()
    assert not validate_spec(spec)
    workflow = n8n_workflow(spec, None, {"tellsmith_build_id": "prose"})
    crm = next(node for node in workflow["nodes"] if node["name"] == "Update mock CRM")
    assert crm["parameters"]["url"] == "http://mock-crm:8080/v1/updates"
    assert crm["parameters"]["method"] == "POST"


def test_an_unresolvable_action_says_which_check_it_failed():
    """The bare sentence told the engineer nothing about what to change."""
    spec = _prose_action_spec()
    spec["actions"] = [{"type": "notify", "method": "tell the rep", "system": "Pager"},
                       {"type": "route", "method": "enqueue by region", "system": "Queue System"}]
    problems = [item for item in validate_spec(spec) if "HTTP POST action" in item]
    assert len(problems) == 1
    detail = problems[0]
    # Each action gets the first check it actually failed, not a generic line.
    assert "'Pager'" in detail and "Website Form" in detail, detail       # unknown system, with the known names
    assert "'Queue System', which has no URL" in detail, detail           # known system, no endpoint

    # And when the system does resolve, the method is named.
    spec["actions"] = [{"type": "create", "method": "enqueue by region", "system": "CRM"}]
    detail = next(item for item in validate_spec(spec) if "HTTP POST action" in item)
    assert "'enqueue by region'" in detail and "rather than POST" in detail, detail


def _session_as_extracted():
    """One structured spec plus the prose requirements restating the same rules.

    This is what extraction actually emits for a discovery call, and what
    session ccb365b5 contained.
    """
    return [
        {"id": "scope-spec", "title": "Inbound Lead Intake and Routing", "body": "Structured specification.",
         "evidence": [{"line_id": "demo-011", "excerpt": "North America goes to the north-america queue."}],
         "configuration": {
             "name": "Inbound Lead Intake and Routing",
             "trigger": {"type": "http", "event": "website form submission"},
             "systems": [{"name": "CRM", "kind": "crm", "url": None}],
             "required_fields": ["name", "email", "region"],
             "field_mappings": [{"source": "priority", "target": "priority"}],
             "routing_rules": [{"condition": "region == 'North America'", "action": "route to north-america queue"},
                               {"condition": "region == 'Europe'", "action": "route to eu queue"},
                               {"condition": "region not in ('North America', 'Europe')", "action": "reject lead"}],
             "actions": [{"type": "create", "method": "POST lead with receipt capture", "system": "CRM"}],
             "failure_behavior": "Record the CRM failure and stop.", "missing_details": [],
             "evidence": [{"excerpt": "North America goes to the north-america queue, Europe goes to the eu queue; reject any other region."}]}},
        {"id": "scope-fields", "title": "Required lead fields", "configuration": {},
         "evidence": [{"line_id": "demo-007", "excerpt": "Name, email, and region."}],
         "body": ("A lead must contain name, email, and region before it is accepted; any lead missing one or "
                  "more of these fields is rejected at intake with a response indicating which fields are missing.")},
        {"id": "scope-routing", "title": "Region-based queue routing", "configuration": {},
         "evidence": [{"line_id": "demo-011", "excerpt": "North America goes to the north-america queue."}],
         "body": ('When a lead passes validation, it is routed to a queue based on its region value: region '
                  '"North America" goes to the north-america queue, region "Europe" goes to the eu queue; any '
                  'other region value causes the lead to be rejected and not queued.')},
    ]


def test_prose_requirements_are_credited_to_the_steps_they_restate():
    """They were reported "not automatable" although the build already covers them."""
    spec, missing = compile_approved_scope(_session_as_extracted())
    assert missing == [], missing
    assert spec["unmapped"] == [], "neither requirement is unmapped once it is credited"

    required = {field["name"]: field["source_scope_item_ids"] for field in spec["fields"] if field.get("required")}
    assert set(required) == {"name", "email", "region"}
    for name, sources in required.items():
        assert "scope-fields" in sources, name
        assert "scope-routing" not in sources, f"routing does not describe the {name} check"

    for condition in spec["conditions"]:
        assert "scope-routing" in condition["source_scope_item_ids"], condition
        assert "scope-fields" not in condition["source_scope_item_ids"], condition


def test_crediting_one_element_does_not_credit_its_siblings():
    """Every element owned the same two list objects, so one append hit them all."""
    spec, _ = compile_approved_scope(_session_as_extracted())
    optional = [field for field in spec["fields"] if not field.get("required")]
    assert optional, "the priority mapping should still be present"
    for field in optional:
        # priority is named by neither prose requirement, so it keeps one source.
        assert field["source_scope_item_ids"] == ["scope-spec"], field
    assert spec["trigger"][0]["source_scope_item_ids"] == ["scope-spec"]
    assert spec["actions"][0]["source_scope_item_ids"] == ["scope-spec"]


def test_a_requirement_that_restates_nothing_is_still_reported():
    """Attribution must not quietly absorb requirements the build does not cover."""
    items = _session_as_extracted()
    items.append({"id": "scope-sla", "title": "Same-morning response", "configuration": {}, "evidence": [],
                  "body": "Every lead must receive a reply the same morning it arrives."})
    spec, _ = compile_approved_scope(items)
    assert [entry["title"] for entry in spec["unmapped"]] == ["Same-morning response"]


def test_crediting_adds_provenance_without_changing_the_workflow():
    """No step is created from prose, so the built automation is identical."""
    with_prose = compile_approved_scope(_session_as_extracted())[0]
    spec_only = compile_approved_scope(_session_as_extracted()[:1])[0]
    strip = lambda spec: [{k: v for k, v in element.items() if k not in {"source_scope_item_ids", "evidence_line_ids"}}
                          for element in spec["conditions"] + spec["fields"] + spec["actions"]]
    assert strip(with_prose) == strip(spec_only)
    assert with_prose["routing_rules"] == spec_only["routing_rules"]
    assert with_prose["required_fields"] == spec_only["required_fields"]
