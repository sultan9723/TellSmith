"""Keep explicit engineer participant binding without a reciprocal FK cycle."""
from alembic import op

revision = "0012_remove_scope_binding_cycle"
down_revision = "0011_live_scope_panel"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("live_sessions_engineer_participant_id_fkey", "live_sessions", type_="foreignkey")


def downgrade():
    op.create_foreign_key(
        "live_sessions_engineer_participant_id_fkey",
        "live_sessions",
        "live_session_participants",
        ["engineer_participant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
