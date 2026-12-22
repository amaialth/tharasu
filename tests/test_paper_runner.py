"""Tests for the daily paper-trade runner.

The runner is the automation half of the win-rate loop: it must open only
long picks that clear the alignment bar, never duplicate an open ticker, and
respect the trade cap. All market data and the recommender are stubbed so the
tests are offline and deterministic.
"""

from __future__ import annotations

import os
import tempfile

import pytest

import backend.paper_runner as runner


def _rec(ticker, direction="BUY", score=3.0, aligned=3):
    signals = [{"type": f"Sig {i}", "direction": "BULLISH", "value": "x", "weight": 1.0} for i in range(aligned)]
    return {
        "ticker": ticker,
        "direction": direction,
        "score": score,
        "confidence": "MEDIUM",
        "success_probability": 60,
        "signals": signals,
    }


@pytest.fixture
def fake_market(monkeypatch):
    """Recommender + trade opening stubbed; the real SQLite is used."""
    home = tempfile.mkdtemp(prefix="ita-runner-")
    monkeypatch.setenv("TRADINGAGENTS_HOME", home)
    from backend.db import ensure_db

    ensure_db()

    state = {"recommendation": {}, "opened": [], "refresh_calls": 0}

    def fake_recommend(universe="nifty100", **kwargs):
        return state["recommendation"]

    def fake_open_paper_trade(**kwargs):
        state["opened"].append(kwargs["ticker"])
        return {"ok": True, "trade_id": len(state["opened"]), "ticker": kwargs["ticker"],
                "direction": "LONG", "entry_price": 100.0, "strategy": kwargs.get("strategy")}

    def fake_refresh(trade_id=None):
        state["refresh_calls"] += 1
        return {"ok": True, "updated": 0}

    import pandas as pd

    monkeypatch.setattr("backend.market_cache.history", lambda symbol, period="3mo": pd.DataFrame({"Close": [100.0, 100.0]}))
    monkeypatch.setattr("backend.recommender.recommend", fake_recommend)
    monkeypatch.setattr("backend.red_flags.tag_paper_trade", lambda trade_id, ticker: None)
    monkeypatch.setattr("backend.simulation.open_paper_trade", fake_open_paper_trade)
    monkeypatch.setattr("backend.simulation.refresh_paper_trade_prices", fake_refresh)
    return state


def test_opens_only_long_picks_in_score_order(fake_market):
    fake_market["recommendation"] = {
        "total_with_signals": 4,
        "strong_buys": [_rec("BRITANNIA", "STRONG BUY", 5.0)],
        "buys": [_rec("CIPLA", "BUY", 2.0), _rec("WIPRO", "BUY", 3.5)],
        "sells": [_rec("TCS", "SELL", -2.5)],
        "strong_sells": [_rec("INFY", "STRONG SELL", -5.0)],
    }

    summary = runner.run_daily_paper_trades(universe="nifty50")

    assert summary["opened"][0]["ticker"] == "BRITANNIA"   # STRONG BUY first
    assert fake_market["opened"] == ["BRITANNIA", "WIPRO", "CIPLA"]  # then by score
    assert "TCS" not in fake_market["opened"]  # shorts are never opened
    assert summary["repriced"] == 0 and fake_market["refresh_calls"] == 1


def test_skips_picks_below_the_alignment_bar(fake_market):
    fake_market["recommendation"] = {
        "total_with_signals": 2,
        "strong_buys": [],
        "buys": [_rec("CIPLA", "BUY", 2.0, aligned=1), _rec("WIPRO", "BUY", 2.5, aligned=3)],
        "sells": [], "strong_sells": [],
    }

    summary = runner.run_daily_paper_trades(min_aligned=2)

    assert fake_market["opened"] == ["WIPRO"]
    reasons = {s["ticker"]: s["reason"] for s in summary["skipped"]}
    assert reasons["CIPLA"] == "only 1 aligned signal(s)"


def test_respects_the_trade_cap(fake_market):
    fake_market["recommendation"] = {
        "total_with_signals": 5,
        "strong_buys": [_rec(f"AAA{i}", "STRONG BUY", 5.0 - i) for i in range(5)],
        "buys": [], "sells": [], "strong_sells": [],
    }

    summary = runner.run_daily_paper_trades(max_trades=2)

    assert len(fake_market["opened"]) == 2
    assert any("trade cap" in s["reason"] for s in summary["skipped"])


def test_does_not_duplicate_a_ticker_already_open(fake_market):
    from backend.db import add_paper_trade

    add_paper_trade({
        "ticker": "CIPLA", "source": "manual", "strategy": "Manual Entry",
        "direction": "LONG", "signal": "BUY", "entry_price": 100.0,
    })
    fake_market["recommendation"] = {
        "total_with_signals": 1, "strong_buys": [],
        "buys": [_rec("CIPLA", "BUY", 2.0)], "sells": [], "strong_sells": [],
    }

    summary = runner.run_daily_paper_trades()

    assert fake_market["opened"] == []
    assert summary["skipped"][0]["reason"] == "already has an open paper trade"


def test_dry_run_opens_nothing(fake_market):
    fake_market["recommendation"] = {
        "total_with_signals": 1, "strong_buys": [_rec("BRITANNIA", "STRONG BUY", 5.0)],
        "buys": [], "sells": [], "strong_sells": [],
    }

    summary = runner.run_daily_paper_trades(dry_run=True)

    assert fake_market["opened"] == []
    assert fake_market["refresh_calls"] == 0
    assert summary["opened"][0]["dry_run"] is True


@pytest.mark.parametrize("dry_run", [False, True])
def test_stops_at_the_sector_limit_and_moves_on(fake_market, dry_run):
    from backend.db import set_setting

    set_setting("paper_rules", '{"max_per_sector": 3}')
    fake_market["recommendation"] = {
        "buys": [_rec("TCS", score=6.0), _rec("INFY", score=5.0), _rec("WIPRO", score=4.0),
                 _rec("HCLTECH", score=3.5), _rec("CIPLA", score=3.0)],
    }

    summary = runner.run_daily_paper_trades(dry_run=dry_run)

    assert [t["ticker"] for t in summary["opened"]] == ["TCS", "INFY", "WIPRO", "CIPLA"]
    assert [s["ticker"] for s in summary["skipped"]] == ["HCLTECH"]
    assert "IT already has 3 open trades" in summary["skipped"][0]["reason"]
