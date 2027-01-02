from types import SimpleNamespace

import pytest

from app.shopping import pepper


RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Pepper</title>
<item><title>Kawa ziarnista Lavazza 1 kg</title>
<description><![CDATA[<p>Dobra cena na kawę.</p>]]></description>
<link>https://www.pepper.pl/promocje/kawa-lavazza-123</link></item>
<item><title>Słuchawki bezprzewodowe</title><description>Promocja na słuchawki</description>
<link>https://www.pepper.pl/promocje/sluchawki-456</link></item>
</channel></rss>""".encode("utf-8")


def test_fetch_pepper_rss_uses_chrome_impersonation_and_parses_entries(monkeypatch):
    captured = {}

    class FakeResponse:
        content = RSS
        headers = {"content-type": "application/rss+xml"}

        def raise_for_status(self):
            return None

    def fake_get(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr(pepper.requests, "get", fake_get)
    entries = pepper.fetch_pepper_rss()

    assert captured["url"] == pepper.PEPPER_RSS_URL
    assert captured["impersonate"] == "chrome"
    assert len(entries) == 2
    assert entries[0] == {
        "title": "Kawa ziarnista Lavazza 1 kg",
        "description": "Dobra cena na kawę.",
        "link": "https://www.pepper.pl/promocje/kawa-lavazza-123",
    }


def test_search_pepper_rss_filters_and_ranks_matching_entries(monkeypatch):
    monkeypatch.setattr(pepper, "fetch_pepper_rss", lambda **kwargs: [
        {"title": "Kawa ziarnista Lavazza 1 kg", "description": "Dobra cena", "link": "https://www.pepper.pl/a"},
        {"title": "Słuchawki bezprzewodowe", "description": "Promocja", "link": "https://www.pepper.pl/b"},
    ])

    results = pepper.search_pepper_rss("kawa Lavazza")

    assert len(results) == 1
    assert results[0]["title"] == "Kawa ziarnista Lavazza 1 kg"
    assert results[0]["match_quality"] == "unknown"


def test_fetch_pepper_rss_rejects_html_challenge(monkeypatch):
    class FakeResponse:
        content = b"<html><title>Access denied</title></html>"
        headers = {"content-type": "text/html"}

        def raise_for_status(self):
            return None

    monkeypatch.setattr(pepper.requests, "get", lambda *args, **kwargs: FakeResponse())

    with pytest.raises(pepper.PepperFeedError):
        pepper.fetch_pepper_rss()


def test_fetch_pepper_rss_wraps_http_errors(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("network failure")

    monkeypatch.setattr(pepper.requests, "get", fail)

    with pytest.raises(pepper.PepperFeedError):
        pepper.fetch_pepper_rss()
