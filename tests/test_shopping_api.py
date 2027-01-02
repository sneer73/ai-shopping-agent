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



def test_grouped_search_runs_pepper_rss_only_when_selected(monkeypatch):
    monkeypatch.setattr(shopping_api, "_session_payload", lambda request: {"google_sub": "google-user"})
    monkeypatch.setattr(
        shopping_api,
        "search_purchase_history",
        lambda *args, **kwargs: {"matches": [], "total": 0},
    )
    called = {}

    def fake_pepper_search(query, *, limit):
        called["query"] = query
        called["limit"] = limit
        return [{
            "title": "Kawa ziarnista Lavazza 1 kg",
            "description": "Dobra cena",
            "link": "https://www.pepper.pl/promocje/kawa-123",
            "match_quality": "unknown",
        }]

    monkeypatch.setattr(shopping_api, "search_pepper_rss", fake_pepper_search)
    response = client.get(
        "/api/shopping/search",
        params=[("q", "kawa Lavazza"), ("sources", "pepper")],
    )

    assert response.status_code == 200
    payload = response.json()
    assert called == {"query": "kawa Lavazza", "limit": 30}
    assert payload["source_status"]["pepper"] == "searched"
    assert payload["pepper_deals"][0]["title"] == "Kawa ziarnista Lavazza 1 kg"



def test_grouped_search_uses_original_query_for_pepper_when_history_matches(monkeypatch):
    monkeypatch.setattr(shopping_api, "_session_payload", lambda request: {"google_sub": "google-user"})
    monkeypatch.setattr(
        shopping_api,
        "search_purchase_history",
        lambda *args, **kwargs: {
            "matches": [{
                "title": "SFD WPC 80 PURE 700G WHEY BIAŁKO SERWATKOWE KONCENTRAT BIAŁKA NATURAL",
                "brand": "SFD",
                "seller_name": "Example seller",
            }],
            "total": 1,
        },
    )

    class ProviderMustNotSearch:
        def search(self, query, *, limit):
            raise AssertionError("Google Shopping must not run when only Pepper is selected")

        def search_official_store(self, *args, **kwargs):
            raise AssertionError("Manufacturer search must not run when only Pepper is selected")

    monkeypatch.setattr(shopping_api, "SerpApiShoppingProvider", ProviderMustNotSearch)
    observed = {}

    def fake_pepper_search(query, *, limit):
        observed.update(query=query, limit=limit)
        return []

    monkeypatch.setattr(shopping_api, "search_pepper_rss", fake_pepper_search)
    response = client.get(
        "/api/shopping/search",
        params=[("q", "SFD WPC 80 700g"), ("sources", "pepper")],
    )

    assert response.status_code == 200
    assert observed == {"query": "SFD WPC 80 700g", "limit": 30}
    assert response.json()["source_status"]["pepper"] == "no_results"


def test_grouped_search_marks_empty_google_shopping_results(monkeypatch):
    monkeypatch.setattr(shopping_api, "_session_payload", lambda request: {"google_sub": "google-user"})
    monkeypatch.setattr(
        shopping_api,
        "search_purchase_history",
        lambda *args, **kwargs: {"matches": [], "total": 0},
    )

    class EmptyProvider:
        def search(self, query, *, limit):
            assert query == "SFD WPC 80 700g"
            assert limit == 40
            return []

    monkeypatch.setattr(shopping_api, "SerpApiShoppingProvider", EmptyProvider)
    response = client.get(
        "/api/shopping/search",
        params=[("q", "SFD WPC 80 700g"), ("sources", "other")],
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["source_status"]["other"] == "no_results"
    assert payload["shopping_offers"] == []


def test_grouped_search_keeps_other_results_when_google_shopping_is_unavailable(monkeypatch):
    monkeypatch.setattr(shopping_api, "_session_payload", lambda request: {"google_sub": "google-user"})
    monkeypatch.setattr(
        shopping_api,
        "search_purchase_history",
        lambda *args, **kwargs: {
            "matches": [{"item_id": 7, "title": "SFD WPC 80 700g", "seller_name": "Allegro"}],
            "total": 1,
        },
    )

    class BrokenProvider:
        def search(self, query, *, limit):
            raise SerpApiError("provider failure with private details")

    monkeypatch.setattr(shopping_api, "SerpApiShoppingProvider", BrokenProvider)
    response = client.get(
        "/api/shopping/search",
        params=[("q", "SFD WPC 80 700g"), ("sources", "other")],
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["source_status"]["other"] == "temporarily_unavailable"
    assert payload["shopping_offers"] == []
    assert payload["history_match_count"] == 1
    assert payload["history_matches"][0]["title"] == "SFD WPC 80 700g"
    assert "private details" not in response.text
