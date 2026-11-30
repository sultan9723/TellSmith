"""Record safe automation build execution mode and agent evidence."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0018_build_agent_observability"
down_revision = "0017_automation_builds"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("automation_builds", sa.Column("execution_mode", sa.String(16), nullable=True))
    op.add_column("automation_builds", sa.Column("agent_observability", postgresql.JSONB(), nullable=False, server_default="{}"))


def downgrade():
    op.drop_column("automation_builds", "agent_observability")
    op.drop_column("automation_builds", "execution_mode")
