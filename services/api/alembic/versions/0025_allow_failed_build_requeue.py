"""Allow a fresh build record after a failed automation build.

Failed builds remain immutable history. The API serializes submissions per
session and deduplicates active/completed requests, so the old scope-hash
unique constraint is no longer compatible with a new queued build for the
same locked scope.
"""

from alembic import op


revision = "0025_allow_failed_build_requeue"
down_revision = "0024_scope_item_approved"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("uq_automation_build_session_scope", "automation_builds", type_="unique")


def downgrade() -> None:
    op.create_unique_constraint("uq_automation_build_session_scope", "automation_builds", ["live_session_id", "scope_hash"])
