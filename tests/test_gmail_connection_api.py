from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_gmail_authorize_requires_private_connect_key(monkeypatch):
    monkeypatch.setattr("app.shopping.gmail_connection_api.get_connect_key", lambda: "private-key")
    response = client.get("/api/connections/gmail/authorize")
    assert response.status_code == 401


def test_gmail_authorize_rejects_wrong_private_connect_key(monkeypatch):
    monkeypatch.setattr("app.shopping.gmail_connection_api.get_connect_key", lambda: "private-key")
    response = client.get(
        "/api/connections/gmail/authorize",
        headers={"X-Shopping-Connect-Key": "wrong-key"},
    )
    assert response.status_code == 401


def test_gmail_authorize_returns_provider_url_only_after_key_check(monkeypatch):
    monkeypatch.setattr("app.shopping.gmail_connection_api.get_connect_key", lambda: "private-key")
    monkeypatch.setattr(
        "app.shopping.gmail_connection_api._log_oauth_config_fingerprint",
        lambda event: None,
    )
    monkeypatch.setattr(
        "app.shopping.gmail_connection_api.build_authorization_url",
        lambda: "https://accounts.google.com/o/oauth2/auth?example=1",
    )
    response = client.get(
        "/api/connections/gmail/authorize",
        headers={"X-Shopping-Connect-Key": "private-key"},
    )
    assert response.status_code == 200
    assert response.json()["authorization_url"].startswith("https://accounts.google.com/")


def test_gmail_status_requires_private_connect_key(monkeypatch):
    monkeypatch.setattr("app.shopping.gmail_connection_api.get_connect_key", lambda: "private-key")
    response = client.get("/api/connections/gmail/status")
    assert response.status_code == 401


def test_gmail_status_rejects_wrong_private_connect_key(monkeypatch):
    monkeypatch.setattr("app.shopping.gmail_connection_api.get_connect_key", lambda: "private-key")
    response = client.get(
        "/api/connections/gmail/status",
        headers={"X-Shopping-Connect-Key": "wrong-key"},
    )
    assert response.status_code == 401


def test_gmail_test_read_requires_private_connect_key(monkeypatch):
    monkeypatch.setattr("app.shopping.gmail_connection_api.get_connect_key", lambda: "private-key")
    response = client.get("/api/connections/gmail/test-read")
    assert response.status_code == 401


def test_gmail_import_preview_requires_private_connect_key(monkeypatch):
    monkeypatch.setattr("app.shopping.gmail_connection_api.get_connect_key", lambda: "private-key")
    response = client.get("/api/connections/gmail/preview")
    assert response.status_code == 401


def test_gmail_import_preview_rejects_wrong_private_connect_key(monkeypatch):
    monkeypatch.setattr("app.shopping.gmail_connection_api.get_connect_key", lambda: "private-key")
    response = client.get(
        "/api/connections/gmail/preview",
        headers={"X-Shopping-Connect-Key": "wrong-key"},
    )
    assert response.status_code == 401


def test_gmail_import_dry_run_requires_private_connect_key(monkeypatch):
    monkeypatch.setattr("app.shopping.gmail_connection_api.get_connect_key", lambda: "private-key")
    response = client.get("/api/connections/gmail/import-dry-run")
    assert response.status_code == 401


def test_gmail_import_dry_run_rejects_wrong_private_connect_key(monkeypatch):
    monkeypatch.setattr("app.shopping.gmail_connection_api.get_connect_key", lambda: "private-key")
    response = client.get(
        "/api/connections/gmail/import-dry-run",
        headers={"X-Shopping-Connect-Key": "wrong-key"},
    )
    assert response.status_code == 401


def test_allegro_preview_classifier_keeps_purchase_and_shipping_evidence():
    from app.shopping.gmail_connection_api import _classify_purchase_message

    assert _classify_purchase_message(
        "Allegro <powiadomienia@allegro.pl>",
        "Kupiłeś i zapłaciłeś: Lusterko rowerowe Zefal",
    ) == "order_confirmation"
    assert _classify_purchase_message(
        "Allegro <powiadomienia@allegro.pl>",
        "Przesyłka w drodze! Zawiera produkt Lusterko rowerowe",
    ) == "shipping_update"
    # Forwarded messages arrive from the user's Proton address, not Allegro.
    assert _classify_purchase_message(
        "Bartek <bart.latka@proton.me>",
        "Fw: Kupiłeś i zapłaciłeś: słuchawki",
    ) == "order_confirmation"


def test_gmail_purchase_query_includes_native_and_forwarded_messages():
    from app.shopping.gmail_connection_api import _build_gmail_purchase_query

    query = _build_gmail_purchase_query("2024/12/23")

    assert "after:2024/12/23" in query
    assert "from:allegro.pl" in query
    assert 'subject:"zapłaciłeś"' in query
    assert 'subject:"zaplaciles"' in query
    assert 'subject:"kupiłeś"' in query
    assert 'subject:"kupiles"' in query


def test_allegro_preview_classifier_excludes_non_purchase_messages():
    from app.shopping.gmail_connection_api import _classify_purchase_message

    assert _classify_purchase_message(
        "Allegro <powiadomienia@allegro.pl>",
        "Rozpocząłeś proces zmiany adresu e-mail w Allegro.",
    ) is None
    assert _classify_purchase_message(
        "Allegro <powiadomienia@allegro.pl>",
        "Masz nową wiadomość od użytkownika w Centrum Wiadomości",
    ) is None
    assert _classify_purchase_message(
        "Allegro <powiadomienia@allegro.pl>",
        "Twoja płatność się nie udała. Nie opłaciłeś produktu.",
    ) is None


def test_allegro_order_normalization_groups_messages_and_preserves_line_items():
    from app.shopping.gmail_connection_api import _normalize_allegro_orders

    order = {
        "@type": "Order",
        "orderNumber": "order-123",
        "orderDate": "25.03.2025, 21:32",
        "price": "65.98",
        "priceCurrency": "PLN",
        "seller": {"name": "K&amp;M KIMElectro"},
        "acceptedOffer": [
            {
                "@type": "Offer",
                "itemOffered": {"@type": "Product", "name": "Dzwonek &amp; ROCKBROS"},
                "price": "32.99",
                "priceCurrency": "PLN",
                "eligibleQuantity": {"value": "2"},
            }
        ],
    }
    messages = [
        {"message_id": "message-a", "structured_data": [[order]]},
        {"message_id": "message-b", "structured_data": [order]},
    ]

    normalized = _normalize_allegro_orders(messages)

    assert len(normalized) == 1
    assert normalized[0]["order_number"] == "order-123"
    assert normalized[0]["seller"] == "K&M KIMElectro"
    assert normalized[0]["total"] == "65.98"
    assert normalized[0]["products_subtotal"] == "65.98"
    assert normalized[0]["unallocated_amount"] == "0.00"
    assert len(normalized[0]["products"]) == 1
    assert normalized[0]["products"][0]["name"] == "Dzwonek & ROCKBROS"
    assert normalized[0]["products"][0]["quantity"] == "2"
    assert normalized[0]["source_message_ids"] == ["message-a", "message-b"]


def test_allegro_order_normalization_ignores_non_order_jsonld():
    from app.shopping.gmail_connection_api import _normalize_allegro_orders

    assert _normalize_allegro_orders([
        {"structured_data": [{"@type": "Product", "name": "Not an order"}]}
    ]) == []


def test_allegro_order_normalization_separates_unallocated_order_amount():
    from app.shopping.gmail_connection_api import _normalize_allegro_orders

    order = {
        "@type": "Order",
        "orderNumber": "order-with-extra-cost",
        "price": "52.92",
        "priceCurrency": "PLN",
        "acceptedOffer": [
            {
                "@type": "Offer",
                "itemOffered": {"@type": "Product", "name": "Szkło hartowane"},
                "price": "42.93",
                "priceCurrency": "PLN",
                "eligibleQuantity": {"value": "1"},
            }
        ],
    }

    normalized = _normalize_allegro_orders([{"structured_data": [order]}])

    assert normalized[0]["products_subtotal"] == "42.93"
    # This is deliberately not called shipping_cost: the source data does
    # not prove whether the difference is delivery or another fee.
    assert normalized[0]["unallocated_amount"] == "9.99"


def test_gmail_import_execute_requires_private_connect_key(monkeypatch):
    monkeypatch.setattr("app.shopping.gmail_connection_api.get_connect_key", lambda: "private-key")
    response = client.post("/api/connections/gmail/import")
    assert response.status_code == 401


def test_gmail_import_execute_rejects_wrong_private_connect_key(monkeypatch):
    monkeypatch.setattr("app.shopping.gmail_connection_api.get_connect_key", lambda: "private-key")
    response = client.post(
        "/api/connections/gmail/import",
        headers={"X-Shopping-Connect-Key": "wrong-key"},
    )
    assert response.status_code == 401


def test_gmail_router_registers_each_endpoint_exactly_once():
    from app.shopping.gmail_connection_api import router as gmail_router

    expected_paths = [
        "/api/connections/gmail/status",
        "/api/connections/gmail/test-read",
        "/api/connections/gmail/authorize",
        "/api/connections/gmail/callback",
        "/api/connections/gmail/preview",
        "/api/connections/gmail/import-dry-run",
        "/api/connections/gmail/import",
        "/api/connections/gmail/forwarded-payment-preview",
    ]

    # APIRouter versions may expose route.path either with or without the
    # router prefix. Normalize both representations before checking duplicates.
    router_paths = []
    for route in gmail_router.routes:
        route_path = getattr(route, "path", None)
        if route_path is None:
            continue
        if route_path.startswith(gmail_router.prefix + "/"):
            router_paths.append(route_path)
        else:
            router_paths.append(f"{gmail_router.prefix}{route_path}")

    for path in expected_paths:
        assert router_paths.count(path) == 1, (
            f"Expected exactly one Gmail router declaration for {path}, "
            f"found {router_paths.count(path)}"
        )

    # Also verify that the router is included in the actual application schema.
    openapi_paths = app.openapi()["paths"]
    for path in expected_paths:
        assert path in openapi_paths, f"{path} is missing from the application OpenAPI schema"
