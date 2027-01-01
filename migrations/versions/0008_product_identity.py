"""Add optional structured product identity fields to order items.

Revision ID: 0008_product_identity
Revises: 0007_google_login_oidc_nonce
"""
from alembic import op
import sqlalchemy as sa


revision = "0008_product_identity"
down_revision = "0007_google_login_oidc_nonce"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("shopping_order_items", sa.Column("ean_gtin", sa.String(length=14), nullable=True))
    op.add_column("shopping_order_items", sa.Column("manufacturer", sa.String(length=255), nullable=True))
    op.add_column("shopping_order_items", sa.Column("brand", sa.String(length=255), nullable=True))
    op.add_column("shopping_order_items", sa.Column("variant", sa.String(length=255), nullable=True))
    op.add_column("shopping_order_items", sa.Column("package_size", sa.String(length=128), nullable=True))
    op.add_column("shopping_order_items", sa.Column("normalized_title", sa.String(length=1000), nullable=True))
    op.create_index("ix_shopping_item_ean_gtin", "shopping_order_items", ["ean_gtin"])


def downgrade() -> None:
    op.drop_index("ix_shopping_item_ean_gtin", table_name="shopping_order_items")
    op.drop_column("shopping_order_items", "normalized_title")
    op.drop_column("shopping_order_items", "package_size")
    op.drop_column("shopping_order_items", "variant")
    op.drop_column("shopping_order_items", "brand")
    op.drop_column("shopping_order_items", "manufacturer")
    op.drop_column("shopping_order_items", "ean_gtin")
