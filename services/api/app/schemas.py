import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

SLUG = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
Role = Literal["owner", "admin", "engineer", "reviewer", "client"]


class InputModel(BaseModel):
    @field_validator("name", "slug", "email", mode="before", check_fields=False)
    @classmethod
    def strip_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class RegisterInput(InputModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)


class LoginInput(InputModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: EmailStr
    created_at: datetime


class SessionOutput(BaseModel):
    user: UserOutput
    csrf_token: str


class CsrfOutput(BaseModel):
    csrf_token: str


class OrganizationInput(InputModel):
    name: str = Field(min_length=2, max_length=160)
    slug: str = Field(min_length=3, max_length=80, pattern=SLUG)


class OrganizationOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    slug: str
    created_at: datetime


class MembershipInput(InputModel):
    email: EmailStr
    role: Role


class MembershipUpdateInput(BaseModel):
    role: Role


class MembershipOutput(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: EmailStr
    role: Role
    created_at: datetime


class ProjectInput(InputModel):
    name: str = Field(min_length=2, max_length=160)
    slug: str = Field(min_length=3, max_length=80, pattern=SLUG)
    description: str | None = Field(default=None, max_length=5000)


class ProjectUpdateInput(InputModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    slug: str | None = Field(default=None, min_length=3, max_length=80, pattern=SLUG)
    description: str | None = Field(default=None, max_length=5000)


class ProjectOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    slug: str
    description: str | None
    created_at: datetime


LiveSessionStatus = Literal["created", "active", "ended", "failed"]
ArtifactType = Literal["requirement", "decision"]
ArtifactStatus = Literal["proposed", "approved"]


class LiveSessionOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    project_id: uuid.UUID
    organization_id: uuid.UUID
    room_name: str
    status: LiveSessionStatus
    created_by_user_id: uuid.UUID
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    engineer_user_id: uuid.UUID | None = None
    engineer_participant_id: uuid.UUID | None = None
    engineer_external_participant_id: str | None = None


class LiveSessionJoinOutput(BaseModel):
    session: LiveSessionOutput
    livekit_url: str
    token: str
    participant_identity: str
    participant_id: uuid.UUID


class EngineerBindingInput(BaseModel):
    participant_id: uuid.UUID | None = None
    external_participant_id: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def require_binding_id(self):
        if self.participant_id is None and not self.external_participant_id:
            raise ValueError("participant_id or external_participant_id is required")
        return self


class TranscriptLineInput(BaseModel):
    line_id: str = Field(min_length=1, max_length=128)
    speaker_participant_id: uuid.UUID | None = None
    speaker_external_participant_id: str | None = Field(default=None, min_length=1, max_length=128)
    occurred_at: datetime
    text: str = Field(min_length=1, max_length=10000)
    source: str = Field(default="server", min_length=1, max_length=64)

    @model_validator(mode="after")
    def require_speaker(self):
        if self.speaker_participant_id is None and not self.speaker_external_participant_id:
            raise ValueError("speaker_participant_id or speaker_external_participant_id is required")
        return self


class TranscriptLineOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    live_session_id: uuid.UUID
    line_id: str
    speaker_participant_id: uuid.UUID | None
    speaker_external_participant_id: str
    speaker_identity: str
    text: str
    occurred_at: datetime
    source: str
    created_at: datetime


ScopeItemKind = Literal["problem", "proposal", "question"]
ScopeItemStatus = Literal["proposed", "locked", "rejected", "needs_evidence", "approved"]


class ScopeEvidenceOutput(BaseModel):
    """The provenance of one cited span, as the workspace needs to render it.

    Typed so a regression cannot quietly drop the quote, speaker or timestamp the
    product's evidence claim depends on. ``extra="allow"`` keeps rows written by
    earlier versions serialisable, and the span fields stay optional because a
    manually cited line carries no resolved offset.
    """
    model_config = ConfigDict(extra="allow")
    excerpt: str
    line_id: str
    timestamp: datetime
    speaker_id: str | None = None
    # Kept as a string, not a UUID: rows written before the shape fix stored the
    # literal "None" here, and a stricter type would fail to serialise them.
    speaker_participant_id: str | None = None
    line_ids: list[str] = Field(default_factory=list)
    char_offset: int | None = None


class ScopeItemInput(BaseModel):
    kind: ScopeItemKind = "proposal"
    title: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=2, max_length=5000)
    evidence_line_ids: list[str] = Field(default_factory=list, max_length=20)
    dedupe_key: str | None = Field(default=None, min_length=1, max_length=128)
    supersedes_item_id: uuid.UUID | None = None
    configuration: dict[str, Any] = Field(default_factory=dict)


class ScopeItemUpdateInput(BaseModel):
    kind: ScopeItemKind | None = None
    title: str | None = Field(default=None, min_length=2, max_length=200)
    body: str | None = Field(default=None, min_length=2, max_length=5000)
    configuration: dict[str, Any] | None = None


class ScopeItemOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    live_session_id: uuid.UUID
    kind: ScopeItemKind
    title: str
    body: str
    status: ScopeItemStatus
    evidence: list[ScopeEvidenceOutput]
    configuration: dict[str, Any]
    supersedes_item_id: uuid.UUID | None
    rejection_reason: str | None
    created_by_user_id: uuid.UUID | None
    locked_by_user_id: uuid.UUID | None
    locked_at: datetime | None
    approved_by_user_id: uuid.UUID | None
    approved_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AutomationBuildRetryInput(BaseModel):
    expected_attempt: int = Field(ge=1)


class AutomationBuildInput(BaseModel):
    scope_item_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class AutomationBuildOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    live_session_id: uuid.UUID
    requested_by_user_id: uuid.UUID
    selected_scope_item_ids: list[uuid.UUID]
    scope_snapshot: dict[str, Any]
    scope_hash: str
    specification: dict[str, Any]
    workflow_hash: str | None
    n8n_workflow_id: str | None
    status: str
    attempt: int
    test_results: dict[str, Any]
    execution_mode: str | None
    agent_observability: dict[str, Any]
    error_code: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    updated_at: datetime


class AutomationPreviewInput(BaseModel):
    lead: dict[str, Any] = Field(min_length=1, max_length=20)


class AutomationPreviewOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    live_session_id: uuid.UUID
    build_id: uuid.UUID
    requested_by_user_id: uuid.UUID
    input_payload: dict[str, Any]
    scope_hash: str
    workflow_hash: str
    n8n_workflow_id: str
    status: str
    execution_id: str | None
    result: dict[str, Any]
    error_code: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    updated_at: datetime


class AutomationAppPreviewOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    live_session_id: uuid.UUID
    build_id: uuid.UUID
    version: int
    parent_preview_id: uuid.UUID | None
    change_request_id: uuid.UUID | None
    scope_hash: str
    workflow_hash: str
    app_hash: str | None
    entrypoint: str
    status: str
    error_code: str | None
    error_message: str | None
    preview_fields: list[str] = Field(default_factory=list)
    preview_url: str
    created_at: datetime
    updated_at: datetime


class AutomationPreviewChangeRequestInput(BaseModel):
    request_text: str = Field(min_length=1, max_length=4000)


class AutomationPreviewChangeRequestOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    live_session_id: uuid.UUID
    build_id: uuid.UUID
    preview_id: uuid.UUID
    requested_by_user_id: uuid.UUID
    request_text: str
    status: str
    reviewed_by_user_id: uuid.UUID | None
    reviewed_at: datetime | None
    applied_preview_id: uuid.UUID | None
    created_at: datetime


class ArtifactInput(InputModel):
    artifact_type: ArtifactType
    title: str = Field(min_length=2, max_length=200)
    body: dict[str, Any] = Field(default_factory=dict)


class ArtifactOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    project_id: uuid.UUID
    live_session_id: uuid.UUID | None
    artifact_type: ArtifactType
    title: str
    body: dict[str, Any]
    status: ArtifactStatus
    created_by_user_id: uuid.UUID
    approved_by_user_id: uuid.UUID | None
    created_at: datetime
    approved_at: datetime | None


class DevelopmentTaskOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    organization_id: uuid.UUID
    project_id: uuid.UUID
    source_artifact_id: uuid.UUID
    title: str
    objective: str
    scope: dict[str, Any]
    requirement_snapshot: dict[str, Any]
    confirmed_acceptance_criteria: list[str]
    criteria_confirmed_by_user_id: uuid.UUID | None
    criteria_confirmed_at: datetime | None
    status: Literal["draft", "ready"]
    created_by_user_id: uuid.UUID
    created_at: datetime


class AcceptanceCriteriaInput(BaseModel):
    criteria: list[str] = Field(min_length=1, max_length=20)

    @field_validator("criteria")
    @classmethod
    def valid_criteria(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values]
        if any(not value or len(value) > 1000 for value in cleaned):
            raise ValueError("Each acceptance criterion must contain 1-1000 characters")
        return cleaned
