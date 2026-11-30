from app.automation import evidence_coverage_gaps, execute_mock, locked_scope_spec, n8n_workflow, parse_routing_rule, resolve_action_endpoint, synthetic_validation_cases, validate_spec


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
        "routing_rules": [{"condition": 'region == "NA"', "action": "route to north-america"}],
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
