import hmac
from datetime import datetime, timezone

from fastapi import APIRouter, Header, HTTPException, Query
from sqlalchemy import select

from app.db.session import create_session_factory
from app.shopping.gmail_oauth import build_authorization_url, exchange_authorization_code
from app.shopping.models import ShoppingSourceConnection
from app.shopping.oauth_config import get_connect_key
from app.shopping.secret_store import GoogleSecretStore

router = APIRouter(prefix="/api/connections/gmail", tags=["gmail-connection"])


@router.get("/authorize")
def authorize_gmail(x_shopping_connect_key: str = Header(default="")):
    try:
        if not hmac.compare_digest(x_shopping_connect_key, get_connect_key()):
            raise HTTPException(status_code=401, detail="Unauthorized")
        return {"authorization_url": build_authorization_url()}
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/callback")
def gmail_callback(code: str = Query(min_length=1), state: str = Query(min_length=1)):
    try:
        credential_payload = exchange_authorization_code(code, state)
        store = GoogleSecretStore()
        Session = create_session_factory()
        with Session() as session:
            connected = session.scalar(
                select(ShoppingSourceConnection).where(
                    ShoppingSourceConnection.provider == "gmail",
                    ShoppingSourceConnection.status == "connected",
                )
            )
            if connected:
                raise HTTPException(
                    status_code=409,
                    detail="A Gmail account is already connected. Disconnect it before connecting another account.",
                )
            connection = ShoppingSourceConnection(
                provider="gmail",
                external_account_id=credential_payload["google_account_id"],
                account_label=credential_payload["google_email"],
                status="connected",
                granted_scopes=credential_payload["scopes"],
                connected_at=datetime.now(timezone.utc),
            )
            session.add(connection)
            session.flush()
            secret_ref = store.put(str(connection.id), credential_payload)
            connection.token_secret_ref = secret_ref
            session.commit()
        return {"status": "connected", "message": "Gmail account connected. You can close this page."}
    except HTTPException:
        raise
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        # Do not expose provider responses, tokens, or exception text to the client.
        raise HTTPException(status_code=502, detail="Gmail connection could not be completed") from exc
