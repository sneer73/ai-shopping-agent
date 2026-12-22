"""Create isolated purchase-history tables."""
from alembic import op
import sqlalchemy as sa

revision = "0001_purchase_history"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("shopping_source_connections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("external_account_id", sa.String(255)),
        sa.Column("account_label", sa.String(255)),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("granted_scopes", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("token_secret_ref", sa.String(512)),
        sa.Column("sync_cursor", sa.JSON()),
        sa.Column("connected_at", sa.DateTime(timezone=True)),
        sa.Column("last_synced_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("provider", "external_account_id", name="uq_shopping_source_account"),
        sa.CheckConstraint("provider IN ('gmail', 'allegro', 'manual')", name="ck_shopping_source_provider"),
        sa.CheckConstraint("status IN ('pending', 'connected', 'reauthorization_required', 'revoked', 'error')", name="ck_shopping_source_status"))
    op.create_table("shopping_orders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_connection_id", sa.Integer(), sa.ForeignKey("shopping_source_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_order_id", sa.String(255)),
        sa.Column("deduplication_key", sa.String(128), nullable=False),
        sa.Column("ordered_at", sa.DateTime(timezone=True)),
        sa.Column("seller_name", sa.String(255)),
        sa.Column("currency", sa.String(3), nullable=False, server_default="PLN"),
        sa.Column("total_amount", sa.Numeric(14, 2)),
        sa.Column("status", sa.String(32), nullable=False, server_default="unknown"),
        sa.Column("extraction_confidence", sa.Numeric(5, 4)),
        sa.Column("needs_review", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("source_connection_id", "source_order_id", name="uq_shopping_order_source_id"),
        sa.UniqueConstraint("source_connection_id", "deduplication_key", name="uq_shopping_order_dedup_key"),
        sa.CheckConstraint("length(currency) = 3", name="ck_shopping_order_currency"),
        sa.CheckConstraint("status IN ('unknown', 'placed', 'paid', 'processing', 'shipped', 'delivered', 'cancelled', 'returned')", name="ck_shopping_order_status"))
    op.create_index("ix_shopping_orders_ordered_at", "shopping_orders", ["ordered_at"])
    op.create_table("shopping_order_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("shopping_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_item_id", sa.String(255)), sa.Column("title", sa.String(1000), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False, server_default="1"),
        sa.Column("unit_price", sa.Numeric(14, 2)), sa.Column("line_total", sa.Numeric(14, 2)),
        sa.Column("product_url", sa.Text()),
        sa.CheckConstraint("quantity > 0", name="ck_shopping_item_quantity_positive"),
        sa.CheckConstraint("unit_price IS NULL OR unit_price >= 0", name="ck_shopping_item_unit_price_nonnegative"),
        sa.CheckConstraint("line_total IS NULL OR line_total >= 0", name="ck_shopping_item_line_total_nonnegative"))
    op.create_table("shopping_order_costs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("shopping_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cost_type", sa.String(32), nullable=False), sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False), sa.Column("description", sa.String(500)),
        sa.CheckConstraint("amount >= 0", name="ck_shopping_cost_amount_nonnegative"),
        sa.CheckConstraint("cost_type IN ('delivery', 'mandatory_fee', 'discount', 'tax', 'other')", name="ck_shopping_cost_type"))
    op.create_table("shopping_order_evidence",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("shopping_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_connection_id", sa.Integer(), sa.ForeignKey("shopping_source_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("evidence_type", sa.String(32), nullable=False), sa.Column("external_reference", sa.String(512), nullable=False),
        sa.Column("source_url", sa.Text()), sa.Column("message_date", sa.DateTime(timezone=True)),
        sa.Column("content_fingerprint", sa.String(128)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("source_connection_id", "external_reference", name="uq_shopping_evidence_source_ref"),
        sa.CheckConstraint("evidence_type IN ('gmail_message', 'allegro_order', 'user_upload', 'manual')", name="ck_shopping_evidence_type"))
    op.create_table("shopping_import_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_connection_id", sa.Integer(), sa.ForeignKey("shopping_source_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="running"),
        sa.Column("lookback_months", sa.Integer(), server_default="24"),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("messages_scanned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("orders_created", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("orders_updated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("messages_skipped", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("safe_error_code", sa.String(64)),
        sa.CheckConstraint("status IN ('running', 'completed', 'partial', 'failed', 'cancelled')", name="ck_shopping_import_status"))


def downgrade() -> None:
    op.drop_table("shopping_import_runs")
    op.drop_table("shopping_order_evidence")
    op.drop_table("shopping_order_costs")
    op.drop_table("shopping_order_items")
    op.drop_index("ix_shopping_orders_ordered_at", table_name="shopping_orders")
    op.drop_table("shopping_orders")
    op.drop_table("shopping_source_connections")
