from fastapi.testclient import TestClient

from app.main import app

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
    assert set(payload["sources"]) == {
        "allegro", "amazon", "olx", "zalando", "producer", "other"
    }
