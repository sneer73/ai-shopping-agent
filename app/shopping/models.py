from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ShoppingSourceConnection(Base):
    __tablename__ = "shopping_source_connections"
    __table_args__ = (
        UniqueConstraint("provider", "external_account_id", name="uq_shopping_source_account"),
        CheckConstraint("provider IN ('gmail', 'allegro', 'manual')", name="ck_shopping_source_provider"),
        CheckConstraint("status IN ('pending', 'connected', 'reauthorization_required', 'revoked', 'error')", name="ck_shopping_source_status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    external_account_id: Mapped[str | None] = mapped_column(String(255))
    account_label: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    granted_scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    token_secret_ref: Mapped[str | None] = mapped_column(String(512))
    sync_cursor: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    orders: Mapped[list[ShoppingOrder]] = relationship(back_populates="source", cascade="all, delete-orphan")
    import_runs: Mapped[list[ShoppingImportRun]] = relationship(back_populates="source", cascade="all, delete-orphan")


class ShoppingOrder(Base):
    __tablename__ = "shopping_orders"
    __table_args__ = (
        UniqueConstraint("source_connection_id", "source_order_id", name="uq_shopping_order_source_id"),
        UniqueConstraint("source_connection_id", "deduplication_key", name="uq_shopping_order_dedup_key"),
        CheckConstraint("length(currency) = 3", name="ck_shopping_order_currency"),
        CheckConstraint("status IN ('unknown', 'placed', 'paid', 'processing', 'shipped', 'delivered', 'cancelled', 'returned')", name="ck_shopping_order_status"),
        Index("ix_shopping_orders_ordered_at", "ordered_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_connection_id: Mapped[int] = mapped_column(ForeignKey("shopping_source_connections.id", ondelete="CASCADE"), nullable=False)
    source_order_id: Mapped[str | None] = mapped_column(String(255))
    deduplication_key: Mapped[str] = mapped_column(String(128), nullable=False)
    ordered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    seller_name: Mapped[str | None] = mapped_column(String(255))
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="PLN")
    total_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    unallocated_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")
    extraction_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    source: Mapped[ShoppingSourceConnection] = relationship(back_populates="orders")
    items: Mapped[list[ShoppingOrderItem]] = relationship(back_populates="order", cascade="all, delete-orphan")
    costs: Mapped[list[ShoppingOrderCost]] = relationship(back_populates="order", cascade="all, delete-orphan")
    evidence: Mapped[list[ShoppingOrderEvidence]] = relationship(back_populates="order", cascade="all, delete-orphan")


class ShoppingOrderItem(Base):
    __tablename__ = "shopping_order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_shopping_item_quantity_positive"),
        CheckConstraint("unit_price IS NULL OR unit_price >= 0", name="ck_shopping_item_unit_price_nonnegative"),
        CheckConstraint("line_total IS NULL OR line_total >= 0", name="ck_shopping_item_line_total_nonnegative"),
        CheckConstraint("condition IN ('new', 'used', 'unknown')", name="ck_shopping_item_condition"),
        Index("ix_shopping_item_ean_gtin", "ean_gtin"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("shopping_orders.id", ondelete="CASCADE"), nullable=False)
    source_item_id: Mapped[str | None] = mapped_column(String(255))
    title: Mapped[str] = mapped_column(String(1000), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False, default=1)
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    line_total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    product_url: Mapped[str | None] = mapped_column(Text)
    condition: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown", server_default="unknown")
    # Optional identity attributes; NULL means the source did not provide evidence.
    ean_gtin: Mapped[str | None] = mapped_column(String(14))
    manufacturer: Mapped[str | None] = mapped_column(String(255))
    brand: Mapped[str | None] = mapped_column(String(255))
    variant: Mapped[str | None] = mapped_column(String(255))
    package_size: Mapped[str | None] = mapped_column(String(128))
    normalized_title: Mapped[str | None] = mapped_column(String(1000))
    order: Mapped[ShoppingOrder] = relationship(back_populates="items")


class ShoppingOrderCost(Base):
    __tablename__ = "shopping_order_costs"
    __table_args__ = (
        CheckConstraint("amount >= 0", name="ck_shopping_cost_amount_nonnegative"),
        CheckConstraint("cost_type IN ('delivery', 'mandatory_fee', 'discount', 'tax', 'other')", name="ck_shopping_cost_type"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("shopping_orders.id", ondelete="CASCADE"), nullable=False)
    cost_type: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    order: Mapped[ShoppingOrder] = relationship(back_populates="costs")


class ShoppingOrderEvidence(Base):
    __tablename__ = "shopping_order_evidence"
    __table_args__ = (
        UniqueConstraint("source_connection_id", "external_reference", name="uq_shopping_evidence_source_ref"),
        CheckConstraint("evidence_type IN ('gmail_message', 'allegro_order', 'user_upload', 'manual')", name="ck_shopping_evidence_type"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("shopping_orders.id", ondelete="CASCADE"), nullable=False)
    source_connection_id: Mapped[int] = mapped_column(ForeignKey("shopping_source_connections.id", ondelete="CASCADE"), nullable=False)
    evidence_type: Mapped[str] = mapped_column(String(32), nullable=False)
    external_reference: Mapped[str] = mapped_column(String(512), nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text)
    message_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    content_fingerprint: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    order: Mapped[ShoppingOrder] = relationship(back_populates="evidence")


class ShoppingImportRun(Base):
    __tablename__ = "shopping_import_runs"
    __table_args__ = (CheckConstraint("status IN ('running', 'completed', 'partial', 'failed', 'cancelled')", name="ck_shopping_import_status"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_connection_id: Mapped[int] = mapped_column(ForeignKey("shopping_source_connections.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    lookback_months: Mapped[int | None] = mapped_column(Integer, default=24)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    messages_scanned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    orders_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    orders_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    messages_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    safe_error_code: Mapped[str | None] = mapped_column(String(64))
    source: Mapped[ShoppingSourceConnection] = relationship(back_populates="import_runs")


class ShoppingOAuthState(Base):
    __tablename__ = "shopping_oauth_states"

    nonce: Mapped[str] = mapped_column(String(128), primary_key=True)
    code_verifier: Mapped[str] = mapped_column(String(128), nullable=False)
    # Optional to preserve compatibility with the separate Gmail OAuth flow.
    oidc_nonce: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ShoppingUserSession(Base):
    __tablename__ = "shopping_user_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    google_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
