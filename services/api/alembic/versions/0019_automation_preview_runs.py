"""Persist synthetic preview executions for completed automation builds."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0019_automation_preview_runs"
down_revision = "0018_build_agent_observability"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "automation_preview_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("live_session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("live_sessions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("build_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("automation_builds.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("requested_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("input_payload", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("scope_hash", sa.String(64), nullable=False),
        sa.Column("workflow_hash", sa.String(64), nullable=False),
        sa.Column("n8n_workflow_id", sa.String(128), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("execution_id", sa.String(128)),
        sa.Column("result", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("error_code", sa.String(64)),
        sa.Column("error_message", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed', 'outdated')", name="ck_automation_preview_status"),
    )
    op.create_index("ix_automation_preview_runs_organization_id", "automation_preview_runs", ["organization_id"])
    op.create_index("ix_automation_preview_runs_project_id", "automation_preview_runs", ["project_id"])
    op.create_index("ix_automation_preview_runs_live_session_id", "automation_preview_runs", ["live_session_id"])
    op.create_index("ix_automation_preview_runs_build_id", "automation_preview_runs", ["build_id"])


def downgrade():
    op.drop_table("automation_preview_runs")
