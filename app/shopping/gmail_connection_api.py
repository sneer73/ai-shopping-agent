import hmac
import logging
import re
from datetime import datetime, timezone
from html.parser import HTMLParser

from fastapi import APIRouter, Header, HTTPException, Query, Request
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials
import requests
from sqlalchemy import select

from app.db.session import create_session_factory
from app.shopping.gmail_oauth import build_authorization_url, exchange_authorization_code
from app.shopping.auth_api import _require_same_origin, _session_payload
from app.shopping.models import ShoppingSourceConnection
from app.shopping.oauth_config import get_connect_key, get_google_client_config
from app.shopping.secret_store import GoogleSecretStore


import hashlib
import base64
import html
import json

def gmail_import_dry_run(x_shopping_connect_key: str = Header(default="")):
    """Show the exact Allegro records that would be inserted; perform no writes."""
    if not hmac.compare_digest(x_shopping_connect_key, get_connect_key()):
        raise HTTPException(status_code=401, detail="Unauthorized")

    # Reuse the already-tested read-only preview pipeline. It fetches Allegro
    # order confirmations and normalizes the source data without persisting it.
    preview = gmail_import_preview(
        x_shopping_connect_key=x_shopping_connect_key,
        limit=100,
        page_token=None,
    )
    if preview.get("has_more"):
        raise HTTPException(
            status_code=409,
            detail="Preview has additional pages; complete pagination before dry-run.",
        )

    Session = create_session_factory()
    with Session() as session:
        connection = session.scalar(
            select(ShoppingSourceConnection).where(
                ShoppingSourceConnection.provider == "gmail",
                ShoppingSourceConnection.status == "connected",
            )
        )
        if connection is None:
            raise HTTPException(status_code=409, detail="Gmail is not connected")

        from app.shopping.models import ShoppingOrder, ShoppingOrderEvidence

        orders = preview.get("normalized_orders", [])
        order_numbers = [
            order["order_number"]
            for order in orders
            if order.get("order_number")
        ]
        existing_orders = {}
        if order_numbers:
            rows = session.scalars(
                select(ShoppingOrder).where(
                    ShoppingOrder.source_connection_id == connection.id,
                    ShoppingOrder.source_order_id.in_(order_numbers),
                )
            ).all()
            existing_orders = {row.source_order_id: row for row in rows}

        evidence_ids = sorted({
            message_id
            for order in orders
            for message_id in order.get("source_message_ids", [])
        })
        existing_evidence = set()
        if evidence_ids:
            existing_evidence = set(session.scalars(
                select(ShoppingOrderEvidence.external_reference).where(
                    ShoppingOrderEvidence.source_connection_id == connection.id,
                    ShoppingOrderEvidence.external_reference.in_(evidence_ids),
                )
            ).all())

        planned_orders = []
        new_product_count = 0
        skipped_order_count = 0
        for order in orders:
            existing = existing_orders.get(order["order_number"])
            action = "skip_existing" if existing else "create"
            if existing:
                skipped_order_count += 1
            else:
                new_product_count += len(order.get("products", []))

            planned_orders.append({
                "action": action,
                "reason": "source_order_id_already_exists" if existing else "not_found_in_database",
                "existing_database_id": existing.id if existing else None,
                "order_number": order.get("order_number"),
                "order_date": order.get("order_date"),
                "seller": order.get("seller"),
                "currency": order.get("currency") or "PLN",
                "total_amount": order.get("total"),
                "products_subtotal": order.get("products_subtotal"),
                "unallocated_amount": order.get("unallocated_amount"),
                "products": [
                    {
                        "title": product.get("name"),
                        "quantity": product.get("quantity") or "1",
                        "unit_price": product.get("unit_price"),
                        "line_total": (
                            str(
                                __import__("decimal").Decimal(str(product.get("unit_price") or "0"))
                                * __import__("decimal").Decimal(str(product.get("quantity") or "1"))
                            )
                            if product.get("unit_price") is not None
                            else None
                        ),
                        "product_url": product.get("product_url"),
                        "condition_user_confirmed": "new",
                    }
                    for product in order.get("products", [])
                ],
                "source_message_ids": order.get("source_message_ids", []),
            })

        planned_evidence_count = sum(
            1
            for order in orders
            if order["order_number"] not in existing_orders
            for message_id in order.get("source_message_ids", [])
            if message_id not in existing_evidence
        )

        return {
            "status": "dry_run_only",
            "account": connection.account_label,
            "source": "allegro_via_gmail",
            "lookback_days": preview.get("lookback_days"),
            "orders_found": len(orders),
            "orders_to_create": len(orders) - skipped_order_count,
            "orders_to_skip": skipped_order_count,
            "products_to_create": new_product_count,
            "evidence_to_create": planned_evidence_count,
            "orders": planned_orders,
            "database_writes": False,
            "gmail_messages_read": preview.get("message_bodies_read_count", 0),
            "note": (
                "Dry run only. Product condition is user-confirmed as new and will be persisted. "
                "Unallocated order amounts are stored separately, not assigned to a cost category."
            ),
        }

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/connections/gmail", tags=["gmail-connection"])


def _log_oauth_config_fingerprint(event: str) -> None:
    """Log comparable, non-reversible OAuth config diagnostics without secrets."""
    config = get_google_client_config()["web"]
    client_id = config["client_id"]
    client_secret = config["client_secret"]
    redirect_uri = config["redirect_uris"][0]
    secret_fingerprint = hashlib.sha256(client_secret.encode("utf-8")).hexdigest()[:12]
    logger.warning(
        "Gmail OAuth config event=%s client_id_suffix=%s client_secret_length=%s "
        "client_secret_fingerprint=%s redirect_uri=%s",
        event,
        client_id[-8:],
        len(client_secret),
        secret_fingerprint,
        redirect_uri,
    )


@router.get("/status")
def gmail_connection_status(x_shopping_connect_key: str = Header(default="")):
    """Return safe Gmail connection metadata without exposing credential material."""
    if not hmac.compare_digest(x_shopping_connect_key, get_connect_key()):
        raise HTTPException(status_code=401, detail="Unauthorized")
    Session = create_session_factory()
    with Session() as session:
        connection = session.scalar(
            select(ShoppingSourceConnection).where(
                ShoppingSourceConnection.provider == "gmail",
                ShoppingSourceConnection.status == "connected",
            )
        )
        if connection is None:
            return {"status": "not_connected"}

        return {
            "status": connection.status,
            "account": connection.account_label,
            "granted_scopes": connection.granted_scopes,
            "connected_at": (
                connection.connected_at.isoformat()
                if connection.connected_at is not None
                else None
            ),
            "last_synced_at": (
                connection.last_synced_at.isoformat()
                if connection.last_synced_at is not None
                else None
            ),
            "credentials_reference_present": bool(connection.token_secret_ref),
        }


@router.get("/test-read")
def gmail_test_read_one_header(x_shopping_connect_key: str = Header(default="")):
    """Verify Gmail access by reading headers of at most one message; store nothing."""
    if not hmac.compare_digest(x_shopping_connect_key, get_connect_key()):
        raise HTTPException(status_code=401, detail="Unauthorized")

    Session = create_session_factory()
    with Session() as session:
        connection = session.scalar(
            select(ShoppingSourceConnection).where(
                ShoppingSourceConnection.provider == "gmail",
                ShoppingSourceConnection.status == "connected",
            )
        )
        if connection is None or not connection.token_secret_ref:
            raise HTTPException(status_code=409, detail="Gmail is not connected")

        secret_ref = connection.token_secret_ref
        account = connection.account_label

    try:
        payload = GoogleSecretStore().get(secret_ref)
        credentials = Credentials(
            token=payload.get("token"),
            refresh_token=payload["refresh_token"],
            token_uri=payload["token_uri"],
            client_id=payload["client_id"],
            client_secret=payload["client_secret"],
            scopes=payload.get("scopes"),
        )
        credentials.refresh(GoogleAuthRequest())

        listing = requests.get(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages",
            headers={"Authorization": f"Bearer {credentials.token}"},
            params={"maxResults": 1},
            timeout=15,
        )
        listing.raise_for_status()
        messages = listing.json().get("messages", [])
        if not messages:
            return {"status": "ok", "account": account, "message_found": False}

        message = requests.get(
            f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{messages[0]['id']}",
            headers={"Authorization": f"Bearer {credentials.token}"},
            params={
                "format": "metadata",
                "metadataHeaders": ["From", "Subject", "Date"],
            },
            timeout=15,
        )
        message.raise_for_status()
        headers = {
            item.get("name", "").lower(): item.get("value", "")
            for item in message.json().get("payload", {}).get("headers", [])
            if item.get("name", "").lower() in {"from", "subject", "date"}
        }
        return {
            "status": "ok",
            "account": account,
            "message_found": True,
            "headers": headers,
        }
    except Exception as exc:
        logger.error(
            "Gmail read-only test failed exception_type=%s",
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=502,
            detail="Gmail read-only test failed; check application logs",
        ) from exc


@router.get("/authorize")
def authorize_gmail(x_shopping_connect_key: str = Header(default="")):
    try:
        if not hmac.compare_digest(x_shopping_connect_key, get_connect_key()):
            raise HTTPException(status_code=401, detail="Unauthorized")
        _log_oauth_config_fingerprint("authorize")
        return {"authorization_url": build_authorization_url()}
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/callback")
def gmail_callback(code: str = Query(min_length=1), state: str = Query(min_length=1)):
    stage = "oauth_exchange_and_identity"
    try:
        _log_oauth_config_fingerprint("callback")
        credential_payload = exchange_authorization_code(code, state)

        stage = "secret_store_initialization"
        store = GoogleSecretStore()

        stage = "database_session_initialization"
        Session = create_session_factory()
        with Session() as session:
            stage = "existing_connection_lookup"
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

            stage = "database_connection_insert"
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

            stage = "secret_manager_write"
            secret_ref = store.put(credential_payload)
            connection.token_secret_ref = secret_ref

            stage = "database_commit"
            session.commit()

        return {"status": "connected", "message": "Gmail account connected. You can close this page."}
    except HTTPException:
        raise
    except (ValueError, RuntimeError) as exc:
        logger.error(
            "Gmail callback failed at stage=%s exception_type=%s",
            stage,
            type(exc).__name__,
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        # OAuth libraries expose a short protocol error code (for example,
        # "invalid_grant"). Log only that code and a numeric HTTP status when
        # available. Never log exception text, descriptions, URLs, codes, state,
        # tokens, provider response bodies, or credential payloads.
        provider_error = getattr(exc, "error", None)
        if not isinstance(provider_error, str) or not re.fullmatch(
            r"[A-Za-z0-9_.-]{1,64}", provider_error
        ):
            provider_error = "unavailable"
        http_status = getattr(exc, "status_code", None)
        if not isinstance(http_status, int):
            response = getattr(exc, "response", None)
            http_status = getattr(response, "status_code", None)
        if not isinstance(http_status, int):
            http_status = 0
        # OAuth error descriptions are provider-supplied. Keep only a short,
        # conservative character set; never log response bodies or request data.
        provider_description = getattr(exc, "description", None)
        if not isinstance(provider_description, str):
            provider_description = ""
        provider_description = re.sub(r"[^A-Za-z0-9 _.,:;()/-]", "", provider_description)[:160]
        logger.error(
            "Gmail callback failed at stage=%s exception_type=%s provider_error=%s "
            "http_status=%s provider_description=%s",
            stage,
            type(exc).__name__,
            provider_error,
            http_status,
            provider_description or "unavailable",
        )
        raise HTTPException(status_code=502, detail="Gmail connection could not be completed") from exc


def _build_gmail_purchase_query(gmail_after: str) -> str:
    """Find native Allegro mail and forwarded Allegro purchase confirmations."""
    return (
        f'after:{gmail_after} {{from:allegro.pl subject:"zapłaciłeś" '
        f'subject:"zaplaciles" subject:"kupiłeś" subject:"kupiles"}}'
    )


def _classify_purchase_message(sender: str, subject: str) -> str | None:
    """Keep only Allegro order/payment/shipping evidence; reject account and promo mail."""
    text = f"{sender} {subject}".casefold()
    if any(term in text for term in (
        "zmiana adresu e-mail", "nowa wiadomość", "centrum wiadomości",
        "czekamy na twoją ocenę", "zajrzyj do ulubionej", "ulubione oferty",
        "newsletter", "oferta tygodnia", "promocja",
    )):
        return None
    if any(term in text for term in (
        "płatność", "platnosc", "płatność", "nie udała", "nie udana",
        "nie opłaciłeś", "nie oplaciles",
    )):
        return None
    if "kupiłeś" in text or "kupiles" in text:
        return "order_confirmation"
    if "zapłaciłeś" in text or "zaplaciles" in text:
        return "payment_confirmation"
    if "przesyłka" in text and ("zawiera produkt" in text or "czeka na odbiór" in text):
        return "shipping_update"
    if "zamówienie" in text or "zamowienie" in text:
        return "order_confirmation"
    return None


class _ReadableEmailHTMLParser(HTMLParser):
    """Extract visible HTML text and schema.org JSON-LD, ignoring CSS and scripts."""

    BLOCK_TAGS = {
        "br", "p", "div", "tr", "td", "th", "li", "table", "h1", "h2",
        "h3", "h4", "section", "article",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text_parts: list[str] = []
        self.jsonld_parts: list[str] = []
        self._ignored_depth = 0
        self._jsonld_depth = 0
        self._current_jsonld: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag in {"style", "script"}:
            if tag == "script" and "ld+json" in (attributes.get("type") or "").lower():
                self._jsonld_depth = 1
                self._current_jsonld = []
            else:
                self._ignored_depth += 1
        elif not self._ignored_depth and tag in self.BLOCK_TAGS:
            self.text_parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._jsonld_depth:
            self.jsonld_parts.append("".join(self._current_jsonld))
            self._current_jsonld = []
            self._jsonld_depth = 0
        elif tag in {"style", "script"} and self._ignored_depth:
            self._ignored_depth -= 1
        elif not self._ignored_depth and tag in self.BLOCK_TAGS:
            self.text_parts.append(" ")

    def handle_data(self, data: str) -> None:
        if self._jsonld_depth:
            self._current_jsonld.append(data)
        elif not self._ignored_depth:
            self.text_parts.append(data)


def _iter_order_objects(value):
    """Yield schema.org Order objects from nested JSON-LD containers."""
    if isinstance(value, list):
        for child in value:
            yield from _iter_order_objects(child)
    elif isinstance(value, dict):
        types = value.get("@type", [])
        if types == "Order" or (isinstance(types, list) and "Order" in types):
            yield value
        else:
            for child in value.values():
                if isinstance(child, (dict, list)):
                    yield from _iter_order_objects(child)


def _parse_polish_order_date(text: str) -> str | None:
    """Parse the purchase date embedded in a forwarded Polish Allegro email."""
    months = {
        "stycznia": 1, "lutego": 2, "marca": 3, "kwietnia": 4,
        "maja": 5, "czerwca": 6, "lipca": 7, "sierpnia": 8,
        "września": 9, "października": 10, "listopada": 11, "grudnia": 12,
    }
    match = re.search(
        r"\bz dnia\s+(\d{1,2})\s+([a-ząćęłńóśźż]+)\s+(\d{4}),\s*(\d{1,2}):(\d{2})",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    day, month_name, year, hour, minute = match.groups()
    month = months.get(month_name.casefold())
    if month is None:
        return None
    try:
        return datetime(
            int(year), month, int(day), int(hour), int(minute)
        ).strftime("%d.%m.%Y, %H:%M")
    except ValueError:
        return None


def _parse_polish_money(value: str) -> str | None:
    """Convert a Polish zł amount to a decimal string without guessing."""
    from decimal import Decimal, InvalidOperation

    normalized = re.sub(r"\s+", "", value).replace(",", ".")
    try:
        return str(Decimal(normalized).quantize(Decimal("0.01")))
    except (InvalidOperation, ValueError):
        return None


def _normalize_forwarded_allegro_message(message: dict) -> list[dict]:
    """Extract seller-specific orders and products from a forwarded plain-text email."""
    body = message.get("body_text")
    if not isinstance(body, str) or not body.strip():
        return []

    # Proton's forwarded-message representation prefixes quoted lines with ">". 
    lines = [
        re.sub(r"^\s*>\s?", "", line).strip()
        for line in body.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    ]
    clean_body = "\n".join(lines)
    order_date = _parse_polish_order_date(clean_body)
    message_id = message.get("message_id")

    seller_markers = list(re.finditer(
        r"(?im)^\s*od\s+([^\r\n]+?)\s*$",
        clean_body,
    ))
    normalized_orders = []

    for index, marker in enumerate(seller_markers):
        block_start = marker.end()
        block_end = seller_markers[index + 1].start() if index + 1 < len(seller_markers) else len(clean_body)
        block = clean_body[block_start:block_end]
        seller = html.unescape(marker.group(1)).strip()

        order_match = re.search(
            r"/moje-allegro/zakupy/kupione/([0-9a-fA-F-]{36})(?:[?/)])",
            block,
        )
        if not order_match:
            continue
        order_number = order_match.group(1)

        product_links = [
            match for match in re.finditer(
                r"\[(?P<name>[^\]]+)\]\((?P<url>https?://[^)\s]+/oferta/[^)\s]+)\)",
                block,
                flags=re.IGNORECASE,
            )
            if not re.fullmatch(r"\(\d{6,}\)", match.group("name").strip())
        ]
        products = []
        for product_index, product_match in enumerate(product_links):
            name = html.unescape(product_match.group("name")).strip()
            product_url = html.unescape(product_match.group("url"))
            next_product_start = (
                product_links[product_index + 1].start()
                if product_index + 1 < len(product_links)
                else len(block)
            )
            product_section = block[product_match.end():next_product_start]
            product_section = re.split(
                r"(?im)^\s*(?:Metoda dostawy|Przejdź do Szczegółów zakupu|Masz wątpliwości)",
                product_section,
                maxsplit=1,
            )[0]

            quantity = 1
            unit_price = None
            quantity_match = re.search(
                r"(?<!\d)(\d+)\s*[×x]\s*([\d\s]+[,.]\d{2})\s*zł",
                product_section,
                flags=re.IGNORECASE,
            )
            if quantity_match:
                quantity = int(quantity_match.group(1))
                unit_price = _parse_polish_money(quantity_match.group(2))
            else:
                amount_match = re.search(
                    r"([\d\s]+[,.]\d{2})\s*zł",
                    product_section,
                    flags=re.IGNORECASE,
                )
                if amount_match:
                    unit_price = _parse_polish_money(amount_match.group(1))

            # An item without a visible price is not safe to import as a priced line.
            if unit_price is None:
                continue
            products.append({
                "name": name,
                "quantity": str(quantity),
                "unit_price": unit_price,
                "currency": "PLN",
                "product_url": product_url,
            })

        if not products:
            continue

        from decimal import Decimal

        products_subtotal = sum(
            Decimal(product["unit_price"]) * Decimal(product["quantity"])
            for product in products
        ).quantize(Decimal("0.01"))
        normalized_orders.append({
            "order_number": order_number,
            "order_date": order_date,
            "seller": seller,
            "total": str(products_subtotal),
            "currency": "PLN",
            "products": products,
            "source_message_ids": [message_id] if message_id else [],
            "products_subtotal": str(products_subtotal),
            "unallocated_amount": "0.00",
        })

    return normalized_orders


def _normalize_allegro_orders(messages: list[dict]) -> list[dict]:
    """Normalize schema.org orders and forwarded plain-text purchase confirmations."""
    orders: dict[str, dict] = {}
    for message in messages:
        for order in _iter_order_objects(message.get("structured_data", [])):
            order_number = order.get("orderNumber")
            if not isinstance(order_number, str) or not order_number.strip():
                continue
            normalized = orders.setdefault(
                order_number,
                {
                    "order_number": order_number,
                    "order_date": order.get("orderDate"),
                    "seller": html.unescape((order.get("seller") or {}).get("name", ""))
                    if isinstance(order.get("seller"), dict) else None,
                    "total": order.get("price"),
                    "currency": order.get("priceCurrency"),
                    "products": [],
                    "source_message_ids": [],
                },
            )
            message_id = message.get("message_id")
            if message_id and message_id not in normalized["source_message_ids"]:
                normalized["source_message_ids"].append(message_id)

            offers = order.get("acceptedOffer", [])
            if isinstance(offers, dict):
                offers = [offers]
            if not isinstance(offers, list):
                continue
            for offer in offers:
                if not isinstance(offer, dict):
                    continue
                product = offer.get("itemOffered") or {}
                if not isinstance(product, dict):
                    continue
                name = product.get("name")
                if not isinstance(name, str) or not name.strip():
                    continue
                name = html.unescape(name)
                quantity = (offer.get("eligibleQuantity") or {}).get("value", 1)
                line = {
                    "name": name,
                    "quantity": quantity,
                    "unit_price": offer.get("price"),
                    "currency": offer.get("priceCurrency") or order.get("priceCurrency"),
                    "product_url": product.get("url"),
                }
                if line not in normalized["products"]:
                    normalized["products"].append(line)

    # Forwarded Proton messages often have no JSON-LD. Parse their readable text as
    # a fallback, preserving the original schema.org path for native Allegro emails.
    for message in messages:
        for forwarded_order in _normalize_forwarded_allegro_message(message):
            order_number = forwarded_order["order_number"]
            normalized = orders.setdefault(order_number, forwarded_order)
            if normalized is not forwarded_order:
                for key in ("order_date", "seller", "total", "currency"):
                    if not normalized.get(key) and forwarded_order.get(key):
                        normalized[key] = forwarded_order[key]
                for product in forwarded_order["products"]:
                    if product not in normalized["products"]:
                        normalized["products"].append(product)
                for message_id in forwarded_order["source_message_ids"]:
                    if message_id not in normalized["source_message_ids"]:
                        normalized["source_message_ids"].append(message_id)

    # Keep order-level totals separate from product line totals. The difference
    # may include delivery or other fees, so do not label it as shipping without
    # explicit evidence from the source message.
    from decimal import Decimal, InvalidOperation

    for normalized in orders.values():
        product_subtotal = Decimal("0")
        for product in normalized["products"]:
            try:
                product_subtotal += Decimal(str(product.get("unit_price") or "0")) * Decimal(
                    str(product.get("quantity") or "1")
                )
            except (InvalidOperation, ValueError):
                continue
        try:
            order_total = Decimal(str(normalized.get("total") or "0"))
            # Plain-text forwarded orders have no schema.org order total. Their
            # product lines are the defensible subtotal; delivery stays unallocated.
            if normalized.get("unallocated_amount") == "0.00" and not normalized.get("total"):
                order_total = product_subtotal
            difference = order_total - product_subtotal
            normalized["products_subtotal"] = str(product_subtotal.quantize(Decimal("0.01")))
            normalized["unallocated_amount"] = str(difference.quantize(Decimal("0.01")))
        except (InvalidOperation, ValueError):
            normalized["products_subtotal"] = None
            normalized["unallocated_amount"] = None

    return sorted(
        orders.values(),
        key=lambda item: (item.get("order_date") or "", item["order_number"]),
        reverse=True,
    )

def _extract_gmail_content(payload: dict) -> dict:
    """Extract readable text and schema.org JSON-LD from a Gmail MIME payload."""
    plain_parts: list[str] = []
    html_parts: list[str] = []

    def walk(part: dict) -> None:
        mime = part.get("mimeType", "")
        data = (part.get("body") or {}).get("data")
        if data:
            try:
                decoded = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode(
                    "utf-8", errors="replace"
                )
                if mime == "text/plain":
                    plain_parts.append(decoded)
                elif mime == "text/html":
                    html_parts.append(decoded)
            except (ValueError, UnicodeError):
                pass
        for child in part.get("parts", []) or []:
            walk(child)

    walk(payload)
    structured_data = []
    if html_parts:
        parser = _ReadableEmailHTMLParser()
        parser.feed("\\n".join(html_parts))
        visible_text = " ".join(parser.text_parts)
        for raw_json in parser.jsonld_parts:
            try:
                parsed = json.loads(raw_json)
                structured_data.append(parsed)
            except (json.JSONDecodeError, TypeError):
                continue
    else:
        visible_text = ""

    text = "\\n".join(plain_parts) if plain_parts else visible_text
    text = html.unescape(text)
    text = re.sub(r"\\s+", " ", text).strip()
    return {
        "body_text": text[:8000],
        "structured_data": structured_data[:10],
    }


@router.get("/preview")
def gmail_import_preview(
    x_shopping_connect_key: str = Header(default=""),
    limit: int = Query(default=100, ge=1, le=100),
    page_token: str | None = Query(default=None, max_length=2048),
):
    """Preview Allegro order evidence; read bodies only for order confirmations; never persist."""
    if not hmac.compare_digest(x_shopping_connect_key, get_connect_key()):
        raise HTTPException(status_code=401, detail="Unauthorized")

    Session = create_session_factory()
    with Session() as session:
        connection = session.scalar(
            select(ShoppingSourceConnection).where(
                ShoppingSourceConnection.provider == "gmail",
                ShoppingSourceConnection.status == "connected",
            )
        )
        if connection is None or not connection.token_secret_ref:
            raise HTTPException(status_code=409, detail="Gmail is not connected")
        secret_ref = connection.token_secret_ref
        account = connection.account_label

    try:
        payload = GoogleSecretStore().get(secret_ref)
        credentials = Credentials(
            token=payload.get("token"),
            refresh_token=payload["refresh_token"],
            token_uri=payload["token_uri"],
            client_id=payload["client_id"],
            client_secret=payload["client_secret"],
            scopes=payload.get("scopes"),
        )
        credentials.refresh(GoogleAuthRequest())

        from datetime import timedelta

        cutoff = datetime.now(timezone.utc) - timedelta(days=730)
        gmail_after = cutoff.strftime("%Y/%m/%d")
        query = _build_gmail_purchase_query(gmail_after)
        params = {"q": query, "maxResults": limit}
        if page_token:
            params["pageToken"] = page_token
        listing = requests.get(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages",
            headers={"Authorization": f"Bearer {credentials.token}"},
            params=params,
            timeout=20,
        )
        listing.raise_for_status()
        listing_data = listing.json()
        message_refs = listing_data.get("messages", [])

        results = []
        bodies_read = 0
        for message_ref in message_refs:
            message_id = message_ref["id"]
            metadata = requests.get(
                f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{message_id}",
                headers={"Authorization": f"Bearer {credentials.token}"},
                params={
                    "format": "metadata",
                    "metadataHeaders": ["From", "Subject", "Date"],
                },
                timeout=15,
            )
            metadata.raise_for_status()
            headers = {
                item.get("name", "").lower(): item.get("value", "")
                for item in metadata.json().get("payload", {}).get("headers", [])
                if item.get("name", "").lower() in {"from", "subject", "date"}
            }
            category = _classify_purchase_message(
                headers.get("from", ""),
                headers.get("subject", ""),
            )
            if category is None:
                continue

            item = {
                "message_id": message_id,
                "date": headers.get("date"),
                "from": headers.get("from", ""),
                "subject": headers.get("subject", ""),
                "category": category,
            }
            if category in {"order_confirmation", "payment_confirmation"}:
                full = requests.get(
                    f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{message_id}",
                    headers={"Authorization": f"Bearer {credentials.token}"},
                    params={"format": "full"},
                    timeout=20,
                )
                full.raise_for_status()
                item.update(_extract_gmail_content(full.json().get("payload", {})))
                bodies_read += 1
            results.append(item)

        next_page_token = listing_data.get("nextPageToken")
        normalized_orders = _normalize_allegro_orders(results)
        return {
            "status": "preview_only",
            "account": account,
            "lookback_days": 730,
            "returned": len(results),
            "scanned": len(message_refs),
            "limit": limit,
            "messages": results,
            "normalized_orders": normalized_orders,
            "normalized_order_count": len(normalized_orders),
            "normalized_product_count": sum(len(order["products"]) for order in normalized_orders),
            "has_more": bool(next_page_token),
            "next_page_token": next_page_token,
            "persisted": False,
            "message_bodies_read": bodies_read > 0,
            "message_bodies_read_count": bodies_read,
            "note": "Bodies are read for order and payment confirmations; no messages or extracted data are persisted.",
        }
    except Exception as exc:
        logger.error(
            "Gmail import preview failed exception_type=%s",
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=502,
            detail="Gmail preview failed; check application logs",
        ) from exc

def gmail_import_execute(x_shopping_connect_key: str = Header(default="")):
    """Import normalized Allegro orders atomically; safe to repeat without duplicates."""
    if not hmac.compare_digest(x_shopping_connect_key, get_connect_key()):
        raise HTTPException(status_code=401, detail="Unauthorized")

    preview = gmail_import_preview(
        x_shopping_connect_key=x_shopping_connect_key,
        limit=100,
        page_token=None,
    )
    if preview.get("has_more"):
        raise HTTPException(
            status_code=409,
            detail="Preview has additional pages; complete pagination before import.",
        )

    from decimal import Decimal, InvalidOperation
    from hashlib import sha256
    from app.shopping.models import (
        ShoppingImportRun,
        ShoppingOrder,
        ShoppingOrderEvidence,
        ShoppingOrderItem,
    )

    orders = preview.get("normalized_orders", [])
    Session = create_session_factory()
    created_orders = 0
    skipped_orders = 0
    created_items = 0
    created_evidence = 0
    imported_account = None
    import_run_id = None

    try:
        with Session() as session:
            with session.begin():
                connection = session.scalar(
                    select(ShoppingSourceConnection)
                    .where(
                        ShoppingSourceConnection.provider == "gmail",
                        ShoppingSourceConnection.status == "connected",
                    )
                    .with_for_update()
                )
                if connection is None:
                    raise HTTPException(status_code=409, detail="Gmail is not connected")

                imported_account = connection.account_label
                run = ShoppingImportRun(
                    source_connection_id=connection.id,
                    status="running",
                    lookback_months=24,
                    messages_scanned=preview.get("scanned", 0),
                )
                session.add(run)
                session.flush()
                import_run_id = run.id

                for source_order in orders:
                    order_number = source_order.get("order_number")
                    if not order_number:
                        continue
                    deduplication_key = "sha256:" + sha256(
                        f"allegro:{connection.id}:{order_number}".encode("utf-8")
                    ).hexdigest()
                    existing = session.scalar(
                        select(ShoppingOrder).where(
                            ShoppingOrder.source_connection_id == connection.id,
                            (
                                (ShoppingOrder.source_order_id == order_number)
                                | (ShoppingOrder.deduplication_key == deduplication_key)
                            ),
                        )
                    )
                    if existing is not None:
                        skipped_orders += 1
                        # Add products missing from a previously incomplete import.
                        existing_items = session.scalars(
                            select(ShoppingOrderItem).where(ShoppingOrderItem.order_id == existing.id)
                        ).all()
                        existing_keys = {
                            ((item.product_url or '').strip().casefold(), ' '.join(item.title.casefold().split()), str(item.quantity))
                            for item in existing_items
                        }
                        for product in source_order.get('products', []):
                            title = (product.get('name') or 'Unknown product')[:1000]
                            quantity = Decimal(str(product.get('quantity') or '1'))
                            product_url = product.get('product_url')
                            key = ((product_url or '').strip().casefold(), ' '.join(title.casefold().split()), str(quantity))
                            if key in existing_keys:
                                continue
                            unit_price = money(product.get('unit_price'))
                            line_total = (unit_price * quantity).quantize(Decimal('0.01')) if unit_price is not None else None
                            session.add(ShoppingOrderItem(order_id=existing.id, title=title, quantity=quantity, unit_price=unit_price, line_total=line_total, product_url=product_url, condition='new'))
                            created_items += 1
                            existing_keys.add(key)
                        continue

                    ordered_at = None
                    raw_date = source_order.get("order_date")
                    if isinstance(raw_date, str) and raw_date.strip():
                        try:
                            ordered_at = datetime.fromisoformat(
                                raw_date.replace("Z", "+00:00")
                            )
                        except ValueError:
                            try:
                                ordered_at = datetime.strptime(
                                    raw_date, "%d.%m.%Y, %H:%M"
                                ).replace(tzinfo=timezone.utc)
                            except ValueError:
                                ordered_at = None

                    def money(value):
                        if value is None or value == "":
                            return None
                        try:
                            return Decimal(str(value)).quantize(Decimal("0.01"))
                        except (InvalidOperation, ValueError):
                            return None

                    order = ShoppingOrder(
                        source_connection_id=connection.id,
                        source_order_id=order_number,
                        deduplication_key=deduplication_key,
                        ordered_at=ordered_at,
                        seller_name=source_order.get("seller"),
                        currency=(source_order.get("currency") or "PLN")[:3].upper(),
                        total_amount=money(source_order.get("total")),
                        unallocated_amount=money(source_order.get("unallocated_amount")),
                        status="unknown",
                        needs_review=bool(
                            money(source_order.get("unallocated_amount"))
                            and money(source_order.get("unallocated_amount")) != Decimal("0.00")
                        ),
                    )
                    session.add(order)
                    session.flush()
                    created_orders += 1

                    for product in source_order.get("products", []):
                        quantity = Decimal(str(product.get("quantity") or "1"))
                        unit_price = money(product.get("unit_price"))
                        line_total = (
                            (unit_price * quantity).quantize(Decimal("0.01"))
                            if unit_price is not None else None
                        )
                        session.add(
                            ShoppingOrderItem(
                                order_id=order.id,
                                title=(product.get("name") or "Unknown product")[:1000],
                                quantity=quantity,
                                unit_price=unit_price,
                                line_total=line_total,
                                product_url=product.get("product_url"),
                                condition="new",
                            )
                        )
                        created_items += 1

                    for message_id in source_order.get("source_message_ids", []):
                        evidence_exists = session.scalar(
                            select(ShoppingOrderEvidence.id).where(
                                ShoppingOrderEvidence.source_connection_id == connection.id,
                                ShoppingOrderEvidence.external_reference == message_id,
                            )
                        )
                        if evidence_exists is None:
                            session.add(
                                ShoppingOrderEvidence(
                                    order_id=order.id,
                                    source_connection_id=connection.id,
                                    evidence_type="gmail_message",
                                    external_reference=message_id,
                                )
                            )
                            created_evidence += 1

                run.orders_created = created_orders
                run.orders_updated = 0
                run.messages_skipped = 0
                run.status = "completed"
                run.finished_at = datetime.now(timezone.utc)
                connection.last_synced_at = datetime.now(timezone.utc)

        return {
            "status": "completed",
            "account": imported_account,
            "import_run_id": import_run_id,
            "orders_found": len(orders),
            "orders_created": created_orders,
            "orders_skipped_existing": skipped_orders,
            "products_created": created_items,
            "evidence_created": created_evidence,
            "database_writes": True,
            "note": "Unallocated amounts are stored separately on the order; no cost category is inferred.",
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Gmail import failed exception_type=%s", type(exc).__name__)
        raise HTTPException(
            status_code=500,
            detail="Gmail import failed; transaction rolled back. Check application logs.",
        ) from exc

# Additional read-only preview for forwarded Allegro payment emails.

def gmail_forwarded_payment_preview(x_shopping_connect_key: str = Header(default="")):
    """One-off, read-only preview of forwarded Allegro payment emails."""
    if not hmac.compare_digest(x_shopping_connect_key, get_connect_key()):
        raise HTTPException(status_code=401, detail="Unauthorized")

    Session = create_session_factory()
    with Session() as session:
        connection = session.scalar(
            select(ShoppingSourceConnection).where(
                ShoppingSourceConnection.provider == "gmail",
                ShoppingSourceConnection.status == "connected",
            )
        )
        if connection is None or not connection.token_secret_ref:
            raise HTTPException(status_code=409, detail="Gmail is not connected")
        secret_ref = connection.token_secret_ref
        account = connection.account_label

    try:
        payload = GoogleSecretStore().get(secret_ref)
        credentials = Credentials(
            token=payload.get("token"),
            refresh_token=payload["refresh_token"],
            token_uri=payload["token_uri"],
            client_id=payload["client_id"],
            client_secret=payload["client_secret"],
            scopes=payload.get("scopes"),
        )
        credentials.refresh(GoogleAuthRequest())

        from datetime import timedelta

        cutoff = datetime.now(timezone.utc) - timedelta(days=730)
        gmail_after = cutoff.strftime("%Y/%m/%d")
        query = f'after:{gmail_after} {{subject:"zapłaciłeś" subject:"zaplaciles"}}'
        listing = requests.get(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages",
            headers={"Authorization": f"Bearer {credentials.token}"},
            params={"q": query, "maxResults": 100},
            timeout=20,
        )
        listing.raise_for_status()
        listing_data = listing.json()

        messages = []
        for message_ref in listing_data.get("messages", []):
            message_id = message_ref["id"]
            full = requests.get(
                f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{message_id}",
                headers={"Authorization": f"Bearer {credentials.token}"},
                params={"format": "full"},
                timeout=20,
            )
            full.raise_for_status()
            message = full.json()
            headers = {
                item.get("name", "").lower(): item.get("value", "")
                for item in message.get("payload", {}).get("headers", [])
                if item.get("name", "").lower() in {"from", "subject", "date"}
            }
            subject = headers.get("subject", "")
            subject_folded = subject.casefold()
            if "zapłaciłeś" not in subject_folded and "zaplaciles" not in subject_folded:
                continue
            extracted = _extract_gmail_content(message.get("payload", {}))
            messages.append({
                "message_id": message_id,
                "date": headers.get("date"),
                "from": headers.get("from", ""),
                "subject": subject,
                "body_text": extracted.get("body_text", ""),
                "structured_data": extracted.get("structured_data", []),
            })

        return {
            "status": "preview_only",
            "account": account,
            "lookback_days": 730,
            "messages_found": len(messages),
            "messages": messages,
            "has_more": bool(listing_data.get("nextPageToken")),
            "next_page_token": listing_data.get("nextPageToken"),
            "persisted": False,
            "database_writes": False,
            "note": "One-off forwarded-payment preview; message bodies are read but nothing is imported or stored.",
        }
    except Exception as exc:
        logger.error(
            "Forwarded payment preview failed exception_type=%s",
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=502,
            detail="Forwarded payment preview failed; check application logs",
        ) from exc


# /preview, /status, /test-read, /authorize and /callback are registered
# exactly once by their decorators above. Register only the additional operations here.
router.add_api_route("/import-dry-run", gmail_import_dry_run, methods=["GET"])
def gmail_import_execute_session(request: Request):
    """Run Gmail import for the authenticated PWA user; never expose the connect key."""
    _require_same_origin(request)
    identity = _session_payload(request)
    if not identity or not identity.get('google_sub'):
        raise HTTPException(status_code=401, detail='Not authenticated')
    Session = create_session_factory()
    with Session() as session:
        connection = session.scalar(select(ShoppingSourceConnection).where(
            ShoppingSourceConnection.provider == 'gmail',
            ShoppingSourceConnection.external_account_id == identity['google_sub'],
            ShoppingSourceConnection.status == 'connected',
        ))
        if connection is None or not connection.token_secret_ref:
            raise HTTPException(status_code=409, detail='Gmail is not connected for this account')
    return gmail_import_execute(x_shopping_connect_key=get_connect_key())


router.add_api_route('/sync', gmail_import_execute_session, methods=['POST'])
router.add_api_route("/import", gmail_import_execute, methods=["POST"])
router.add_api_route("/forwarded-payment-preview", gmail_forwarded_payment_preview, methods=["GET"])
