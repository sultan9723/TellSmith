"""Remove the redundant reverse FK that made preview version tables cyclic."""
from alembic import op

revision = "0022_remove_preview_fk_cycle"
down_revision = "0021_preview_versions"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("fk_app_preview_change_request", "automation_app_previews", type_="foreignkey")


def downgrade():
    op.create_foreign_key("fk_app_preview_change_request", "automation_app_previews", "automation_preview_change_requests", ["change_request_id"], ["id"], ondelete="SET NULL")
