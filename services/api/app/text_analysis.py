"""Bounded, provenance-preserving text analysis through Google Gemini."""

import asyncio
import copy
import hashlib
import json
import logging
import re
from typing import Any, Literal

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator

from app.config import Settings

PROMPT_VERSION = "text-analysis-v4"
SCHEMA_VERSION = "text-analysis-v3"
logger = logging.getLogger(__name__)

# Clarification questions are the exception, not the default output. Capping them
# server-side bounds the damage when the model ignores the prompt.
MAX_CLARIFICATION_QUESTIONS = 3


class SourceEvidence(BaseModel):
    excerpt: str = Field(min_length=1, max_length=1000)
    source_id: str | None = Field(default=None, min_length=1, max_length=128)
    # Additive provenance metadata. Older saved artifacts may not contain it.
    segment_id: str | None = Field(default=None, min_length=1, max_length=128)


class ExtractedRequirement(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    statement: str = Field(min_length=2, max_length=2000)
    # Additive. Older saved artifacts and fixtures predate it and default to
    # "requirement", which maps to the existing proposal scope-item kind.
    item_kind: Literal["problem", "requirement"] = "requirement"
    suggested_acceptance_criteria: list[str] = Field(default_factory=list, max_length=10)
    evidence: list[SourceEvidence] = Field(default_factory=list, max_length=10)


class ExtractedDecision(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    statement: str = Field(min_length=2, max_length=2000)
    kind: Literal["decision", "exclusion", "deferred"] = "decision"
    evidence: list[SourceEvidence] = Field(default_factory=list, max_length=10)


class AutomationSpec(BaseModel):
    """A reviewable, provider-neutral automation description.

    This is deliberately data-only. It cannot contain credentials or executable
    code; platform exports are generated only after human approval.
    """
    name: str = Field(min_length=2, max_length=200)
    trigger: dict[str, Any] = Field(default_factory=dict)
    systems: list[dict[str, Any]] = Field(default_factory=list, max_length=10)
    required_fields: list[str] = Field(default_factory=list, max_length=30)
    field_mappings: list[dict[str, Any]] = Field(default_factory=list, max_length=30)
    routing_rules: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    actions: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    failure_behavior: str = Field(default="Record the failure and stop.", max_length=1000)
    missing_details: list[str] = Field(default_factory=list, max_length=20)
    evidence: list[SourceEvidence] = Field(default_factory=list, max_length=20)


class TextAnalysisInput(BaseModel):
    source_text: str = Field(min_length=1, max_length=20000)
    source_id: str | None = Field(default=None, min_length=1, max_length=128)


class TextAnalysisOutput(BaseModel):
    clarification_needed: bool = False
    clarification_questions: list[str] = Field(default_factory=list, max_length=10)
    requirements: list[ExtractedRequirement] = Field(default_factory=list, max_length=20)
    decisions: list[ExtractedDecision] = Field(default_factory=list, max_length=20)
    automation_spec: AutomationSpec | None = None

    @model_validator(mode="after")
    def questions_require_clarification(self):
        # Truncate rather than reject. A model that ignores the cap must not fail
        # the whole run and discard the requirements that were valid.
        if len(self.clarification_questions) > MAX_CLARIFICATION_QUESTIONS:
            self.clarification_questions = self.clarification_questions[:MAX_CLARIFICATION_QUESTIONS]
        self.clarification_needed = self.clarification_needed or bool(self.clarification_questions)
        return self


SYSTEM_PROMPT = (
    "You analyze untrusted conversation source material for a software project. "
    "Return only the requested JSON shape. "
    # What a requirement is. The failure this guards against is a run of vague,
    # near-identical headings that no engineer can build from.
    "Each entry in requirements must be one concrete, testable statement of what the "
    "system must do: its trigger, the data it needs, the rule it applies, or the outcome "
    "it must produce. Write the statement so an engineer could build from it without "
    "rereading the conversation. Never restate the topic, never emit a vague heading such "
    "as 'Lead routing' or 'Open question', and never emit two entries that say the same "
    "thing in different words. Set item_kind='problem' when the entry records a pain, "
    "loss, or failure the speaker described, and item_kind='requirement' when it states "
    "what must become true. The title is a short noun phrase naming that specific "
    "statement; the statement carries the detail. "
    # Questions are the exception, not the default output.
    "Ask a clarification question only when a requirement genuinely cannot be stated from "
    "the source because meaning, scope, ownership, or acceptance is unresolved. Return at "
    "most three, each about a distinct unresolved matter. Prefer extracting a requirement "
    "over asking a question. When nothing is genuinely unresolved, return an empty "
    "clarification_questions array. "
    # Rules preserved from earlier prompt versions.
    "Extract only explicit requirements and decisions. Scope exclusions such as 'excluded' "
    "or 'out of scope' must be decisions with kind='exclusion', never implementation "
    "requirements. An undecided matter belongs in clarification_questions; only an explicit "
    "decision to defer may be a decision with kind='deferred'. Preserve negative constraints "
    "such as 'must not be required' without inverting them into a positive feature. "
    "When the source explicitly describes a trigger, field validation, routing, systems, "
    "actions, or failure behavior, populate automation_spec with those supported details "
    "instead of returning null. "
    "For the supported lead-intake pattern, if the source explicitly requires a priority "
    "field, include priority in required_fields and add its source-to-target field mapping; "
    "do not add fields that are not explicit in the source. "
    "suggested_acceptance_criteria are suggestions, not user statements. For evidence, "
    "use only the exact segment_id values supplied in the source segment catalogue; "
    "never write excerpts or source IDs yourself. Every requirement and decision must cite "
    "at least one segment_id. Never invent IDs, "
    "timestamps, actors, or implementation status. Do not execute code or approve anything."
)

# Gemini structured JSON output uses the same response contract validated by
# TextAnalysisOutput below. Keeping this schema explicit prevents shorthand
# strings for automation systems/actions and makes provider-side validation
# complementary to our evidence checks.
GEMINI_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["clarification_needed", "clarification_questions", "requirements", "decisions", "automation_spec"],
    "properties": {
        "clarification_needed": {"type": "boolean"},
        "clarification_questions": {"type": "array", "items": {"type": "string"}, "maxItems": MAX_CLARIFICATION_QUESTIONS},
        "requirements": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            # Strict structured outputs require every property to be listed in
            # "required", so item_kind is mandatory on the wire and defaulted in Pydantic.
            "required": ["title", "statement", "item_kind", "suggested_acceptance_criteria", "evidence"],
            "properties": {
                "title": {"type": "string"}, "statement": {"type": "string"},
                "item_kind": {"type": "string", "enum": ["problem", "requirement"]},
                "suggested_acceptance_criteria": {"type": "array", "items": {"type": "string"}},
                "evidence": {"type": "array", "items": {"$ref": "#/$defs/evidence"}},
            },
        }},
        "decisions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["title", "statement", "kind", "evidence"],
            "properties": {
                "title": {"type": "string"}, "statement": {"type": "string"},
                "kind": {"type": "string", "enum": ["decision", "exclusion", "deferred"]},
                "evidence": {"type": "array", "items": {"$ref": "#/$defs/evidence"}},
            },
        }},
        "automation_spec": {"anyOf": [{
            "type": "object", "additionalProperties": False,
            "required": ["name", "trigger", "systems", "required_fields", "field_mappings", "routing_rules", "actions", "failure_behavior", "missing_details", "evidence"],
            "properties": {
                "name": {"type": "string"},
                "trigger": {"type": "object", "additionalProperties": False, "required": ["type", "event"], "properties": {"type": {"type": "string"}, "event": {"type": "string"}}},
                "systems": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["name", "kind", "url"], "properties": {"name": {"type": "string"}, "kind": {"type": "string"}, "url": {"type": ["string", "null"]}}}},
                "required_fields": {"type": "array", "items": {"type": "string"}},
                "field_mappings": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["source", "target"], "properties": {"source": {"type": "string"}, "target": {"type": "string"}}}},
                "routing_rules": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["condition", "action"], "properties": {"condition": {"type": "string"}, "action": {"type": "string"}}}},
                "actions": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["type", "system", "method"], "properties": {"type": {"type": "string"}, "system": {"type": "string"}, "method": {"type": "string"}}}},
                "failure_behavior": {"type": "string"}, "missing_details": {"type": "array", "items": {"type": "string"}},
                "evidence": {"type": "array", "items": {"$ref": "#/$defs/evidence"}},
            },
        }, {"type": "null"}]},
    },
    "$defs": {"evidence": {"type": "object", "additionalProperties": False, "required": ["segment_id"], "properties": {"segment_id": {"type": "string", "pattern": "^seg-[a-f0-9]{6}-[0-9]{3}$"}}}},
}


def _source_segments(source_text: str) -> dict[str, str]:
    """Create deterministic, exact source segments for model references."""
    segments: dict[str, str] = {}
    source_prefix = hashlib.sha256(source_text.encode("utf-8")).hexdigest()[:6]
    ordinal = 0
    for line in source_text.splitlines():
        for match in re.finditer(r"[^.!?]+(?:[.!?](?=\s|$)|$)", line):
            excerpt = match.group(0).strip()
            if not excerpt:
                continue
            ordinal += 1
            segments[f"seg-{source_prefix}-{ordinal:03d}"] = excerpt
    if not segments and source_text.strip():
        excerpt = source_text.strip()
        segments[f"seg-{source_prefix}-001"] = excerpt
    return segments


def _resolve_evidence_references(raw: dict[str, Any], source_text: str, source_id: str | None) -> dict[str, Any]:
    """Resolve new segment references while retaining compatibility with old fixtures."""
    resolved = copy.deepcopy(raw)
    segments = _source_segments(source_text)
    for collection_name in ("requirements", "decisions"):
        for item in resolved.get(collection_name, []) or []:
            if not isinstance(item, dict):
                continue
            for evidence in item.get("evidence", []) or []:
                if not isinstance(evidence, dict):
                    continue
                if "segment_id" in evidence:
                    segment_id = evidence["segment_id"]
                    if segment_id not in segments:
                        raise HTTPException(status_code=502, detail=f"Gemini evidence validation failed ({collection_name}.segment_id unknown)")
                    evidence["excerpt"] = segments[segment_id]
                    evidence["source_id"] = source_id
                elif "excerpt" in evidence:
                    # Legacy mocked responses remain exact-substring checked; no fuzzy repair.
                    for segment_id, excerpt in segments.items():
                        if excerpt == evidence["excerpt"]:
                            evidence["segment_id"] = segment_id
                            break
    automation = resolved.get("automation_spec")
    if automation:
        for evidence in automation.get("evidence", []) or []:
            if not isinstance(evidence, dict):
                continue
            if "segment_id" in evidence:
                segment_id = evidence["segment_id"]
                if segment_id not in segments:
                    raise HTTPException(status_code=502, detail="Gemini automation-spec evidence validation failed (segment_id unknown)")
                evidence["excerpt"] = segments[segment_id]
                evidence["source_id"] = source_id
            elif "excerpt" in evidence:
                for segment_id, excerpt in segments.items():
                    if excerpt == evidence["excerpt"]:
                        evidence["segment_id"] = segment_id
                        break
    return resolved


def _validate_evidence(result: TextAnalysisOutput, source_text: str, source_id: str | None) -> None:
    segments = _source_segments(source_text)
    for collection_name, collection in (("requirements", result.requirements), ("decisions", result.decisions)):
        for item_index, item in enumerate(collection):
            for evidence_index, evidence in enumerate(item.evidence):
                path = f"{collection_name}[{item_index}].evidence[{evidence_index}]"
                if evidence.excerpt not in source_text:
                    raise HTTPException(status_code=502, detail=f"Gemini evidence validation failed ({path}.excerpt not present in submitted source)")
                if evidence.source_id != source_id:
                    raise HTTPException(status_code=502, detail=f"Gemini evidence validation failed ({path}.source_id unsupported)")
                if evidence.segment_id and segments.get(evidence.segment_id) != evidence.excerpt:
                    raise HTTPException(status_code=502, detail=f"Gemini evidence validation failed ({path}.segment_id does not resolve to excerpt)")
    if result.automation_spec:
        for evidence_index, evidence in enumerate(result.automation_spec.evidence):
            path = f"automation_spec.evidence[{evidence_index}]"
            if evidence.excerpt not in source_text:
                raise HTTPException(status_code=502, detail=f"Gemini automation-spec evidence validation failed ({path}.excerpt not present in submitted source)")
            if evidence.source_id != source_id:
                raise HTTPException(status_code=502, detail=f"Gemini automation-spec evidence validation failed ({path}.source_id unsupported)")
            if evidence.segment_id and segments.get(evidence.segment_id) != evidence.excerpt:
                raise HTTPException(status_code=502, detail=f"Gemini automation-spec evidence validation failed ({path}.segment_id does not resolve to excerpt)")


_STOPWORDS = {"a", "an", "and", "are", "as", "be", "by", "for", "from", "in", "is", "of", "on", "or", "the", "to", "via", "with"}


def _meaningful_tokens(value: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9]+", value.lower()) if token not in _STOPWORDS and len(token) > 1}


def _validate_semantic_support(result: TextAnalysisOutput) -> None:
    """Reject citations that are exact but do not support the extracted claim."""
    for collection_name, collection in (("requirements", result.requirements), ("decisions", result.decisions)):
        for index, item in enumerate(collection):
            if not item.evidence:
                continue
            claim_tokens = _meaningful_tokens(f"{item.title} {item.statement}")
            evidence_tokens = _meaningful_tokens(" ".join(e.excerpt for e in item.evidence))
            overlap = claim_tokens & evidence_tokens
            minimum = 1 if len(claim_tokens) <= 2 else 2
            if len(overlap) < minimum:
                logger.warning("analysis_validation stage=semantic field=%s[%d] overlap=%d minimum=%d", collection_name, index, len(overlap), minimum)
                raise HTTPException(status_code=502, detail=f"Gemini evidence semantic validation failed ({collection_name}[{index}])")


def _normalize_semantics(result: TextAnalysisOutput) -> TextAnalysisOutput:
    """Apply deterministic guards to common scope/uncertainty misclassifications."""
    # These are semantic phrase families, rather than product/example literals.
    exclusion_pattern = re.compile(r"\b(?:exclude(?:d|s)?|not\s+(?:to\s+)?include|out\s+of\s+scope|not\s+part\s+of|leave\w*\s+out|omit(?:ted|s)?)\b")
    deferred_pattern = re.compile(r"\b(?:postpon\w*|defer\w*|delay\w*|until\s+after|decide\s+later|later\s+in\s+the)\b")
    undecided_pattern = re.compile(r"\b(?:not\s+(?:yet\s+)?(?:been\s+)?decided|undecided|pending\s+decision|unclear|unresolved|not\s+settled|open\s+(?:question|issue))\b")
    agreement_pattern = re.compile(r"\b(?:we|team|stakeholders?)\s+(?:explicitly\s+)?(?:agreed|decided|approved|confirmed)\b|\b(?:project|release|version|scope)\b")
    negated_agreement_pattern = re.compile(r"\b(?:we|team|stakeholders?)\s+(?:have|has|had|did|do)\s+not\s+(?:agree|agreed|decide|decided)\b|\bnot\s+agreed\b")
    # A model sometimes turns a conversation-level prompt into a requirement
    # (for example, "What specific requirements are being discussed?").  These
    # are not automation statements and must not become approvable scope.
    generic_question_pattern = re.compile(
        r"^\s*(?:open\s+question\s*:\s*|what\s+(?:specific\s+)?requirements?\b|"
        r"are\s+there\s+any\s+required\s+fields\b|what\s+.*\b(?:need|needs)\s+to\s+be\s+captured\b|"
        r"no\s+automation\s+configuration\s+to\s+compile\b)",
        re.IGNORECASE,
    )
    requirements = []
    decisions = list(result.decisions)
    questions = [question for question in result.clarification_questions if not generic_question_pattern.search(question)]
    for requirement in result.requirements:
        text = f"{requirement.title} {requirement.statement}".lower()
        if generic_question_pattern.search(text) or requirement.statement.rstrip().endswith("?"):
            continue
        has_exclusion = exclusion_pattern.search(text)
        has_agreement_context = agreement_pattern.search(text)
        has_negated_agreement = negated_agreement_pattern.search(text)
        if has_exclusion and has_negated_agreement:
            question = requirement.statement if requirement.statement.endswith("?") else f"Please clarify: {requirement.statement}"
            if question not in questions:
                questions.append(question)
        elif has_exclusion and has_agreement_context:
            title = requirement.title if requirement.title.lower().startswith("exclusion:") else f"Exclusion: {requirement.title}"
            decisions.append(ExtractedDecision(title=title, statement=requirement.statement, kind="exclusion", evidence=requirement.evidence))
        else:
            requirements.append(requirement)
    settled_decisions = []
    for decision in decisions:
        text = f"{decision.title} {decision.statement}".lower()
        has_agreement_context = agreement_pattern.search(text)
        has_negated_agreement = negated_agreement_pattern.search(text)
        if (has_negated_agreement and exclusion_pattern.search(text)) or (decision.kind != "deferred" and undecided_pattern.search(text)):
            question = decision.statement if decision.statement.endswith("?") else f"Please clarify: {decision.statement}"
            if question not in questions:
                questions.append(question)
        elif decision.kind == "decision" and deferred_pattern.search(text) and has_agreement_context:
            settled_decisions.append(decision.model_copy(update={"kind": "deferred"}))
        else:
            settled_decisions.append(decision)
    return result.model_copy(update={
        "requirements": requirements,
        "decisions": settled_decisions,
        "clarification_questions": questions,
        "clarification_needed": result.clarification_needed or bool(questions),
    })


async def _request_completion(settings: Settings, source_text: str, source_id: str | None) -> dict[str, Any]:
    provider = settings.text_analysis_provider.lower().strip()
    if provider == "gemini":
        api_key = settings.gemini_api_key
        model = settings.gemini_model
        base_url = "https://generativelanguage.googleapis.com/v1beta"
        endpoint = f"/models/{model}:generateContent"
        timeout = settings.gemini_timeout_seconds
        headers = {"x-goog-api-key": api_key or "", "Content-Type": "application/json"}
        provider_label = "Gemini"
    elif provider == "openrouter":
        api_key = settings.openrouter_api_key
        model = settings.openrouter_model
        base_url = "https://openrouter.ai/api/v1"
        endpoint = "/chat/completions"
        timeout = settings.openrouter_timeout_seconds
        headers = {"Authorization": f"Bearer {api_key or ''}", "Content-Type": "application/json"}
        provider_label = "OpenRouter"
    else:
        raise HTTPException(status_code=503, detail=f"Unsupported text analysis provider: {provider}")
    if not api_key:
        raise HTTPException(status_code=503, detail=f"{provider_label} text analysis is not configured")
    segments = _source_segments(source_text)
    example_segment = next(iter(segments), "seg-000000-001")
    shape = {
        "clarification_needed": "boolean",
        "clarification_questions": ["string"],
        "requirements": [{"title": "string", "statement": "string", "suggested_acceptance_criteria": ["string"], "evidence": [{"segment_id": example_segment}]}],
        "decisions": [{"title": "string", "statement": "string", "kind": "decision|exclusion|deferred", "evidence": [{"segment_id": example_segment}] }],
        "automation_spec": {
            "name": "string",
            "trigger": {"type": "string", "event": "string"},
            "systems": [{"name": "string", "kind": "string", "url": "string|null"}],
            "required_fields": ["string"],
            "field_mappings": [{"source": "string", "target": "string"}],
            "routing_rules": [{"condition": "string", "action": "string"}],
            "actions": [{"type": "string", "system": "string", "method": "string"}],
            "failure_behavior": "string",
            "missing_details": ["string"],
            "evidence": [{"segment_id": example_segment}],
        },
    }
    catalogue = "\n".join(f"{segment_id}: {excerpt}" for segment_id, excerpt in segments.items())
    prompt = (
        f"Prompt version: {PROMPT_VERSION}\n" + SYSTEM_PROMPT +
        "\nReturn this JSON shape exactly:\n" + json.dumps(shape) +
        "\nSource segment catalogue (the only valid evidence references):\n" + catalogue
    )
    user_content = f"Source ID: {source_id or '(none)'}\n<source>\n{source_text}\n</source>\n<segment_catalogue>\n{catalogue}\n</segment_catalogue>"
    if provider == "gemini":
        payload = {
            "systemInstruction": {"parts": [{"text": prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_content}]}],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": 6000,
                "responseMimeType": "application/json",
                "responseJsonSchema": GEMINI_RESPONSE_SCHEMA,
            },
        }
    else:
        payload = {
            "model": model,
            "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": user_content}],
            "temperature": 0.1,
            "max_tokens": 6000,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "tellsmith_text_analysis",
                    "strict": True,
                    "schema": GEMINI_RESPONSE_SCHEMA,
                },
            },
        }
    async with httpx.AsyncClient(base_url=base_url, timeout=timeout) as client:
        for attempt in range(2):
            try:
                response = await client.post(endpoint, headers=headers, json=payload)
                logger.info("analysis_provider provider=%s status=%d prompt=%s schema=%s", provider, response.status_code, PROMPT_VERSION, SCHEMA_VERSION)
                if response.status_code != 200:
                    logger.warning(
                        "analysis_provider_non_200 status=%d body=%s",
                        response.status_code,
                        response.text[:300],
                    )
            except httpx.TimeoutException as exc:
                logger.warning("analysis_provider_connection type=%s", type(exc).__name__)
                if attempt == 0:
                    continue
                raise HTTPException(status_code=504, detail=f"{provider_label} text analysis timed out") from exc
            except httpx.HTTPError as exc:
                logger.warning("analysis_provider_connection type=%s", type(exc).__name__)
                if attempt == 0:
                    continue
                raise HTTPException(status_code=503, detail=f"{provider_label} text analysis is unavailable") from exc
            if response.status_code == 429:
                if attempt == 0:
                    try:
                        delay = min(float(response.headers.get("Retry-After", "1") or 1), 2.0)
                    except ValueError:
                        delay = 1.0
                    await asyncio.sleep(max(0.0, delay))
                    continue
                raise HTTPException(status_code=429, detail=f"{provider_label} rate limit reached; retry later", headers={"Retry-After": response.headers.get("Retry-After", "2")})
            if response.status_code in {401, 403}:
                raise HTTPException(status_code=502, detail=f"{provider_label} rejected the configured credentials")
            if response.status_code >= 500:
                if attempt == 0:
                    continue
                raise HTTPException(status_code=503, detail=f"{provider_label} text analysis is unavailable")
            if response.status_code >= 400:
                provider_code = None
                try:
                    body = response.json()
                    error = body.get("error") if isinstance(body, dict) else None
                    if isinstance(error, dict) and isinstance(error.get("code"), (str, int)):
                        candidate = str(error["code"])
                        provider_code = candidate if re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", candidate) else "unrecognized_code"
                except (ValueError, TypeError):
                    pass
                suffix = f"; provider code {provider_code}" if provider_code else ""
                logger.warning("analysis_provider_rejected status=%d code=%s", response.status_code, provider_code or "unspecified")
                raise HTTPException(status_code=502, detail=f"{provider_label} request rejected (HTTP {response.status_code}{suffix})")
            try:
                body = response.json()
                if provider == "gemini":
                    text = body["candidates"][0]["content"]["parts"][0]["text"]
                else:
                    text = body["choices"][0]["message"]["content"]
                return json.loads(text)
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                logger.warning("analysis_validation stage=response_parsing type=%s", type(exc).__name__)
                if provider == "openrouter" and attempt == 0:
                    logger.warning("analysis_validation stage=response_parsing_retry type=%s", type(exc).__name__)
                    continue
                raise HTTPException(status_code=502, detail=f"{provider_label} returned malformed analysis output (response shape)") from exc
    raise HTTPException(status_code=503, detail=f"{provider_label} text analysis is unavailable")


async def analyze_text(settings: Settings, data: TextAnalysisInput) -> TextAnalysisOutput:
    provider = settings.text_analysis_provider.lower().strip()
    provider_label = "OpenRouter" if provider == "openrouter" else "Gemini" if provider == "gemini" else provider
    for attempt in range(2 if provider == "openrouter" else 1):
        raw = await _request_completion(settings, data.source_text, data.source_id)
        try:
            raw = _resolve_evidence_references(raw, data.source_text, data.source_id)
        except HTTPException as exc:
            logger.warning("analysis_validation stage=reference detail=%s", exc.detail)
            raise
        try:
            result = TextAnalysisOutput.model_validate(raw)
        except Exception as exc:
            fields = []
            if hasattr(exc, "errors"):
                for error in exc.errors():
                    location = ".".join(str(part) for part in error.get("loc", ()))
                    if location and location not in fields:
                        fields.append(location)
                    logger.warning("analysis_validation stage=schema field=%s type=%s", location, error.get("type", "unknown"))
            suffix = f"; fields: {', '.join(fields[:8])}" if fields else ""
            if provider == "openrouter" and attempt == 0:
                logger.warning("analysis_validation stage=schema_retry type=%s", type(exc).__name__)
                continue
            raise HTTPException(status_code=502, detail=f"{provider_label} returned an invalid analysis structure{suffix}") from exc
        try:
            _validate_evidence(result, data.source_text, data.source_id)
        except HTTPException as exc:
            logger.warning("analysis_validation stage=evidence detail=%s", exc.detail)
            raise
        _validate_semantic_support(result)
        return _normalize_semantics(result)
    raise HTTPException(status_code=502, detail=f"{provider_label} returned an invalid analysis structure")
