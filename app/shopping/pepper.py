"""Read-only Pepper.pl deal search through its public RSS feed."""
from __future__ import annotations

import html
import re
from typing import Any

import feedparser
from curl_cffi import requests


PEPPER_RSS_URL = "https://www.pepper.pl/rss/wszystkie?feeder_proxy=1"
USER_AGENT = "Mobile-Shopper/1.0"


class PepperFeedError(RuntimeError):
    """Pepper RSS could not be fetched or parsed."""


def _plain_text(value: object) -> str:
    text = html.unescape(str(value or ""))
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\\s+", " ", text).strip()


def fetch_pepper_rss(
    url: str = PEPPER_RSS_URL,
    *,
    limit: int = 300,
    timeout_seconds: float = 25,
) -> list[dict[str, str]]:
    """Fetch Pepper's public RSS feed using a Chrome-impersonating HTTP client."""
    try:
        response = requests.get(
            url,
            impersonate="chrome",
            timeout=timeout_seconds,
            headers={
                "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
                "User-Agent": USER_AGENT,
            },
        )
        response.raise_for_status()
    except Exception as exc:
        raise PepperFeedError("Pepper RSS request failed") from exc

    content_type = response.headers.get("content-type", "").casefold()
    body = response.content
    if not body or (
        "html" in content_type
        and "xml" not in content_type
        and not body.lstrip().startswith((b"<?xml", b"<rss", b"<feed"))
    ):
        raise PepperFeedError("Pepper did not return an RSS or Atom document")

    parsed = feedparser.parse(body)
    if parsed.bozo and not parsed.entries:
        raise PepperFeedError("Pepper RSS could not be parsed")

    entries: list[dict[str, str]] = []
    for entry in parsed.entries[: max(1, limit)]:
        title = _plain_text(entry.get("title"))
        description = _plain_text(
            entry.get("summary") or entry.get("description") or ""
        )
        link = str(entry.get("link") or "").strip()
        if title and link.startswith(("https://", "http://")):
            entries.append({
                "title": title,
                "description": description,
                "link": link,
            })
    return entries


def search_pepper_rss(
    query: str,
    *,
    limit: int = 30,
    feed_limit: int = 300,
) -> list[dict[str, Any]]:
    """Search fetched RSS entries locally; no Pepper API or site search endpoint."""
    terms = {
        token.casefold()
        for token in re.findall(r"[\\w]+", query, flags=re.UNICODE)
        if len(token) > 1
    }
    if not terms:
        return []

    entries = fetch_pepper_rss(limit=feed_limit)
    matches: list[tuple[float, dict[str, Any]]] = []
    for entry in entries:
        searchable = f"{entry['title']} {entry['description']}".casefold()
        found = {term for term in terms if term in searchable}
        if not found:
            continue
        score = len(found) / len(terms)
        if score >= 0.5:
            matches.append((score, {**entry, "match_quality": "unknown"}))

    matches.sort(key=lambda item: item[0], reverse=True)
    return [entry for _, entry in matches[: max(1, limit)]]
