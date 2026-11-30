"""Add durable project live-workspace state.

Revision ID: 0004_live_workspace
Revises: 0003_auth_sessions_hardening
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004_live_workspace"
down_revision = "0003_auth_sessions_hardening"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("live_sessions", sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True), sa.Column("organization_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False), sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False), sa.Column("room_name", sa.String(128), nullable=False, unique=True), sa.Column("status", sa.String(16), nullable=False, server_default="created"), sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False), sa.Column("ended_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT")), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False), sa.Column("started_at", sa.DateTime(timezone=True)), sa.Column("ended_at", sa.DateTime(timezone=True)), sa.Column("failure_reason", sa.String(160)), sa.CheckConstraint("status IN ('created', 'active', 'ended', 'failed')", name="ck_live_session_status"))
    op.create_index("ix_live_sessions_project_id", "live_sessions", ["project_id"])
    op.create_index("ix_live_sessions_organization_id", "live_sessions", ["organization_id"])
    op.create_table("live_session_participants", sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True), sa.Column("live_session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("live_sessions.id", ondelete="CASCADE"), nullable=False), sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False), sa.Column("identity", sa.String(128), nullable=False), sa.Column("role_snapshot", sa.String(24), nullable=False), sa.Column("joined_at", sa.DateTime(timezone=True)), sa.Column("left_at", sa.DateTime(timezone=True)), sa.Column("reconnect_count", sa.Integer(), nullable=False, server_default="0"), sa.UniqueConstraint("live_session_id", "user_id", name="uq_live_session_participant"))
    op.create_index("ix_live_session_participants_live_session_id", "live_session_participants", ["live_session_id"])
    op.create_table("live_session_events", sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True), sa.Column("live_session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("live_sessions.id", ondelete="CASCADE"), nullable=False), sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")), sa.Column("event_type", sa.String(64), nullable=False), sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_index("ix_live_session_events_live_session_id", "live_session_events", ["live_session_id"])
    op.create_table("project_artifacts", sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True), sa.Column("organization_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False), sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False), sa.Column("live_session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("live_sessions.id", ondelete="SET NULL")), sa.Column("artifact_type", sa.String(16), nullable=False), sa.Column("title", sa.String(200), nullable=False), sa.Column("body", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")), sa.Column("status", sa.String(16), nullable=False, server_default="proposed"), sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False), sa.Column("approved_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT")), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False), sa.Column("approved_at", sa.DateTime(timezone=True)), sa.CheckConstraint("artifact_type IN ('requirement', 'decision')", name="ck_artifact_type"), sa.CheckConstraint("status IN ('proposed', 'approved')", name="ck_artifact_status"))
    op.create_index("ix_project_artifacts_project_id", "project_artifacts", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_project_artifacts_project_id", table_name="project_artifacts")
    op.drop_table("project_artifacts")
    op.drop_index("ix_live_session_events_live_session_id", table_name="live_session_events")
    op.drop_table("live_session_events")
    op.drop_index("ix_live_session_participants_live_session_id", table_name="live_session_participants")
    op.drop_table("live_session_participants")
    op.drop_index("ix_live_sessions_organization_id", table_name="live_sessions")
    op.drop_index("ix_live_sessions_project_id", table_name="live_sessions")
    op.drop_table("live_sessions")
