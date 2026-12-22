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
