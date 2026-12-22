from itsdangerous import BadSignature, URLSafeTimedSerializer

from app.shopping.oauth_config import get_oauth_state_secret

_SALT = "shopping-agent-gmail-oauth-v1"


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_oauth_state_secret(), salt=_SALT)


def create_oauth_state() -> str:
    return _serializer().dumps({"purpose": "gmail-connect"})


def validate_oauth_state(state: str, max_age_seconds: int = 600) -> None:
    try:
        payload = _serializer().loads(state, max_age=max_age_seconds)
    except BadSignature as exc:
        raise ValueError("Invalid or expired OAuth state") from exc
    if payload != {"purpose": "gmail-connect"}:
        raise ValueError("Invalid OAuth state purpose")
