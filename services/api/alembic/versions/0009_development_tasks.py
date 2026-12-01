"""Add reviewable development tasks linked to approved artifacts."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0009_development_tasks"
down_revision = "0008_normalize_legacy_ids"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "development_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_artifact_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("project_artifacts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column("scope", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("requirement_snapshot", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("confirmed_acceptance_criteria", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("criteria_confirmed_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("criteria_confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("source_artifact_id", name="uq_development_task_source_artifact"),
        sa.CheckConstraint("status IN ('draft', 'ready')", name="ck_development_task_status"),
    )
    op.create_index("ix_development_tasks_organization_id", "development_tasks", ["organization_id"])
    op.create_index("ix_development_tasks_project_id", "development_tasks", ["project_id"])


def downgrade():
    op.drop_index("ix_development_tasks_project_id", table_name="development_tasks")
    op.drop_index("ix_development_tasks_organization_id", table_name="development_tasks")
    op.drop_table("development_tasks")
