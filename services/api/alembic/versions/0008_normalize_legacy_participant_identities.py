"""Make pre-device participant rows addressable by the legacy connection id."""
from alembic import op

revision = "0008_normalize_legacy_ids"
down_revision = "0007_participant_connections"
branch_labels = None
depends_on = None


def upgrade():
    # This is a lossless identifier normalization. It does not delete rows or
    # alter the authenticated user/project/session relationships.
    op.execute(
        "UPDATE live_session_participants "
        "SET identity = identity || '-legacy' "
        "WHERE device_id = 'legacy' AND identity NOT LIKE '%-legacy'"
    )


def downgrade():
    # The normalized suffix is part of the durable connection identity. A
    # downgrade must not guess which rows may have been created with a literal
    # legacy device id, so it intentionally leaves data unchanged.
    pass
