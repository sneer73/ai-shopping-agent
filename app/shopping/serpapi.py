"""Read-only Google Shopping search adapter backed by SerpApi.

This module preserves uncertain commercial facts as unknown. It never infers
delivery dates, shipping prices, or mandatory fees from missing data.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse

from app.shopping.product_identity import ProductIdentity, classify_product_match
from urllib.request import Request, urlopen


SERPAPI_ENDPOINT = "https://serpapi.com/search.json"


class SerpApiError(RuntimeError):
    """Safe provider error that never includes credentials or response URLs."""


@dataclass(frozen=True)
class SerpApiOffer:
    title: str
    seller_name: str | None
    product_url: str | None
    item_price: Decimal | None
    currency: str | None
    delivery_price: Decimal | None
    delivery_text: str | None
    product_id: str | None
    match_quality: str = "unknown"
    availability: str = "unknown"
    declared_delivery_date: None = None
    mandatory_fees: None = None

    @property
    def comparable_total(self) -> None:
        # SerpApi's shopping result does not establish all mandatory fees or a
        # seller-declared delivery date. Do not rank it as a landed-cost offer.
        return None


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _pln_price(price_text: object, extracted_price: object) -> tuple[Decimal | None, str | None]:
    """Accept a numeric price only when the text explicitly identifies PLN."""
    text = str(price_text or "")
    if not re.search(r"(?:PLN|zł)", text, flags=re.IGNORECASE):
        return None, None
    amount = _decimal(extracted_price)
    if amount is None:
    match = re.search(r"(?<!\d)(\d+(?:[.,]\d+)?)\s*(kg|g|ml|l)\b", value, re.I)
        if not match:
            return None, None
        raw = match.group(1).replace(" ", "")
        if "," in raw and "." in raw:
            raw = raw.replace(".", "").replace(",", ".")
        else:
            raw = raw.replace(",", ".")
        amount = _decimal(raw)
    if amount is None or amount < 0:
        return None, None
    return amount, "PLN"


def _package_size(value: str | None) -> str | None:
    """Extract and normalize an explicit package size from a product title."""
    if not value:
        return None
    match = re.search(r"(?<!\d)(\d+(?:[.,]\d+)?)\s*(kg|g|ml|l)\b", value, re.I)
    if not match:
        return None
    amount = Decimal(match.group(1).replace(",", "."))
    unit = match.group(2).casefold()
    if unit == "kg":
        amount *= 1000
        unit = "g"
    elif unit == "l":
        amount *= 1000
        unit = "ml"
    normalized_amount = format(amount.normalize(), "f")
    return f"{normalized_amount} {unit}"


def _product_identity(title: str) -> ProductIdentity:
    return ProductIdentity(title=title, package_size=_package_size(title))


def _merchant_url(*candidates: object) -> str | None:
    """Return only a direct non-Google HTTP(S) merchant URL."""
    for candidate in candidates:
        if not isinstance(candidate, str) or not candidate.strip():
            continue
        url = candidate.strip()
        try:
            parsed = urlparse(url)
            host = (parsed.hostname or "").lower()
        except ValueError:
            continue
        if parsed.scheme not in {"http", "https"} or not host:
            continue
        labels = host.split(".")
        if "google" in labels:
            continue
        if host == "serpapi.com" or host.endswith(".serpapi.com"):
            continue
        return url
    return None


def _delivery_price(delivery_text: object) -> Decimal | None:
    """Parse only explicit free delivery or an explicit PLN shipping amount."""
    text = str(delivery_text or "").strip()
    if not text:
        return None
    if text.casefold() in {"free", "gratis", "bezpłatnie", "bezplatnie", "darmowa", "bezpłatna", "bezplatna"}:
        return Decimal("0")
    if re.search(r"(?:darmowa|bezpłatna|free)\s+(?:dostawa|delivery|shipping)", text, re.I):
        return Decimal("0")
    match = re.search(r"(?<!\d)(\d+(?:[.,]\d+)?)\s*(kg|g|ml|l)\b", value, re.I)
        r"([0-9][0-9\s.,]*)\s*(?:PLN|zł)",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    raw = match.group(1).replace(" ", "")
    if "," in raw and "." in raw:
        raw = raw.replace(".", "").replace(",", ".")
    else:
        raw = raw.replace(",", ".")
    amount = _decimal(raw)
    return amount if amount is not None and amount >= 0 else None


class SerpApiShoppingProvider:
    def __init__(
        self,
        api_key: str | None = None,
        *,
        location: str = "Warsaw, Poland",
        timeout_seconds: float = 20,
    ) -> None:
        self.api_key = api_key or os.getenv("SERPAPI_API_KEY", "")
        self.location = location
        self.timeout_seconds = timeout_seconds

    @property
    def configured(self) -> bool:
        return bool(self.api_key.strip())

    def _request_json(self, params: dict[str, str]) -> dict:
        request_params = {**params, "api_key": self.api_key}
        request = Request(
            f"{SERPAPI_ENDPOINT}?{urlencode(request_params)}",
            headers={"Accept": "application/json", "User-Agent": "Mobile-Shopper/1.0"},
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SerpApiError("SerpApi request failed") from exc

        if not isinstance(payload, dict):
            raise SerpApiError("SerpApi returned an invalid response")
        metadata = payload.get("search_metadata") or {}
        if metadata.get("status") == "Error" or payload.get("error"):
            raise SerpApiError("SerpApi reported a search error")
        return payload

    def _immersive_stores(self, page_token: str) -> list[dict]:
        payload = self._request_json({
            "engine": "google_immersive_product",
            "page_token": page_token,
            "more_stores": "true",
            "gl": "pl",
            "hl": "pl",
        })
        product_results = payload.get("product_results") or {}
        stores = product_results.get("stores") or []
        return [store for store in stores if isinstance(store, dict)]

    @staticmethod
    def _availability(details: object) -> str:
        text = " ".join(str(item) for item in details) if isinstance(details, list) else str(details or "")
        lowered = text.casefold()
        if any(term in lowered for term in ("out of stock", "unavailable", "not available", "niedostępny", "niedostepny", "brak w magazynie")):
            return "unavailable"
        if any(term in lowered for term in ("in stock", "available", "dostępny", "w magazynie")):
            return "available"
        return "unknown"

    def search(self, query: str, *, limit: int = 20) -> list[SerpApiOffer]:
        if not self.configured:
            raise SerpApiError("SerpApi is not configured")
        clean_query = query.strip()
        if not clean_query or len(clean_query) > 200:
            raise ValueError("query must contain between 1 and 200 characters")
        if not 1 <= limit <= 40:
            raise ValueError("limit must be between 1 and 40")

        payload = self._request_json({
            "engine": "google_shopping",
            "q": clean_query,
            "location": self.location,
            "gl": "pl",
            "hl": "pl",
            "google_domain": "google.pl",
        })

        results = payload.get("shopping_results") or []
        offers: list[SerpApiOffer] = []
        query_identity = _product_identity(clean_query)
        seen: dict[tuple[str, str, str], int] = {}
        detail_lookups = 0
        # Immersive lookups are deliberately capped to bound provider usage.
        max_detail_lookups = 5

        def add_offer(offer: SerpApiOffer) -> None:
            key = (
                offer.product_id or offer.title.casefold(),
                (offer.seller_name or "").casefold(),
                offer.title.casefold(),
            )
            previous_index = seen.get(key)
            if previous_index is None:
                seen[key] = len(offers)
                offers.append(offer)
                return
            previous = offers[previous_index]
            if offer.item_price is not None and (
                previous.item_price is None or offer.item_price < previous.item_price
            ):
                offers[previous_index] = offer

        for result in results[:limit]:
            if not isinstance(result, dict):
                continue
            title = str(result.get("title") or "").strip()
            if not title:
                continue
            product_id = str(result.get("product_id")) if result.get("product_id") else None
            initial_match = classify_product_match(
                query_identity, _product_identity(title)
            ).value
            page_token = result.get("immersive_product_page_token")
            stores: list[dict] = []
            if (
                initial_match in {"exact", "strong"}
                and isinstance(page_token, str)
                and page_token.strip()
                and detail_lookups < max_detail_lookups
            ):
                detail_lookups += 1
                try:
                    stores = self._immersive_stores(page_token.strip())
                except SerpApiError:
                    # Preserve the base Shopping result if optional enrichment fails.
                    stores = []

            if stores:
                for store in stores:
                    store_title = str(store.get("title") or title).strip()
                    if not store_title:
                        continue
                    match_quality = classify_product_match(
                        query_identity, _product_identity(store_title)
                    ).value
                    price, currency = _pln_price(store.get("price"), store.get("extracted_price"))
                    shipping_text = store.get("shipping")
                    delivery_price = _delivery_price(shipping_text)
                    details = store.get("details_and_offers") or []
                    if delivery_price is None:
                        for detail in details:
                            parsed_delivery = _delivery_price(detail)
                            if parsed_delivery is not None:
                                delivery_price = parsed_delivery
                                shipping_text = detail
                                break
                    add_offer(SerpApiOffer(
                        title=store_title,
                        seller_name=str(store.get("name") or "").strip() or None,
                        product_url=_merchant_url(store.get("link")),
                        item_price=price,
                        currency=currency,
                        delivery_price=delivery_price,
                        delivery_text=str(shipping_text).strip() if shipping_text else None,
                        product_id=product_id,
                        match_quality=match_quality,
                        availability=self._availability(details),
                    ))
                continue

            item_price, currency = _pln_price(
                result.get("price"), result.get("extracted_price")
            )
            delivery_text = result.get("delivery")
            seller = str(result.get("source") or "").strip() or None
            add_offer(SerpApiOffer(
                title=title,
                seller_name=seller,
                product_url=_merchant_url(result.get("link"), result.get("product_link")),
                item_price=item_price,
                currency=currency,
                delivery_price=_delivery_price(delivery_text),
                delivery_text=str(delivery_text).strip() if delivery_text else None,
                product_id=product_id,
                match_quality=initial_match,
            ))
        return offers
