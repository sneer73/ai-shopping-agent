import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token
from google_auth_oauthlib.flow import Flow
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import delete, select

from app.db.session import create_session_factory
from app.shopping.models import ShoppingOAuthState, ShoppingUserSession
from app.shopping.oauth_config import (
    get_allowed_google_email,
    get_google_client_config,
    required_env,
)

router = APIRouter(prefix="/api/auth", tags=["authentication"])

SESSION_COOKIE = "shopping_agent_session"
SESSION_MAX_AGE = 60 * 60 * 12
STATE_SALT = "shopping-agent-login-state-v1"
LOGIN_SCOPES = ["openid", "https://www.googleapis.com/auth/userinfo.email"]


def _serializer(salt: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(required_env("SHOPPING_SESSION_SECRET"), salt=salt)


def _login_redirect_uri() -> str:
    return required_env("GOOGLE_LOGIN_REDIRECT_URI")


def _hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _new_state() -> tuple[str, str]:
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    Session = create_session_factory()
    with Session() as session:
        session.add(ShoppingOAuthState(nonce=nonce, code_verifier=verifier))
        session.commit()
    state = _serializer(STATE_SALT).dumps({"purpose": "shopping-login", "nonce": nonce})
    return state, verifier


def _consume_state(state: str) -> str:
    try:
        payload = _serializer(STATE_SALT).loads(state, max_age=600)
    except (BadSignature, SignatureExpired) as exc:
        raise ValueError("Invalid or expired login state") from exc
    if not isinstance(payload, dict) or payload.get("purpose") != "shopping-login":
        raise ValueError("Invalid login state")
    nonce = payload.get("nonce")
    if not isinstance(nonce, str) or not nonce:
        raise ValueError("Invalid login state")
    Session = create_session_factory()
    with Session() as session:
        result = session.execute(
            delete(ShoppingOAuthState)
            .where(ShoppingOAuthState.nonce == nonce)
            .returning(ShoppingOAuthState.code_verifier)
        )
        verifier = result.scalar_one_or_none()
        session.commit()
    if not verifier:
        raise ValueError("Login state already used or unknown")
    return verifier


def _issue_session(email: str, google_sub: str) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    Session = create_session_factory()
    with Session() as session:
        session.add(ShoppingUserSession(
            token_hash=_hash_session_token(token),
            email=email,
            google_sub=google_sub,
            expires_at=now + timedelta(seconds=SESSION_MAX_AGE),
        ))
        session.commit()
    return token


def _session_payload(request: Request) -> dict | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or len(token) > 256:
        return None
    now = datetime.now(timezone.utc)
    Session = create_session_factory()
    with Session() as session:
        record = session.execute(
            select(ShoppingUserSession).where(
                ShoppingUserSession.token_hash == _hash_session_token(token),
                ShoppingUserSession.expires_at > now,
                ShoppingUserSession.email == get_allowed_google_email(),
            )
        ).scalar_one_or_none()
        if record is None:
            return None
        return {"email": record.email, "google_sub": record.google_sub}


def _revoke_session(request: Request) -> None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or len(token) > 256:
        return
    Session = create_session_factory()
    with Session() as session:
        session.execute(
            delete(ShoppingUserSession).where(
                ShoppingUserSession.token_hash == _hash_session_token(token)
            )
        )
        session.commit()


def _require_same_origin(request: Request) -> None:
    expected = required_env("SHOPPING_FRONTEND_ORIGIN").rstrip("/")
    origin = request.headers.get("origin", "").rstrip("/")
    if origin != expected:
        raise HTTPException(status_code=403, detail="Invalid request origin")


@router.get("/google")
def google_login():
    config = get_google_client_config()
    state, verifier = _new_state()
    flow = Flow.from_client_config(
        config,
        scopes=LOGIN_SCOPES,
        state=state,
        code_verifier=verifier,
        autogenerate_code_verifier=False,
    )
    flow.redirect_uri = _login_redirect_uri()
    authorization_url, _ = flow.authorization_url(
        access_type="online",
        prompt="select_account",
        code_challenge_method="S256",
    )
    return RedirectResponse(authorization_url, status_code=302)


@router.get("/google/callback")
def google_callback(code: str, state: str):
    try:
        verifier = _consume_state(state)
        config = get_google_client_config()
        flow = Flow.from_client_config(
            config,
            scopes=LOGIN_SCOPES,
            state=state,
            code_verifier=verifier,
            autogenerate_code_verifier=False,
        )
        flow.redirect_uri = _login_redirect_uri()
        flow.fetch_token(code=code)
        raw_id_token = flow.credentials.id_token
        if not raw_id_token:
            raise ValueError("Google did not return an ID token")
        profile = id_token.verify_oauth2_token(
            raw_id_token, GoogleAuthRequest(), audience=config["web"]["client_id"]
        )
        email = str(profile.get("email", "")).strip().lower()
        if profile.get("email_verified") is not True or email != get_allowed_google_email():
            raise ValueError("Google account is not authorized")
        google_sub = str(profile.get("sub", "")).strip()
        if not google_sub:
            raise ValueError("Google account subject is missing")
        session_token = _issue_session(email, google_sub)
    except Exception as exc:
        # Do not expose provider details, authorization codes, tokens or state.
        raise HTTPException(status_code=401, detail="Google sign-in failed or account is not allowed") from exc

    frontend = required_env("SHOPPING_FRONTEND_ORIGIN").rstrip("/")
    response = RedirectResponse(frontend + "/?login=success", status_code=303)
    response.set_cookie(
        key=SESSION_COOKIE,
        value=session_token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )
    return response


@router.get("/me")
def auth_me(request: Request):
    payload = _session_payload(request)
    if not payload:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {"authenticated": True, "email": payload["email"]}


@router.post("/logout")
def auth_logout(request: Request):
    _require_same_origin(request)
    _revoke_session(request)
    response = Response(status_code=204)
    response.delete_cookie(key=SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    return response
