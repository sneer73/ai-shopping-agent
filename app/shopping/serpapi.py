"""Read-only Google Shopping search adapter backed by SerpApi.

This module preserves uncertain commercial facts as unknown. It never infers
delivery dates, shipping prices, or mandatory fees from missing data.
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse

from app.shopping.product_identity import ProductIdentity, classify_product_match
from urllib.request import Request, urlopen


SERPAPI_ENDPOINT = "https://serpapi.com/search.json"
logger = logging.getLogger(__name__)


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
        match = re.search(
            r"([0-9][0-9\s.,]*)\s*(?:PLN|zł)",
            text,
            flags=re.IGNORECASE,
        )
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

    def _request_json(self, params: dict[str, str]) -> dict:
        request_params = {**params, "api_key": self.api_key}
        request = Request(
            f"{SERPAPI_ENDPOINT}?{urlencode(request_params)}",
            headers={"Accept": "application/json", "User-Agent": "Mobile-Shopper/1.0"},
        )
        engine = params.get("engine", "unknown")
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            # Never log the exception text: it may contain the API key in its URL.
            logger.warning(
                "SerpApi HTTP failure: engine=%s status=%s",
                engine,
                exc.code,
            )
            raise SerpApiError("SerpApi request failed") from exc
        except URLError as exc:
            # Log only the reason's type, not its value or request URL.
            logger.warning(
                "SerpApi connection failure: engine=%s reason_type=%s",
                engine,
                type(exc.reason).__name__,
            )
            raise SerpApiError("SerpApi request failed") from exc
        except (TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            logger.warning(
                "SerpApi response failure: engine=%s error_type=%s",
                engine,
                type(exc).__name__,
            )
            raise SerpApiError("SerpApi request failed") from exc

        if not isinstance(payload, dict):
            logger.warning("SerpApi invalid response type: engine=%s", engine)
            raise SerpApiError("SerpApi returned an invalid response")
        metadata = payload.get("search_metadata") or {}
        if metadata.get("status") == "Error" or payload.get("error"):
            # Classify the provider response without logging its raw text:
            # error payloads can contain request details or other sensitive data.
            provider_text = str(payload.get("error") or metadata.get("status_message") or "").casefold()
            if any(term in provider_text for term in ("api key", "unauthorized", "authentication", "invalid key")):
                error_class = "authentication"
            elif any(term in provider_text for term in ("quota", "limit exceeded", "out of searches", "plan")):
                error_class = "quota_or_plan"
            elif any(term in provider_text for term in ("unsupported", "not supported", "invalid engine")):
                error_class = "unsupported_engine"
            elif any(term in provider_text for term in ("invalid parameter", "missing parameter", "invalid query")):
                error_class = "invalid_request"
            elif any(term in provider_text for term in ("no results", "did not return any results", "hasn't returned", "has not returned")):
                error_class = "no_results"
            else:
                error_class = "unknown"
            if engine == "google" and error_class == "no_results":
                logger.info("SerpApi organic search returned no results: engine=%s", engine)
                return {"organic_results": []}
            logger.warning(
                "SerpApi provider error: engine=%s error_class=%s",
                engine,
                error_class,
            )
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


    @staticmethod
    def _organic_domain(result: dict) -> str | None:
        url = result.get("link")
        if not isinstance(url, str):
            return None
        try:
            host = (urlparse(url).hostname or "").lower()
        except ValueError:
            return None
        blocked = ("google.", "youtube.", "facebook.", "instagram.", "allegro.", "amazon.", "ceneo.", "erli.")
        if not host or any(host == item.rstrip(".") or host.endswith("." + item.rstrip(".")) for item in blocked):
            return None
        return host[4:] if host.startswith("www.") else host

    @staticmethod
    def _product_page_data(url: str) -> tuple[str | None, Decimal | None, str | None]:
        """Read public Product JSON-LD metadata without bypassing site controls."""
        try:
            request = Request(url, headers={"User-Agent": "Mobile-Shopper/1.0", "Accept": "text/html"})
            with urlopen(request, timeout=12) as response:
                html = response.read(1_500_000).decode("utf-8", errors="replace")
        except (HTTPError, URLError, TimeoutError, OSError, UnicodeDecodeError):
            return None, None, None
        scripts = re.findall(
            r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
            html, flags=re.I | re.S,
        )

        def walk(value):
            if isinstance(value, dict):
                kind = value.get("@type")
                kinds = kind if isinstance(kind, list) else [kind]
                if any(str(item).casefold() == "product" for item in kinds):
                    yield value
                for child in value.values():
                    yield from walk(child)
            elif isinstance(value, list):
                for child in value:
                    yield from walk(child)

        for script in scripts:
            try:
                payload = json.loads(script.strip())
            except (json.JSONDecodeError, TypeError):
                continue
            for product in walk(payload):
                title = str(product.get("name") or "").strip() or None
                offers = product.get("offers") or {}
                if isinstance(offers, list):
                    offers = offers[0] if offers else {}
                if not isinstance(offers, dict):
                    offers = {}
                price = _decimal(offers.get("price") or offers.get("lowPrice"))
                currency = str(offers.get("priceCurrency") or "").upper() or None
                if currency != "PLN":
                    price = None
                availability_text = str(offers.get("availability") or "").casefold()
                availability = (
                    "available" if "instock" in availability_text
                    else "unavailable" if any(x in availability_text for x in ("outofstock", "soldout", "discontinued"))
                    else None
                )
                return title, price, availability
        return None, None, None

    def search_official_store(
        self,
        product_title: str,
        *,
        brand: str | None = None,
        candidate_domains: list[str] | None = None,
    ) -> tuple[str, list[SerpApiOffer]]:
        """Discover a brand's official domain through Google, then search only that domain."""
        clean_title = product_title.strip()
        clean_brand = (brand or "").strip()
        if not clean_title:
            return "not_found", []
        brand_query = clean_brand or clean_title.split()[0]
        discovery = self._request_json({
            "engine": "google",
            "q": f'"{brand_query}" official store official website',
            "gl": "pl", "hl": "pl", "google_domain": "google.pl",
            "num": "10",
        })
        candidates = discovery.get("organic_results") or []
        official_domain = None
        # A Shopping merchant is only a lead, not proof of official status.
        # Accept it only when its hostname itself contains the brand token.
        for candidate in candidate_domains or []:
            domain = candidate.casefold().removeprefix("www.")
            domain_key = "".join(ch for ch in domain if ch.isalnum())
            brand_key = "".join(ch for ch in brand_query.casefold() if ch.isalnum())
            if domain and brand_key and brand_key in domain_key:
                official_domain = domain
                break
        for result in candidates:
            if official_domain:
                break
            if not isinstance(result, dict):
                continue
            domain = self._organic_domain(result)
            if not domain:
                continue
            title_and_snippet = " ".join(
                str(result.get(key) or "") for key in ("title", "snippet")
            ).casefold()
            brand_key = brand_query.casefold()
            if brand_key not in domain.casefold() and brand_key not in title_and_snippet:
                continue
            # The discovery query already explicitly asks for the brand's
            # official store. Requiring Google to repeat "official" in the
            # title/snippet is brittle: the first result can be the real
            # manufacturer domain without that wording.
            official_domain = domain
            break
        if not official_domain:
            return "not_verified", []

        # Search with compact product terms rather than the complete
        # historical order title, which often contains marketplace wording.
        generic_terms = {
            "odzywka", "bialkowa", "bialko", "protein", "whey",
            "koncentrat", "serwatkowe", "naturalny", "natural",
            "produkt", "sklep", "smak",
        }
        title_terms = re.findall(r"[a-z0-9]+", clean_title.casefold())
        brand_terms = re.findall(r"[a-z0-9]+", brand_query.casefold())
        search_terms = list(dict.fromkeys(
            brand_terms + [
                term for term in title_terms
                if term not in generic_terms and term not in brand_terms
            ]
        ))[:8]
        product_query = " ".join(search_terms) or clean_title
        product_search = self._request_json({
            "engine": "google",
            "q": f"site:{official_domain} {product_query}",
            "gl": "pl", "hl": "pl", "google_domain": "google.pl",
            "num": "10",
        })
        results = product_search.get("organic_results") or []
        offers: list[SerpApiOffer] = []
        for result in results[:5]:
            if not isinstance(result, dict):
                continue
            link = result.get("link")
            domain = self._organic_domain(result)
            if not isinstance(link, str) or domain != official_domain:
                continue
            title = str(result.get("title") or "").strip()
            snippet = str(result.get("snippet") or "")
            if not title:
                continue
            page_title, page_price, page_availability = self._product_page_data(link)
            final_title = page_title or title
            quality = classify_product_match(
                _product_identity(clean_title), _product_identity(final_title)
            ).value
            # The result is already restricted to the verified official
            # domain. Preserve uncertain title matches and let the UI label
            # them for review instead of dropping them here.
            price = page_price
            if price is None:
                match = re.search(r"([0-9][0-9\s.,]*)\s*(?:PLN|zł)", snippet, re.I)
                if match:
                    raw = match.group(1).replace(" ", "")
                    raw = raw.replace(".", "").replace(",", ".") if "," in raw else raw
                    parsed = _decimal(raw)
                    price = parsed if parsed is not None and parsed >= 0 else None
            offers.append(SerpApiOffer(
                title=final_title, seller_name=brand_query,
                product_url=link, item_price=price,
                currency="PLN" if price is not None else None,
                delivery_price=None, delivery_text=None,
                product_id=None, match_quality=quality,
                availability=page_availability or "unknown",
            ))
        return ("found" if offers else "not_found"), offers
