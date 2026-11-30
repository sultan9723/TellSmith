"""Distinguish durable scope extraction runs from generic text analysis."""
from alembic import op
import sqlalchemy as sa

revision = "0015_scope_run_kind"
down_revision = "0014_scope_extract_state"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("text_analysis_runs", sa.Column("run_kind", sa.String(16), nullable=False, server_default="text"))
    op.create_check_constraint("ck_text_analysis_run_kind", "text_analysis_runs", "run_kind IN ('text', 'scope')")


def downgrade():
    op.drop_constraint("ck_text_analysis_run_kind", "text_analysis_runs", type_="check")
    op.drop_column("text_analysis_runs", "run_kind")
