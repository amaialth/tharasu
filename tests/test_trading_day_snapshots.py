"""Verdict and shadow-trade snapshots use India's date and skip non-trading days.

A snapshot on Sunday 29 Nov 2026 repeated Friday's close, showed a fake 0.00%
1-day move and double-counted that session in the accuracy figures.
"""

from datetime import date

import backend.shadow_trades as sh
import backend.verdict_calibration as vc
from tradingagents.utils.market_calendar import is_trading_day_str


def test_trading_day_strings():
    assert is_trading_day_str("2026-11-27") is True      # Friday
    assert is_trading_day_str("2026-11-29") is False     # Sunday
    assert is_trading_day_str("2026-12-25") is False     # Christmas
    assert is_trading_day_str("not a date") is False


def test_verdict_snapshot_skips_a_sunday(monkeypatch):
    monkeypatch.setattr(vc, "today_ist", lambda: date(2026, 11, 29))
    out = vc.snapshot_today()
    assert out["status"] == "skipped" and out["reason"] == "not an NSE trading day"


def test_shadow_trades_are_not_recorded_on_a_sunday(monkeypatch):
    monkeypatch.setattr(sh, "today_ist", lambda: date(2026, 11, 29))
    out = sh.record_shadow_trades_from_recommendations({"strong_buys": [{"ticker": "TCS", "confidence": "HIGH"}]})
    assert out["recorded"] == 0 and out["reason"] == "not an NSE trading day"
