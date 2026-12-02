from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from copy import deepcopy
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import func, select

from app.auth import CsrfProtectedSession, CurrentSession, Db, require_membership
from app.automation import SYNTHETIC_MOCK_CRM_ENDPOINT, compile_approved_scope, n8n_workflow, resolve_action_endpoint
from app.analysis_worker import build_case_passed, build_scope_is_current, materialize_app_preview
from app.generated_preview import apply_supported_preview_change
from app.live_routes import event, session_or_404
from app.models import BUILDABLE_SCOPE_STATUSES, AutomationAppPreview, AutomationBuild, AutomationPreviewChangeRequest, LiveSession, LiveSessionEvent, ScopeItem
from app.n8n_client import N8nClient, N8nUnavailable, workflow_content_hash
from app.schemas import AutomationAppPreviewOutput, AutomationBuildInput, AutomationBuildOutput, AutomationBuildRetryInput, AutomationPreviewChangeRequestInput, AutomationPreviewChangeRequestOutput, AutomationPreviewInput, AutomationPreviewOutput
from app.models import AutomationPreviewRun

router = APIRouter(prefix="/api/v1", tags=["automation-builds"])


def _preview_lead(lead: dict) -> dict:
    """Allow only bounded synthetic lead controls; never accept destinations or credentials."""
    allowed = {"name", "email", "region", "company", "priority", "simulate_crm_failure", "simulate_crm_status", "tellsmith_test_case"}
    unknown = set(lead) - allowed
    if unknown:
        raise HTTPException(422, "Preview input contains unsupported fields.")
    for key, value in lead.items():
        if isinstance(value, str) and len(value) > 500:
            raise HTTPException(422, "Preview input values are too large.")
        if key.startswith("simulate_") and not isinstance(value, (bool, int)):
            raise HTTPException(422, "Preview controls must be boolean or numeric.")
    return dict(lead)


def _preview_mock_only(spec: dict) -> None:
    # Ignore trigger/system descriptors without a destination URL.  Restrict
    # the resolved POST action itself to the isolated mock CRM endpoint.
    destinations = []
    for action in spec.get("actions", []) or []:
        resolved = resolve_action_endpoint(spec, action)
        if resolved is not None:
            destinations.append(resolved[1]["url"])
    if not destinations or any(url.rstrip("/").casefold() != SYNTHETIC_MOCK_CRM_ENDPOINT for url in destinations):
        raise HTTPException(409, "Preview is restricted to the configured synthetic mock CRM.")


def _preview_scope_current(db, build) -> bool:
    from app.analysis_worker import build_scope_is_current
    return build_scope_is_current(db, build)


@router.post("/automation-builds/{build_id}/finalize-evidence", response_model=AutomationBuildOutput)
def finalize_evidence(build_id: uuid.UUID, context: CsrfProtectedSession, db: Db):
    """Finalize a complete, reconciled run without another model/provider call."""
    from app.analysis_worker import build_scope_is_current
    from app.build_recovery import RecoveryBlocked, SUPPORTED_CASES, archive_attempt, reconcile_dispatch
    from app.config import get_settings

    build = db.scalar(select(AutomationBuild).where(AutomationBuild.id == build_id)
                      .with_for_update().execution_options(populate_existing=True))
    if not build:
        raise HTTPException(404, "Automation build not found")
    require_membership(db, context.user, build.organization_id)
    session = db.scalar(select(LiveSession).where(LiveSession.id == build.live_session_id)
                        .execution_options(populate_existing=True))
    _bound(session, context.user)
    if build.status == "succeeded" and (build.agent_observability or {}).get("finalization", {}).get("mode") == "backend_evidence_recovery":
        return build
    if build.status != "failed" or build.lease_owner:
        raise HTTPException(409, "Evidence finalization requires an unleased failed build.")
    results = build.test_results or {}
    if set(results) != SUPPORTED_CASES or any(not build_case_passed(name, row) for name, row in results.items()):
        raise HTTPException(409, "All five validated execution results are required before evidence finalization.")
    if not build_scope_is_current(db, build) or build.requested_by_user_id != context.user.id:
        raise HTTPException(409, "Locked scope is stale or no longer authorized.")
    workflow = n8n_workflow(build.specification, None,
                            {"tellsmith_build_id": str(build.id), "tellsmith_scope_hash": build.scope_hash})
    if workflow_content_hash(workflow) != build.workflow_hash:
        raise HTTPException(409, "Existing workflow content differs from the immutable build.")
    try:
        asyncio.run(reconcile_dispatch(build, N8nClient(get_settings()), workflow))
    except (RecoveryBlocked, N8nUnavailable) as exc:
        raise HTTPException(409, str(exc)) from None
    db.expire_all()
    if not build_scope_is_current(db, build) or build.requested_by_user_id != context.user.id:
        raise HTTPException(409, "Locked scope is stale or no longer authorized.")
    observed = dict(build.agent_observability or {})
    history = list(observed.get("attempt_history", []))
    history.append(archive_attempt(build))
    now = datetime.now(timezone.utc)
    observed["attempt_history"] = history
    observed["finalization"] = {
        "mode": "backend_evidence_recovery",
        "model_finalization": False,
        "source_attempt": build.attempt,
        "finalized_at": now.isoformat(),
        "previous_error_code": build.error_code,
        "previous_error_message": build.error_message,
    }
    observed["last_provider_stop_reason"] = observed.get("stop_reason")
    observed["stop_reason"] = "backend_evidence_recovery"
    build.agent_observability = observed
    build.status = "succeeded"
    build.error_code = None
    build.error_message = None
    build.completed_at = now
    build.updated_at = now
    db.commit()
    db.refresh(build)
    return build


@router.post("/automation-builds/{build_id}/retry", response_model=AutomationBuildOutput, status_code=202)
def retry_build(build_id: uuid.UUID, data: AutomationBuildRetryInput, context: CsrfProtectedSession, db: Db):
    from app.analysis_worker import build_scope_is_current
    from app.build_recovery import RecoveryBlocked, archive_attempt, is_safe_preimport_failure, reconcile_dispatch, require_no_previous_dispatch, require_provider_reset
    from app.config import get_settings
    reference = db.get(AutomationBuild, build_id)
    if reference is None:
        raise HTTPException(404, "Automation build not found")
    require_membership(db, context.user, reference.organization_id)
    # Same session-first lock order as create_build; serializes different keys
    # and other builds in this session without holding locks across HTTP calls.
    session = db.scalar(select(LiveSession).where(LiveSession.id == reference.live_session_id)
                        .with_for_update().execution_options(populate_existing=True))
    _bound(session, context.user)
    build = db.scalar(select(AutomationBuild).where(AutomationBuild.id == build_id)
                      .with_for_update().execution_options(populate_existing=True))
    if build.status != "failed" or build.attempt != data.expected_attempt or build.lease_owner:
        raise HTTPException(409, "Retry requires the same failed, unleased attempt; refresh the build.")
    if any(entry.get("attempt") == data.expected_attempt for entry in (build.agent_observability or {}).get("attempt_history", [])):
        raise HTTPException(409, "A retry has already been requested for this attempt.")
    safe_preimport = is_safe_preimport_failure(build)
    if build.execution_mode != "agent" or (not build.n8n_workflow_id and not safe_preimport):
        raise HTTPException(409, "Retry requires a recorded agent attempt and existing workflow.")
    if not build_scope_is_current(db, build) or build.requested_by_user_id != context.user.id:
        raise HTTPException(409, "Locked scope is stale or no longer authorized.")
    active = db.scalar(select(AutomationBuild.id).where(AutomationBuild.live_session_id == session.id,
                        AutomationBuild.status.in_(["queued", "importing", "testing"])))
    if active:
        raise HTTPException(409, "Another build is already active for this session.")
    require_no_previous_dispatch(build)
    now = datetime.now(timezone.utc)
    require_provider_reset(build.agent_observability or {}, now)
    from app.build_recovery import has_safe_partial_results
    if ((build.agent_observability or {}).get("stop_reason") == "provider_error:ConnectError"
            or safe_preimport
            or has_safe_partial_results(build)):
        # Prove the immutable workflow and remote execution list are unchanged
        # before allowing this pre-dispatch-only recovery to be queued.
        workflow = n8n_workflow(build.specification, None,
                                {"tellsmith_build_id": str(build.id), "tellsmith_scope_hash": build.scope_hash})
        if workflow_content_hash(workflow) != build.workflow_hash:
            raise HTTPException(409, "Existing workflow content differs from the immutable build.")
        if build.n8n_workflow_id:
            try:
                asyncio.run(reconcile_dispatch(build, N8nClient(get_settings()), workflow))
            except (RecoveryBlocked, N8nUnavailable) as exc:
                raise HTTPException(409, str(exc)) from None
        db.expire_all()
        if not build_scope_is_current(db, build) or build.requested_by_user_id != context.user.id:
            raise HTTPException(409, "Locked scope is stale or no longer authorized.")
    previous = archive_attempt(build)
    observed = build.agent_observability or {}
    build.agent_observability = {**observed,
        "attempt_history": [*observed.get("attempt_history", []), previous],
        "retry_request": {"expected_attempt": data.expected_attempt, "requested_by": str(context.user.id),
                          "requested_at": now.isoformat(), "required_mode": "agent"}}
    # Keep the failed attempt intact until a new worker claim starts. Only the
    # queue state changes; immutable scope, workflow ID and prior evidence stay.
    build.status = "queued"
    build.updated_at = now
    db.add(LiveSessionEvent(id=uuid.uuid4(), live_session_id=session.id, actor_user_id=context.user.id,
        event_type="automation.build.retry_requested", payload={"build_id": str(build.id), "attempt": build.attempt}))
    db.commit()
    db.refresh(build)
    return build


@router.post("/automation-builds/{build_id}/evidence-recovery", response_model=AutomationBuildOutput, status_code=202)
def evidence_recovery(build_id: uuid.UUID, data: AutomationBuildRetryInput, context: CsrfProtectedSession, db: Db):
    """Queue one corrected validation attempt while retaining prior evidence."""
    from app.build_recovery import RecoveryBlocked, SUPPORTED_CASES, archive_attempt, historical_execution_ids, reconcile_dispatch, require_provider_reset
    from app.config import get_settings
    build = db.scalar(select(AutomationBuild).where(AutomationBuild.id == build_id).with_for_update())
    if not build:
        raise HTTPException(404, "Automation build not found")
    require_membership(db, context.user, build.organization_id)
    session = db.scalar(select(LiveSession).where(LiveSession.id == build.live_session_id).with_for_update())
    _bound(session, context.user)
    if build.status != "failed" or build.attempt != data.expected_attempt or build.lease_owner:
        raise HTTPException(409, "Evidence recovery requires the same failed, unleased attempt.")
    observed = build.agent_observability or {}
    recovery_marker = observed.get("retry_recovery") or {}
    if recovery_marker.get("expected_attempt") == data.expected_attempt:
        raise HTTPException(409, "Evidence recovery has already been requested for this attempt.")
    if not build.n8n_workflow_id or build.execution_mode != "agent":
        raise HTTPException(409, "Evidence recovery requires an existing agent workflow.")
    if not build_scope_is_current(db, build) or build.requested_by_user_id != context.user.id:
        raise HTTPException(409, "Locked scope is stale or no longer authorized.")
    try:
        historical_ids = historical_execution_ids(build)
        require_provider_reset(observed, datetime.now(timezone.utc))
        workflow = n8n_workflow(build.specification, None,
                                {"tellsmith_build_id": str(build.id), "tellsmith_scope_hash": build.scope_hash})
        if workflow_content_hash(workflow) != build.workflow_hash:
            raise RecoveryBlocked("Existing workflow content differs from the immutable build.")
        reconciliation = asyncio.run(reconcile_dispatch(build, N8nClient(get_settings()), workflow, historical_ids))
    except (RecoveryBlocked, N8nUnavailable) as exc:
        raise HTTPException(409, str(exc)) from None
    # A partial recovery keeps verified cases for the worker to skip; a
    # complete historical set starts a fresh attempt with no active cases.
    current_results = deepcopy(build.test_results or {}) if set(build.test_results or {}) != SUPPORTED_CASES else {}
    previous = archive_attempt(build)
    now = datetime.now(timezone.utc)
    observed = dict(observed)
    observed["attempt_history"] = [*observed.get("attempt_history", []), previous]
    observed["retry_recovery"] = {"expected_attempt": data.expected_attempt, "requested_by": str(context.user.id),
                                   "requested_at": now.isoformat(), "historical_execution_ids": sorted(historical_ids),
                                   "reconciliation": reconciliation, "mode": "corrected_payload_evidence_recovery"}
    observed["retry_request"] = {"expected_attempt": data.expected_attempt, "requested_by": str(context.user.id),
                                  "requested_at": now.isoformat(), "required_mode": "agent"}
    build.agent_observability = observed
    # Preserve already verified current-attempt cases so the next worker
    # claim skips them; they remain immutable evidence in the attempt history.
    build.test_results = current_results
    build.status = "queued"
    build.error_code = None
    build.error_message = None
    build.completed_at = None
    build.updated_at = now
    db.add(LiveSessionEvent(id=uuid.uuid4(), live_session_id=session.id, actor_user_id=context.user.id,
        event_type="automation.build.evidence_recovery_requested",
        payload={"build_id": str(build.id), "attempt": build.attempt, "historical_execution_ids": sorted(historical_ids)}))
    db.commit()
    db.refresh(build)
    return build


def _hash(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _bound(session, user):
    if session.engineer_user_id != user.id:
        raise HTTPException(403, "Only the bound session engineer can build locked scope")


def _snapshot_item(item: ScopeItem) -> dict:
    return {"id": str(item.id), "kind": item.kind, "title": item.title, "body": item.body,
            "status": item.status, "configuration": item.configuration, "evidence": item.evidence,
            "locked_by_user_id": str(item.locked_by_user_id) if item.locked_by_user_id else None,
            "locked_at": item.locked_at.isoformat() if item.locked_at else None}


@router.get("/live-sessions/{session_id}/compiled-spec")
def compiled_spec(session_id: uuid.UUID, context: CurrentSession, db: Db):
    """Compile the session's approved scope without queueing a build.

    Read-only, so the engineer can see what will be built, what is still
    blocking, and which approved requirements did not compile, before
    committing to a build.
    """
    session = session_or_404(db, session_id)
    require_membership(db, context.user, session.organization_id)
    approved = db.scalars(select(ScopeItem).where(
        ScopeItem.live_session_id == session.id, ScopeItem.status == "approved").order_by(ScopeItem.created_at)).all()
    needs_evidence = db.scalar(select(func.count()).select_from(ScopeItem).where(
        ScopeItem.live_session_id == session.id, ScopeItem.status == "needs_evidence"))
    spec, missing = compile_approved_scope([_snapshot_item(item) for item in sorted(approved, key=lambda row: str(row.id))])
    return {"approved_count": len(approved), "needs_evidence_count": needs_evidence,
            "scope_item_ids": [str(item.id) for item in approved],
            "specification": spec, "missing": missing,
            "unmapped": (spec or {}).get("unmapped", []),
            "ready": bool(spec) and not missing and not needs_evidence}


@router.post("/live-sessions/{session_id}/automation-builds", response_model=AutomationBuildOutput, status_code=202)
def create_build(session_id: uuid.UUID, data: AutomationBuildInput, context: CsrfProtectedSession, db: Db):
    session = db.scalar(select(LiveSession).where(LiveSession.id == session_id).with_for_update())
    if session is None:
        raise HTTPException(404, "Live session not found")
    require_membership(db, context.user, session.organization_id)
    _bound(session, context.user)
    requested = list(dict.fromkeys(data.scope_item_ids))
    items = db.scalars(select(ScopeItem).where(ScopeItem.live_session_id == session.id, ScopeItem.id.in_(requested)).with_for_update()).all()
    if len(items) != len(requested):
        raise HTTPException(409, "Every selected scope item must belong to this session")
    if any(item.status == "needs_evidence" for item in items):
        raise HTTPException(409, "Resolve needs-evidence items before building")
    if any(item.status not in BUILDABLE_SCOPE_STATUSES for item in items):
        raise HTTPException(409, "Approve the selected requirements before building")
    ordered = sorted(items, key=lambda item: str(item.id))
    snapshot_items = [_snapshot_item(item) for item in ordered]
    scope_snapshot = {"session_id": str(session.id), "project_id": str(session.project_id), "items": snapshot_items}
    scope_hash = _hash(scope_snapshot)
    request_key = data.idempotency_key or scope_hash
    keyed = db.scalar(select(AutomationBuild).where(AutomationBuild.live_session_id == session.id, AutomationBuild.idempotency_key == request_key).with_for_update())
    if keyed:
        if keyed.scope_hash != scope_hash:
            raise HTTPException(409, "The build idempotency key is already bound to a different scope snapshot")
        # Idempotency deduplicates an active or completed submission. A failed
        # build is immutable history, not a successful submission to replay:
        # each subsequent click must enqueue a distinct attempt/build record.
        if keyed.status not in {"failed", "cancelled", "outdated"}:
            return keyed
        request_key = f"{request_key}:{uuid.uuid4().hex}"
    active = db.scalar(select(AutomationBuild).where(AutomationBuild.live_session_id == session.id, AutomationBuild.status.in_(["queued", "importing", "testing"])).with_for_update())
    existing = db.scalars(select(AutomationBuild).where(AutomationBuild.live_session_id == session.id, AutomationBuild.scope_hash == scope_hash)
                          .order_by(AutomationBuild.created_at.desc())).first()
    if existing and existing.status not in {"failed", "cancelled", "outdated"}:
        return existing
    if active:
        raise HTTPException(409, "Another build is already active for this session")
    spec, missing = compile_approved_scope(snapshot_items)
    if missing:
        raise HTTPException(409, "Resolve the compiled build specification: " + " ".join(missing))
    build_id = uuid.uuid4()
    workflow = n8n_workflow(spec, None, {"tellsmith_build_id": str(build_id), "tellsmith_scope_hash": scope_hash})
    build = AutomationBuild(id=build_id, organization_id=session.organization_id, project_id=session.project_id,
        live_session_id=session.id, requested_by_user_id=context.user.id, idempotency_key=request_key,
        selected_scope_item_ids=[str(item.id) for item in ordered], scope_snapshot=scope_snapshot, scope_hash=scope_hash,
        specification=spec, workflow_hash=workflow_content_hash(workflow), status="queued", updated_at=datetime.now(timezone.utc))
    db.add(build)
    db.add(LiveSessionEvent(id=uuid.uuid4(), live_session_id=session.id, actor_user_id=context.user.id,
        event_type="automation.build.queued", payload={"build_id": str(build.id), "scope_hash": scope_hash}))
    db.commit()
    db.refresh(build)
    return build


@router.get("/automation-builds/{build_id}", response_model=AutomationBuildOutput)
def get_build(build_id: uuid.UUID, context: CurrentSession, db: Db):
    build = db.get(AutomationBuild, build_id)
    if not build:
        raise HTTPException(404, "Automation build not found")
    require_membership(db, context.user, build.organization_id)
    if build.status == "succeeded":
        ids = [uuid.UUID(str(value)) for value in build.selected_scope_item_ids]
        current_items = db.scalars(select(ScopeItem).where(ScopeItem.id.in_(ids))).all()
        if len(current_items) != len(ids) or any(item.status not in BUILDABLE_SCOPE_STATUSES for item in current_items):
            build.status = "outdated"
            build.updated_at = datetime.now(timezone.utc)
            db.commit()
    return build


@router.get("/live-sessions/{session_id}/automation-builds", response_model=list[AutomationBuildOutput])
def list_builds(session_id: uuid.UUID, context: CurrentSession, db: Db):
    session = session_or_404(db, session_id)
    require_membership(db, context.user, session.organization_id)
    return db.scalars(select(AutomationBuild).where(AutomationBuild.live_session_id == session.id).order_by(AutomationBuild.created_at.desc())).all()


@router.post("/automation-builds/{build_id}/cancel", response_model=AutomationBuildOutput)
def cancel_build(build_id: uuid.UUID, context: CsrfProtectedSession, db: Db):
    build = db.get(AutomationBuild, build_id)
    if not build:
        raise HTTPException(404, "Automation build not found")
    require_membership(db, context.user, build.organization_id)
    session = session_or_404(db, build.live_session_id)
    _bound(session, context.user)
    if build.status in {"queued", "importing", "testing"}:
        build.status = "cancelled"
        build.error_code = "cancelled"
        build.error_message = "Cancellation requested; already-started external requests may finish remotely."
        build.updated_at = datetime.now(timezone.utc)
        db.commit()
    return build


@router.get("/automation-builds/{build_id}/previews", response_model=list[AutomationPreviewOutput])
def list_previews(build_id: uuid.UUID, context: CurrentSession, db: Db):
    build = db.get(AutomationBuild, build_id)
    if not build:
        raise HTTPException(404, "Automation build not found")
    require_membership(db, context.user, build.organization_id)
    return db.scalars(select(AutomationPreviewRun).where(AutomationPreviewRun.build_id == build.id)
                      .order_by(AutomationPreviewRun.created_at.desc())).all()


@router.get("/automation-preview-runs/{run_id}", response_model=AutomationPreviewOutput)
def get_preview(run_id: uuid.UUID, context: CurrentSession, db: Db):
    run = db.get(AutomationPreviewRun, run_id)
    if not run:
        raise HTTPException(404, "Automation preview run not found")
    require_membership(db, context.user, run.organization_id)
    return run


@router.post("/automation-builds/{build_id}/previews", response_model=AutomationPreviewOutput, status_code=202)
def create_preview(build_id: uuid.UUID, data: AutomationPreviewInput, context: CsrfProtectedSession, db: Db):
    """Run one bounded synthetic lead through the already verified n8n workflow."""
    from app.analysis_worker import build_scope_is_current
    from app.config import get_settings
    from app import n8n_client as n8n_transport

    build = db.scalar(select(AutomationBuild).where(AutomationBuild.id == build_id).with_for_update())
    if not build:
        raise HTTPException(404, "Automation build not found")
    require_membership(db, context.user, build.organization_id)
    if build.status != "succeeded":
        raise HTTPException(409, "Preview requires a successfully completed build.")
    if not build.n8n_workflow_id or not build.workflow_hash:
        raise HTTPException(409, "This build has no verified n8n workflow.")
    if not build_scope_is_current(db, build):
        build.status = "outdated"
        build.updated_at = datetime.now(timezone.utc)
        db.commit()
        raise HTTPException(409, "This build is outdated; rebuild from the current locked scope.")
    lead = _preview_lead(data.lead)
    _preview_mock_only(build.specification)
    try:
        workflow = n8n_workflow(build.specification, None,
                                {"tellsmith_build_id": str(build.id), "tellsmith_scope_hash": build.scope_hash})
    except HTTPException:
        raise
    if workflow_content_hash(workflow) != build.workflow_hash:
        raise HTTPException(409, "The generated workflow no longer matches this build.")

    now = datetime.now(timezone.utc)
    run = AutomationPreviewRun(
        id=uuid.uuid4(), organization_id=build.organization_id, project_id=build.project_id,
        live_session_id=build.live_session_id, build_id=build.id, requested_by_user_id=context.user.id,
        input_payload=lead, scope_hash=build.scope_hash, workflow_hash=build.workflow_hash,
        n8n_workflow_id=build.n8n_workflow_id, status="running", started_at=now,
        updated_at=now,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    try:
        client = n8n_transport.N8nClient(get_settings())
        if not asyncio.run(client.workflow_matches(build.n8n_workflow_id, workflow)):
            raise RuntimeError("The n8n workflow content differs from the immutable build.")
        # Recheck the authorization boundary immediately before the external
        # webhook dispatch; a withdrawn/changed scope must never be previewed.
        db.expire_all()
        current = db.get(AutomationBuild, build.id)
        if not current or current.status != "succeeded" or not build_scope_is_current(db, current):
            run.status = "outdated"
            run.error_code = "scope_outdated"
            run.error_message = "The locked scope changed before dispatch; no preview request was sent."
            run.completed_at = datetime.now(timezone.utc)
            run.updated_at = run.completed_at
            db.commit()
            raise HTTPException(409, run.error_message)
        result = asyncio.run(client.execute_case(workflow, build.n8n_workflow_id, lead))
        run.result = result
        run.execution_id = result.get("execution_id")
        run.status = "succeeded" if run.execution_id else "failed"
        if not run.execution_id:
            run.error_code = "external_outcome_unknown"
            run.error_message = "n8n did not return a unique execution record; outcome requires reconciliation."
    except HTTPException:
        raise
    except N8nUnavailable as exc:
        run.status = "failed"
        run.error_code = "n8n_unavailable"
        run.error_message = str(exc)[:500]
    except RuntimeError as exc:
        run.status = "outdated"
        run.error_code = "workflow_mismatch"
        run.error_message = str(exc)
        run.completed_at = datetime.now(timezone.utc)
        run.updated_at = run.completed_at
        db.commit()
        raise HTTPException(409, "The n8n workflow content differs from this build.") from None
    except Exception:
        run.status = "failed"
        run.error_code = "preview_execution_failed"
        run.error_message = "The synthetic preview could not be completed."
    run.completed_at = datetime.now(timezone.utc)
    run.updated_at = run.completed_at
    db.commit()
    db.refresh(run)
    return run


def _app_preview_output(preview: AutomationAppPreview) -> dict:
    specification = preview.specification if isinstance(preview.specification, dict) else {}
    required = specification.get("required_fields") if isinstance(specification.get("required_fields"), list) else []
    optional = specification.get("preview_fields") if isinstance(specification.get("preview_fields"), list) else []
    # Older generated previews predate persisted specifications. Their
    # supported lead-intake contract still has these three required fields.
    preview_fields = list(dict.fromkeys([*(str(value) for value in required), *(str(value) for value in optional)]))
    if not preview_fields:
        preview_fields = ["name", "email", "region"]
    return {
        "id": preview.id, "organization_id": preview.organization_id, "project_id": preview.project_id,
        "live_session_id": preview.live_session_id, "build_id": preview.build_id, "version": preview.version,
        "parent_preview_id": preview.parent_preview_id, "change_request_id": preview.change_request_id,
        "scope_hash": preview.scope_hash,
        "workflow_hash": preview.workflow_hash, "app_hash": preview.app_hash, "preview_fields": preview_fields,
        "entrypoint": preview.entrypoint,
        "status": preview.status, "error_code": preview.error_code, "error_message": preview.error_message,
        "preview_url": f"/api/v1/automation-app-previews/{preview.id}/files/{preview.entrypoint}",
        "created_at": preview.created_at, "updated_at": preview.updated_at,
    }


@router.get("/automation-builds/{build_id}/app-preview", response_model=AutomationAppPreviewOutput)
def get_app_preview(build_id: uuid.UUID, context: CurrentSession, db: Db):
    build = db.get(AutomationBuild, build_id)
    if not build:
        raise HTTPException(404, "Automation build not found")
    require_membership(db, context.user, build.organization_id)
    preview = db.scalar(select(AutomationAppPreview).where(AutomationAppPreview.build_id == build.id).order_by(AutomationAppPreview.version.desc()))
    if not preview:
        # Builds created before generated-app materialization remain valid.
        # Materialize them on first access, but never generate from an
        # incomplete, failed, or stale locked-scope snapshot.
        if build.status != "succeeded" or not build_scope_is_current(db, build):
            raise HTTPException(404, "Generated app preview is not available")
        try:
            preview = materialize_app_preview(db, build)
            db.commit()
            db.refresh(preview)
        except ValueError:
            db.rollback()
            raise HTTPException(409, "This successful build lacks the complete configuration required for an app preview.") from None
    elif preview.status == "ready" and build.status == "succeeded" and build_scope_is_current(db, build):
        # Refresh persisted files when the generated client runtime has been
        # corrected, while retaining the same preview version and snapshot.
        try:
            preview = materialize_app_preview(db, build, specification=preview.specification or build.specification)
            db.commit()
            db.refresh(preview)
        except ValueError:
            db.rollback()
            raise HTTPException(409, "This successful build lacks the complete configuration required for an app preview.") from None
    if preview.status == "ready" and (build.status != "succeeded" or not build_scope_is_current(db, build)):
        preview.status = "outdated"
        preview.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(preview)
    return _app_preview_output(preview)


@router.get("/automation-builds/{build_id}/app-previews", response_model=list[AutomationAppPreviewOutput])
def list_app_previews(build_id: uuid.UUID, context: CurrentSession, db: Db):
    build = db.get(AutomationBuild, build_id)
    if not build:
        raise HTTPException(404, "Automation build not found")
    require_membership(db, context.user, build.organization_id)
    rows = db.scalars(select(AutomationAppPreview).where(AutomationAppPreview.build_id == build.id).order_by(AutomationAppPreview.version.desc())).all()
    if not rows and build.status == "succeeded" and build_scope_is_current(db, build):
        try:
            rows = [materialize_app_preview(db, build)]
            db.commit()
            db.refresh(rows[0])
        except ValueError:
            db.rollback()
    return [_app_preview_output(row) for row in rows]


@router.get("/automation-app-previews/{preview_id}/files/{path:path}")
def get_app_preview_file(preview_id: uuid.UUID, path: str, context: CurrentSession, db: Db):
    from app.generated_preview import ALLOWED_FILES
    preview = db.get(AutomationAppPreview, preview_id)
    if not preview:
        raise HTTPException(404, "Generated app preview not found")
    require_membership(db, context.user, preview.organization_id)
    if preview.status != "ready" or path not in ALLOWED_FILES:
        raise HTTPException(404, "Generated preview file is not available")
    content = preview.files.get(path)
    if not isinstance(content, str):
        raise HTTPException(404, "Generated preview file is not available")
    media_type = {"index.html": "text/html", "app.js": "text/javascript", "styles.css": "text/css"}[path]
    return Response(content=content, media_type=media_type, headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        # Permit the documented local web app and the isolated Playwright web
        # port; the preview remains same-origin to the API and credential-free.
        "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors http://localhost:3000 http://localhost:3011",
    })


@router.get("/automation-app-previews/{preview_id}/change-requests", response_model=list[AutomationPreviewChangeRequestOutput])
def list_preview_change_requests(preview_id: uuid.UUID, context: CurrentSession, db: Db):
    preview = db.get(AutomationAppPreview, preview_id)
    if not preview:
        raise HTTPException(404, "Generated app preview not found")
    require_membership(db, context.user, preview.organization_id)
    return db.scalars(select(AutomationPreviewChangeRequest).where(
        AutomationPreviewChangeRequest.preview_id == preview.id,
    ).order_by(AutomationPreviewChangeRequest.created_at.desc())).all()


@router.post("/automation-app-previews/{preview_id}/change-requests/{request_id}/apply", response_model=AutomationAppPreviewOutput, status_code=201)
def apply_preview_change(preview_id: uuid.UUID, request_id: uuid.UUID, context: CsrfProtectedSession, db: Db):
    preview = db.get(AutomationAppPreview, preview_id)
    if not preview:
        raise HTTPException(404, "Generated app preview not found")
    require_membership(db, context.user, preview.organization_id)
    session = db.get(LiveSession, preview.live_session_id)
    build = db.get(AutomationBuild, preview.build_id)
    change = db.scalar(select(AutomationPreviewChangeRequest).where(
        AutomationPreviewChangeRequest.id == request_id,
        AutomationPreviewChangeRequest.preview_id == preview.id,
    ).with_for_update())
    if not session or not build or not change:
        raise HTTPException(404, "Preview change request not found")
    if session.engineer_user_id != context.user.id:
        raise HTTPException(403, "Only the bound engineer can apply preview changes")
    if change.status == "applied" and change.applied_preview_id:
        existing = db.get(AutomationAppPreview, change.applied_preview_id)
        if existing:
            return existing
    if change.status != "open":
        raise HTTPException(409, "This preview change request is no longer open")
    if build.status != "succeeded" or not build_scope_is_current(db, build):
        raise HTTPException(409, "The locked build is no longer current")
    latest_version = db.scalar(select(func.max(AutomationAppPreview.version)).where(AutomationAppPreview.build_id == build.id)) or preview.version
    if preview.version != latest_version:
        raise HTTPException(409, "Apply changes from the latest preview version")
    if preview.scope_hash != build.scope_hash or preview.workflow_hash != (build.workflow_hash or ""):
        raise HTTPException(409, "The preview no longer matches the verified workflow")
    base_spec = preview.specification or build.specification
    try:
        updated_spec = apply_supported_preview_change(base_spec, change.request_text)
        next_preview = materialize_app_preview(db, build, specification=updated_spec, parent_preview=preview, change_request_id=change.id)
    except ValueError as exc:
        change.status = "rejected"
        change.reviewed_by_user_id = context.user.id
        change.reviewed_at = datetime.now(timezone.utc)
        db.commit()
        raise HTTPException(422, str(exc)) from None
    change.status = "applied"
    change.reviewed_by_user_id = context.user.id
    change.reviewed_at = datetime.now(timezone.utc)
    change.applied_preview_id = next_preview.id
    event(db, session, context.user.id, "automation.preview.change_applied", {
        "preview_id": str(next_preview.id), "parent_preview_id": str(preview.id), "change_request_id": str(change.id),
    })
    db.commit()
    db.refresh(next_preview)
    return _app_preview_output(next_preview)


@router.post("/automation-app-previews/{preview_id}/change-requests", response_model=AutomationPreviewChangeRequestOutput, status_code=201)
def create_preview_change_request(preview_id: uuid.UUID, data: AutomationPreviewChangeRequestInput, context: CsrfProtectedSession, db: Db):
    preview = db.get(AutomationAppPreview, preview_id)
    if not preview:
        raise HTTPException(404, "Generated app preview not found")
    require_membership(db, context.user, preview.organization_id)
    build = db.get(AutomationBuild, preview.build_id)
    if not build:
        raise HTTPException(404, "Automation build not found")
    row = AutomationPreviewChangeRequest(
        id=uuid.uuid4(), organization_id=preview.organization_id, project_id=preview.project_id,
        live_session_id=preview.live_session_id, build_id=preview.build_id, preview_id=preview.id,
        requested_by_user_id=context.user.id, request_text=data.request_text.strip(), status="open",
    )
    db.add(row)
    db.add(LiveSessionEvent(id=uuid.uuid4(), live_session_id=preview.live_session_id,
                            actor_user_id=context.user.id, event_type="automation.preview.change_requested",
                            payload={"build_id": str(build.id), "preview_id": str(preview.id)}))
    db.commit()
    db.refresh(row)
    return row
