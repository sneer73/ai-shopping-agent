from datetime import datetime, timedelta, timezone

from fastapi import Request
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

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
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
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


def _mock_google_callback(monkeypatch, profile):
    class Credentials:
        id_token = "fake-id-token"

    class FakeFlow:
        credentials = Credentials()

        def fetch_token(self, **kwargs):
            assert kwargs == {"code": "authorization-code"}

    class FakeFlowFactory:
        @staticmethod
        def from_client_config(*args, **kwargs):
            return FakeFlow()

    monkeypatch.setattr(auth_api, "_consume_state", lambda state: ("pkce-verifier", "expected-oidc-nonce"))
    monkeypatch.setattr(auth_api, "get_google_client_config", lambda: {"web": {"client_id": "test-client"}})
    monkeypatch.setattr(auth_api, "_login_redirect_uri", lambda: "https://backend.example/api/auth/google/callback")
    monkeypatch.setattr(auth_api, "get_allowed_google_email", lambda: "blatka@gmail.com")
    monkeypatch.setattr(auth_api, "Flow", FakeFlowFactory)
    monkeypatch.setattr(auth_api.id_token, "verify_oauth2_token", lambda *args, **kwargs: profile)
    monkeypatch.setenv("SHOPPING_FRONTEND_ORIGIN", "https://frontend.example")


def test_google_callback_accepts_matching_oidc_nonce_and_sets_secure_cookie(monkeypatch):
    _mock_google_callback(monkeypatch, {
        "nonce": "expected-oidc-nonce",
        "email": "blatka@gmail.com",
        "email_verified": True,
        "sub": "google-subject",
    })
    monkeypatch.setattr(auth_api, "_issue_session", lambda email, sub: "opaque-session-token")

    response = auth_api.google_callback("authorization-code", "signed-state")

    assert response.status_code == 303
    set_cookie = next(value.decode() for key, value in response.raw_headers if key.lower() == b"set-cookie")
    cookie_lower = set_cookie.lower()
    assert "httponly" in cookie_lower
    assert "secure" in cookie_lower
    assert "samesite=none" in cookie_lower
    assert "path=/" in cookie_lower


def test_google_callback_rejects_mismatched_oidc_nonce(monkeypatch):
    _mock_google_callback(monkeypatch, {
        "nonce": "wrong-nonce",
        "email": "blatka@gmail.com",
        "email_verified": True,
        "sub": "google-subject",
    })

    import pytest
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as error:
        auth_api.google_callback("authorization-code", "signed-state")
    assert error.value.status_code == 401


def test_google_callback_returns_server_error_for_session_storage_failure(monkeypatch):
    _mock_google_callback(monkeypatch, {
        "nonce": "expected-oidc-nonce",
        "email": "blatka@gmail.com",
        "email_verified": True,
        "sub": "google-subject",
    })

    def fail_session(*args, **kwargs):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(auth_api, "_issue_session", fail_session)

    import pytest
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as error:
        auth_api.google_callback("authorization-code", "signed-state")
    assert error.value.status_code == 500

def test_google_callback_rejects_unverified_email_and_unauthorized_account(monkeypatch):
    import pytest
    from fastapi import HTTPException

    cases = [
        {"nonce": "expected-oidc-nonce", "email": "blatka@gmail.com", "email_verified": False, "sub": "subject"},
        {"nonce": "expected-oidc-nonce", "email": "someone@example.com", "email_verified": True, "sub": "subject"},
        {"nonce": "expected-oidc-nonce", "email": "blatka@gmail.com", "email_verified": True},
    ]
    for profile in cases:
        _mock_google_callback(monkeypatch, profile)
        with pytest.raises(HTTPException) as error:
            auth_api.google_callback("authorization-code", "signed-state")
        assert error.value.status_code == 401


def test_google_callback_passes_expected_audience_to_google_verifier(monkeypatch):
    import pytest
    from fastapi import HTTPException

    _mock_google_callback(monkeypatch, {
        "nonce": "expected-oidc-nonce",
        "email": "blatka@gmail.com",
        "email_verified": True,
        "sub": "google-subject",
    })
    def reject_audience(token, request, audience):
        assert audience == "test-client"
        raise ValueError("Invalid audience")
    monkeypatch.setattr(auth_api.id_token, "verify_oauth2_token", reject_audience)

    with pytest.raises(HTTPException) as error:
        auth_api.google_callback("authorization-code", "signed-state")
    assert error.value.status_code == 401


def test_google_login_sends_oidc_nonce_to_google(monkeypatch):
    captured = {}
    class FakeFlow:
        redirect_uri = None
        def authorization_url(self, **kwargs):
            captured.update(kwargs)
            return "https://accounts.google.test/authorize", "returned-state"
    class FakeFlowFactory:
        @staticmethod
        def from_client_config(*args, **kwargs):
            return FakeFlow()

    monkeypatch.setattr(auth_api, "get_google_client_config", lambda: {"web": {"client_id": "test-client"}})
    monkeypatch.setattr(auth_api, "_new_state", lambda: ("signed-state", "pkce-verifier", "oidc-nonce-value"))
    monkeypatch.setattr(auth_api, "_login_redirect_uri", lambda: "https://backend.example/api/auth/google/callback")
    monkeypatch.setattr(auth_api, "Flow", FakeFlowFactory)

    response = auth_api.google_login()
    assert response.status_code == 302
    assert captured["nonce"] == "oidc-nonce-value"
    assert captured["code_challenge_method"] == "S256"


def test_logout_rejects_foreign_origin_and_revokes_session(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app

    Session = _database(monkeypatch)
    token = auth_api._issue_session("blatka@gmail.com", "google-subject")
    monkeypatch.setenv("SHOPPING_FRONTEND_ORIGIN", "https://frontend.example")
    client = TestClient(app)

    rejected = client.post(
        "/api/auth/logout",
        headers={"Origin": "https://attacker.example"},
        cookies={auth_api.SESSION_COOKIE: token},
    )
    assert rejected.status_code == 403
    with Session() as session:
        assert session.get(ShoppingUserSession, auth_api._hash_session_token(token)) is not None

    accepted = client.post(
        "/api/auth/logout",
        headers={"Origin": "https://frontend.example"},
        cookies={auth_api.SESSION_COOKIE: token},
    )
    assert accepted.status_code == 204
    assert auth_api.SESSION_COOKIE in accepted.headers.get("set-cookie", "")
    with Session() as session:
        assert session.get(ShoppingUserSession, auth_api._hash_session_token(token)) is None

