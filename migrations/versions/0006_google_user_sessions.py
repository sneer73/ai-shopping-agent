"""Persist opaque Google sign-in sessions for the shopping PWA.

Revision ID: 0006_google_user_sessions
Revises: 0005_order_unallocated_amount
"""
from alembic import op
import sqlalchemy as sa


revision = "0006_google_user_sessions"
down_revision = "0005_order_unallocated_amount"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shopping_user_sessions",
        sa.Column("token_hash", sa.String(length=64), primary_key=True),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("google_sub", sa.String(length=255), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_shopping_user_sessions_email", "shopping_user_sessions", ["email"])
    op.create_index("ix_shopping_user_sessions_expires_at", "shopping_user_sessions", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_shopping_user_sessions_expires_at", table_name="shopping_user_sessions")
    op.drop_index("ix_shopping_user_sessions_email", table_name="shopping_user_sessions")
    op.drop_table("shopping_user_sessions")
