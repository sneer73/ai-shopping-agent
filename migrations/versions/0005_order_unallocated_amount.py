"""Store unallocated order amount separately.

Revision ID: 0005_order_unallocated_amount
Revises: 0004_shopping_item_condition
"""
from alembic import op
import sqlalchemy as sa


revision = "0005_order_unallocated_amount"
down_revision = "0004_shopping_item_condition"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "shopping_orders",
        sa.Column("unallocated_amount", sa.Numeric(14, 2), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("shopping_orders", "unallocated_amount")
