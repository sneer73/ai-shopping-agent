import calendar
import hmac
from datetime import datetime, timezone
from fastapi import APIRouter, Header, HTTPException, Query, Request
from sqlalchemy import and_, func, select
from sqlalchemy.orm import selectinload

from app.db.session import create_session_factory
from app.shopping.auth_api import _session_payload
from app.shopping.models import ShoppingOrder, ShoppingOrderItem, ShoppingSourceConnection
from app.shopping.oauth_config import get_connect_key
from app.shopping.schemas import DEFAULT_SOURCES, ShoppingPolicy, ShoppingSource
from app.shopping.serpapi import SerpApiError, SerpApiShoppingProvider
from app.shopping.pepper import PepperFeedError, search_pepper_rss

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
    identity = _session_payload(request)
    if not identity:
        raise HTTPException(status_code=401, detail="Not authenticated")
    google_sub = identity.get("google_sub")
    if not google_sub:
        raise HTTPException(status_code=403, detail="Purchase history is not available for this account")

    terms = [term for term in q.strip().split() if term]
    if not terms:
        raise HTTPException(status_code=422, detail="Search query is empty")

    filters = [ShoppingOrderItem.title.ilike(f"%{term}%") for term in terms]
    statement = (
        select(ShoppingOrderItem, ShoppingOrder)
        .join(ShoppingOrder, ShoppingOrder.id == ShoppingOrderItem.order_id)
        .join(ShoppingSourceConnection, ShoppingSourceConnection.id == ShoppingOrder.source_connection_id)
        .where(
            and_(
                *filters,
                ShoppingSourceConnection.provider == "gmail",
                ShoppingSourceConnection.external_account_id == google_sub,
                ShoppingSourceConnection.status == "connected",
            )
        )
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


@router.get("/offers/search")
def search_market_offers(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    limit: int = Query(default=20, ge=1, le=40),
):
    """Search external Google Shopping offers; this endpoint is read-only."""
    if not _session_payload(request):
        raise HTTPException(status_code=401, detail="Not authenticated")

    if not q.strip():
        raise HTTPException(status_code=422, detail="Search query is empty")

    try:
        offers = SerpApiShoppingProvider().search(q, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid search request") from exc
    except SerpApiError as exc:
        # Do not expose provider response text, request URLs, or credentials.
        message = str(exc)
        status_code = 503 if message == "SerpApi is not configured" else 502
        detail = "Shopping search provider is not configured" if status_code == 503 else "Shopping search provider failed"
        raise HTTPException(status_code=status_code, detail=detail) from exc

    exact_matches = [offer for offer in offers if offer.match_quality in {"exact", "strong"}]
    alternatives = [offer for offer in offers if offer.match_quality == "similar"]
    excluded_count = len(offers) - len(exact_matches) - len(alternatives)

    def serialize_offer(offer):
        return {
                "title": offer.title,
                "seller_name": offer.seller_name,
                "product_url": offer.product_url,
                "item_price": str(offer.item_price) if offer.item_price is not None else None,
                "currency": offer.currency,
                "delivery_price": str(offer.delivery_price) if offer.delivery_price is not None else None,
                "delivery_text": offer.delivery_text,
                "product_id": offer.product_id,
                "match_quality": offer.match_quality,
                "availability": offer.availability,
                "declared_delivery_date": offer.declared_delivery_date,
                "mandatory_fees": offer.mandatory_fees,
                "comparable_total": (
                    str(offer.comparable_total) if offer.comparable_total is not None else None
                ),
            }

    return {
        "query": q.strip(),
        "provider": "google_shopping",
        "total": len(exact_matches),
        "offers": [serialize_offer(offer) for offer in exact_matches],
        "alternatives": [serialize_offer(offer) for offer in alternatives],
        "excluded_count": excluded_count,
    }




@router.get("/search")
def grouped_shopping_search(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    history_lookback_months: int | None = Query(default=24, ge=1, le=240),
    sources: list[ShoppingSource] | None = Query(default=None),
):
    """Return purchase history and offers only from explicitly enabled integrations."""
    identity = _session_payload(request)
    if not identity:
        raise HTTPException(status_code=401, detail="Not authenticated")
    if not identity.get("google_sub"):
        raise HTTPException(status_code=403, detail="Purchase history is not available for this account")
    if not q.strip():
        raise HTTPException(status_code=422, detail="Search query is empty")
    selected_sources = set(sources if sources is not None else DEFAULT_SOURCES)
    if not selected_sources:
        raise HTTPException(status_code=422, detail="Select at least one search source")

    history = search_purchase_history(
        request,
        q=q,
        history_lookback_months=history_lookback_months,
        limit=100,
    )
    last_purchase = history["matches"][0] if history["matches"] else None
    offer_query = last_purchase["title"] if last_purchase else q.strip()

    provider = SerpApiShoppingProvider()
    offers = []
    if ShoppingSource.OTHER in selected_sources:
        try:
            offers = provider.search(offer_query, limit=40)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Invalid search request") from exc
        except SerpApiError as exc:
            message = str(exc)
            status_code = 503 if message == "SerpApi is not configured" else 502
            detail = "Shopping search provider is not configured" if status_code == 503 else "Shopping search provider failed"
            raise HTTPException(status_code=status_code, detail=detail) from exc

    # Reuse direct Shopping merchant domains when the seller name and domain
    # both identify the historical brand. This gives manufacturer lookup a
    # concrete lead instead of making it rediscover the same store from scratch.
    brand = (last_purchase or {}).get("brand") or (last_purchase or {}).get("manufacturer")
    if not brand:
        first_token = offer_query.split()[0] if offer_query.split() else ""
        brand = first_token if first_token.isupper() and len(first_token) >= 2 else None
    brand_key = "".join(ch for ch in (brand or "").casefold() if ch.isalnum())
    candidate_domains = []
    if brand_key:
        for offer in offers:
            if not offer.seller_name or not offer.product_url:
                continue
            seller_key = "".join(ch for ch in offer.seller_name.casefold() if ch.isalnum())
            try:
                from urllib.parse import urlparse
                host = (urlparse(offer.product_url).hostname or "").casefold()
            except ValueError:
                continue
            host_key = "".join(ch for ch in host if ch.isalnum())
            if brand_key in seller_key and brand_key in host_key:
                candidate_domains.append(host.removeprefix("www."))
    candidate_domains = list(dict.fromkeys(candidate_domains))

    # Manufacturer discovery is an optional enrichment. A failure in this
    # secondary Google engine must never hide successful Shopping results.
    manufacturer_offers = []
    manufacturer_status = "not_selected"
    if ShoppingSource.PRODUCER in selected_sources:
        try:
            manufacturer_status, manufacturer_offers = provider.search_official_store(
                offer_query,
                brand=brand,
                candidate_domains=candidate_domains,
            )
        except (ValueError, SerpApiError):
            manufacturer_status, manufacturer_offers = "temporarily_unavailable", []

    pepper_deals = []
    pepper_status = "not_selected"
    if ShoppingSource.PEPPER in selected_sources:
        try:
            pepper_deals = search_pepper_rss(offer_query, limit=30)
            pepper_status = "searched" if pepper_deals else "no_results"
        except PepperFeedError:
            pepper_status = "temporarily_unavailable"

    def serialize_offer(offer):
        return {
            "title": offer.title,
            "seller_name": offer.seller_name,
            "product_url": offer.product_url,
            "item_price": str(offer.item_price) if offer.item_price is not None else None,
            "currency": offer.currency,
            "delivery_price": str(offer.delivery_price) if offer.delivery_price is not None else None,
            "delivery_text": offer.delivery_text,
            "product_id": offer.product_id,
            "match_quality": offer.match_quality,
            "availability": offer.availability,
            "declared_delivery_date": offer.declared_delivery_date,
            "mandatory_fees": offer.mandatory_fees,
            "comparable_total": (
                str(offer.comparable_total) if offer.comparable_total is not None else None
            ),
        }

    last_seller = (last_purchase or {}).get("seller_name")
    last_seller_key = " ".join(last_seller.casefold().split()) if last_seller else None
    last_seller_offers = [
        offer for offer in offers
        if last_seller_key
        and offer.seller_name
        and " ".join(offer.seller_name.casefold().split()) == last_seller_key
    ]
    # Keep uncertain candidates visible instead of silently dropping them.
    # "unknown" is not a claim that the product matches; the UI labels it for review.
    similar_products = [
        offer for offer in offers if offer.match_quality in {"similar", "unknown"}
    ][:3]

    return {
        "query": q.strip(),
        "offer_query": offer_query,
        "provider": "google_shopping",
        "selected_sources": [source.value for source in DEFAULT_SOURCES if source in selected_sources],
        "source_status": {
            "allegro": "not_integrated" if ShoppingSource.ALLEGRO in selected_sources else "not_selected",
            "amazon": "not_integrated" if ShoppingSource.AMAZON in selected_sources else "not_selected",
            "olx": "not_integrated" if ShoppingSource.OLX in selected_sources else "not_selected",
            "zalando": "not_integrated" if ShoppingSource.ZALANDO in selected_sources else "not_selected",
            "producer": manufacturer_status,
            "ceneo": "not_integrated" if ShoppingSource.CENEO in selected_sources else "not_selected",
            "pepper": pepper_status,
            "other": "searched" if ShoppingSource.OTHER in selected_sources else "not_selected",
        },
        "last_purchase": last_purchase,
        "history_matches": history["matches"],
        "history_match_count": history["total"],
        "last_seller_offers": [serialize_offer(offer) for offer in last_seller_offers],
        "shopping_offers": [serialize_offer(offer) for offer in offers],
        # This group is populated only after Google discovery identifies a
        # candidate official domain and the product page strongly matches.
        "manufacturer_offers": [serialize_offer(offer) for offer in manufacturer_offers],
        "manufacturer_offers_status": manufacturer_status,
        "pepper_deals": pepper_deals,
        "similar_products": [serialize_offer(offer) for offer in similar_products],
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
