"""Allow multiple authenticated devices in one LiveKit room."""
from alembic import op
import sqlalchemy as sa

revision = "0007_participant_connections"
down_revision = "0006_agent_runs"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("live_session_participants", sa.Column("device_id", sa.String(64), nullable=False, server_default="legacy"))
    op.drop_constraint("uq_live_session_participant", "live_session_participants", type_="unique")
    op.create_unique_constraint("uq_live_session_participant_identity", "live_session_participants", ["live_session_id", "identity"])


def downgrade():
    op.drop_constraint("uq_live_session_participant_identity", "live_session_participants", type_="unique")
    op.create_unique_constraint("uq_live_session_participant", "live_session_participants", ["live_session_id", "user_id"])
    op.drop_column("live_session_participants", "device_id")
