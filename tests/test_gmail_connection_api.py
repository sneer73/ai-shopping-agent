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
