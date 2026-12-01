"""Persist locked-scope automation build jobs and evidence."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0017_automation_builds"
down_revision = "0016_scope_item_configuration"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "automation_builds",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("live_session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("live_sessions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("requested_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("selected_scope_item_ids", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("scope_snapshot", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("scope_hash", sa.String(64), nullable=False),
        sa.Column("specification", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("workflow_hash", sa.String(64)),
        sa.Column("n8n_workflow_id", sa.String(128)),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lease_owner", sa.String(128)),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("test_results", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("error_code", sa.String(64)),
        sa.Column("error_message", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("live_session_id", "scope_hash", name="uq_automation_build_session_scope"),
        sa.CheckConstraint("status IN ('queued', 'importing', 'testing', 'succeeded', 'failed', 'cancelled', 'outdated')", name="ck_automation_build_status"),
    )
    op.create_index("ix_automation_builds_organization_id", "automation_builds", ["organization_id"])
    op.create_index("ix_automation_builds_project_id", "automation_builds", ["project_id"])
    op.create_index("ix_automation_builds_live_session_id", "automation_builds", ["live_session_id"])


def downgrade():
    op.drop_table("automation_builds")
