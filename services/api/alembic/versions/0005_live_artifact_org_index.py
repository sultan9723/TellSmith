"""Add organization artifact authorization index.

Revision ID: 0005_live_artifact_org_index
Revises: 0004_live_workspace
"""
from alembic import op

revision = "0005_live_artifact_org_index"
down_revision = "0004_live_workspace"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_project_artifacts_organization_id", "project_artifacts", ["organization_id"])


def downgrade() -> None:
    op.drop_index("ix_project_artifacts_organization_id", table_name="project_artifacts")
