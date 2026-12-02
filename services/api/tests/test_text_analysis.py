import pytest
from fastapi import HTTPException

from app.config import Settings
from app.text_analysis import TextAnalysisInput, _source_segments, analyze_text


def settings(**overrides):
    values = {"groq_api_key": "test-key", "groq_model": "openai/gpt-oss-120b"}
    values.update(overrides)
    return Settings(**values)


@pytest.mark.anyio
async def test_ambiguous_analysis_returns_questions(monkeypatch):
    async def fake(*_args):
        return {"clarification_needed": True, "clarification_questions": ["Which users should have access?"], "requirements": [], "decisions": []}
    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    result = await analyze_text(settings(), TextAnalysisInput(source_text="Add access control."))
    assert result.clarification_needed
    assert result.clarification_questions


@pytest.mark.anyio
async def test_lead_assignment_meta_questions_produce_no_scope_requirements(monkeypatch):
    source = "What specific requirements are being discussed?"
    async def fake(*_args):
        return {
            "clarification_needed": True,
            "clarification_questions": [
                "Open question: no automation configuration to compile",
                "What specific requirements are being discussed?",
            ],
            "requirements": [{
                "title": "Open question: no automation configuration to compile",
                "statement": "What specific requirements are being discussed?",
                "suggested_acceptance_criteria": [], "evidence": [{"excerpt": source, "source_id": None}],
            }],
            "decisions": [],
        }
    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    result = await analyze_text(settings(), TextAnalysisInput(source_text=source))
    assert result.requirements == []
    assert result.clarification_questions == []


@pytest.mark.anyio
async def test_scope_exclusion_is_mapped_to_labeled_decision_not_requirement(monkeypatch):
    source = "Email invitations are excluded from this release."
    async def fake(*_args):
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [{"title": "Email invitations", "statement": source, "suggested_acceptance_criteria": [], "evidence": [{"excerpt": source, "source_id": None}]}], "decisions": []}
    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    result = await analyze_text(settings(), TextAnalysisInput(source_text=source))
    assert result.requirements == []
    assert result.decisions[0].kind == "exclusion"
    assert result.decisions[0].title.startswith("Exclusion:")


@pytest.mark.anyio
async def test_undecided_matter_becomes_clarification_not_settled_decision(monkeypatch):
    source = "Audit-log retention has not been decided."
    async def fake(*_args):
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [], "decisions": [{"title": "Audit-log retention", "statement": source, "kind": "decision", "evidence": [{"excerpt": source, "source_id": None}]}]}
    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    result = await analyze_text(settings(), TextAnalysisInput(source_text=source))
    assert result.decisions == []
    assert result.clarification_needed
    assert any("Audit-log retention" in question for question in result.clarification_questions)


@pytest.mark.anyio
async def test_negative_constraint_is_preserved_as_written(monkeypatch):
    source = "Customers must not be required to use SSO."
    async def fake(*_args):
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [{"title": "SSO requirement constraint", "statement": source, "suggested_acceptance_criteria": [], "evidence": [{"excerpt": source, "source_id": None}]}], "decisions": []}
    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    result = await analyze_text(settings(), TextAnalysisInput(source_text=source))
    assert result.requirements[0].statement == source
    assert "must not" in result.requirements[0].statement


@pytest.mark.anyio
async def test_paraphrased_exclusion_is_normalized_without_example_literal(monkeypatch):
    source = "We agreed not to include invitation emails in version one."
    async def fake(*_args):
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [{"title": "Invitation emails", "statement": source, "suggested_acceptance_criteria": [], "evidence": [{"excerpt": source, "source_id": None}]}], "decisions": []}
    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    result = await analyze_text(settings(), TextAnalysisInput(source_text=source))
    assert not result.requirements
    assert result.decisions[0].kind == "exclusion"


@pytest.mark.anyio
async def test_paraphrased_deferral_is_labeled_deferred(monkeypatch):
    source = "We explicitly agreed to postpone choosing an analytics vendor until after the pilot."
    async def fake(*_args):
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [], "decisions": [{"title": "Analytics vendor", "statement": source, "kind": "decision", "evidence": [{"excerpt": source, "source_id": None}]}]}
    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    result = await analyze_text(settings(), TextAnalysisInput(source_text=source))
    assert result.decisions[0].kind == "deferred"


@pytest.mark.anyio
async def test_paraphrased_unresolved_item_becomes_question(monkeypatch):
    source = "The audit-history retention duration remains unresolved."
    async def fake(*_args):
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [], "decisions": [{"title": "Audit-history retention", "statement": source, "kind": "decision", "evidence": [{"excerpt": source, "source_id": None}]}]}
    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    result = await analyze_text(settings(), TextAnalysisInput(source_text=source))
    assert not result.decisions
    assert result.clarification_needed
    assert result.clarification_questions == [f"Please clarify: {source}"]


@pytest.mark.anyio
async def test_product_delay_remains_requirement(monkeypatch):
    source = "Delay sending notifications until after payment succeeds."
    async def fake(*_args):
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [{"title": "Notification timing", "statement": source, "suggested_acceptance_criteria": [], "evidence": [{"excerpt": source, "source_id": None}]}], "decisions": []}
    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    result = await analyze_text(settings(), TextAnalysisInput(source_text=source))
    assert len(result.requirements) == 1
    assert not result.decisions


@pytest.mark.anyio
async def test_product_log_redaction_remains_requirement(monkeypatch):
    source = "Omit passwords from application logs."
    async def fake(*_args):
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [{"title": "Log redaction", "statement": source, "suggested_acceptance_criteria": [], "evidence": [{"excerpt": source, "source_id": None}]}], "decisions": []}
    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    result = await analyze_text(settings(), TextAnalysisInput(source_text=source))
    assert len(result.requirements) == 1
    assert not result.decisions


@pytest.mark.anyio
async def test_explicit_vendor_deferral_remains_deferred(monkeypatch):
    source = "We agreed to postpone selecting a vendor."
    async def fake(*_args):
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [], "decisions": [{"title": "Vendor selection", "statement": source, "kind": "decision", "evidence": [{"excerpt": source, "source_id": None}]}]}
    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    result = await analyze_text(settings(), TextAnalysisInput(source_text=source))
    assert result.decisions[0].kind == "deferred"


@pytest.mark.anyio
async def test_negated_exclusion_agreement_requires_clarification(monkeypatch):
    source = "We have not agreed to exclude email invitations."
    async def fake(*_args):
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [{"title": "Email invitations", "statement": source, "suggested_acceptance_criteria": [], "evidence": [{"excerpt": source, "source_id": None}]}], "decisions": []}
    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    result = await analyze_text(settings(), TextAnalysisInput(source_text=source))
    assert not result.decisions
    assert result.clarification_needed
    assert any("not agreed" in question for question in result.clarification_questions)


@pytest.mark.anyio
async def test_evidence_must_be_exact_source_text(monkeypatch):
    async def fake(*_args):
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [{"title": "SSO", "statement": "Use SSO", "suggested_acceptance_criteria": [], "evidence": [{"excerpt": "not in source", "source_id": None}]}], "decisions": []}
    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    with pytest.raises(HTTPException, match="not present"):
        await analyze_text(settings(), TextAnalysisInput(source_text="The client requested SSO."))


@pytest.mark.anyio
async def test_missing_key_fails_closed():
    with pytest.raises(HTTPException) as error:
        await analyze_text(settings(groq_api_key=None), TextAnalysisInput(source_text="A requirement."))
    assert error.value.status_code == 503


@pytest.mark.anyio
async def test_malformed_provider_payload_is_rejected(monkeypatch):
    async def fake(*_args):
        return {"requirements": "not-a-list"}
    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    with pytest.raises(HTTPException, match="invalid analysis"):
        await analyze_text(settings(), TextAnalysisInput(source_text="A requirement."))


class FakeResponse:
    def __init__(self, status_code, body=None, headers=None):
        self.status_code = status_code
        self._body = body or {}
        self.headers = headers or {}

    def json(self):
        return self._body


class FakeClient:
    responses = []

    def __init__(self, *args, **kwargs):
        self.calls = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, *args, **kwargs):
        response = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        return response


@pytest.mark.anyio
async def test_rate_limit_retries_once_then_surfaces_retry_after(monkeypatch):
    FakeClient.responses = [FakeResponse(429, headers={"Retry-After": "0"}), FakeResponse(429, headers={"Retry-After": "3"})]
    monkeypatch.setattr("app.text_analysis.httpx.AsyncClient", FakeClient)
    with pytest.raises(HTTPException) as error:
        await analyze_text(settings(), TextAnalysisInput(source_text="A requirement."))
    assert error.value.status_code == 429
    assert error.value.headers["Retry-After"] == "3"


@pytest.mark.anyio
async def test_timeout_retries_once_then_returns_gateway_timeout(monkeypatch):
    class TimeoutClient(FakeClient):
        async def post(self, *args, **kwargs):
            raise __import__("httpx").ReadTimeout("timed out")
    monkeypatch.setattr("app.text_analysis.httpx.AsyncClient", TimeoutClient)
    with pytest.raises(HTTPException) as error:
        await analyze_text(settings(), TextAnalysisInput(source_text="A requirement."))
    assert error.value.status_code == 504


@pytest.mark.anyio
async def test_groq_request_uses_reasoning_budget_for_demo_automation(monkeypatch):
    class CaptureClient(FakeClient):
        request_json = None

        async def post(self, *args, **kwargs):
            CaptureClient.request_json = kwargs["json"]
            return FakeResponse(200, {"choices": [{"message": {"content": '{"requirements": [], "decisions": []}'}}]})

    monkeypatch.setattr("app.text_analysis.httpx.AsyncClient", CaptureClient)
    await analyze_text(settings(), TextAnalysisInput(source_text="A requirement."))
    assert CaptureClient.request_json["reasoning_effort"] == "low"
    assert CaptureClient.request_json["max_completion_tokens"] == 6000
    assert CaptureClient.request_json["response_format"]["type"] == "json_schema"
    assert CaptureClient.request_json["response_format"]["json_schema"]["strict"] is True
    assert '"systems": [{"name": "string"' in CaptureClient.request_json["messages"][0]["content"]


@pytest.mark.anyio
async def test_provider_http_rejection_preserves_safe_status_and_code(monkeypatch):
    FakeClient.responses = [FakeResponse(400, {"error": {"code": "model_not_found", "message": "sensitive provider detail"}})]
    monkeypatch.setattr("app.text_analysis.httpx.AsyncClient", FakeClient)
    with pytest.raises(HTTPException) as error:
        await analyze_text(settings(), TextAnalysisInput(source_text="A requirement."))
    assert error.value.status_code == 502
    assert "HTTP 400" in error.value.detail
    assert "model_not_found" in error.value.detail
    assert "sensitive provider detail" not in error.value.detail


@pytest.mark.anyio
async def test_multiline_punctuation_segments_are_stable_and_resolved(monkeypatch):
    source = "Inbound lead arrives by webhook.\nValidate name, email, and region!"
    first = _source_segments(source)
    assert first == _source_segments(source)
    segment_id = next(key for key, value in first.items() if value.endswith("region!"))

    async def fake(*_args):
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [{"title": "Validate lead region", "statement": "Validate the lead region", "suggested_acceptance_criteria": [], "evidence": [{"segment_id": segment_id}]}], "decisions": []}

    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    result = await analyze_text(settings(), TextAnalysisInput(source_text=source))
    assert result.requirements[0].evidence[0].excerpt == "Validate name, email, and region!"
    assert result.requirements[0].evidence[0].segment_id == segment_id


@pytest.mark.anyio
async def test_unknown_segment_reference_is_rejected(monkeypatch):
    async def fake(*_args):
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [{"title": "SSO", "statement": "Use SSO", "suggested_acceptance_criteria": [], "evidence": [{"segment_id": "seg-999-missing"}]}], "decisions": []}

    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    with pytest.raises(HTTPException, match="segment_id unknown"):
        await analyze_text(settings(), TextAnalysisInput(source_text="The client requested SSO."))


@pytest.mark.anyio
async def test_segment_reference_isolated_to_submitted_source(monkeypatch):
    other_id = next(iter(_source_segments("Other source says approve payment.") ))

    async def fake(*_args):
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [{"title": "Payment approval", "statement": "Approve payment", "suggested_acceptance_criteria": [], "evidence": [{"segment_id": other_id}]}], "decisions": []}

    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    with pytest.raises(HTTPException, match="segment_id unknown"):
        await analyze_text(settings(), TextAnalysisInput(source_text="The client requested SSO."))


@pytest.mark.anyio
async def test_exact_reference_that_does_not_support_claim_is_rejected(monkeypatch):
    segment_id = next(iter(_source_segments("The client requested SSO.")))

    async def fake(*_args):
        return {"clarification_needed": False, "clarification_questions": [], "requirements": [{"title": "Export invoices", "statement": "Export invoices", "suggested_acceptance_criteria": [], "evidence": [{"segment_id": segment_id}]}], "decisions": []}

    monkeypatch.setattr("app.text_analysis._request_completion", fake)
    with pytest.raises(HTTPException, match="semantic validation"):
        await analyze_text(settings(), TextAnalysisInput(source_text="The client requested SSO."))
