import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.auth import CurrentSession, CsrfProtectedSession, Db, require_membership
from app.automation import execute_mock, n8n_workflow, spec_hash, validate_spec
from app.live_routes import session_or_404
from app.models import LiveSessionEvent, ProjectArtifact

router = APIRouter(prefix="/api/v1", tags=["automation"])


class AutomationExecutionInput(BaseModel):
    lead: dict = Field(default_factory=dict)


def _artifact(db: Db, artifact_id: uuid.UUID, context):
    artifact = db.get(ProjectArtifact, artifact_id)
    if artifact is None:
        raise HTTPException(404, "Artifact not found")
    require_membership(db, context.user, artifact.organization_id)
    if artifact.artifact_type != "requirement" or artifact.status != "approved":
        raise HTTPException(409, "Only approved automation requirements can be exported or executed")
    return artifact


def _spec(artifact: ProjectArtifact) -> dict:
    spec = artifact.body.get("automation_spec") if isinstance(artifact.body, dict) else None
    if not isinstance(spec, dict):
        raise HTTPException(409, "This approved requirement has no automation specification")
    return spec


@router.get("/artifacts/{artifact_id}/automation-export")
def automation_export(artifact_id: uuid.UUID, context: CurrentSession, db: Db):
    artifact = _artifact(db, artifact_id, context)
    return {"artifact_id": artifact.id, "platform": "n8n", "status": "approved", "synthetic": True, "workflow": n8n_workflow(_spec(artifact), str(artifact.id))}


@router.post("/artifacts/{artifact_id}/automation-executions", status_code=201)
def automation_execute(artifact_id: uuid.UUID, data: AutomationExecutionInput, context: CsrfProtectedSession, db: Db):
    artifact = _artifact(db, artifact_id, context)
    member = require_membership(db, context.user, artifact.organization_id)
    if member.role not in {"owner", "admin"}:
        raise HTTPException(403, "Only an organization owner or admin can execute the controlled prototype")
    spec = _spec(artifact)
    missing = validate_spec(spec)
    if missing:
        raise HTTPException(409, "Resolve automation details before execution: " + " ".join(missing))
    approved_hash = spec_hash(spec)
    result = execute_mock(spec, data.lead)
    execution_id = uuid.uuid4()
    session_id = artifact.live_session_id
    if session_id is None:
        raise HTTPException(409, "Automation execution requires a session-linked artifact")
    event = LiveSessionEvent(id=execution_id, live_session_id=session_id, actor_user_id=context.user.id,
        event_type="automation.execution.completed", payload={"execution_id": str(execution_id), "artifact_id": str(artifact.id), "platform": "tellsmith-mock", "approved_spec_hash": approved_hash, "synthetic": True, "mock_crm": True, "created_at": datetime.now(timezone.utc).isoformat(), **result})
    db.add(event)
    db.commit()
    return {"id": execution_id, "artifact_id": artifact.id, "platform": "tellsmith-mock", "approved_spec_hash": approved_hash, "synthetic": True, "mock_crm": True, **result}


@router.get("/automation-executions/{execution_id}")
def automation_execution(execution_id: uuid.UUID, context: CurrentSession, db: Db):
    event = db.get(LiveSessionEvent, execution_id)
    if event is None or event.event_type != "automation.execution.completed":
        raise HTTPException(404, "Automation execution not found")
    session = session_or_404(db, event.live_session_id)
    require_membership(db, context.user, session.organization_id)
    return {"id": execution_id, **event.payload}
