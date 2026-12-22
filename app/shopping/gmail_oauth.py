from google_auth_oauthlib.flow import Flow

from app.shopping.oauth_config import get_google_client_config
from app.shopping.oauth_state import create_oauth_state, validate_oauth_state

GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


def build_authorization_url() -> str:
    flow = Flow.from_client_config(
        get_google_client_config(),
        scopes=[GMAIL_READONLY_SCOPE],
        state=create_oauth_state(),
    )
    flow.redirect_uri = get_google_client_config()["web"]["redirect_uris"][0]
    url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="false",
        prompt="consent",
    )
    return url


def exchange_authorization_code(code: str, state: str) -> dict:
    validate_oauth_state(state)
    config = get_google_client_config()
    flow = Flow.from_client_config(
        config,
        scopes=[GMAIL_READONLY_SCOPE],
        state=state,
    )
    flow.redirect_uri = config["web"]["redirect_uris"][0]
    flow.fetch_token(code=code)
    credentials = flow.credentials
    if not credentials.refresh_token:
        raise ValueError("Google did not return a refresh token; reconnect with consent")
    return {
        "token": credentials.token,
        "refresh_token": credentials.refresh_token,
        "token_uri": credentials.token_uri,
        "client_id": credentials.client_id,
        "client_secret": credentials.client_secret,
        "scopes": list(credentials.scopes or [GMAIL_READONLY_SCOPE]),
    }
