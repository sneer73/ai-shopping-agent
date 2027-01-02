from datetime import datetime, timezone
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.main import app
from app.shopping import api as shopping_api
from app.shopping.models import ShoppingOrder, ShoppingOrderItem, ShoppingSourceConnection

client = TestClient(app)


def _database(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(shopping_api, "create_session_factory", lambda: Session)
    monkeypatch.setattr(shopping_api, "_session_payload", lambda request: {"email": "blatka@gmail.com", "google_sub": "gmail-test"})
    with Session() as session:
        source = ShoppingSourceConnection(
            provider="gmail",
            external_account_id="gmail-test",
            status="connected",
        )
        session.add(source)
        session.flush()
        order = ShoppingOrder(
            source_connection_id=source.id,
            source_order_id="order-1",
            deduplication_key="order-1",
            ordered_at=datetime.now(timezone.utc),
            seller_name="Example seller",
            currency="PLN",
            status="delivered",
        )
        session.add(order)
        session.flush()
        session.add(ShoppingOrderItem(
            order_id=order.id,
            title="SFD WPC 80 protein vanilla",
            quantity=Decimal("1"),
            unit_price=Decimal("89.99"),
            line_total=Decimal("89.99"),
            condition="new",
        ))
        # A second Google account's matching history must never leak into this session.
        other_source = ShoppingSourceConnection(
            provider="gmail",
            external_account_id="another-google-account",
            status="connected",
        )
        session.add(other_source)
        session.flush()
        other_order = ShoppingOrder(
            source_connection_id=other_source.id,
            source_order_id="other-order",
            deduplication_key="other-order",
            ordered_at=datetime.now(timezone.utc),
            seller_name="Private seller",
            currency="PLN",
            status="delivered",
        )
        session.add(other_order)
        session.flush()
        session.add(ShoppingOrderItem(
            order_id=other_order.id,
            title="SFD WPC 80 protein vanilla",
            quantity=Decimal("1"),
            unit_price=Decimal("79.99"),
            line_total=Decimal("79.99"),
            condition="new",
        ))
        session.commit()
    return Session


def test_history_search_returns_all_matching_items(monkeypatch):
    Session = _database(monkeypatch)
    with Session() as session:
        source = session.query(ShoppingSourceConnection).filter_by(external_account_id="gmail-test").one()
        order = ShoppingOrder(
            source_connection_id=source.id,
            source_order_id="order-protein-2",
            deduplication_key="order-protein-2",
            ordered_at=datetime.now(timezone.utc),
            seller_name="Another seller",
            currency="PLN",
            status="delivered",
        )
        session.add(order)
        session.flush()
        session.add(ShoppingOrderItem(
            order_id=order.id,
            title="Allnutrition Vegan Protein chocolate",
            quantity=Decimal("1"),
            unit_price=Decimal("49.99"),
            line_total=Decimal("49.99"),
            condition="new",
        ))
        session.commit()

    response = client.get("/api/shopping/history/search", params={"q": "protein"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    assert {item["title"] for item in payload["matches"]} == {
        "SFD WPC 80 protein vanilla",
        "Allnutrition Vegan Protein chocolate",
    }


def test_history_search_requires_login(monkeypatch):
    monkeypatch.setattr(shopping_api, "_session_payload", lambda request: None)
    response = client.get("/api/shopping/history/search", params={"q": "SFD"})
    assert response.status_code == 401


def test_history_search_returns_matching_imported_items(monkeypatch):
    _database(monkeypatch)
    response = client.get("/api/shopping/history/search", params={"q": "SFD"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    assert payload["matches"][0]["title"] == "SFD WPC 80 protein vanilla"
    assert payload["matches"][0]["seller_name"] == "Example seller"
    assert payload["matches"][0]["line_total"] == "89.99"


def test_history_search_matches_all_query_terms(monkeypatch):
    _database(monkeypatch)
    response = client.get("/api/shopping/history/search", params={"q": "SFD vanilla"})
    assert response.status_code == 200
    assert response.json()["total"] == 1

    no_match = client.get("/api/shopping/history/search", params={"q": "SFD chocolate"})
    assert no_match.status_code == 200
    assert no_match.json()["total"] == 0

def test_history_search_requires_google_account_binding(monkeypatch):
    monkeypatch.setattr(shopping_api, "_session_payload", lambda request: {"email": "blatka@gmail.com"})
    response = client.get("/api/shopping/history/search", params={"q": "SFD"})
    assert response.status_code == 403


def test_grouped_search_uses_latest_purchase_and_keeps_groups_separate(monkeypatch):
    _database(monkeypatch)
    from types import SimpleNamespace

    def offer(title, seller, quality):
        return SimpleNamespace(
            title=title,
            seller_name=seller,
            product_url=f"https://shop.example/{title.lower().replace(' ', '-')}",
            item_price=Decimal("10.00"),
            currency="PLN",
            delivery_price=None,
            delivery_text=None,
            product_id=title,
            match_quality=quality,
            availability="unknown",
            declared_delivery_date=None,
            mandatory_fees=None,
            comparable_total=None,
        )

    class FakeProvider:
        def search(self, query, *, limit):
            assert query == "SFD WPC 80 protein vanilla"
            assert limit == 40
            return [
                offer("SFD WPC 80 protein vanilla 900 g", "Example seller", "strong"),
                offer("SFD WPC 80 protein vanilla 900 g", "Different seller", "strong"),
                offer("Alternative protein vanilla", "Other seller 1", "similar"),
                offer("Alternative protein chocolate", "Other seller 2", "similar"),
                offer("Alternative protein strawberry", "Other seller 3", "similar"),
                offer("Alternative protein banana", "Other seller 4", "similar"),
            ]

        def search_official_store(self, query, *, brand=None, candidate_domains=None):
            assert query == "SFD WPC 80 protein vanilla"
            assert brand == "SFD"
            assert candidate_domains == []
            return "found", [offer("SFD WPC 80 protein vanilla 700 g", "SFD", "strong")]

    monkeypatch.setattr(shopping_api, "SerpApiShoppingProvider", FakeProvider)
    response = client.get("/api/shopping/search", params={"q": "SFD"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["last_purchase"]["seller_name"] == "Example seller"
    assert payload["offer_query"] == "SFD WPC 80 protein vanilla"
    assert [item["seller_name"] for item in payload["last_seller_offers"]] == ["Example seller"]
    assert [item["seller_name"] for item in payload["shopping_offers"]] == [
        "Example seller", "Different seller", "Other seller 1", "Other seller 2", "Other seller 3", "Other seller 4"
    ]
    assert len(payload["manufacturer_offers"]) == 1
    assert payload["manufacturer_offers"][0]["seller_name"] == "SFD"
    assert payload["manufacturer_offers_status"] == "found"
    assert len(payload["similar_products"]) == 3
    assert all(item["match_quality"] == "similar" for item in payload["similar_products"])


def test_grouped_search_requires_google_account(monkeypatch):
    monkeypatch.setattr(shopping_api, "_session_payload", lambda request: None)

    def unexpected_provider():
        raise AssertionError("provider must not be constructed for anonymous requests")

    monkeypatch.setattr(shopping_api, "SerpApiShoppingProvider", unexpected_provider)
    response = client.get("/api/shopping/search", params={"q": "SFD"})
    assert response.status_code == 401



def test_grouped_search_respects_selected_sources(monkeypatch):
    _database(monkeypatch)
    calls = {"shopping": 0, "producer": 0}

    class FakeProvider:
        def search(self, query, *, limit):
            calls["shopping"] += 1
            return []

        def search_official_store(self, query, *, brand=None, candidate_domains=None):
            calls["producer"] += 1
            return "found", []

    monkeypatch.setattr(shopping_api, "SerpApiShoppingProvider", FakeProvider)
    response = client.get(
        "/api/shopping/search",
        params=[("q", "SFD"), ("sources", "ceneo"), ("sources", "pepper")],
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["selected_sources"] == ["ceneo", "pepper"]
    assert calls == {"shopping": 0, "producer": 0}
    assert payload["shopping_offers"] == []
    assert payload["manufacturer_offers_status"] == "not_selected"
    assert payload["source_status"]["ceneo"] == "not_integrated"
    assert payload["source_status"]["pepper"] == "not_integrated"


def test_grouped_search_can_disable_manufacturer_search(monkeypatch):
    _database(monkeypatch)
    calls = {"shopping": 0, "producer": 0}

    class FakeProvider:
        def search(self, query, *, limit):
            calls["shopping"] += 1
            return []

        def search_official_store(self, query, *, brand=None, candidate_domains=None):
            calls["producer"] += 1
            return "found", []

    monkeypatch.setattr(shopping_api, "SerpApiShoppingProvider", FakeProvider)
    response = client.get(
        "/api/shopping/search",
        params=[("q", "SFD"), ("sources", "other")],
    )
    assert response.status_code == 200
    assert calls == {"shopping": 1, "producer": 0}
    assert response.json()["source_status"]["producer"] == "not_selected"
