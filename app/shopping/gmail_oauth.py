import logging
import re
import secrets

from google_auth_oauthlib.flow import Flow

from app.shopping.oauth_config import get_allowed_google_email, get_google_client_config
from app.shopping.oauth_state import create_oauth_state, validate_oauth_state

logger = logging.getLogger(__name__)

GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GOOGLE_EMAIL_SCOPE = "https://www.googleapis.com/auth/userinfo.email"
OPENID_SCOPE = "openid"
GMAIL_OAUTH_SCOPES = [OPENID_SCOPE, GMAIL_READONLY_SCOPE, GOOGLE_EMAIL_SCOPE]


def _log_oauth_step_failure(step: str, exc: Exception) -> None:
    provider_error = getattr(exc, "error", None)
    if not isinstance(provider_error, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", provider_error):
        provider_error = "unavailable"
    http_status = getattr(exc, "status_code", None)
    if not isinstance(http_status, int):
        response = getattr(exc, "response", None)
        http_status = getattr(response, "status_code", None)
    if not isinstance(http_status, int):
        http_status = 0
    description = getattr(exc, "description", None)
    if not isinstance(description, str):
        description = ""
    description = re.sub(r"[^A-Za-z0-9 _.,:;()/-]", "", description)[:160]

    # Warning instances can be raised by oauthlib when warnings are configured
    # as errors. Log only a short, sanitized message; never expose URLs,
    # authorization codes, state values, tokens, or credential material.
    warning_message = ""
    if isinstance(exc, Warning):
        warning_message = str(exc)
        warning_message = re.sub(r"https?://[^\\s]+", "[url]", warning_message)
        warning_message = re.sub(
            r"(?i)\\b(code|state|access_token|refresh_token|client_secret|authorization)\\s*[:=]\\s*[^,\\s;]+",
            r"\\1=[redacted]",
            warning_message,
        )
        warning_message = re.sub(r"[^A-Za-z0-9 _.,:;()/-]", "", warning_message)[:160]

    logger.error(
        "Gmail OAuth step failed step=%s exception_type=%s provider_error=%s "
        "http_status=%s provider_description=%s warning_message=%s",
        step,
        type(exc).__name__,
        provider_error,
        http_status,
        description or "unavailable",
        warning_message or "unavailable",
    )


def build_authorization_url() -> str:
    config = get_google_client_config()
    code_verifier = secrets.token_urlsafe(64)
    state = create_oauth_state(code_verifier)
    flow = Flow.from_client_config(
        config,
        scopes=GMAIL_OAUTH_SCOPES,
        state=state,
        code_verifier=code_verifier,
        autogenerate_code_verifier=False,
    )
    flow.redirect_uri = config["web"]["redirect_uris"][0]
    url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="false",
        prompt="consent",
        code_challenge_method="S256",
    )
    return url


def exchange_authorization_code(code: str, state: str) -> dict:
    try:
        code_verifier = validate_oauth_state(state)
    except Exception as exc:
        _log_oauth_step_failure("state_validation", exc)
        raise

    try:
        config = get_google_client_config()
        flow = Flow.from_client_config(
            config,
            scopes=GMAIL_OAUTH_SCOPES,
            state=state,
            code_verifier=code_verifier,
            autogenerate_code_verifier=False,
        )
        flow.redirect_uri = config["web"]["redirect_uris"][0]
    except Exception as exc:
        _log_oauth_step_failure("flow_configuration", exc)
        raise

    try:
        flow.fetch_token(code=code)
        credentials = flow.credentials
    except Exception as exc:
        _log_oauth_step_failure("token_exchange", exc)
        raise

    if not credentials.refresh_token:
        raise ValueError("Google did not return a refresh token; reconnect with consent")

    # Ask Google for the identity associated with this access token.
    import requests

    try:
        response = requests.get(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {credentials.token}"},
            timeout=10,
        )
        response.raise_for_status()
        profile = response.json()
    except Exception as exc:
        _log_oauth_step_failure("userinfo_request", exc)
        raise

    try:
        email = str(profile.get("email", "")).strip().lower()
        if not email or profile.get("verified_email") is not True:
            raise ValueError("Google account email is missing or not verified")
        if email != get_allowed_google_email():
            raise ValueError("This Google account is not on the Shopping Agent allowlist")
    except Exception as exc:
        _log_oauth_step_failure("identity_validation", exc)
        raise

    return {
        "token": credentials.token,
        "refresh_token": credentials.refresh_token,
        "token_uri": credentials.token_uri,
        "client_id": credentials.client_id,
        "client_secret": credentials.client_secret,
        "scopes": list(credentials.scopes or GMAIL_OAUTH_SCOPES),
        "google_account_id": str(profile.get("id", "")),
        "google_email": email,
    }
