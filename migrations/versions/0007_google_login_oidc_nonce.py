"""Persist OIDC nonce for Google sign-in state.

Revision ID: 0007_google_login_oidc_nonce
Revises: 0006_google_user_sessions
"""
from alembic import op
import sqlalchemy as sa


revision = "0007_google_login_oidc_nonce"
down_revision = "0006_google_user_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "shopping_oauth_states",
        sa.Column("oidc_nonce", sa.String(length=128), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("shopping_oauth_states", "oidc_nonce")
