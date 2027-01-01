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
