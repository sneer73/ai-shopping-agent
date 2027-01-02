import json
import logging
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

import pytest

from app.shopping.serpapi import (
    SerpApiError,
    SerpApiShoppingProvider,
    _delivery_price,
    _pln_price,
    _package_size,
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
    assert offer.match_quality == "strong"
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



def test_search_rejects_google_product_page_as_merchant_url_and_deduplicates(monkeypatch):
    payload = {"shopping_results": [
        {"title": "Melvit płatki jaglane 500 g", "source": "Allegro",
         "product_link": "https://www.google.pl/search?ibp=oshop", "price": "7,34 zł",
         "extracted_price": 7.34, "product_id": "same"},
        {"title": "Melvit płatki jaglane 500 g", "source": "Allegro",
         "product_link": "https://www.google.pl/search?ibp=oshop", "price": "6,99 zł",
         "extracted_price": 6.99, "product_id": "same"},
        {"title": "Melvit płatki owsiane", "source": "Shop",
         "link": "https://shop.example/oats", "price": "5,00 zł",
         "extracted_price": 5.00, "product_id": "oats"},
    ]}
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return json.dumps(payload).encode()
    monkeypatch.setattr("app.shopping.serpapi.urlopen", lambda *a, **k: FakeResponse())
    offers = SerpApiShoppingProvider("test-secret").search("Melvit płatki jaglane")
    assert len(offers) == 2
    exact = next(o for o in offers if o.product_id == "same")
    irrelevant = next(o for o in offers if o.product_id == "oats")
    assert exact.item_price == Decimal("6.99")
    assert exact.product_url is None
    assert exact.match_quality == "strong"
    assert irrelevant.match_quality == "unknown"



def test_search_enriches_matching_product_with_direct_store_offers(monkeypatch):
    shopping_payload = {"shopping_results": [{
        "title": "Płatki jaglane błyskawiczne 500g Melvit",
        "source": "Google Shopping",
        "price": "7,34 zł",
        "extracted_price": 7.34,
        "product_id": "6071101301383010442",
        "immersive_product_page_token": "test-page-token",
    }]}
    immersive_payload = {"product_results": {"stores": [
        {
            "name": "Allegro",
            "title": "Płatki jaglane błyskawiczne 500g Melvit",
            "link": "https://allegro.pl/oferta/melvit-platki-jaglane",
            "price": "7,34 zł",
            "extracted_price": 7.34,
            "shipping": "9,99 zł",
            "details_and_offers": ["In stock online"],
        },
        {
            "name": "Sklep testowy",
            "title": "Płatki jaglane błyskawiczne 500g Melvit",
            "link": "https://shop.example/melvit",
            "price": "8,00 zł",
            "extracted_price": 8.00,
            "shipping": "Free",
            "details_and_offers": ["Dostępny"],
        },
    ]}}

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return json.dumps(self.payload).encode()

    def fake_urlopen(request, timeout):
        params = parse_qs(urlparse(request.full_url).query)
        if params["engine"] == ["google_shopping"]:
            assert params["q"] == ["Melvit płatki jaglane"]
            return FakeResponse(shopping_payload)
        assert params["engine"] == ["google_immersive_product"]
        assert params["page_token"] == ["test-page-token"]
        assert params["more_stores"] == ["true"]
        return FakeResponse(immersive_payload)

    monkeypatch.setattr("app.shopping.serpapi.urlopen", fake_urlopen)
    offers = SerpApiShoppingProvider("test-secret").search("Melvit płatki jaglane")

    assert len(offers) == 2
    allegro = next(offer for offer in offers if offer.seller_name == "Allegro")
    assert allegro.product_url == "https://allegro.pl/oferta/melvit-platki-jaglane"
    assert allegro.item_price == Decimal("7.34")
    assert allegro.delivery_price == Decimal("9.99")
    assert allegro.availability == "available"
    assert allegro.comparable_total is None
    free_shipping = next(offer for offer in offers if offer.seller_name == "Sklep testowy")
    assert free_shipping.delivery_price == Decimal("0")
    assert free_shipping.availability == "available"



def test_package_size_normalization_detects_unit_equivalents_and_conflicts():
    assert _package_size("Melvit płatki jaglane 400 g") == "400 g"
    assert _package_size("Melvit płatki jaglane 0,4 kg") == "400 g"
    assert _package_size("Melvit płatki jaglane 500g") == "500 g"
    assert _package_size("Melvit płatki jaglane") is None


def test_search_marks_different_package_size_as_similar_not_strong(monkeypatch):
    payload = {"shopping_results": [{
        "title": "Melvit płatki jaglane 500 g",
        "source": "Allegro",
        "link": "https://allegro.pl/oferta/melvit-500g",
        "price": "7,34 zł",
        "extracted_price": 7.34,
        "product_id": "shared-google-product-id",
    }]}

    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return json.dumps(payload).encode()

    monkeypatch.setattr("app.shopping.serpapi.urlopen", lambda *a, **k: FakeResponse())
    offers = SerpApiShoppingProvider("test-secret").search(
        "Melvit płatki jaglane 400 g"
    )

    assert len(offers) == 1
    assert offers[0].match_quality == "similar"
    assert offers[0].product_url == "https://allegro.pl/oferta/melvit-500g"

 
 
def test_provider_error_logs_safe_error_class_without_raw_payload(monkeypatch, caplog):
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self):
            return json.dumps({
                "search_metadata": {"status": "Error"},
                "error": "Google engine is not supported by this plan; secret=test-secret",
            }).encode()

    monkeypatch.setattr("app.shopping.serpapi.urlopen", lambda *a, **k: FakeResponse())
    with pytest.raises(SerpApiError):
        SerpApiShoppingProvider("test-secret")._request_json({"engine": "google"})

    assert "engine=google" in caplog.text
    assert "error_class=quota_or_plan" in caplog.text
    assert "test-secret" not in caplog.text
    assert "not supported by this plan" not in caplog.text


def test_google_no_results_is_returned_as_empty_organic_results(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="app.shopping.serpapi")
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self):
            return json.dumps({
                "search_metadata": {"status": "Error"},
                "error": "Google has not returned any results for this query",
            }).encode()

    monkeypatch.setattr("app.shopping.serpapi.urlopen", lambda *a, **k: FakeResponse())
    provider = SerpApiShoppingProvider("test-secret")
    payload = provider._request_json({"engine": "google", "q": "brand official store"})
    assert payload == {"organic_results": []}
    assert "no results" in caplog.text
    assert "provider error" not in caplog.text


def test_google_shopping_no_results_remains_provider_error(monkeypatch):
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self):
            return json.dumps({
                "search_metadata": {"status": "Error"},
                "error": "Google has not returned any results for this query",
            }).encode()

    monkeypatch.setattr("app.shopping.serpapi.urlopen", lambda *a, **k: FakeResponse())
    with pytest.raises(SerpApiError):
        SerpApiShoppingProvider("test-secret")._request_json({"engine": "google_shopping", "q": "product"})



def test_official_store_prefers_brand_domain_from_shopping_candidates(monkeypatch):
    calls = []

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return json.dumps(self.payload).encode()

    def fake_urlopen(request, timeout):
        params = parse_qs(urlparse(request.full_url).query)
        calls.append(params)
        if params["q"][0].startswith('"SFD"'):
            return FakeResponse({"organic_results": []})
        if params["q"][0].startswith("site:sklep.sfd.pl"):
            return FakeResponse({"organic_results": [{
                "title": "SFD WPC 80 Protein Vanilla 700 g",
                "link": "https://sklep.sfd.pl/wpc-80-vanilla",
                "snippet": "89,99 zł",
            }]})
        raise AssertionError(params["q"][0])

    monkeypatch.setattr("app.shopping.serpapi.urlopen", fake_urlopen)
    monkeypatch.setattr(
        "app.shopping.serpapi.SerpApiShoppingProvider._product_page_data",
        lambda self, url: ("SFD WPC 80 Protein Vanilla 700 g", Decimal("89.99"), "available"),
    )
    status, offers = SerpApiShoppingProvider("test-secret").search_official_store(
        "SFD WPC 80 protein vanilla",
        brand="SFD",
        candidate_domains=["sklep.sfd.pl"],
    )
    assert status == "found"
    assert len(offers) == 1
    assert offers[0].product_url == "https://sklep.sfd.pl/wpc-80-vanilla"
    assert calls[1]["q"] == ["site:sklep.sfd.pl SFD WPC 80 protein vanilla"]



def test_official_store_keeps_uncertain_product_from_verified_domain(monkeypatch):
    calls = []

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return json.dumps(self.payload).encode()

    def fake_urlopen(request, timeout):
        params = parse_qs(urlparse(request.full_url).query)
        calls.append(params)
        if params["q"][0].startswith('"SFD"'):
            return FakeResponse({"organic_results": []})
        if params["q"][0].startswith("site:sklep.sfd.pl"):
            return FakeResponse({"organic_results": [{
                "title": "WPC 80 Vanilla - odżywka",
                "link": "https://sklep.sfd.pl/wpc-80-vanilla",
                "snippet": "89,99 zł",
            }]})
        raise AssertionError(params["q"][0])

    monkeypatch.setattr("app.shopping.serpapi.urlopen", fake_urlopen)
    monkeypatch.setattr(
        "app.shopping.serpapi.SerpApiShoppingProvider._product_page_data",
        lambda self, url: (None, Decimal("89.99"), "available"),
    )
    status, offers = SerpApiShoppingProvider("test-secret").search_official_store(
        "SFD WPC 80 protein vanilla",
        brand="SFD",
        candidate_domains=["sklep.sfd.pl"],
    )
    assert status == "found"
    assert len(offers) == 1
    assert offers[0].match_quality == "unknown"
    assert calls[1]["q"] == ["site:sklep.sfd.pl sfd wpc 80 vanilla"]
