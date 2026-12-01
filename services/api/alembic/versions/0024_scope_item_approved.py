"""Allow the approved scope item status and record who approved it.

A locked item carries the engineer's wording; an approved item records that the
client agreed to that wording in the call. The attestation is kept on the item
itself so the approval cannot outlive the row it refers to.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0024_scope_item_approved"
down_revision = "0023_scope_item_needs_evidence"
branch_labels = None
depends_on = None

OLD = "status IN ('proposed', 'locked', 'rejected', 'needs_evidence')"
NEW = "status IN ('proposed', 'locked', 'rejected', 'needs_evidence', 'approved')"


def upgrade() -> None:
    op.drop_constraint("ck_scope_item_status", "scope_items", type_="check")
    op.create_check_constraint("ck_scope_item_status", "scope_items", NEW)
    op.add_column("scope_items", sa.Column("approved_by_user_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("scope_items", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        "fk_scope_items_approved_by_user_id_users", "scope_items", "users",
        ["approved_by_user_id"], ["id"], ondelete="SET NULL",
    )


def downgrade() -> None:
    # An approved item falls back to locked: the wording still stands, only the
    # record of the client's agreement is lost with the columns holding it.
    op.execute("UPDATE scope_items SET status = 'locked' WHERE status = 'approved'")
    op.drop_constraint("fk_scope_items_approved_by_user_id_users", "scope_items", type_="foreignkey")
    op.drop_column("scope_items", "approved_at")
    op.drop_column("scope_items", "approved_by_user_id")
    op.drop_constraint("ck_scope_item_status", "scope_items", type_="check")
    op.create_check_constraint("ck_scope_item_status", "scope_items", OLD)
