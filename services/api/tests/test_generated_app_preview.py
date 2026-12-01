import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.analysis_worker import materialize_app_preview
from app.db import SessionLocal
from app.generated_preview import generate_lead_preview
from app.main import app
from app.models import AutomationAppPreview, AutomationBuild

from test_automation_preview import _ready_build


def test_generated_app_files_are_persisted_served_and_change_requests_are_durable(monkeypatch):
    with TestClient(app) as client:
        headers, _session, build = _ready_build(client, monkeypatch)
        metadata = client.get(f"/api/v1/automation-builds/{build['id']}/app-preview", headers=headers)
        assert metadata.status_code == 200, metadata.text
        preview = metadata.json()
        assert preview["status"] == "ready"
        assert preview["preview_fields"] == ["name", "email", "region"]
        html = client.get(preview["preview_url"], headers=headers)
        assert html.status_code == 200
        assert "Submit synthetic lead" in html.text
        assert "frame-ancestors http://localhost:3000 http://localhost:3011" in html.headers["content-security-policy"]
        script = client.get(f"/api/v1/automation-app-previews/{preview['id']}/files/app.js", headers=headers)
        assert script.status_code == 200
        assert build["id"] in script.text
        change = client.post(f"/api/v1/automation-app-previews/{preview['id']}/change-requests", headers=headers,
                             json={"request_text": "Also collect company name."})
        assert change.status_code == 201, change.text
        listed = client.get(f"/api/v1/automation-app-previews/{preview['id']}/change-requests", headers=headers)
        assert listed.status_code == 200
        assert listed.json()[0]["request_text"] == "Also collect company name."


def test_generated_app_rejects_unknown_files(monkeypatch):
    with TestClient(app) as client:
        headers, _session, build = _ready_build(client, monkeypatch)
        with SessionLocal() as db:
            row = db.get(AutomationBuild, uuid.UUID(build["id"]))
            preview = materialize_app_preview(db, row)
            db.commit()
            preview_id = str(preview.id)
        response = client.get(f"/api/v1/automation-app-previews/{preview_id}/files/secret.txt", headers=headers)
        assert response.status_code == 404


def test_legacy_preview_without_persisted_fields_gets_compatibility_fields(monkeypatch):
    with TestClient(app) as client:
        headers, _session, build = _ready_build(client, monkeypatch)
        first = client.get(f"/api/v1/automation-builds/{build['id']}/app-preview", headers=headers)
        assert first.status_code == 200, first.text
        with SessionLocal() as db:
            row_preview = db.scalar(
                select(AutomationAppPreview).where(AutomationAppPreview.build_id == uuid.UUID(build["id"]))
            )
            row_preview.specification = {}
            db.commit()
        response = client.get(f"/api/v1/automation-builds/{build['id']}/app-preview", headers=headers)
        assert response.status_code == 200, response.text
        assert response.json()["preview_fields"] == ["name", "email", "region"]


def test_bound_engineer_applies_supported_change_as_new_version(monkeypatch):
    with TestClient(app) as client:
        headers, _session, build = _ready_build(client, monkeypatch)
        latest = client.get(f"/api/v1/automation-builds/{build['id']}/app-preview", headers=headers).json()
        request = client.post(
            f"/api/v1/automation-app-previews/{latest['id']}/change-requests",
            headers=headers, json={"request_text": "Add a company field to the lead intake form."},
        )
        assert request.status_code == 201, request.text
        applied = client.post(
            f"/api/v1/automation-app-previews/{latest['id']}/change-requests/{request.json()['id']}/apply",
            headers=headers,
        )
        assert applied.status_code == 201, applied.text
        assert applied.json()["version"] == 2
        assert "name=\"company\"" in client.get(
            f"/api/v1/automation-app-previews/{applied.json()['id']}/files/index.html", headers=headers,
        ).text
        versions = client.get(f"/api/v1/automation-builds/{build['id']}/app-previews", headers=headers).json()
        assert [item["version"] for item in versions] == [2, 1]
        assert versions[0]["preview_fields"] == ["name", "email", "region", "company"]
        assert versions[1]["preview_fields"] == ["name", "email", "region"]


def test_unsupported_preview_change_is_rejected_without_new_version(monkeypatch):
    with TestClient(app) as client:
        headers, _session, build = _ready_build(client, monkeypatch)
        latest = client.get(f"/api/v1/automation-builds/{build['id']}/app-preview", headers=headers).json()
        request = client.post(
            f"/api/v1/automation-app-previews/{latest['id']}/change-requests",
            headers=headers, json={"request_text": "Build a payments dashboard."},
        )
        applied = client.post(
            f"/api/v1/automation-app-previews/{latest['id']}/change-requests/{request.json()['id']}/apply",
            headers=headers,
        )
        assert applied.status_code == 422
        assert client.get(f"/api/v1/automation-builds/{build['id']}/app-previews", headers=headers).json()[0]["version"] == 1


def test_supported_specs_generate_distinct_app_files():
    base = {
        "trigger": {"type": "webhook"}, "systems": [{"name": "mock-crm", "url": "http://mock-crm:8080/v1/updates"}],
        "required_fields": ["name", "email", "region"], "field_mappings": [{"source": "name", "target": "name"}],
        "routing_rules": [{"condition": 'region == "NA"', "action": "route to north-america"}],
        "actions": [{"type": "http_post", "method": "POST", "system": "mock-crm"}], "failure_behavior": "reject",
    }
    changed = {**base, "preview_fields": ["company"]}
    files_a, hash_a = generate_lead_preview(base, "build-a")
    files_b, hash_b = generate_lead_preview(changed, "build-b")
    assert hash_a != hash_b
    assert 'name="company"' not in files_a["index.html"]
    assert 'name="company"' in files_b["index.html"]


def test_priority_requirement_generates_priority_field_and_preserves_mapping():
    spec = {
        "trigger": {"type": "webhook"},
        "systems": [{"name": "mock-crm", "url": "http://mock-crm:8080/v1/updates"}],
        "required_fields": ["name", "email", "region", "priority"],
        "field_mappings": [
            {"source": "name", "target": "name"},
            {"source": "email", "target": "email"},
            {"source": "region", "target": "region"},
            {"source": "priority", "target": "priority"},
        ],
        "routing_rules": [{"condition": 'region == "NA"', "action": "route to north-america"}],
        "actions": [{"type": "http_post", "method": "POST", "system": "mock-crm"}],
        "failure_behavior": "reject",
    }
    files, _ = generate_lead_preview(spec, "priority-build")
    assert 'name="priority"' in files["index.html"]
    assert '"priority"' in files["app.js"]


def test_preview_route_display_accepts_single_quoted_na_and_rejects_unknown_region():
    spec = {
        "trigger": {"type": "webhook"},
        "systems": [{"name": "mock-crm", "url": "http://mock-crm:8080/v1/updates"}],
        "required_fields": ["name", "email", "region"],
        "field_mappings": [{"source": field, "target": field} for field in ("name", "email", "region")],
        "routing_rules": [
            {"condition": "region == 'NA'", "action": "route to north-america"},
            {"condition": "region not in ['NA']", "action": "reject unsupported region"},
        ],
        "actions": [{"type": "http_post", "method": "POST", "system": "mock-crm"}],
        "failure_behavior": "reject",
    }
    files, _ = generate_lead_preview(spec, "route-display-build")
    script = files["app.js"]
    assert "condition[1]===region" in script
    assert "Lead accepted and routed to" in script
    assert "payload.region||response.region" in script
    assert "response.region||input.region" in script
    assert "response.receipt_id||payload.receipt_id" in script
    assert "Rejected: unsupported region" in script
