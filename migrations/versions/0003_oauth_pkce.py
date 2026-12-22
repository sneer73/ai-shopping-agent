"""Persist PKCE verifier for Gmail OAuth callbacks."""
from alembic import op
import sqlalchemy as sa

revision = "0003_oauth_pkce"
down_revision = "0002_oauth_states"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "shopping_oauth_states",
        sa.Column("code_verifier", sa.String(length=128), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("shopping_oauth_states", "code_verifier")
