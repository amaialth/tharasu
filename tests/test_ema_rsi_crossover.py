"""Tests for the EMA 9/21 crossover and RSI-confirmed crossover signals.

Covers three things:
  1. the EMA / crossover maths itself,
  2. that the recommender emits the new signal types with the right
     direction and weight (yfinance and the DB are stubbed out),
  3. that Signal Performance actually attributes paper trades to the new
     signals and produces a win rate — the "win-rate check" for the signal.
"""

from __future__ import annotations

import json
import os
import tempfile

import numpy as np
import pandas as pd
import pytest

import backend.recommender as rec
import backend.signal_performance as sp
from backend import cyclical, market_cache


# ---------------------------------------------------------------- maths


def test_ema_matches_hand_calculation():
    # alpha = 2/(3+1) = 0.5, seeded with the first value
    assert rec._compute_ema([1, 2, 3, 4, 5], 3).tolist() == pytest.approx([1, 1.5, 2.25, 3.125, 4.0625])


def _spread(closes):
    f = rec._compute_ema(closes, rec.EMA_FAST)
    s = rec._compute_ema(closes, rec.EMA_SLOW)
    return f[-2] - s[-2], f[-1] - s[-1]


def test_crossover_fires_once_on_the_crossing_day():
    downtrend = np.linspace(120, 100, 60)
    # third up bar is where the 9 EMA overtakes the 21 EMA in this series
    for n in range(1, 9):
        closes = downtrend.tolist() + [100 + 4 * i for i in range(1, n + 1)]
        prev, now = _spread(closes)
        assert (prev <= 0 < now) == (n == 3), f"cross-up fired on bar {n}"


def test_no_crossover_on_flat_series():
    prev, now = _spread([100.0] * 40)
    assert prev == pytest.approx(0) and now == pytest.approx(0)


# ------------------------------------------------- recommender wiring


def _make_hist(closes, volumes=None):
    closes = np.asarray(closes, dtype=float)
    idx = pd.date_range("2026-01-01", periods=len(closes), freq="D", tz="Asia/Kolkata")
    return pd.DataFrame(
        {
            "Open": closes,
            "High": closes * 1.005,
            "Low": closes * 0.995,
            "Close": closes,
            "Volume": volumes if volumes is not None else np.full(len(closes), 1_000_000),
        },
        index=idx,
    )


@pytest.fixture
def stub_market(monkeypatch):
    """Serve a synthetic series to the recommender instead of yfinance."""

    class FakeTicker:
        def __init__(self, symbol):
            self.symbol = symbol

        def history(self, period="6mo"):
            return _make_hist(self._series)

    def install(series):
        FakeTicker._series = series
        market_cache.reset()  # bars are cached per symbol, and every test uses TESTCO
        monkeypatch.setattr(market_cache.yf, "Ticker", FakeTicker)

    yield install
    market_cache.reset()
    cyclical.reset_month_cache()


def _cross_up_series():
    # long decline, then three sharp up bars -> EMA 9 crosses above EMA 21 today
    return np.linspace(120, 100, 80).tolist() + [100 + 4 * i for i in range(1, 4)]


def test_cross_up_emits_signal_and_scores(stub_market, monkeypatch):
    stub_market(_cross_up_series())
    monkeypatch.setattr(rec, "_ACTIVE_WEIGHTS", dict(rec.DEFAULT_WEIGHTS))

    result = rec._analyze_stock("TESTCO")
    assert result is not None
    types = {s["type"]: s for s in result["signals"]}
    assert "EMA 9/21 Cross Up" in types
    assert types["EMA 9/21 Cross Up"]["direction"] == "BULLISH"
    assert types["EMA 9/21 Cross Up"]["weight"] == rec.DEFAULT_WEIGHTS["ema9_above_ema21"]


def test_rsi_confirms_the_cross(stub_market, monkeypatch):
    stub_market(_cross_up_series())
    monkeypatch.setattr(rec, "_ACTIVE_WEIGHTS", dict(rec.DEFAULT_WEIGHTS))

    result = rec._analyze_stock("TESTCO")
    types = {s["type"]: s for s in result["signals"]}
    # a sharp three-bar rally leaves RSI above 50, so the confluence fires too
    assert "RSI Confirmed Cross Up" in types
    assert types["RSI Confirmed Cross Up"]["weight"] == rec.DEFAULT_WEIGHTS["rsi_ema_bull"]


def test_no_cross_signal_without_a_cross(stub_market, monkeypatch):
    stub_market(np.linspace(120, 100, 90).tolist())  # pure downtrend, no turn
    monkeypatch.setattr(rec, "_ACTIVE_WEIGHTS", dict(rec.DEFAULT_WEIGHTS))

    result = rec._analyze_stock("TESTCO")
    types = {s["type"] for s in result["signals"]}
    assert "EMA 9/21 Cross Up" not in types
    assert "RSI Confirmed Cross Up" not in types


# -------------------------------------------- win-rate attribution


@pytest.fixture
def temp_db(monkeypatch):
    """Point the app's SQLite at a scratch home so real trades are untouched."""
    home = tempfile.mkdtemp(prefix="ita-test-")
    monkeypatch.setenv("TRADINGAGENTS_HOME", home)
    from backend.db import ensure_db

    ensure_db()
    yield os.path.join(home, "trading_agent.db")


def _insert_closed_trade(db_path, signals, pnl_5d_pct, entry_date):
    import sqlite3

    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        INSERT INTO paper_trades
            (ticker, source, strategy, direction, signal, score, confidence,
             success_probability, triggered_signals, entry_price, notes,
             entry_date, pnl_5d_pct)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "TESTCO", "recommender", "unified", "BUY", "BUY", 3.0, "MEDIUM",
            60.0, json.dumps(signals), 100.0, None, entry_date, pnl_5d_pct,
        ),
    )
    conn.commit()
    conn.close()


def test_signal_performance_measures_the_new_signals(temp_db):
    bull = {"type": "RSI Confirmed Cross Up", "direction": "BULLISH"}
    bear = {"type": "RSI Confirmed Cross Down", "direction": "BEARISH"}
    plain = {"type": "EMA 9/21 Cross Up", "direction": "BULLISH"}

    # 7 winners, 3 losers for the confirmed cross-up (70% raw win rate)
    for i in range(7):
        _insert_closed_trade(temp_db, [bull], 2.0, "2026-11-10")
    for i in range(3):
        _insert_closed_trade(temp_db, [bull], -1.0, "2026-11-10")
    # confirmed cross-down wins when price falls
    for i in range(4):
        _insert_closed_trade(temp_db, [bear], -2.0, "2026-11-10")
    # the plain cross, on its own, is weaker: 3 of 6
    for i in range(3):
        _insert_closed_trade(temp_db, [plain], 1.0, "2026-11-10")
    for i in range(3):
        _insert_closed_trade(temp_db, [plain], -1.0, "2026-11-10")

    report = sp.compute_signal_performance(window_days=90)
    by_key = {s["weight_key"]: s for s in report["signals"]}

    confirmed = by_key["rsi_ema_bull"]
    assert confirmed["n"] == 10
    assert confirmed["wins"] == 7
    assert confirmed["win_rate"] == pytest.approx(0.7)
    assert confirmed["verdict"] in {"TUNE_UP", "KEEP"}  # 70% must never tune down
    assert confirmed["wilson_lower_80"] < 0.7  # honest small-sample discount

    down = by_key["rsi_ema_bear"]
    assert down["n"] == 4 and down["wins"] == 4
    assert down["verdict"] == "INSUFFICIENT_DATA"  # below MIN_SAMPLE_SIZE

    plain_cross = by_key["ema9_above_ema21"]
    assert plain_cross["n"] == 6 and plain_cross["wins"] == 3

    # every new weight key is reported, even before it has trades
    for key in ("ema9_above_ema21", "ema9_below_ema21", "rsi_ema_bull", "rsi_ema_bear"):
        assert key in by_key
