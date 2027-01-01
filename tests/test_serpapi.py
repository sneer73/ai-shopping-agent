import json
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

import pytest

from app.shopping.serpapi import (
    SerpApiError,
    SerpApiShoppingProvider,
    _delivery_price,
    _pln_price,
)


def test_pln_price_requires_explicit_currency():
    assert _pln_price("129,99 zł", 129.99) == (Decimal("129.99"), "PLN")
    assert _pln_price("129.99", 129.99) == (None, None)


def test_delivery_price_only_parses_explicit_values():
    assert _delivery_price("Darmowa dostawa") == Decimal("0")
    assert _delivery_price("Dostawa: 12,99 zł") == Decimal("12.99")
    assert _delivery_price("Dostawa w 2-3 dni") is None
    assert _delivery_price(None) is None


def test_search_maps_result_without_inventing_delivery_or_fees(monkeypatch):
    payload = {
        "search_metadata": {"status": "Success"},
        "shopping_results": [{
            "title": "Melvit płatki jaglane 400 g",
            "source": "Sklep testowy",
            "link": "https://shop.example/product",
            "price": "12,49 zł",
            "extracted_price": 12.49,
            "delivery": "Dostawa: 9,99 zł",
            "product_id": "123",
        }],
    }

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(payload).encode()

    def fake_urlopen(request, timeout):
        parsed = urlparse(request.full_url)
        params = parse_qs(parsed.query)
        assert params["engine"] == ["google_shopping"]
        assert params["gl"] == ["pl"]
        assert params["hl"] == ["pl"]
        assert params["q"] == ["Melvit płatki jaglane 400 g"]
        assert params["api_key"] == ["test-secret"]
        assert timeout == 20
        return FakeResponse()

    monkeypatch.setattr("app.shopping.serpapi.urlopen", fake_urlopen)
    offers = SerpApiShoppingProvider("test-secret").search(
        "Melvit płatki jaglane 400 g"
    )

    assert len(offers) == 1
    offer = offers[0]
    assert offer.title == "Melvit płatki jaglane 400 g"
    assert offer.seller_name == "Sklep testowy"
    assert offer.product_url == "https://shop.example/product"
    assert offer.item_price == Decimal("12.49")
    assert offer.delivery_price == Decimal("9.99")
    assert offer.declared_delivery_date is None
    assert offer.mandatory_fees is None
    assert offer.comparable_total is None


def test_search_requires_api_key():
    with pytest.raises(SerpApiError, match="not configured"):
        SerpApiShoppingProvider("").search("test")


def test_search_rejects_invalid_query_and_limit():
    provider = SerpApiShoppingProvider("test-secret")
    with pytest.raises(ValueError):
        provider.search("  ")
    with pytest.raises(ValueError):
        provider.search("test", limit=41)


def test_provider_error_does_not_expose_provider_payload(monkeypatch):
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({"error": "invalid api key test-secret"}).encode()

    monkeypatch.setattr("app.shopping.serpapi.urlopen", lambda *a, **k: FakeResponse())
    with pytest.raises(SerpApiError, match="search error") as exc:
        SerpApiShoppingProvider("test-secret").search("test")
    assert "test-secret" not in str(exc.value)
