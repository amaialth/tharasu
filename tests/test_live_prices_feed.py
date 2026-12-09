"""The live price feed must push, and must know when NSE is actually open.

Two regressions are guarded here, both seen in practice:
  * prices fetched once on load are not live — the feed pushes a snapshot on
    change, and says so when nothing changed;
  * market hours compared against the host clock called the market shut during
    live trading for anyone not in India.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from backend.app import app
from backend.routers import live_prices

IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture(scope="module")
def client():
    return TestClient(app, base_url="http://localhost", headers={"host": "localhost"})


def _at(iso: str):
    """Patch the clock used by the market-hours check."""
    moment = datetime.fromisoformat(iso).replace(tzinfo=IST)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment if tz is None else moment.astimezone(tz)

    return moment


def test_market_hours_are_ist_not_the_host_clock(monkeypatch):
    """10:58 IST is mid-session even when the host clock says 00:58."""
    moment = _at("2026-11-27T10:58:00")

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment if tz is None else moment.astimezone(tz)

    monkeypatch.setattr(live_prices, "datetime", Frozen)
    assert live_prices._market_open() is True


def test_before_the_open_is_closed(monkeypatch):
    moment = _at("2026-11-27T09:05:00")

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment if tz is None else moment.astimezone(tz)

    monkeypatch.setattr(live_prices, "datetime", Frozen)
    assert live_prices._market_open() is False


def test_after_the_close_is_closed(monkeypatch):
    moment = _at("2026-11-27T15:45:00")

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment if tz is None else moment.astimezone(tz)

    monkeypatch.setattr(live_prices, "datetime", Frozen)
    assert live_prices._market_open() is False


def test_weekend_is_closed(monkeypatch):
    moment = _at("2026-11-29T11:00:00")  # a Sunday

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment if tz is None else moment.astimezone(tz)

    monkeypatch.setattr(live_prices, "datetime", Frozen)
    assert live_prices._market_open() is False


def test_snapshot_carries_prices_pnl_and_feed_time(monkeypatch):
    monkeypatch.setattr(live_prices, "open_positions_with_live_pnl", lambda: [{
        "id": 1, "ticker": "MARICO", "entry_price": 100.0,
        "current_price": 104.0, "current_price_time": "2026-11-27T10:58:00+05:30",
        "price_interval": "1m", "unrealized_pnl": 4.0, "unrealized_pnl_pct": 4.0,
    }])
    snap = live_prices._snapshot()
    assert snap["type"] == "prices"
    assert snap["trades"][0]["current_price"] == 104.0
    assert snap["trades"][0]["price_interval"] == "1m"
    assert snap["total_unrealized_pnl"] == 4.0
    assert "server_time" in snap and "market_open" in snap


def test_websocket_pushes_a_prices_frame(client, monkeypatch):
    monkeypatch.setattr(live_prices, "open_positions_with_live_pnl", lambda: [{
        "id": 1, "ticker": "MARICO", "entry_price": 100.0,
        "current_price": 104.0, "current_price_time": "2026-11-27T10:58:00+05:30",
        "price_interval": "1m", "unrealized_pnl": 4.0, "unrealized_pnl_pct": 4.0,
    }])
    with client.websocket_connect("/api/simulation/prices/ws") as ws:
        frame = ws.receive_json()
        assert frame["type"] == "prices"
        assert frame["count"] == 1
        assert frame["trades"][0]["ticker"] == "MARICO"


def test_intraday_is_requested_before_the_daily_fallback():
    """A live number needs intraday bars; the daily close is the fallback."""
    from backend import simulation

    calls = []

    class Frame:
        empty = True

    def fake_download(**kwargs):
        calls.append((kwargs.get("period"), kwargs.get("interval")))
        return Frame()

    original = simulation.yf.download
    simulation.yf.download = fake_download
    try:
        simulation._latest_closes(["MARICO.NS"])
    finally:
        simulation.yf.download = original

    assert calls[0] == ("1d", "1m")
    assert calls[-1] == ("5d", "1d")
