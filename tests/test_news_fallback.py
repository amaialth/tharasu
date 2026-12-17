from __future__ import annotations

from datetime import datetime, timezone

from tradingagents.dataflows import yfinance_news as yn


def _stamp(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(hour=12, tzinfo=timezone.utc).timestamp())


class DownTicker:
    """The per-stock news feed is down; the rest of Yahoo answers."""

    info = {"longName": "Hindalco Industries Limited"}

    def __init__(self, symbol):
        pass

    def get_news(self, count=10):
        raise RuntimeError("*** YAHOO! FINANCE IS CURRENTLY DOWN! ***")


class FakeSearch:
    queries: list[str] = []

    def __init__(self, query, news_count=8):
        FakeSearch.queries.append(query)
        self.news = [
            {"title": "Hindalco signs pact", "publisher": "ET", "link": "https://x/1", "relatedTickers": ["RIO", "HINDALCO.BO"], "providerPublishTime": _stamp("2026-12-16")},
            {"title": "Old story", "publisher": "ET", "link": "https://x/2", "relatedTickers": ["HINDALCO.NS"], "providerPublishTime": _stamp("2026-01-01")},
            {"title": "Another company", "publisher": "ET", "link": "https://x/3", "relatedTickers": ["RS"], "providerPublishTime": _stamp("2026-12-16")},
        ]


def _patch(monkeypatch):
    FakeSearch.queries = []
    monkeypatch.setattr(yn.yf, "Ticker", DownTicker)
    monkeypatch.setattr(yn.yf, "Search", FakeSearch)


def test_search_news_stands_in_when_the_stock_feed_fails(monkeypatch):
    _patch(monkeypatch)
    text = yn.get_news_yfinance("HINDALCO.NS", "2026-12-10", "2026-12-17")
    assert "Hindalco signs pact" in text
    assert "Old story" not in text                       # the date window still applies
    assert "Another company" not in text                 # search matches words, not the stock
    assert FakeSearch.queries == ["HINDALCO", "Hindalco Industries"]


def test_duplicates_are_listed_once(monkeypatch):
    _patch(monkeypatch)
    titles = [a["content"]["title"] for a in yn.fetch_stock_news("HINDALCO.NS", 10)]
    assert titles == ["Hindalco signs pact", "Old story"]


def test_failure_of_both_is_still_reported(monkeypatch):
    _patch(monkeypatch)

    def broken(*args, **kwargs):
        raise RuntimeError("search down")

    monkeypatch.setattr(yn.yf, "Search", broken)
    assert "CURRENTLY DOWN" in yn.get_news_yfinance("HINDALCO.NS", "2026-12-10", "2026-12-17")
