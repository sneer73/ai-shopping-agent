import os


def required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"{name} must be configured before Gmail OAuth is enabled")
    return value


def get_oauth_state_secret() -> str:
    return required_env("GMAIL_OAUTH_STATE_SECRET")


def get_connect_key() -> str:
    return required_env("GMAIL_CONNECT_KEY")


def get_allowed_google_email() -> str:
    return required_env("GMAIL_ALLOWED_EMAIL").strip().lower()


def get_google_client_config() -> dict:
    return {
        "web": {
            "client_id": required_env("GOOGLE_OAUTH_CLIENT_ID"),
            "client_secret": required_env("GOOGLE_OAUTH_CLIENT_SECRET"),
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [required_env("GOOGLE_OAUTH_REDIRECT_URI")],
        }
    }


def get_secret_manager_project() -> str:
    return required_env("GOOGLE_CLOUD_PROJECT")
