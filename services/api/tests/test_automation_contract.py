from app.automation import compile_approved_scope, evidence_coverage_gaps, execute_mock, is_supported_rejection_rule, locked_scope_spec, n8n_workflow, parse_routing_rule, resolve_action_endpoint, synthetic_validation_cases, validate_spec


def test_synthetic_validation_cases_derive_from_three_and_four_field_specs():
    for required in (["name", "email", "region"], ["name", "email", "region", "priority"]):
        cases = {name: payload for name, payload, _ in synthetic_validation_cases({"required_fields": required})}
        assert set(cases["valid_na"]) == set(required)
        assert set(cases["missing_email"]) == set(required) - {"email"}
        assert set(cases["unsupported_region"]) == set(required)
        assert set(cases["crm_503"]) == set(required) | {"simulate_crm_failure"}
        assert set(cases["unexpected_201"]) == set(required) | {"simulate_crm_status"}
    assert cases["valid_na"]["priority"] == "high"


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


def test_compile_approved_scope_surfaces_unmapped_item():
    spec, missing = compile_approved_scope([{"id": "scope-unmapped", "configuration": {}, "evidence": []}])
    assert spec is None
    assert "scope-unmapped" in missing[0]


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
