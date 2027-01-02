from decimal import Decimal
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.main import app
from app.shopping import api as shopping_api
from app.shopping.serpapi import SerpApiError

client = TestClient(app)


def test_health_is_public():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_shopping_config_returns_expected_policy():
    response = client.get("/api/shopping/config")
    assert response.status_code == 200
    payload = response.json()
    assert payload["history_lookback_months"] == 24
    assert payload["currency"] == "PLN"
    assert payload["require_known_delivery_cost"] is True
    assert set(payload["sources"]) == {"allegro", "amazon", "olx", "zalando", "producer", "ceneo", "pepper", "other"}


def test_market_offer_search_requires_login(monkeypatch):
    def unexpected_provider():
        raise AssertionError("provider must not be constructed for anonymous requests")

    monkeypatch.setattr(shopping_api, "SerpApiShoppingProvider", unexpected_provider)
    response = client.get("/api/shopping/offers/search", params={"q": "Melvit płatki jaglane"})
    assert response.status_code == 401


def test_market_offer_search_returns_conservative_offer_data(monkeypatch):
    monkeypatch.setattr(shopping_api, "_session_payload", lambda request: {"email": "buyer@example.com"})

    offer = SimpleNamespace(
        title="Melvit płatki jaglane 400 g",
        seller_name="Example Shop",
        product_url="https://shop.example/product",
        item_price=Decimal("8.49"),
        currency="PLN",
        delivery_price=None,
        delivery_text="Dostawa od 9,99 zł",
        product_id="example-product-id",
        match_quality="strong",
        availability="unknown",
        declared_delivery_date=None,
        mandatory_fees=None,
        comparable_total=None,
    )

    class FakeProvider:
        def search(self, query, *, limit):
            assert query == "Melvit płatki jaglane"
            assert limit == 10
            return [offer]

    monkeypatch.setattr(shopping_api, "SerpApiShoppingProvider", FakeProvider)
    response = client.get(
        "/api/shopping/offers/search",
        params={"q": "Melvit płatki jaglane", "limit": 10},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"] == "google_shopping"
    assert payload["total"] == 1
    assert payload["alternatives"] == []
    assert payload["excluded_count"] == 0
    assert payload["offers"][0]["seller_name"] == "Example Shop"
    assert payload["offers"][0]["item_price"] == "8.49"
    assert payload["offers"][0]["currency"] == "PLN"
    assert payload["offers"][0]["delivery_price"] is None
    assert payload["offers"][0]["availability"] == "unknown"
    assert payload["offers"][0]["comparable_total"] is None


def test_market_offer_search_hides_provider_errors(monkeypatch):
    monkeypatch.setattr(shopping_api, "_session_payload", lambda request: {"email": "buyer@example.com"})

    class BrokenProvider:
        def search(self, query, *, limit):
            raise SerpApiError("provider failed with sensitive details")

    monkeypatch.setattr(shopping_api, "SerpApiShoppingProvider", BrokenProvider)
    response = client.get("/api/shopping/offers/search", params={"q": "test"})

    assert response.status_code == 502
    assert response.json()["detail"] == "Shopping search provider failed"
    assert "sensitive" not in response.text
