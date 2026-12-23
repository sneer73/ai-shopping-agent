import hmac
from fastapi import APIRouter, Header, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.db.session import create_session_factory
from app.shopping.models import ShoppingOrder
from app.shopping.oauth_config import get_connect_key
from app.shopping.schemas import DEFAULT_SOURCES, ShoppingPolicy

router = APIRouter(prefix="/api/shopping", tags=["shopping"])


@router.get("/config", response_model=ShoppingPolicy)
def shopping_config() -> ShoppingPolicy:
    """Expose the effective, read-only Shopping Agent policy."""
    return ShoppingPolicy(sources=tuple(DEFAULT_SOURCES))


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
                        }
                        for item in order.items
                    ],
                }
                for order in orders
            ],
        }
