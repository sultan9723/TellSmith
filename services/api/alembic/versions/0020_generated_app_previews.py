"""Persist generated lead-intake preview files and client requests."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0020_generated_app_previews"
down_revision = "0019_automation_preview_runs"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "automation_app_previews",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("live_session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("live_sessions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("build_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("automation_builds.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("scope_hash", sa.String(64), nullable=False),
        sa.Column("workflow_hash", sa.String(64), nullable=False),
        sa.Column("app_hash", sa.String(64)),
        sa.Column("entrypoint", sa.String(64), nullable=False, server_default="index.html"),
        sa.Column("files", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(16), nullable=False, server_default="ready"),
        sa.Column("error_code", sa.String(64)),
        sa.Column("error_message", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("build_id", name="uq_automation_app_preview_build"),
        sa.CheckConstraint("status IN ('ready', 'failed', 'outdated')", name="ck_automation_app_preview_status"),
    )
    for column in ("organization_id", "project_id", "live_session_id", "build_id"):
        op.create_index(f"ix_automation_app_previews_{column}", "automation_app_previews", [column])
    op.create_table(
        "automation_preview_change_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("live_session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("live_sessions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("build_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("automation_builds.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("preview_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("automation_app_previews.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("requested_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("request_text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('open', 'reviewed')", name="ck_automation_preview_change_status"),
    )
    for column in ("organization_id", "project_id", "live_session_id", "build_id", "preview_id"):
        op.create_index(f"ix_automation_preview_change_requests_{column}", "automation_preview_change_requests", [column])


def downgrade():
    op.drop_table("automation_preview_change_requests")
    op.drop_table("automation_app_previews")
