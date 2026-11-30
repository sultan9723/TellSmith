"""Allow the needs_evidence scope item status.

A requirement whose cited evidence cannot be located in the stored transcript is
kept and flagged instead of being dropped or failing the extraction run.
"""

from alembic import op

revision = "0023_scope_item_needs_evidence"
down_revision = "0022_remove_preview_fk_cycle"
branch_labels = None
depends_on = None

OLD = "status IN ('proposed', 'locked', 'rejected')"
NEW = "status IN ('proposed', 'locked', 'rejected', 'needs_evidence')"


def upgrade() -> None:
    op.drop_constraint("ck_scope_item_status", "scope_items", type_="check")
    op.create_check_constraint("ck_scope_item_status", "scope_items", NEW)


def downgrade() -> None:
    # Flagged items become explicit rejections so the narrower constraint can hold.
    op.execute(
        "UPDATE scope_items SET status = 'rejected', rejection_reason = 'evidence_unresolved' "
        "WHERE status = 'needs_evidence'"
    )
    op.drop_constraint("ck_scope_item_status", "scope_items", type_="check")
    op.create_check_constraint("ck_scope_item_status", "scope_items", OLD)
