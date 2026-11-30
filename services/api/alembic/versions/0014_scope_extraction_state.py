"""Persist per-session transcript extraction checkpoints."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0014_scope_extract_state"
down_revision = "0013_ext_participants"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "scope_extraction_states",
        sa.Column("session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("live_sessions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("last_processed_line_id", sa.String(128)),
        sa.Column("active_run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("text_analysis_runs.id", ondelete="SET NULL")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade():
    op.drop_table("scope_extraction_states")
