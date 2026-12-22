import pytest
from itsdangerous import URLSafeTimedSerializer

from app.shopping import oauth_state


def test_oauth_state_round_trip(monkeypatch):
    monkeypatch.setattr(oauth_state, "get_oauth_state_secret", lambda: "test-secret")
    state = oauth_state.create_oauth_state()
    assert oauth_state.validate_oauth_state(state) is None


def test_oauth_state_rejects_tampering(monkeypatch):
    monkeypatch.setattr(oauth_state, "get_oauth_state_secret", lambda: "test-secret")
    state = oauth_state.create_oauth_state()
    with pytest.raises(ValueError):
        oauth_state.validate_oauth_state(state + "tampered")


def test_oauth_state_rejects_wrong_purpose(monkeypatch):
    monkeypatch.setattr(oauth_state, "get_oauth_state_secret", lambda: "test-secret")
    state = URLSafeTimedSerializer("test-secret", salt=oauth_state._SALT).dumps({"purpose": "other"})
    with pytest.raises(ValueError):
        oauth_state.validate_oauth_state(state)
