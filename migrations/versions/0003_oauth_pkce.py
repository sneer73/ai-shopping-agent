"""Persist PKCE verifier for Gmail OAuth callbacks."""
from alembic import op
import sqlalchemy as sa

revision = "0003_oauth_pkce"
down_revision = "0002_oauth_states"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Pending pre-PKCE states cannot complete safely; expire them before
    # making the verifier mandatory for all newly issued states.
    op.execute("DELETE FROM shopping_oauth_states")
    op.add_column(
        "shopping_oauth_states",
        sa.Column("code_verifier", sa.String(length=128), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("shopping_oauth_states", "code_verifier")
