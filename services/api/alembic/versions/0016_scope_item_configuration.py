"""Store engineer-authored structured automation configuration on scope items."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0016_scope_item_configuration"
down_revision = "0015_scope_run_kind"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("scope_items", sa.Column("configuration", postgresql.JSONB(), nullable=False, server_default="{}"))


def downgrade():
    op.drop_column("scope_items", "configuration")
