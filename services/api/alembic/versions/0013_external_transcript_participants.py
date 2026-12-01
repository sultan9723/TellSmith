"""Allow explicit external participant identities for transcript scope."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0013_ext_participants"
down_revision = "0012_remove_scope_binding_cycle"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("live_sessions", sa.Column("engineer_external_participant_id", sa.String(128)))
    op.add_column("transcript_lines", sa.Column("speaker_external_participant_id", sa.String(128)))
    op.alter_column("transcript_lines", "speaker_participant_id", existing_type=postgresql.UUID(as_uuid=True), nullable=True)
    op.execute("UPDATE transcript_lines SET speaker_external_participant_id = speaker_identity WHERE speaker_external_participant_id IS NULL")
    op.alter_column("transcript_lines", "speaker_external_participant_id", existing_type=sa.String(128), nullable=False)


def downgrade():
    op.drop_column("transcript_lines", "speaker_external_participant_id")
    op.alter_column("transcript_lines", "speaker_participant_id", existing_type=postgresql.UUID(as_uuid=True), nullable=False)
    op.drop_column("live_sessions", "engineer_external_participant_id")
