"""Explicit test-only ASGI entry point. Never imported by app.main."""
import asyncio
import os
from contextlib import asynccontextmanager, suppress

from fastapi import HTTPException
from sqlalchemy import select

if os.environ.get("TELLSMITH_TEST_HARNESS") != "1":
    raise RuntimeError("The MVP fake provider requires TELLSMITH_TEST_HARNESS=1")

from app import agent_routes  # noqa: E402
from app.analysis_worker import process_run, process_automation_build  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AutomationBuild, TextAnalysisRun  # noqa: E402

MODEL = "test-only-mvp"
get_settings().groq_model = MODEL


async def fixture_analysis(_settings, data):
    # This branch is used by the scope-panel browser acceptance test. It
    # deliberately consumes the speaker-labelled transcript emitted by the
    # real ingestion path; no authority is inferred from the speaker text.
    if "[client-scope]" in data.source_text.lower() or "[engineer-scope]" in data.source_text.lower():
        lines = []
        for raw_line in data.source_text.splitlines():
            if "] " in raw_line:
                speaker, text = raw_line.split("] ", 1)
                lines.append((speaker.lstrip("["), text))
        requirements = []
        for speaker, text in lines:
            lowered = text.lower()
            if speaker == "client-scope" and ("urgent support" in lowered or "support requests" in lowered):
                requirements.append({"title": "Urgent support problem", "statement": text,
                                     "evidence": [{"excerpt": text}]})
            elif speaker == "engineer-scope" and "queue" in lowered:
                requirements.append({"title": "Urgent support queue", "statement": text,
                                     "evidence": [{"excerpt": text}]})
            elif speaker == "engineer-scope" and "slack" in lowered:
                requirements.append({"title": "Slack alerts", "statement": text,
                                     "evidence": [{"excerpt": text}]})
            elif speaker == "engineer-scope" and "email" in lowered:
                requirements.append({"title": "Email alerts", "statement": text,
                                     "evidence": [{"excerpt": text}]})
        questions = ["Who should receive the email alerts?"] if any("unresolved" in text.lower() or "one person or a group" in text.lower() for _, text in lines) else []
        return {"clarification_needed": bool(questions), "clarification_questions": questions,
                "decisions": [], "automation_spec": None, "requirements": requirements}

    spec = None
    if "inbound lead" in data.source_text.lower():
        spec = {"name": "Inbound lead routing", "trigger": {"type": "webhook", "event": "inbound_lead"},
                "systems": [{"name": "Mock CRM", "kind": "mock_crm", "url": "http://mock-crm:8080/v1/updates"}],
                "required_fields": ["name", "email", "region"],
                "field_mappings": [{"source": "name", "target": "lead.name"}, {"source": "email", "target": "lead.email"}, {"source": "region", "target": "lead.region"}],
                "routing_rules": [{"region": "NA", "queue": "north-america"}, {"region": "EMEA", "queue": "europe"}],
                "actions": [{"type": "http_request", "system": "Mock CRM", "method": "POST"}],
                "failure_behavior": "Record the failure and stop.", "missing_details": [],
                "evidence": [{"excerpt": data.source_text, "source_id": data.source_id}]}
    title = "Inbound lead automation" if spec else "Approved record export"
    return {"clarification_needed": False, "clarification_questions": [], "decisions": [], "automation_spec": spec,
            "requirements": [{"title": title, "statement": data.source_text,
                              "suggested_acceptance_criteria": ["Only approved records appear in the export."],
                              "evidence": [{"excerpt": data.source_text, "source_id": data.source_id}]}]}


async def queue_first(*_args):
    raise HTTPException(503, "Test provider warming up", headers={"Retry-After": "0"})


async def drain():
    while True:
        await asyncio.sleep(2)
        with SessionLocal() as db:
            ids = db.scalars(select(TextAnalysisRun.id).where(
                TextAnalysisRun.model == MODEL, TextAnalysisRun.status == "queued")).all()
        for run_id in ids:
            await process_run(run_id, analyzer=fixture_analysis)
        with SessionLocal() as db:
            builds = db.scalars(select(AutomationBuild.id).where(AutomationBuild.status == "queued")).all()
        for build_id in builds:
            await process_automation_build(build_id)


class FixtureN8nClient:
    """Browser-only transport fixture, NOT n8n execution evidence."""
    def __init__(self, _settings):
        pass

    async def import_workflow(self, workflow):
        await asyncio.sleep(1)
        return "fixture-" + workflow["meta"]["tellsmith_build_id"]

    async def workflow_matches(self, _workflow_id, _workflow):
        return True

    async def execute_case(self, workflow, workflow_id, payload):
        await asyncio.sleep(.2)
        name = payload.get("tellsmith_test_case", "valid_na")
        result = {"execution_id": f"fixture-{name}", "evidence_kind": "fixture",
                  "execution_status": "error", "http_status": 500}
        errors = {
            "missing_email": ("Validate required fields", "Missing required fields: email"),
            "unsupported_region": ("Reject unsupported region", "Unsupported region"),
            "crm_503": ("Update mock CRM", "503"),
            "unexpected_201": ("Capture CRM receipt", "Unexpected CRM response status: 201"),
        }
        if name == "valid_na":
            result.update(execution_status="success", http_status=200,
                          response={"accepted_status": 202, "receipt_id": "fixture-receipt"})
        else:
            result.update(error_node=errors[name][0], error_message=errors[name][1])
        return result


@asynccontextmanager
async def lifespan(_app):
    task = asyncio.create_task(drain())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


agent_routes.analyze_text = queue_first
from app import live_routes  # noqa: E402
live_routes.analyze_text = fixture_analysis
from app import n8n_client  # noqa: E402
n8n_client.N8nClient = FixtureN8nClient
app.router.lifespan_context = lifespan
