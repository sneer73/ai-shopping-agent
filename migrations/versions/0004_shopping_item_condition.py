"""Add condition to shopping order items.

Revision ID: 0004_shopping_item_condition
Revises: 0003_oauth_pkce
"""
from alembic import op
import sqlalchemy as sa


revision = "0004_shopping_item_condition"
down_revision = "0003_oauth_pkce"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "shopping_order_items",
        sa.Column(
            "condition",
            sa.String(length=16),
            server_default="unknown",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_shopping_item_condition",
        "shopping_order_items",
        "condition IN ('new', 'used', 'unknown')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_shopping_item_condition",
        "shopping_order_items",
        type_="check",
    )
    op.drop_column("shopping_order_items", "condition")
