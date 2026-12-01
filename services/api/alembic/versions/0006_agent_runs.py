"""Scoped agent credentials and usage records; preserves existing business data."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB

revision = "0006_agent_runs"
down_revision = "0005_live_artifact_org_index"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("agent_runs",
        sa.Column("id", UUID(), primary_key=True),
        sa.Column("live_session_id", UUID(), sa.ForeignKey("live_sessions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("requested_by", UUID(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("credential_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("dispatch_id", sa.String(128)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metrics", JSONB(), nullable=False))
    op.create_index("ix_agent_runs_live_session_id", "agent_runs", ["live_session_id"])


def downgrade():
    op.drop_index("ix_agent_runs_live_session_id", table_name="agent_runs")
    op.drop_table("agent_runs")
