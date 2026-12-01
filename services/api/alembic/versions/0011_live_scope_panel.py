"""Add transcript evidence and live scope items."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0011_live_scope_panel"
down_revision = "0010_text_analysis_runs"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("live_sessions", sa.Column("engineer_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT")))
    op.add_column("live_sessions", sa.Column("engineer_participant_id", postgresql.UUID(as_uuid=True)))
    op.create_table(
        "transcript_lines",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("live_session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("live_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("line_id", sa.String(128), nullable=False),
        sa.Column("speaker_participant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("live_session_participants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("speaker_identity", sa.String(128), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(64), nullable=False, server_default="server"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("live_session_id", "line_id", name="uq_transcript_session_line"),
    )
    op.create_index("ix_transcript_lines_live_session_id", "transcript_lines", ["live_session_id"])
    op.create_table(
        "scope_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("live_session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("live_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False, server_default="proposal"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="proposed"),
        sa.Column("dedupe_key", sa.String(128), nullable=False),
        sa.Column("evidence", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("supersedes_item_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("scope_items.id", ondelete="SET NULL")),
        sa.Column("rejection_reason", sa.String(128)),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("locked_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("locked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("live_session_id", "dedupe_key", name="uq_scope_item_dedupe"),
        sa.CheckConstraint("status IN ('proposed', 'locked', 'rejected')", name="ck_scope_item_status"),
        sa.CheckConstraint("kind IN ('problem', 'proposal', 'question')", name="ck_scope_item_kind"),
    )
    for column in ("organization_id", "project_id", "live_session_id"):
        op.create_index(f"ix_scope_items_{column}", "scope_items", [column])


def downgrade():
    for column in ("live_session_id", "project_id", "organization_id"):
        op.drop_index(f"ix_scope_items_{column}", table_name="scope_items")
    op.drop_table("scope_items")
    op.drop_index("ix_transcript_lines_live_session_id", table_name="transcript_lines")
    op.drop_table("transcript_lines")
    op.drop_column("live_sessions", "engineer_participant_id")
    op.drop_column("live_sessions", "engineer_user_id")
