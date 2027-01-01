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
from urllib.parse import urlencode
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
        match = re.search(r"([0-9][0-9\s.,]*)\s*(?:PLN|zł)", text, flags=re.IGNORECASE)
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


def _delivery_price(delivery_text: object) -> Decimal | None:
    """Parse only explicit free delivery or an explicit PLN shipping amount."""
    text = str(delivery_text or "").strip()
    if not text:
        return None
    if re.search(r"(?:darmowa|bezpłatna|free)\s+(?:dostawa|delivery|shipping)", text, re.I):
        return Decimal("0")
    match = re.search(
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

    def search(self, query: str, *, limit: int = 20) -> list[SerpApiOffer]:
        if not self.configured:
            raise SerpApiError("SerpApi is not configured")
        clean_query = query.strip()
        if not clean_query or len(clean_query) > 200:
            raise ValueError("query must contain between 1 and 200 characters")
        if not 1 <= limit <= 40:
            raise ValueError("limit must be between 1 and 40")

        params = urlencode({
            "engine": "google_shopping",
            "q": clean_query,
            "location": self.location,
            "gl": "pl",
            "hl": "pl",
            "google_domain": "google.pl",
            "api_key": self.api_key,
        })
        request = Request(
            f"{SERPAPI_ENDPOINT}?{params}",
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

        results = payload.get("shopping_results") or []
        offers: list[SerpApiOffer] = []
        for result in results[:limit]:
            if not isinstance(result, dict):
                continue
            item_price, currency = _pln_price(
                result.get("price"), result.get("extracted_price")
            )
            delivery_text = result.get("delivery")
            offers.append(SerpApiOffer(
                title=str(result.get("title") or "").strip(),
                seller_name=str(result.get("source") or "").strip() or None,
                # Prefer the merchant URL. product_link is Google's product page,
                # so retain it only as a fallback and never fabricate a URL.
                product_url=result.get("link") or result.get("product_link"),
                item_price=item_price,
                currency=currency,
                delivery_price=_delivery_price(delivery_text),
                delivery_text=str(delivery_text).strip() if delivery_text else None,
                product_id=str(result.get("product_id")) if result.get("product_id") else None,
            ))
        return [offer for offer in offers if offer.title]
