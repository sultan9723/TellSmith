"""Add revocable opaque sessions and case-insensitive email uniqueness.

Revision ID: 0003_auth_sessions_hardening
Revises: 0002_users_memberships
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_auth_sessions_hardening"
down_revision = "0002_users_memberships"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The explicit preflight makes an unsafe historical data condition visible
    # instead of silently choosing one of two accounts that differ only by case.
    duplicates = op.get_bind().execute(sa.text("""
        SELECT lower(email) FROM users GROUP BY lower(email) HAVING count(*) > 1 LIMIT 1
    """)).scalar()
    if duplicates:
        raise RuntimeError("Cannot create case-insensitive email index: duplicate normalized email exists")

    op.create_table(
        "auth_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("verifier_hash", sa.String(64), nullable=False),
        sa.Column("csrf_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idle_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("absolute_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_auth_sessions_user_active", "auth_sessions", ["user_id", "revoked_at", "idle_expires_at"])
    op.create_index("uq_users_email_lower", "users", [sa.text("lower(email)")], unique=True)


def downgrade() -> None:
    op.drop_index("uq_users_email_lower", table_name="users")
    op.drop_index("ix_auth_sessions_user_active", table_name="auth_sessions")
    op.drop_table("auth_sessions")
