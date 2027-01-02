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


def test_forwarded_allegro_plain_text_normalization_extracts_date_product_and_order_id():
    from app.shopping.gmail_connection_api import _normalize_allegro_orders

    message = {
        "message_id": "forwarded-message-1",
        "structured_data": [],
        "body_text": """
------- Forwarded Message -------
Data: wtorek, 17 lutego 2026 10:42 PM
> Twój zakup: opłacony
> z dnia 17 lutego 2026, 22:41
> od Perfumeria-pl
> [LANVIN L'Homme EDT 100ml](https://allegro.pl/oferta/lanvin-edt-100ml-17700452530)
> [(17700452530)](https://allegro.pl/oferta/lanvin-edt-100ml-17700452530)\\t82,67 zł
> Metoda dostawy
> [Przejdź do Szczegółów zakupu](https://allegro.pl/moje-allegro/zakupy/kupione/5c36d7c0-0c49-11f1-ab88-1f99195857d3)
""",
    }

    normalized = _normalize_allegro_orders([message])

    assert len(normalized) == 1
    assert normalized[0]["order_number"] == "5c36d7c0-0c49-11f1-ab88-1f99195857d3"
    assert normalized[0]["order_date"] == "17.02.2026, 22:41"
    assert normalized[0]["seller"] == "Perfumeria-pl"
    assert normalized[0]["total"] == "82.67"
    assert normalized[0]["products_subtotal"] == "82.67"
    assert normalized[0]["unallocated_amount"] == "0.00"
    assert normalized[0]["products"] == [{
        "name": "LANVIN L'Homme EDT 100ml",
        "quantity": "1",
        "unit_price": "82.67",
        "currency": "PLN",
        "product_url": "https://allegro.pl/oferta/lanvin-edt-100ml-17700452530",
    }]


def test_forwarded_allegro_plain_text_normalization_handles_multiple_products_and_quantities():
    from app.shopping.gmail_connection_api import _normalize_allegro_orders

    message = {
        "message_id": "forwarded-message-2",
        "structured_data": [],
        "body_text": """
> z dnia 2 marca 2026, 17:03
> od ewarzywkopl
> [Jabłka Szara Reneta 1 kg](https://allegro.pl/oferta/jablka-18118075590)
> [(18118075590)](https://allegro.pl/oferta/jablka-18118075590)\\t13,80 zł
> 2 × 6,90 zł
> [Granat świeży 1 sztuka](https://allegro.pl/oferta/granat-18325325516)
> [(18325325516)](https://allegro.pl/oferta/granat-18325325516)\\t8,40 zł
> Metoda dostawy
> [Przejdź do Szczegółów zakupu](https://allegro.pl/moje-allegro/zakupy/kupione/40644070-1651-11f1-bd21-9f385f07fe32)
""",
    }

    normalized = _normalize_allegro_orders([message])

    assert len(normalized) == 1
    assert len(normalized[0]["products"]) == 2
    assert normalized[0]["products"][0]["quantity"] == "2"
    assert normalized[0]["products"][0]["unit_price"] == "6.90"
    assert normalized[0]["products_subtotal"] == "22.20"
    assert normalized[0]["total"] == "22.20"


def test_forwarded_allegro_plain_text_normalization_splits_multiple_sellers_into_orders():
    from app.shopping.gmail_connection_api import _normalize_allegro_orders

    message = {
        "message_id": "forwarded-message-3",
        "structured_data": [],
        "body_text": """
> z dnia 18 sierpnia 2026, 13:10
> od Smaki_Portugalii
> [Sardynki Ramirez 125g](https://allegro.pl/oferta/ramirez-18224918734)
> [(18224918734)](https://allegro.pl/oferta/ramirez-18224918734)\\t76,45 zł
> 5 × 15,29 zł
> Metoda dostawy
> [Przejdź do Szczegółów zakupu](https://allegro.pl/moje-allegro/zakupy/kupione/75444730-9af5-11f1-9a3a-432d86b78f0e)
> 76,45 zł
> od ZlotaRybka-sklep
> [Sardynki w oliwie 120g](https://allegro.pl/oferta/sardynki-17666051765)
> [(17666051765)](https://allegro.pl/oferta/sardynki-17666051765)\\t87,00 zł
> 6 × 14,50 zł
> [Sardynki Ramirez 125g](https://allegro.pl/oferta/ramirez-18502715164)
> [(18502715164)](https://allegro.pl/oferta/ramirez-18502715164)\\t71,82 zł
> 6 × 11,97 zł
> Metoda dostawy
> [Przejdź do Szczegółów zakupu](https://allegro.pl/moje-allegro/zakupy/kupione/75444731-9af5-11f1-9a3a-432d86b78f0e)
""",
    }

    normalized = _normalize_allegro_orders([message])

    assert len(normalized) == 2
    by_seller = {order["seller"]: order for order in normalized}
    assert by_seller["Smaki_Portugalii"]["order_number"] == "75444730-9af5-11f1-9a3a-432d86b78f0e"
    assert by_seller["Smaki_Portugalii"]["products_subtotal"] == "76.45"
    assert by_seller["Smaki_Portugalii"]["products"][0]["quantity"] == "5"
    assert by_seller["ZlotaRybka-sklep"]["order_number"] == "75444731-9af5-11f1-9a3a-432d86b78f0e"
    assert by_seller["ZlotaRybka-sklep"]["products_subtotal"] == "158.82"
    assert len(by_seller["ZlotaRybka-sklep"]["products"]) == 2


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


def test_gmail_session_sync_requires_authenticated_same_origin(monkeypatch):
    monkeypatch.setattr("app.shopping.gmail_connection_api._require_same_origin", lambda request: None)
    monkeypatch.setattr("app.shopping.gmail_connection_api._session_payload", lambda request: None)
    response = client.post("/api/connections/gmail/sync")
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
        "/api/connections/gmail/sync",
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
