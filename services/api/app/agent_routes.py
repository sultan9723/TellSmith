import hmac
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Response
from livekit import api
from pydantic import BaseModel, Field, FiniteFloat
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.auth import CsrfProtectedSession, CurrentSession, Db, _sha256, require_membership
from app.config import get_settings
from app.live_routes import session_or_404, event
from app.media import call_media
from app.models import AgentRun, LiveSession, Project, ProjectArtifact, ScopeExtractionState, TextAnalysisRun, User
from app.text_analysis import PROMPT_VERSION, SCHEMA_VERSION, TextAnalysisInput, analyze_text
from app.analysis_worker import MAX_ATTEMPTS, process_run, payload_hash

router = APIRouter(prefix="/api/v1", tags=["agent"])


def analysis_summary(run: TextAnalysisRun) -> dict:
    output = {"id": run.id, "organization_id": run.organization_id, "project_id": run.project_id,
              "live_session_id": run.live_session_id, "requested_by_user_id": run.requested_by_user_id,
              "provider": run.provider, "model": run.model, "prompt_version": run.prompt_version,
              "schema_version": run.schema_version, "status": run.status, "attempts": run.attempts,
              "max_attempts": run.max_attempts, "created_at": run.created_at, "updated_at": run.updated_at,
              "started_at": run.started_at, "completed_at": run.completed_at, "error_code": run.error_code,
              "error_message": run.error_message, "parent_run_id": run.parent_run_id, "result": run.result}
    # Compatibility for existing clients while they migrate to run polling.
    if run.result:
        output.update(run.result)
    return output


def _authorized_analysis_run(run_id: uuid.UUID, context, db):
    run = db.get(TextAnalysisRun, run_id)
    if not run:
        raise HTTPException(404, "Analysis run not found")
    require_membership(db, context.user, run.organization_id)
    return run


@router.post("/live-sessions/{session_id}/text-analysis")
async def text_analysis(session_id: uuid.UUID, data: TextAnalysisInput, context: CsrfProtectedSession, db: Db, response: Response,
                        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    meeting = session_or_404(db, session_id)
    require_membership(db, context.user, meeting.organization_id)
    key = (idempotency_key or uuid.uuid4().hex).strip()
    if not key or len(key) > 128:
        raise HTTPException(400, "Idempotency-Key must be between 1 and 128 characters")
    digest = payload_hash(data.model_dump(mode="json"))
    existing = db.scalar(select(TextAnalysisRun).where(TextAnalysisRun.organization_id == meeting.organization_id,
        TextAnalysisRun.requested_by_user_id == context.user.id, TextAnalysisRun.idempotency_key == key))
    if existing:
        if existing.request_hash != digest:
            raise HTTPException(409, "Idempotency-Key was already used with a different request")
        return analysis_summary(existing)
    settings = get_settings()
    run = TextAnalysisRun(id=uuid.uuid4(), organization_id=meeting.organization_id, project_id=meeting.project_id,
        live_session_id=meeting.id, requested_by_user_id=context.user.id, idempotency_key=key, request_hash=digest,
        request_payload=data.model_dump(mode="json"), provider="gemini", model=settings.gemini_model,
        prompt_version=PROMPT_VERSION, schema_version=SCHEMA_VERSION, status="queued", max_attempts=MAX_ATTEMPTS,
        attempts=0, updated_at=datetime.now(timezone.utc))
    db.add(run)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        existing = db.scalar(select(TextAnalysisRun).where(TextAnalysisRun.organization_id == meeting.organization_id,
            TextAnalysisRun.requested_by_user_id == context.user.id, TextAnalysisRun.idempotency_key == key))
        if existing and existing.request_hash == digest:
            return analysis_summary(existing)
        raise HTTPException(409, "Unable to reserve this idempotency key") from exc
    # Local compatibility executes through the same atomic claim/lease path as
    # the standalone worker. The provider request occurs after the claim commit.
    await process_run(run.id, analyzer=analyze_text, db=db)
    db.expire_all()
    completed = db.get(TextAnalysisRun, run.id)
    response.status_code = 200 if completed and completed.status == "succeeded" else 202
    return analysis_summary(completed or run)


@router.get("/live-sessions/{session_id}/text-analysis-runs")
def list_analysis_runs(session_id: uuid.UUID, context: CurrentSession, db: Db):
    meeting = session_or_404(db, session_id)
    require_membership(db, context.user, meeting.organization_id)
    return [analysis_summary(run) for run in db.scalars(select(TextAnalysisRun).where(TextAnalysisRun.live_session_id == session_id).order_by(TextAnalysisRun.created_at.desc())).all()]


@router.get("/text-analysis-runs/{run_id}")
def get_analysis_run(run_id: uuid.UUID, context: CurrentSession, db: Db):
    return analysis_summary(_authorized_analysis_run(run_id, context, db))


@router.post("/text-analysis-runs/{run_id}/cancel")
def cancel_analysis_run(run_id: uuid.UUID, context: CsrfProtectedSession, db: Db):
    run = _authorized_analysis_run(run_id, context, db)
    if run.requested_by_user_id != context.user.id:
        member = require_membership(db, context.user, run.organization_id)
        if member.role not in {"owner", "admin"}:
            raise HTTPException(403, "Only the requester or an organization administrator can cancel this run")
    if run.status in {"queued", "running"}:
        run.status = "cancelled"
        run.completed_at = datetime.now(timezone.utc)
        run.updated_at = run.completed_at
        run.lease_owner = None
        run.lease_expires_at = None
        db.commit()
    return analysis_summary(run)


@router.post("/text-analysis-runs/{run_id}/retry", status_code=202)
async def retry_analysis_run(run_id: uuid.UUID, context: CsrfProtectedSession, db: Db,
                             idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    previous = _authorized_analysis_run(run_id, context, db)
    member = require_membership(db, context.user, previous.organization_id)
    if context.user.id != previous.requested_by_user_id and member.role not in {"owner", "admin"}:
        raise HTTPException(403, "Only the requester or an organization administrator can retry this run")
    if previous.status != "failed":
        raise HTTPException(409, "Only failed analysis runs can be retried")
    key = (idempotency_key or uuid.uuid4().hex).strip()
    if not key or len(key) > 128:
        raise HTTPException(400, "Idempotency-Key must be between 1 and 128 characters")
    digest = previous.request_hash
    existing = db.scalar(select(TextAnalysisRun).where(TextAnalysisRun.organization_id == previous.organization_id,
        TextAnalysisRun.requested_by_user_id == context.user.id, TextAnalysisRun.idempotency_key == key))
    if existing:
        if existing.request_hash != digest:
            raise HTTPException(409, "Idempotency-Key was already used with a different request")
        return analysis_summary(existing)
    settings = get_settings()
    scope_state = None
    if previous.run_kind == "scope":
        scope_state = db.scalar(select(ScopeExtractionState).where(
            ScopeExtractionState.session_id == previous.live_session_id).with_for_update())
        # Older failures retained their active pointer. Only the exact failed
        # parent can be replaced; a different run may still own extraction.
        if scope_state is None or scope_state.active_run_id not in {None, previous.id}:
            raise HTTPException(409, "Scope extraction is already active or its session state is unavailable")
    run = TextAnalysisRun(id=uuid.uuid4(), organization_id=previous.organization_id, project_id=previous.project_id,
        live_session_id=previous.live_session_id, requested_by_user_id=context.user.id, idempotency_key=key,
        request_hash=digest, request_payload=previous.request_payload, provider=previous.provider, model=settings.gemini_model,
        prompt_version=PROMPT_VERSION, schema_version=SCHEMA_VERSION, parent_run_id=previous.id,
        run_kind=previous.run_kind,
        status="queued", max_attempts=MAX_ATTEMPTS, updated_at=datetime.now(timezone.utc))
    db.add(run)
    try:
        # Persist the FK target before updating the extraction-state pointer.
        # Both writes remain in this transaction and roll back together.
        db.flush()
        if scope_state is not None:
            scope_state.active_run_id = run.id
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        existing = db.scalar(select(TextAnalysisRun).where(TextAnalysisRun.organization_id == previous.organization_id,
            TextAnalysisRun.requested_by_user_id == context.user.id, TextAnalysisRun.idempotency_key == key))
        if existing and existing.request_hash == digest:
            return analysis_summary(existing)
        raise HTTPException(409, "Unable to reserve this idempotency key") from exc
    await process_run(run.id, analyzer=analyze_text, db=db)
    db.expire_all()
    return analysis_summary(db.get(TextAnalysisRun, run.id))


def summary(run):
    return {"id": run.id, "status": run.status, "updated_at": run.updated_at, "metrics": run.metrics}


@router.post("/live-sessions/{session_id}/ai-agent", status_code=202)
def dispatch(session_id: uuid.UUID, context: CsrfProtectedSession, db: Db):
    meeting = session_or_404(db, session_id)
    member = require_membership(db, context.user, meeting.organization_id)
    if member.role not in {"owner", "admin"} and meeting.created_by_user_id != context.user.id:
        raise HTTPException(403, "Only the meeting creator or an administrator can enable AI")
    meeting = db.scalar(select(LiveSession).where(LiveSession.id == session_id).with_for_update().execution_options(populate_existing=True))
    if meeting.status != "active":
        raise HTTPException(409, "Join an active meeting before enabling AI")
    if not get_settings().agent_enabled:
        raise HTTPException(503, "AI worker is disabled; configure voice providers and enable the worker")
    # Serialize concurrent dispatches for this meeting.
    db.execute(select(LiveSession).where(LiveSession.id == session_id).with_for_update())
    now = datetime.now(timezone.utc)
    existing = db.scalar(select(AgentRun).where(AgentRun.live_session_id == session_id, AgentRun.status.in_(["queued", "running", "thinking", "speaking"])).order_by(AgentRun.created_at.desc()))
    if existing:
        if existing.updated_at > now - timedelta(seconds=90):
            return summary(existing)
        existing.status = "unavailable"
    secret = secrets.token_urlsafe(32)
    run = AgentRun(id=uuid.uuid4(), live_session_id=session_id, requested_by=context.user.id, credential_hash=_sha256(secret), status="queued", expires_at=now + timedelta(hours=2), updated_at=now, metrics={})
    db.add(run)
    db.commit()
    try:
        result = call_media("agent_dispatch", "create_dispatch", api.CreateAgentDispatchRequest(
            agent_name=get_settings().agent_name, room=meeting.room_name,
            metadata=json.dumps({"run_id": str(run.id), "credential": secret, "participant_identity": f"agent-{run.id}"}),
        ))
        run.dispatch_id = result.id
        event(db, meeting, context.user.id, "agent.requested")
        db.commit()
    except HTTPException:
        run.status = "failed"
        db.commit()
        raise
    return summary(run)


@router.get("/live-sessions/{session_id}/ai-agent")
def agent_status(session_id: uuid.UUID, context: CurrentSession, db: Db):
    meeting = session_or_404(db, session_id)
    require_membership(db, context.user, meeting.organization_id)
    if not get_settings().agent_enabled:
        return {"status": "disabled", "detail": "Voice AI is unavailable because the voice worker is disabled."}
    run = db.scalar(select(AgentRun).where(AgentRun.live_session_id == session_id).order_by(AgentRun.created_at.desc()))
    if not run:
        return {"status": "off"}
    if run.status in {"running", "queued", "thinking", "speaking"} and run.updated_at < datetime.now(timezone.utc) - timedelta(seconds=90):
        return {**summary(run), "status": "unavailable"}
    return summary(run)


def authorize_run(db, run_id, authorization):
    run = db.get(AgentRun, run_id)
    if not run or not authorization or not authorization.startswith("Bearer ") or not hmac.compare_digest(run.credential_hash, _sha256(authorization.removeprefix("Bearer "))):
        raise HTTPException(401, "Invalid worker credential")
    meeting = db.get(LiveSession, run.live_session_id)
    if run.expires_at <= datetime.now(timezone.utc) or meeting.status != "active" or run.status not in {"queued", "running", "thinking", "speaking"}:
        raise HTTPException(403, "Worker scope expired or meeting ended")
    require_membership(db, db.get(User, run.requested_by), meeting.organization_id)
    return run, meeting


@router.get("/internal/agent-runs/{run_id}/context")
def agent_context(run_id: uuid.UUID, db: Db, authorization: str | None = Header(default=None)):
    run, meeting = authorize_run(db, run_id, authorization)
    project = db.get(Project, meeting.project_id)
    artifacts = db.scalars(select(ProjectArtifact).where(ProjectArtifact.project_id == project.id).limit(50)).all()
    return {"room_name": meeting.room_name, "project": {"name": project.name, "description": project.description},
            "artifacts": [{"title": row.title, "status": row.status, "type": row.artifact_type} for row in artifacts]}


class WorkerStatus(BaseModel):
    status: Literal["running", "thinking", "speaking", "failed", "stopped"]
    metrics: dict[str, FiniteFloat] = Field(default_factory=dict, max_length=30)


class RequirementProposal(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    rationale: str = Field(min_length=2, max_length=4000)
    evidence: str = Field(default="", max_length=4000)


@router.post("/internal/agent-runs/{run_id}/proposals", status_code=201)
def propose_requirement(run_id: uuid.UUID, data: RequirementProposal, db: Db, authorization: str | None = Header(default=None)):
    run, meeting = authorize_run(db, run_id, authorization)
    # Voice turns may be retried after a timeout or reconnect.  Treat an
    # identical proposed title in the same live session as idempotent so a
    # retry cannot create duplicate requirements.
    existing = db.scalar(select(ProjectArtifact).where(
        ProjectArtifact.live_session_id == meeting.id,
        ProjectArtifact.artifact_type == "requirement",
        ProjectArtifact.title == data.title,
        ProjectArtifact.status == "proposed",
        ProjectArtifact.created_by_user_id == run.requested_by,
    ).order_by(ProjectArtifact.created_at.desc()))
    if existing:
        return {"id": existing.id, "status": existing.status, "title": existing.title}
    artifact = ProjectArtifact(
        id=uuid.uuid4(), organization_id=meeting.organization_id, project_id=meeting.project_id,
        live_session_id=meeting.id, artifact_type="requirement", title=data.title,
        body={"rationale": data.rationale, "evidence": data.evidence,
              "provenance": {"source": "voice_agent", "agent_run_id": str(run.id),
                              "requested_by_user_id": str(run.requested_by)}},
        created_by_user_id=run.requested_by,
    )
    db.add(artifact)
    event(db, meeting, run.requested_by, "agent.requirement.proposed")
    db.commit()
    db.refresh(artifact)
    return {"id": artifact.id, "status": artifact.status, "title": artifact.title}


@router.post("/internal/agent-runs/{run_id}/status", status_code=204)
def worker_status(run_id: uuid.UUID, data: WorkerStatus, db: Db, authorization: str | None = Header(default=None)):
    run, meeting = authorize_run(db, run_id, authorization)
    if run.status != data.status:
        event(db, meeting, None, "agent." + data.status)
    run.status = data.status
    run.metrics = data.metrics
    run.updated_at = datetime.now(timezone.utc)
    db.commit()
