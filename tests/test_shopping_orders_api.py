from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import app
from app.shopping.api import router as shopping_router

client = TestClient(app)


def test_shopping_orders_requires_private_connect_key(monkeypatch):
    monkeypatch.setattr("app.shopping.api.get_connect_key", lambda: "private-key")
    response = client.get("/api/shopping/orders")
    assert response.status_code == 401


def test_shopping_orders_rejects_wrong_private_connect_key(monkeypatch):
    monkeypatch.setattr("app.shopping.api.get_connect_key", lambda: "private-key")
    response = client.get(
        "/api/shopping/orders",
        headers={"X-Shopping-Connect-Key": "wrong-key"},
    )
    assert response.status_code == 401


def test_shopping_orders_endpoint_is_registered_on_router():
    paths = [route.path for route in shopping_router.routes if getattr(route, "path", None)]
    assert paths.count("/api/shopping/orders") == 1

    test_app = FastAPI()
    test_app.include_router(shopping_router)
    assert "/api/shopping/orders" in test_app.openapi()["paths"]
