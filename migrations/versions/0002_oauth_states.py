"""Add one-time OAuth state storage."""
from alembic import op
import sqlalchemy as sa

revision = "0002_oauth_states"
down_revision = "0001_purchase_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shopping_oauth_states",
        sa.Column("nonce", sa.String(128), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("shopping_oauth_states")
