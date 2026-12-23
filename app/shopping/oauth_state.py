import secrets

from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import delete

from app.db.session import create_session_factory
from app.shopping.models import ShoppingOAuthState
from app.shopping.oauth_config import get_oauth_state_secret

_SALT = "shopping-agent-gmail-oauth-v1"


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_oauth_state_secret(), salt=_SALT)


def create_oauth_state(code_verifier: str) -> str:
    nonce = secrets.token_urlsafe(32)
    Session = create_session_factory()
    with Session() as session:
        session.add(ShoppingOAuthState(nonce=nonce, code_verifier=code_verifier))
        session.commit()
    return _serializer().dumps({"purpose": "gmail-connect", "nonce": nonce})


def validate_oauth_state(state: str, max_age_seconds: int = 600) -> str:
    try:
        payload = _serializer().loads(state, max_age=max_age_seconds)
    except BadSignature as exc:
        raise ValueError("Invalid or expired OAuth state") from exc
    if not isinstance(payload, dict) or payload.get("purpose") != "gmail-connect":
        raise ValueError("Invalid OAuth state purpose")
    nonce = payload.get("nonce")
    if not isinstance(nonce, str) or not nonce:
        raise ValueError("Invalid OAuth state nonce")

    # Atomic one-time consumption: a replay cannot pass after the first callback.
    Session = create_session_factory()
    with Session() as session:
        result = session.execute(
            delete(ShoppingOAuthState)
            .where(ShoppingOAuthState.nonce == nonce)
            .returning(ShoppingOAuthState.code_verifier)
        )
        code_verifier = result.scalar_one_or_none()
        session.commit()
        if not code_verifier:
            raise ValueError("OAuth state has already been used or is unknown")
        return code_verifier
