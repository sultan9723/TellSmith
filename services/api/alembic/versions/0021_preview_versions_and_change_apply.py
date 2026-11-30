"""Version generated previews and support engineer-applied changes."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0021_preview_versions"
down_revision = "0020_generated_app_previews"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("uq_automation_app_preview_build", "automation_app_previews", type_="unique")
    op.add_column("automation_app_previews", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("automation_app_previews", sa.Column("parent_preview_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("automation_app_previews", sa.Column("change_request_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("automation_app_previews", sa.Column("specification", postgresql.JSONB(), nullable=False, server_default="{}"))
    op.create_foreign_key("fk_app_preview_parent", "automation_app_previews", "automation_app_previews", ["parent_preview_id"], ["id"], ondelete="RESTRICT")
    op.create_foreign_key("fk_app_preview_change_request", "automation_app_previews", "automation_preview_change_requests", ["change_request_id"], ["id"], ondelete="SET NULL")
    op.create_unique_constraint("uq_automation_app_preview_build_version", "automation_app_previews", ["build_id", "version"])
    op.add_column("automation_preview_change_requests", sa.Column("reviewed_by_user_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("automation_preview_change_requests", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("automation_preview_change_requests", sa.Column("applied_preview_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key("fk_preview_change_reviewer", "automation_preview_change_requests", "users", ["reviewed_by_user_id"], ["id"], ondelete="RESTRICT")
    op.create_foreign_key("fk_preview_change_applied_preview", "automation_preview_change_requests", "automation_app_previews", ["applied_preview_id"], ["id"], ondelete="SET NULL")
    op.drop_constraint("ck_automation_preview_change_status", "automation_preview_change_requests", type_="check")
    op.create_check_constraint("ck_automation_preview_change_status", "automation_preview_change_requests", "status IN ('open', 'reviewed', 'applied', 'rejected')")


def downgrade():
    op.drop_constraint("ck_automation_preview_change_status", "automation_preview_change_requests", type_="check")
    op.create_check_constraint("ck_automation_preview_change_status", "automation_preview_change_requests", "status IN ('open', 'reviewed')")
    op.drop_constraint("fk_preview_change_applied_preview", "automation_preview_change_requests", type_="foreignkey")
    op.drop_constraint("fk_preview_change_reviewer", "automation_preview_change_requests", type_="foreignkey")
    op.drop_column("automation_preview_change_requests", "applied_preview_id")
    op.drop_column("automation_preview_change_requests", "reviewed_at")
    op.drop_column("automation_preview_change_requests", "reviewed_by_user_id")
    op.drop_constraint("uq_automation_app_preview_build_version", "automation_app_previews", type_="unique")
    op.drop_constraint("fk_app_preview_change_request", "automation_app_previews", type_="foreignkey")
    op.drop_constraint("fk_app_preview_parent", "automation_app_previews", type_="foreignkey")
    op.drop_column("automation_app_previews", "specification")
    op.drop_column("automation_app_previews", "change_request_id")
    op.drop_column("automation_app_previews", "parent_preview_id")
    op.drop_column("automation_app_previews", "version")
    op.create_unique_constraint("uq_automation_app_preview_build", "automation_app_previews", ["build_id"])
