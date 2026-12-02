"""Durable, single-concurrency worker for Gemini text-analysis runs."""
import asyncio
import hashlib
import json
import logging
import os
import random
import socket
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import BUILDABLE_SCOPE_STATUSES, AutomationAppPreview, AutomationBuild, LiveSession, Membership, ScopeExtractionState, ScopeItem, TextAnalysisRun, TranscriptLine
from app.text_analysis import TextAnalysisInput, analyze_text

MAX_ATTEMPTS = 3
LEASE_SECONDS = 90
POLL_SECONDS = 1.0
DEADLINE_SECONDS = 120
BUILD_LEASE_SECONDS = 180

logger = logging.getLogger("tellsmith.worker")


def build_scope_is_current(db: Session, build: AutomationBuild) -> bool:
    session = db.get(LiveSession, build.live_session_id, populate_existing=True)
    if not session or session.engineer_user_id != build.requested_by_user_id:
        return False
    if not db.scalar(select(Membership.id).where(
        Membership.organization_id == build.organization_id,
        Membership.user_id == build.requested_by_user_id,
    )):
        return False
    items = db.scalars(select(ScopeItem).where(
        ScopeItem.id.in_([uuid.UUID(value) for value in build.selected_scope_item_ids])
    ).execution_options(populate_existing=True)).all()
    snapshot = build.scope_snapshot["items"]
    return len(items) == len(snapshot) and all(
        item.status in BUILDABLE_SCOPE_STATUSES and item.live_session_id == session.id
        and any(str(item.id) == saved["id"] and all(
            getattr(item, field) == saved[field]
            for field in ("kind", "title", "body", "configuration", "evidence")
        ) for saved in snapshot) for item in items
    )


def build_case_passed(name: str, result: dict) -> bool:
    # HTTP errors alone are not evidence of the expected workflow boundary.
    if not result.get("execution_id"):
        return False
    if name == "valid_na":
        response = result.get("response") or {}
        return (result.get("execution_status") == "success" and isinstance(response, dict)
                and response.get("accepted_status") == 202 and bool(response.get("receipt_id")))
    expected = {
        "missing_email": ("Validate required fields", "Missing required"),
        "unsupported_region": ("Reject unsupported region", "Unsupported region"),
        "crm_503": ("Update mock CRM", None),
        "unexpected_201": ("Capture CRM receipt", "Unexpected CRM response status: 201"),
    }
    node, message = expected[name]
    message_ok = (result.get("error_status") == 503
                  or result.get("error_description") == "synthetic_downstream_failure"
                  or "503" in result.get("error_message", "")) if name == "crm_503" else message in result.get("error_message", "")
    return (result.get("execution_status") == "error" and result.get("error_node") == node and message_ok)


def _scope_source(lines: list[TranscriptLine]) -> str:
    return "\n".join(f"[{line.speaker_external_participant_id}] {line.text}" for line in lines)


def _scope_key(session: LiveSession, lines: list[TranscriptLine]) -> str:
    return "scope-extract-" + hashlib.sha256((session.id.hex + "|" + "|".join(line.line_id for line in lines)).encode()).hexdigest()[:48]


#: Live sessions the idle sweep still watches. A call that has ended is finished
#: speaking, so re-reading its transcript forever only burns provider quota.
SWEEPABLE_SESSION_STATUSES = ("created", "active")


def enqueue_scope_work(db: Session, session_id: uuid.UUID | None = None, actor_id: uuid.UUID | None = None) -> int:
    """Durably enqueue the newest transcript batch; never calls a provider.

    The unfiltered sweep only considers sessions that are still open. It used to
    walk every session ever created, re-queueing an analysis run for each one
    whose transcript had not been fully processed, which meant a long-lived
    database drowned the provider in work for calls that ended days ago and
    starved the draft the engineer was actually waiting on.

    An explicit ``session_id`` is always honoured, so drafting from an ended
    session's transcript still works -- that is a person asking, not the sweep.
    """
    if session_id:
        sessions = [db.get(LiveSession, session_id)]
    else:
        sessions = db.scalars(select(LiveSession).where(LiveSession.status.in_(SWEEPABLE_SESSION_STATUSES))).all()
    created = 0
    for session in sessions:
        if not session:
            continue
        lines = db.scalars(select(TranscriptLine).where(TranscriptLine.live_session_id == session.id).order_by(TranscriptLine.occurred_at, TranscriptLine.created_at)).all()
        if not lines:
            continue
        state = db.scalar(select(ScopeExtractionState).where(ScopeExtractionState.session_id == session.id).with_for_update())
        if state is None:
            state = ScopeExtractionState(session_id=session.id)
            db.add(state)
            db.flush()
        if state.active_run_id or state.last_processed_line_id == lines[-1].line_id:
            continue
        actor = actor_id or session.engineer_user_id or session.created_by_user_id
        source_payload = {"source_text": _scope_source(lines), "source_id": f"transcript:{session.id}",
                          "scope_line_ids": [line.line_id for line in lines]}
        key = _scope_key(session, lines)
        run = db.scalar(select(TextAnalysisRun).where(
            TextAnalysisRun.organization_id == session.organization_id,
            TextAnalysisRun.requested_by_user_id == actor,
            TextAnalysisRun.idempotency_key == key,
        ))
        if run is None:
            settings = get_settings()
            run = TextAnalysisRun(id=uuid.uuid4(), organization_id=session.organization_id, project_id=session.project_id,
                live_session_id=session.id, requested_by_user_id=actor, idempotency_key=key,
                request_hash=payload_hash(source_payload), request_payload=source_payload,
                provider=settings.text_analysis_provider, model=settings.text_analysis_model, prompt_version="scope-extraction-v1",
                schema_version="scope-extraction-v1", run_kind="scope", status="queued", max_attempts=MAX_ATTEMPTS,
                attempts=0, updated_at=utcnow())
            db.add(run)
            db.flush()
            created += 1
        elif run.status in {"failed", "cancelled"}:
            # This exact transcript batch already finished badly. Pointing the
            # session at a dead run would make the sweep and the pointer release
            # fight each other once a second forever, and nothing would come of
            # it: the worker only picks up queued runs. Reviving it needs a
            # person -- Draft or Retry -- or a new line that changes the batch.
            continue
        state.active_run_id = run.id
        state.updated_at = utcnow()
    db.commit()
    return created


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def payload_hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def materialize_app_preview(
    db: Session,
    build: AutomationBuild,
    specification: dict | None = None,
    parent_preview: AutomationAppPreview | None = None,
    change_request_id: uuid.UUID | None = None,
) -> AutomationAppPreview:
    from app.generated_preview import generate_lead_preview

    spec = specification if specification is not None else build.specification
    files, app_hash = generate_lead_preview(spec, str(build.id))
    if parent_preview is not None:
        latest_version = db.scalar(select(func.max(AutomationAppPreview.version)).where(AutomationAppPreview.build_id == build.id)) or 0
        preview = AutomationAppPreview(
            id=uuid.uuid4(), organization_id=build.organization_id, project_id=build.project_id,
            live_session_id=build.live_session_id, build_id=build.id, version=latest_version + 1,
            parent_preview_id=parent_preview.id, change_request_id=change_request_id,
            scope_hash=build.scope_hash, workflow_hash=build.workflow_hash or "", app_hash=app_hash,
            files=files, specification=spec, status="ready", updated_at=utcnow(),
        )
        db.add(preview)
        db.flush()
        return preview
    preview = db.scalar(select(AutomationAppPreview).where(AutomationAppPreview.build_id == build.id).order_by(AutomationAppPreview.version.desc()).with_for_update())
    if preview is None:
        preview = AutomationAppPreview(
            id=uuid.uuid4(), organization_id=build.organization_id, project_id=build.project_id,
            live_session_id=build.live_session_id, build_id=build.id, scope_hash=build.scope_hash,
            workflow_hash=build.workflow_hash or "", app_hash=app_hash, files=files, specification=spec, status="ready",
            updated_at=utcnow(),
        )
        db.add(preview)
    elif preview.scope_hash != build.scope_hash or preview.workflow_hash != build.workflow_hash:
        raise RuntimeError("Generated app no longer matches the immutable build snapshot.")
    elif preview.status != "ready" or preview.app_hash != app_hash:
        preview.app_hash = app_hash
        preview.files = files
        preview.specification = spec
        preview.status = "ready"
        preview.error_code = None
        preview.error_message = None
        preview.updated_at = utcnow()
    db.flush()
    return preview


def _build_claim(build_id: uuid.UUID, owner: str, db: Session, execution_mode: str | None = None) -> AutomationBuild | None:
    build = db.scalar(select(AutomationBuild).where(AutomationBuild.id == build_id).with_for_update())
    if not build or build.status not in {"queued", "importing", "testing"}:
        return None
    if build.lease_expires_at and build.lease_expires_at > utcnow():
        return None
    from app.build_recovery import require_provider_reset, retry_metadata
    retained = retry_metadata(build)
    if retained.get("retry_request"):
        if execution_mode != "agent":
            build.status = "failed"
            build.error_code = "agent_mode_required"
            build.error_message = "This retry requires an agent-enabled worker; no deterministic fallback is allowed."
            db.commit()
            return None
        try:
            history = retained["attempt_history"][-1]
            require_provider_reset(history["agent_observability"], utcnow())
        except (HTTPException, KeyError, IndexError):
            build.status = "failed"
            build.error_code = "retry_reset_blocked"
            build.error_message = "Retry reset information requires review."
            db.commit()
            return None
        build.started_at = None
        build.completed_at = None
        build.error_code = None
        build.error_message = None
    build.lease_owner = owner
    build.lease_expires_at = utcnow() + timedelta(seconds=BUILD_LEASE_SECONDS)
    build.attempt += 1
    build.started_at = build.started_at or utcnow()
    build.status = "importing"
    if execution_mode in {"deterministic", "agent"}:
        build.execution_mode = execution_mode
        build.agent_observability = retained
    build.updated_at = utcnow()
    db.commit()
    return build


async def process_automation_build(build_id: uuid.UUID, owner: str | None = None) -> None:
    from app.automation import n8n_workflow
    from app.config import get_settings
    from app.n8n_client import N8nClient, N8nUnavailable, workflow_content_hash
    owner = owner or f"{socket.gethostname()}-{os.getpid()}"
    db = SessionLocal()
    settings = get_settings()
    execution_mode = "agent" if settings.automation_agent_enabled else "deterministic"
    build = _build_claim(build_id, owner, db, execution_mode)
    if not build:
        db.close()
        return
    try:
        session = db.get(LiveSession, build.live_session_id)
        item_ids = [uuid.UUID(str(value)) for value in build.selected_scope_item_ids]
        items = db.scalars(select(ScopeItem).where(ScopeItem.id.in_(item_ids))).all()
        if not session or len(items) != len(item_ids) or any(item.status not in BUILDABLE_SCOPE_STATUSES or item.live_session_id != session.id for item in items):
            raise RuntimeError("Selected scope is no longer approved and authorized.")
        current_items = sorted(items, key=lambda item: str(item.id))
        current_snapshot = {"session_id": str(session.id), "project_id": str(session.project_id), "items": [
            {"id": str(item.id), "kind": item.kind, "title": item.title, "body": item.body,
             "status": item.status, "configuration": item.configuration, "evidence": item.evidence,
             "locked_by_user_id": str(item.locked_by_user_id) if item.locked_by_user_id else None,
             "locked_at": item.locked_at.isoformat() if item.locked_at else None} for item in current_items
        ]}
        if payload_hash(current_snapshot) != build.scope_hash:
            raise RuntimeError("Selected scope changed; this build is outdated.")
        if not build_scope_is_current(db, build):
            raise RuntimeError("Selected scope is no longer approved and authorized.")
        workflow = n8n_workflow(build.specification, None, {"tellsmith_build_id": str(build.id), "tellsmith_scope_hash": build.scope_hash})
        workflow_hash = workflow_content_hash(workflow)
        # Builds created before the canonical-import hash was introduced used
        # the full generated object. Keep those immutable historical records
        # resumable, while all new builds persist and verify the canonical hash.
        legacy_workflow_hash = payload_hash(workflow)
        if build.workflow_hash not in {workflow_hash, legacy_workflow_hash}:
            raise RuntimeError("Generated workflow no longer matches the immutable build snapshot.")
        client = N8nClient(settings)
        workflow_id = build.n8n_workflow_id
        if (build.agent_observability or {}).get("retry_request"):
            from app.build_recovery import is_safe_preimport_failure, reconcile_dispatch
            db.commit()
            if workflow_id:
                expected_ids = set((build.agent_observability.get("retry_recovery") or {}).get("historical_execution_ids") or [])
                reconciled = await reconcile_dispatch(build, client, workflow, expected_ids or None)
            elif is_safe_preimport_failure(type("RetryBuild", (), {
                "error_code": (build.agent_observability.get("attempt_history") or [{}])[-1].get("error_code"),
                "agent_observability": (build.agent_observability.get("attempt_history") or [{}])[-1].get("agent_observability", {}),
                "n8n_workflow_id": None, "test_results": build.test_results,
            })()):
                reconciled = {"preimport_recovery": True, "workflow_content_verified": True,
                              "checked_at": utcnow().isoformat()}
            else:
                raise RuntimeError("Retry requires reconciliation before dispatch.")
            db.refresh(build)
            if build.status == "cancelled" or build.lease_owner != owner or not build_scope_is_current(db, build):
                raise RuntimeError("Selected scope is no longer approved and authorized.")
            build.agent_observability = {**build.agent_observability, "retry_reconciliation": reconciled}
            db.commit()
        if not workflow_id:
            workflow_id = await client.import_workflow(workflow)
            current = db.scalar(select(AutomationBuild).where(AutomationBuild.id == build.id, AutomationBuild.lease_owner == owner).with_for_update())
            if not current or current.status == "cancelled":
                return
            current.n8n_workflow_id = workflow_id
            current.status = "testing"
            current.updated_at = utcnow()
            db.commit()
        else:
            if not await client.workflow_matches(workflow_id, workflow):
                raise RuntimeError("Persisted n8n workflow content does not match this build snapshot.")
        if settings.automation_agent_enabled:
            from app.automation_agent import run_agent_build
            await run_agent_build(build, owner, db, workflow, workflow_id, client, settings)
            db.expire_all()
            completed = db.get(AutomationBuild, build.id)
            if completed and completed.status == "succeeded":
                materialize_app_preview(db, completed)
                db.commit()
            return
        from app.automation import synthetic_validation_cases
        cases = synthetic_validation_cases(build.specification)
        results = {}
        for name, payload, should_succeed in cases:
            db.expire_all()
            current = db.scalar(select(AutomationBuild).where(AutomationBuild.id == build.id).with_for_update())
            if (not current or current.status == "cancelled" or current.lease_owner != owner
                    or not current.lease_expires_at or current.lease_expires_at <= utcnow()):
                return
            if not build_scope_is_current(db, current):
                raise RuntimeError("Selected scope is no longer approved and authorized.")
            current.status = "testing"
            current.lease_expires_at = utcnow() + timedelta(seconds=BUILD_LEASE_SECONDS)
            current.test_results = results
            current.updated_at = utcnow()
            db.commit()
            result = await client.execute_case(workflow, workflow_id, {**payload, "tellsmith_test_case": name})
            passed = build_case_passed(name, result)
            results[name] = {"expected_success": should_succeed,
                             "execution_status": "succeeded" if result.get("http_status", 0) < 400 else "failed",
                             "verdict": "passed" if passed else "failed", "passed": passed, **result}
            db.expire_all()
            current = db.scalar(select(AutomationBuild).where(AutomationBuild.id == build.id, AutomationBuild.lease_owner == owner).with_for_update())
            if (not current or current.status == "cancelled" or not current.lease_expires_at
                    or current.lease_expires_at <= utcnow()):
                return
            current.test_results = results
            current.updated_at = utcnow()
            db.commit()
        # Publish generated app files only after all n8n evidence is complete.
        materialize_app_preview(db, build)
        db.commit()
        current = db.scalar(select(AutomationBuild).where(AutomationBuild.id == build.id, AutomationBuild.lease_owner == owner).with_for_update())
        if current:
            if (current.status == "cancelled" or not current.lease_expires_at
                    or current.lease_expires_at <= utcnow()):
                return
            if not build_scope_is_current(db, current):
                raise RuntimeError("Selected scope is no longer approved and authorized.")
            current.status = "succeeded" if all(value.get("passed") for value in results.values()) else "failed"
            current.completed_at = utcnow()
            current.lease_owner = None
            current.lease_expires_at = None
            current.updated_at = utcnow()
            db.commit()
    except N8nUnavailable as exc:
        current = db.get(AutomationBuild, build.id)
        if current and current.lease_owner == owner:
            current.status = "failed"
            current.error_code = "n8n_unavailable"
            current.error_message = str(exc)
            if current.execution_mode == "agent":
                current.agent_observability = {**(current.agent_observability or {}),
                                               "stop_reason": "n8n_unavailable",
                                               "completed_at": utcnow().isoformat()}
            current.completed_at = utcnow()
            current.lease_owner = None
            current.lease_expires_at = None
            current.updated_at = utcnow()
            db.commit()
    except Exception as exc:
        current = db.get(AutomationBuild, build.id)
        if current and current.lease_owner == owner:
            _finish_build_error(current, exc)
            db.commit()
    finally:
        db.close()


def _finish_build_error(current: AutomationBuild, exc: Exception) -> None:
    """Keep the agent's safe failure evidence even through MCP ExceptionGroups."""
    observed = dict(current.agent_observability or {})
    # A provider failure after all five persisted executions must not erase a
    # backend-verifiable success. Every case still needs an execution ID and a
    # true evidence-derived verdict; a pending or unknown case remains failed.
    expected_cases = {"valid_na", "missing_email", "unsupported_region", "crm_503", "unexpected_201"}
    persisted = current.test_results or {}
    evidence_complete = (
        set(persisted) == expected_cases
        and not observed.get("pending_case")
        and all(type(row) is dict and row.get("passed") is True and row.get("execution_id") for row in persisted.values())
    )
    if evidence_complete and current.status != "cancelled":
        current.status = "succeeded"
        current.error_code = None
        current.error_message = None
        current.completed_at = utcnow()
        current.lease_owner = None
        current.lease_expires_at = None
        current.updated_at = utcnow()
        current.agent_observability = {**observed,
                                       "finalization_mode": "backend_evidence_recovery",
                                       "stop_reason": "verified_evidence_after_provider_error",
                                       "completed_at": current.completed_at.isoformat()}
        return
    rate_limited = (current.execution_mode == "agent"
                    and current.error_code == "provider_rate_limited"
                    and observed.get("stop_reason") == "provider_rate_limited")
    is_outdated = "outdated" in str(exc).lower() or "no longer approved" in str(exc).lower()
    from app.build_recovery import RecoveryBlocked
    uncertain = isinstance(exc, RecoveryBlocked) or current.error_code == "external_outcome_unknown" or bool(observed.get("pending_case"))
    if current.status == "cancelled":
        current.lease_owner = None
        current.lease_expires_at = None
        return
    current.status = "outdated" if is_outdated else "failed"
    if uncertain:
        current.error_code = "external_outcome_unknown"
        current.error_message = "Retry reconciliation is incomplete; no further test dispatch is allowed."
        observed["stop_reason"] = "external_outcome_unknown"
    elif not rate_limited or is_outdated:
        current.error_code = "scope_outdated" if is_outdated else "build_failed"
        current.error_message = ("Selected scope is no longer approved or authorized." if is_outdated
                                 else "Build verification failed; inspect safe server diagnostics.")
    if current.execution_mode == "agent":
        current.agent_observability = {**observed,
            "stop_reason": "scope_outdated" if is_outdated else (observed.get("stop_reason") or "worker_error"),
            "completed_at": utcnow().isoformat()}
    current.completed_at = utcnow()
    current.lease_owner = None
    current.lease_expires_at = None
    current.updated_at = utcnow()


def _failure(exc: Exception) -> tuple[str, str, bool, float | None]:
    if isinstance(exc, HTTPException):
        detail = str(exc.detail)
        if exc.status_code == 429:
            retry_after = None
            try:
                retry_after = float((exc.headers or {}).get("Retry-After", ""))
            except (TypeError, ValueError):
                pass
            return "rate_limited", "The analysis provider is rate limited; try again later.", True, retry_after
        if exc.status_code in {503, 504}:
            if "not configured" in detail.lower():
                return "configuration", "Text analysis is not configured.", False, None
            if detail == "Text analysis deadline exceeded":
                # Our own deadline, not the provider's health. Reporting this as a
                # provider outage was both untrue and retryable, so a run whose
                # deadline had already passed was requeued to fail instantly again.
                return "deadline_exceeded", "The analysis ran out of time before it could finish.", False, None
            return "provider_unavailable", "The text analysis provider is temporarily unavailable.", True, None
        if exc.status_code == 502:
            detail = str(exc.detail)
            if detail.startswith(("Groq evidence semantic validation failed", "Gemini evidence semantic validation failed")):
                return "semantic_validation", detail, False, None
            if detail in {"Groq rejected the configured credentials", "Gemini rejected the configured credentials"}:
                return "provider_authentication", "The analysis provider rejected its configured credentials.", False, None
            if detail.startswith(("Groq request rejected", "Gemini request rejected")):
                return "provider_http_rejected", detail, False, None
            if detail.startswith(("Groq returned malformed", "Gemini returned malformed")):
                return "provider_malformed_output", detail, False, None
            if detail.startswith(("Groq returned an invalid analysis structure", "Gemini returned an invalid analysis structure")):
                return "schema_validation", detail, False, None
            if detail.startswith(("Groq evidence validation failed", "Gemini evidence validation failed")):
                return "evidence_validation", detail, False, None
            if detail.startswith(("Groq automation-spec evidence validation failed", "Gemini automation-spec evidence validation failed")):
                return "automation_evidence_validation", detail, False, None
            return "provider_error", "The text analysis provider rejected or returned invalid output.", False, None
        return "provider_error", "The text analysis request failed.", False, None
    return "internal_error", "Text analysis failed unexpectedly.", False, None


def _claim(run_id: uuid.UUID, owner: str, db: Session | None = None) -> TextAnalysisRun | None:
    owns_session = db is None
    db = db or SessionLocal()
    try:
        now = utcnow()
        run = db.scalar(select(TextAnalysisRun).where(TextAnalysisRun.id == run_id).with_for_update())
        if not run or run.status not in {"queued", "running"}:
            return None
        if run.status == "running" and run.lease_expires_at and run.lease_expires_at > now:
            return None
        if run.retry_after_at and run.retry_after_at > now:
            return None
        if run.attempts >= run.max_attempts:
            run.status = "failed"
            run.error_code = "attempts_exhausted"
            run.error_message = "The analysis exhausted its retry limit."
            run.completed_at = now
            run.updated_at = now
            db.commit()
            return None
        run.status = "running"
        run.attempts += 1
        run.lease_owner = owner
        run.lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
        run.deadline_at = run.deadline_at or now + timedelta(seconds=DEADLINE_SECONDS)
        run.started_at = run.started_at or now
        run.updated_at = now
        db.commit()
        return run
    finally:
        if owns_session:
            db.close()


async def process_run(run_id: uuid.UUID, owner: str | None = None, analyzer=None, db: Session | None = None) -> None:
    analyzer = analyzer or analyze_text
    owner = owner or f"{socket.gethostname()}-{os.getpid()}"
    owns_session = db is None
    db = db or SessionLocal()
    run = _claim(run_id, owner, db)
    if not run:
        logger.info("run %s not claimed (not queued, leased by another worker, or cooling down)", run_id)
        if owns_session:
            db.close()
        return
    attempt = run.attempts
    try:
        analysis_input = TextAnalysisInput.model_validate(run.request_payload)
        deadline_at = run.deadline_at
        # End the read transaction before the provider call. Otherwise the
        # connection stays "idle in transaction" for the whole Groq request,
        # holding any locks taken earlier and blocking other workers.
        db.rollback()
        if deadline_at and utcnow() >= deadline_at:
            raise HTTPException(status_code=504, detail="Text analysis deadline exceeded")
        result = await analyzer(get_settings(), analysis_input)
        result_payload = result.model_dump(mode="json") if hasattr(result, "model_dump") else result
        try:
            now = utcnow()
            if run.run_kind == "scope":
                current = db.scalar(select(TextAnalysisRun).where(
                    TextAnalysisRun.id == run.id,
                    TextAnalysisRun.status == "running",
                    TextAnalysisRun.lease_owner == owner,
                    TextAnalysisRun.attempts == attempt,
                ).with_for_update())
                if not current or not current.lease_expires_at or current.lease_expires_at <= now or not current.deadline_at or current.deadline_at <= now:
                    logger.warning("run %s result discarded: lease or deadline expired before save", run.id)
                    db.rollback()
                    return
                session = db.get(LiveSession, current.live_session_id)
                state = db.scalar(select(ScopeExtractionState).where(ScopeExtractionState.session_id == current.live_session_id).with_for_update())
                if not session or not state or state.active_run_id != current.id:
                    logger.warning("run %s result discarded: session or extraction state no longer points at this run", run.id)
                    db.rollback()
                    return
                line_ids = current.request_payload.get("scope_line_ids", [])
                query = select(TranscriptLine).where(TranscriptLine.live_session_id == session.id)
                if line_ids:
                    query = query.where(TranscriptLine.line_id.in_(line_ids))
                lines = db.scalars(query.order_by(TranscriptLine.occurred_at, TranscriptLine.created_at)).all()
                # Import lazily: live_routes uses process_run, so importing it at
                # module load would create a cycle. Materialization is still part
                # of this worker transaction.
                from app.live_routes import _materialize_scope_result
                current.result = result_payload
                _materialize_scope_result(db, session, current, lines, current.requested_by_user_id)
                if lines:
                    state.last_processed_line_id = lines[-1].line_id
                state.active_run_id = None
                state.updated_at = now
                updated = db.execute(update(TextAnalysisRun).where(
                    TextAnalysisRun.id == current.id,
                    TextAnalysisRun.status == "running",
                    TextAnalysisRun.lease_owner == owner,
                    TextAnalysisRun.attempts == attempt,
                ).values(status="succeeded", result=result_payload, completed_at=now, updated_at=now,
                         lease_owner=None, lease_expires_at=None, error_code=None, error_message=None)).rowcount
            else:
                updated = db.execute(update(TextAnalysisRun).where(
                    TextAnalysisRun.id == run.id,
                    TextAnalysisRun.status == "running",
                    TextAnalysisRun.lease_owner == owner,
                    TextAnalysisRun.attempts == attempt,
                    TextAnalysisRun.lease_expires_at > now,
                    TextAnalysisRun.deadline_at > now,
                ).values(status="succeeded", result=result_payload, completed_at=now, updated_at=now,
                         lease_owner=None, lease_expires_at=None, error_code=None, error_message=None)).rowcount
            db.commit()
            if not updated:
                logger.warning("run %s finished but lost its lease; result not saved", run.id)
                return
            logger.info("run %s succeeded (attempt %s)", run.id, attempt)
            if run.run_kind == "scope":
                enqueue_scope_work(db, session_id=run.live_session_id, actor_id=run.requested_by_user_id)
        finally:
            if owns_session:
                db.close()
    except Exception as exc:
        code, message, retryable, retry_after = _failure(exc)
        logger.warning("run %s attempt %s failed: %s (retryable=%s)", run.id, attempt, code, retryable)
        try:
            current = db.scalar(select(TextAnalysisRun).where(TextAnalysisRun.id == run.id).with_for_update().execution_options(populate_existing=True))
            if not current or current.status != "running" or current.lease_owner != owner or current.attempts != attempt:
                db.rollback()
                return
            now = utcnow()
            delay = retry_after if retry_after is not None else min(30.0, 2 ** max(0, current.attempts - 1)) + random.uniform(0, 0.5)
            next_attempt_at = now + timedelta(seconds=max(0.0, delay))
            # A retry scheduled past the run's own deadline cannot succeed: it is
            # claimed, immediately exceeds the deadline, and fails again. The
            # provider's Retry-After is routinely longer than DEADLINE_SECONDS, so
            # this happened on every rate limit. Stop, and keep the real reason.
            outlives_deadline = bool(current.deadline_at) and next_attempt_at >= current.deadline_at
            can_retry = retryable and current.attempts < current.max_attempts and not outlives_deadline
            if can_retry:
                current.status = "queued"
                current.retry_after_at = next_attempt_at
            else:
                if retryable and outlives_deadline:
                    message = (f"{message} The next attempt would have been {int(delay)}s away, "
                               "past the deadline for this analysis.")
                current.status = "failed"
                current.completed_at = now
                current.retry_after_at = None
            current.error_code = code
            current.error_message = message
            current.updated_at = now
            current.lease_owner = None
            current.lease_expires_at = None
            if current.run_kind == "scope":
                state = db.scalar(select(ScopeExtractionState).where(
                    ScopeExtractionState.session_id == current.live_session_id
                ).with_for_update())
                if state and state.active_run_id == current.id:
                    state.active_run_id = None
                    state.updated_at = now
            db.commit()
            if current.run_kind == "scope" and can_retry:
                enqueue_scope_work(db, session_id=current.live_session_id, actor_id=current.requested_by_user_id)
        finally:
            if owns_session:
                db.close()


def recover_stale_runs() -> int:
    db = SessionLocal()
    try:
        now = utcnow()
        rows = db.scalars(select(TextAnalysisRun).where(TextAnalysisRun.status == "running", TextAnalysisRun.lease_expires_at < now).with_for_update(skip_locked=True)).all()
        count = 0
        for run in rows:
            run.lease_owner = None
            run.lease_expires_at = None
            run.updated_at = now
            if run.run_kind == "scope":
                state = db.scalar(select(ScopeExtractionState).where(
                    ScopeExtractionState.session_id == run.live_session_id
                ).with_for_update())
                if state and state.active_run_id == run.id:
                    state.active_run_id = None
                    state.updated_at = now
            if run.attempts >= run.max_attempts:
                run.status = "failed"
                run.error_code = "worker_lease_expired"
                run.error_message = "The analysis worker stopped before completion."
                run.completed_at = now
            else:
                run.status = "queued"
                if run.run_kind == "scope" and state:
                    state.active_run_id = run.id
                    state.updated_at = now
            count += 1
        db.commit()
        return count
    finally:
        db.close()


def recover_stale_builds() -> int:
    db = SessionLocal()
    try:
        now = utcnow()
        rows = db.scalars(select(AutomationBuild).where(
            AutomationBuild.status.in_(["importing", "testing"]), AutomationBuild.lease_expires_at < now
        ).with_for_update(skip_locked=True)).all()
        for build in rows:
            # An interrupted import/webhook may have completed remotely. Do not
            # repeat external side effects without a reconciled remote outcome.
            build.status = "failed"
            build.error_code = "external_outcome_unknown"
            build.error_message = "Worker interrupted; external outcome unknown. Reconcile n8n evidence before retrying."
            build.completed_at = now
            build.lease_owner = None
            build.lease_expires_at = None
            build.updated_at = now
        db.commit()
        return len(rows)
    finally:
        db.close()


def release_finished_scope_runs() -> int:
    """Clear an extraction pointer whose run has already finished.

    A failed run left ``scope_extraction_states.active_run_id`` set, and
    ``enqueue_scope_work`` skips any session that still has a pointer. One
    provider failure therefore wedged that session's drafting permanently: the
    sweep would not re-enqueue it and the pointer was never cleared by anything.
    Succeeded runs are released by ``recover_scope_materialization`` once their
    result is published; this handles the terminal failures it does not see. A
    foreign key keeps the pointer from dangling, so only its run's status matters.
    """
    db = SessionLocal()
    released = 0
    try:
        states = db.scalars(select(ScopeExtractionState).where(
            ScopeExtractionState.active_run_id.is_not(None)
        ).with_for_update(skip_locked=True)).all()
        for state in states:
            run = db.get(TextAnalysisRun, state.active_run_id)
            if run is not None and run.status not in {"failed", "cancelled"}:
                continue
            reason = "no longer exists" if run is None else run.status
            logger.info("session %s: releasing extraction pointer to run %s (%s)",
                        state.session_id, state.active_run_id, reason)
            state.active_run_id = None
            state.updated_at = utcnow()
            released += 1
        db.commit()
        return released
    finally:
        db.close()


def recover_scope_materialization() -> int:
    """Publish already-validated scope results without repeating the provider call."""
    db = SessionLocal()
    count = 0
    try:
        # Only runs a session still points at can be published. Without this the
        # sweep locked every succeeded run in the database on every poll.
        rows = db.scalars(select(TextAnalysisRun).where(
            TextAnalysisRun.run_kind == "scope",
            TextAnalysisRun.status == "succeeded",
            TextAnalysisRun.result.is_not(None),
            TextAnalysisRun.id.in_(select(ScopeExtractionState.active_run_id).where(
                ScopeExtractionState.active_run_id.is_not(None))),
        ).order_by(TextAnalysisRun.created_at).with_for_update(skip_locked=True)).all()
        from app.live_routes import _materialize_scope_result
        for run in rows:
            state = db.scalar(select(ScopeExtractionState).where(
                ScopeExtractionState.session_id == run.live_session_id,
                ScopeExtractionState.active_run_id == run.id,
            ).with_for_update())
            session = db.get(LiveSession, run.live_session_id)
            if not state or not session:
                continue
            line_ids = run.request_payload.get("scope_line_ids", [])
            query = select(TranscriptLine).where(TranscriptLine.live_session_id == session.id)
            if line_ids:
                query = query.where(TranscriptLine.line_id.in_(line_ids))
            lines = db.scalars(query.order_by(TranscriptLine.occurred_at, TranscriptLine.created_at)).all()
            _materialize_scope_result(db, session, run, lines, run.requested_by_user_id)
            if lines:
                state.last_processed_line_id = lines[-1].line_id
            state.active_run_id = None
            state.updated_at = utcnow()
            count += 1
        db.commit()
        return count
    finally:
        db.close()


async def worker_loop() -> None:
    owner = f"{socket.gethostname()}-{os.getpid()}"
    logger.info("worker %s started; polling for queued builds and analysis runs", owner)
    while True:
        recover_stale_runs()
        recover_stale_builds()
        release_finished_scope_runs()
        recover_scope_materialization()
        # This also discovers lines committed immediately before an API crash,
        # when the API background task never ran.
        db = SessionLocal()
        try:
            enqueue_scope_work(db)
        finally:
            db.close()
        db = SessionLocal()
        try:
            now = utcnow()
            build = db.scalar(select(AutomationBuild.id).where(
                AutomationBuild.status == "queued"
            ).order_by(AutomationBuild.created_at).limit(1))
            run = db.scalar(select(TextAnalysisRun.id).where(
                TextAnalysisRun.status == "queued",
                (TextAnalysisRun.retry_after_at.is_(None) | (TextAnalysisRun.retry_after_at <= now)),
            ).order_by(TextAnalysisRun.created_at).limit(1))
        finally:
            db.close()
        if build:
            logger.info("claiming build %s", build)
            await process_automation_build(build, owner)
        elif run:
            logger.info("claiming analysis run %s", run)
            await process_run(run, owner)
        else:
            await asyncio.sleep(POLL_SECONDS)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    _probe = SessionLocal()
    _url = _probe.bind.url
    _probe.close()
    logger.info("worker database: host=%s database=%s", _url.host, _url.database)
    asyncio.run(worker_loop())
