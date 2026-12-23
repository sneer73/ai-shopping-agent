from datetime import datetime, timedelta, timezone

from fastapi import Request
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.shopping import auth_api
from app.shopping.models import ShoppingUserSession


def _request_with_cookie(token: str) -> Request:
    return Request({
        "type": "http",
        "method": "GET",
        "path": "/api/auth/me",
        "headers": [(b"cookie", f"{auth_api.SESSION_COOKIE}={token}".encode())],
        "query_string": b"",
        "server": ("testserver", 80),
        "client": ("testclient", 50000),
        "scheme": "http",
    })


def _database(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(auth_api, "create_session_factory", lambda: Session)
    monkeypatch.setattr(auth_api, "get_allowed_google_email", lambda: "blatka@gmail.com")
    return Session


def test_session_token_is_opaque_and_only_hash_is_stored(monkeypatch):
    Session = _database(monkeypatch)
    token = auth_api._issue_session("blatka@gmail.com", "google-subject")
    assert len(token) >= 40
    with Session() as session:
        record = session.get(ShoppingUserSession, auth_api._hash_session_token(token))
    assert record is not None
    assert record.email == "blatka@gmail.com"
    assert record.google_sub == "google-subject"
    assert record.token_hash != token


def test_session_is_valid_until_expiry_and_can_be_revoked(monkeypatch):
    Session = _database(monkeypatch)
    token = auth_api._issue_session("blatka@gmail.com", "google-subject")
    request = _request_with_cookie(token)
    assert auth_api._session_payload(request)["email"] == "blatka@gmail.com"

    auth_api._revoke_session(request)
    assert auth_api._session_payload(request) is None


def test_expired_session_is_rejected(monkeypatch):
    Session = _database(monkeypatch)
    token = "expired-test-token"
    with Session() as session:
        session.add(ShoppingUserSession(
            token_hash=auth_api._hash_session_token(token),
            email="blatka@gmail.com",
            google_sub="google-subject",
            expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        ))
        session.commit()
    assert auth_api._session_payload(_request_with_cookie(token)) is None



def test_oauth_state_persists_and_consumes_oidc_nonce_once(monkeypatch):
    Session = _database(monkeypatch)
    monkeypatch.setenv("SHOPPING_SESSION_SECRET", "test-session-secret-with-sufficient-entropy")
    state, verifier, oidc_nonce = auth_api._new_state()

    stored_verifier, stored_nonce = auth_api._consume_state(state)
    assert stored_verifier == verifier
    assert stored_nonce == oidc_nonce

    import pytest
    with pytest.raises(ValueError):
        auth_api._consume_state(state)


def test_oauth_state_rejects_tampered_state(monkeypatch):
    _database(monkeypatch)
    monkeypatch.setenv("SHOPPING_SESSION_SECRET", "test-session-secret-with-sufficient-entropy")
    state, _, _ = auth_api._new_state()

    import pytest
    with pytest.raises(ValueError):
        auth_api._consume_state(state + "tampered")
