import pytest
from itsdangerous import URLSafeTimedSerializer

from app.shopping import oauth_state


class FakeResult:
    def __init__(self, code_verifier):
        self.code_verifier = code_verifier

    def scalar_one_or_none(self):
        return self.code_verifier


class FakeSession:
    def __init__(self, consumed):
        self.consumed = consumed
        self.added = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def add(self, value):
        self.added.append(value)

    def commit(self):
        pass

    def execute(self, statement):
        if self.consumed:
            return FakeResult(None)
        self.consumed = True
        return FakeResult(self.added[0].code_verifier)


def test_oauth_state_is_one_time(monkeypatch):
    monkeypatch.setattr(oauth_state, "get_oauth_state_secret", lambda: "test-secret")
    fake = FakeSession(False)
    monkeypatch.setattr(oauth_state, "create_session_factory", lambda: lambda: fake)
    state = oauth_state.create_oauth_state("test-code-verifier")
    assert len(fake.added) == 1
    assert fake.added[0].code_verifier == "test-code-verifier"
    assert oauth_state.validate_oauth_state(state) == "test-code-verifier"
    with pytest.raises(ValueError, match="already been used"):
        oauth_state.validate_oauth_state(state)


def test_oauth_state_rejects_tampering(monkeypatch):
    monkeypatch.setattr(oauth_state, "get_oauth_state_secret", lambda: "test-secret")
    state = URLSafeTimedSerializer("test-secret", salt=oauth_state._SALT).dumps(
        {"purpose": "gmail-connect", "nonce": "nonce"}
    )
    monkeypatch.setattr(oauth_state, "create_session_factory", lambda: lambda: FakeSession(False))
    with pytest.raises(ValueError, match="Invalid"):
        oauth_state.validate_oauth_state(state + "tampered")


def test_oauth_state_rejects_wrong_purpose(monkeypatch):
    monkeypatch.setattr(oauth_state, "get_oauth_state_secret", lambda: "test-secret")
    state = URLSafeTimedSerializer("test-secret", salt=oauth_state._SALT).dumps(
        {"purpose": "other", "nonce": "nonce"}
    )
    with pytest.raises(ValueError, match="purpose"):
        oauth_state.validate_oauth_state(state)
