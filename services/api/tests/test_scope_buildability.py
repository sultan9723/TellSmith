"""Fixture-backed materialization tests; these do not measure model quality."""
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.live_routes import _materialize_scope_result, _question_evidence, _record_scope_rejection
from app.models import LiveSessionEvent, ScopeItem

DATASET = json.loads((Path(__file__).parents[1] / "evaluation/scope_buildability.json").read_text(encoding="utf-8"))


def materialize(case):
    session = SimpleNamespace(id=uuid.uuid4(), project_id=uuid.uuid4(), organization_id=uuid.uuid4())
    line = SimpleNamespace(line_id="line-1", text=case["source"], speaker_participant_id=None,
                           speaker_external_participant_id="speaker-1", occurred_at=datetime.now(timezone.utc))
    requirements = [{**item, "evidence": [{"excerpt": item["statement"]}]} for item in case["requirements"]]
    run = SimpleNamespace(id=uuid.uuid4(), prompt_version="scope-extraction-v2", result={
        "requirements": requirements, "clarification_questions": case["questions"],
    })
    db = MagicMock()
    db.scalars.return_value.all.return_value = []
    db.scalar.return_value = None
    created, _ = _materialize_scope_result(db, session, run, [line], uuid.uuid4())
    events = [call.args[0] for call in db.add.call_args_list if isinstance(call.args[0], LiveSessionEvent)]
    return created, [event for event in events if event.event_type == "scope.extraction.rejected"], line


@pytest.mark.parametrize("case", DATASET["cases"], ids=lambda case: case["id"])
def test_scope_buildability_fixtures(case):
    items, rejected, line = materialize(case)
    assert len(items) == case["expected_items"]
    assert len(rejected) == case["expected_rejections"]
    for item in items:
        assert isinstance(item, ScopeItem)
        assert item.status == "proposed"
        assert item.evidence
        assert all(entry["excerpt"] in line.text for entry in item.evidence)
    for event in rejected:
        assert set(event.payload) == {"run_id", "candidate", "reason"}


def test_questions_require_exact_resolved_quote_and_cap_three():
    case = {"source": "Route big accounts to the sales queue.", "requirements": [], "questions": [
        "Who owns this?", 'What does "invented quote" mean?',
        'For "big accounts", what size counts?', 'For "big accounts", which revenue threshold counts?',
        'For "big accounts", which currency applies?', 'For "big accounts", which period applies?',
    ]}
    items, rejected, line = materialize(case)
    assert len(items) == 3
    assert [e.payload["reason"] for e in rejected] == ["missing_question_evidence", "unresolved_question_evidence", "question_limit"]
    assert _question_evidence('What does "BIG accounts" mean?', [line])[1] == "unresolved_question_evidence"


def test_requirement_without_automation_mapping_is_rejected_with_event():
    case = {"source": "Practice your pitch.", "requirements": [{"title": "Practice", "statement": "Practice your pitch."}], "questions": []}
    items, rejected, _ = materialize(case)
    assert not items
    assert rejected[0].payload["reason"] == "unsupported_automation_requirement"


def test_requirement_rejects_nonverbatim_evidence():
    items, rejected, _ = materialize({"source": "Route NA leads.", "requirements": [
        {"title": "Routing", "statement": "route NA leads.", "automation_component": "condition"}], "questions": []})
    assert not items
    assert rejected[0].payload["reason"] == "unsupported_automation_requirement"


def test_generic_question_rejected_even_with_valid_quote():
    items, rejected, _ = materialize({"source": "big accounts", "requirements": [],
        "questions": ['For "big accounts", what specific requirements are being discussed?']})
    assert not items
    assert rejected[0].payload["reason"] == "generic_meta_question"


def test_replaying_rejected_question_does_not_duplicate_event():
    session = SimpleNamespace(id=uuid.uuid4())
    run = SimpleNamespace(id=uuid.uuid4())
    db = MagicMock()
    db.scalars.return_value.all.return_value = []
    actor = uuid.uuid4()
    _record_scope_rejection(db, session, run, actor, "question:0", "missing_question_evidence")
    recorded = db.add.call_args.args[0]
    db.scalars.return_value.all.return_value = [recorded]
    _record_scope_rejection(db, session, run, actor, "question:0", "missing_question_evidence")
    assert db.add.call_count == 1


def test_scope_provider_request_uses_versioned_buildability_schema(monkeypatch):
    import asyncio
    import httpx
    from app.config import Settings
    from app.text_analysis import _request_completion

    seen = []
    async def post(_client, _url, **kwargs):
        seen.append(kwargs["json"])
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    asyncio.run(_request_completion(Settings(groq_api_key="synthetic-test-key"), "Practice your pitch.", "fixture", True))
    payload = seen[0]
    schema = payload["response_format"]["json_schema"]["schema"]
    assert "automation_component" in schema["properties"]["requirements"]["items"]["required"]
    assert "scope-extraction-v2" in payload["messages"][0]["content"]
    assert "If nothing buildable" in payload["messages"][0]["content"]
