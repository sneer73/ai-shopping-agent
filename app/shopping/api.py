import calendar
import hmac
from datetime import datetime, timezone
from fastapi import APIRouter, Header, HTTPException, Query, Request
from sqlalchemy import and_, func, select
from sqlalchemy.orm import selectinload

from app.db.session import create_session_factory
from app.shopping.auth_api import _session_payload
from app.shopping.models import ShoppingOrder, ShoppingOrderItem
from app.shopping.oauth_config import get_connect_key
from app.shopping.schemas import DEFAULT_SOURCES, ShoppingPolicy

router = APIRouter(prefix="/api/shopping", tags=["shopping"])


def _months_ago(value: datetime, months: int) -> datetime:
    month_index = value.year * 12 + value.month - 1 - months
    year, month_zero_based = divmod(month_index, 12)
    month = month_zero_based + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


@router.get("/config", response_model=ShoppingPolicy)
def shopping_config() -> ShoppingPolicy:
    """Expose the effective, read-only Shopping Agent policy."""
    return ShoppingPolicy(sources=tuple(DEFAULT_SOURCES))


@router.get("/history/search")
def search_purchase_history(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    history_lookback_months: int | None = Query(default=24, ge=1, le=240),
    limit: int = Query(default=50, ge=1, le=100),
):
    """Search previously imported order items for the signed-in user."""
    if not _session_payload(request):
        raise HTTPException(status_code=401, detail="Not authenticated")

    terms = [term for term in q.strip().split() if term]
    if not terms:
        raise HTTPException(status_code=422, detail="Search query is empty")

    filters = [ShoppingOrderItem.title.ilike(f"%{term}%") for term in terms]
    statement = (
        select(ShoppingOrderItem, ShoppingOrder)
        .join(ShoppingOrder, ShoppingOrder.id == ShoppingOrderItem.order_id)
        .where(and_(*filters))
        .order_by(ShoppingOrder.ordered_at.desc().nullslast(), ShoppingOrder.id.desc())
        .limit(limit)
    )
    if history_lookback_months is not None:
        cutoff = _months_ago(datetime.now(timezone.utc), history_lookback_months)
        statement = statement.where(
            (ShoppingOrder.ordered_at.is_(None)) | (ShoppingOrder.ordered_at >= cutoff)
        )

    session_factory = create_session_factory()
    with session_factory() as session:
        rows = session.execute(statement).all()
        return {
            "query": q,
            "history_lookback_months": history_lookback_months,
            "total": len(rows),
            "matches": [
                {
                    "item_id": item.id,
                    "title": item.title,
                    "quantity": str(item.quantity),
                    "unit_price": str(item.unit_price) if item.unit_price is not None else None,
                    "line_total": str(item.line_total) if item.line_total is not None else None,
                    "currency": order.currency,
                    "condition": item.condition,
                    "product_url": item.product_url,
                    "ean_gtin": item.ean_gtin,
                    "manufacturer": item.manufacturer,
                    "brand": item.brand,
                    "variant": item.variant,
                    "package_size": item.package_size,
                    "normalized_title": item.normalized_title,
                    "order_id": order.id,
                    "ordered_at": order.ordered_at.isoformat() if order.ordered_at else None,
                    "seller_name": order.seller_name,
                    "order_status": order.status,
                }
                for item, order in rows
            ],
        }


@router.get("/orders")
def shopping_orders(
    x_shopping_connect_key: str = Header(default="", alias="X-Shopping-Connect-Key"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    """Return stored orders and line items; this endpoint never writes to the database."""
    if not hmac.compare_digest(x_shopping_connect_key, get_connect_key()):
        raise HTTPException(status_code=401, detail="Unauthorized")

    session_factory = create_session_factory()
    with session_factory() as session:
        total = session.scalar(select(func.count()).select_from(ShoppingOrder)) or 0
        statement = (
            select(ShoppingOrder)
            .options(selectinload(ShoppingOrder.items))
            .order_by(ShoppingOrder.ordered_at.desc().nullslast(), ShoppingOrder.id.desc())
            .offset(offset)
            .limit(limit)
        )
        orders = session.scalars(statement).all()

        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "orders": [
                {
                    "id": order.id,
                    "source_connection_id": order.source_connection_id,
                    "source_order_id": order.source_order_id,
                    "ordered_at": order.ordered_at.isoformat() if order.ordered_at else None,
                    "seller_name": order.seller_name,
                    "currency": order.currency,
                    "total_amount": str(order.total_amount) if order.total_amount is not None else None,
                    "unallocated_amount": str(order.unallocated_amount) if order.unallocated_amount is not None else None,
                    "status": order.status,
                    "needs_review": order.needs_review,
                    "items": [
                        {
                            "id": item.id,
                            "title": item.title,
                            "quantity": str(item.quantity),
                            "unit_price": str(item.unit_price) if item.unit_price is not None else None,
                            "line_total": str(item.line_total) if item.line_total is not None else None,
                            "product_url": item.product_url,
                            "condition": item.condition,
                            "ean_gtin": item.ean_gtin,
                            "manufacturer": item.manufacturer,
                            "brand": item.brand,
                            "variant": item.variant,
                            "package_size": item.package_size,
                            "normalized_title": item.normalized_title,
                        }
                        for item in order.items
                    ],
                }
                for order in orders
            ],
        }
