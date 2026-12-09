"""The paper account's safety limits."""

from __future__ import annotations

import tempfile

import pytest

from backend import paper_rules as pr


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("TRADINGAGENTS_HOME", tempfile.mkdtemp(prefix="ita-rules-"))
    from backend.db import ensure_db

    ensure_db()


STATE = {"equity": 1_000_000.0, "cash": 500_000.0}


def test_price_floor_blocks_penny_stocks():
    assert "floor" in pr.check_trade(20.0, 10_000, STATE, 0, pr.Rules())
    assert pr.check_trade(500.0, 10_000, STATE, 0, pr.Rules()) is None


def test_position_size_limit():
    assert "over 10%" in pr.check_trade(500.0, 150_000, STATE, 0, pr.Rules())


def test_cash_buffer_limit():
    low_cash = {"equity": 1_000_000.0, "cash": 25_000.0}
    assert "cash buffer" in pr.check_trade(500.0, 10_000, low_cash, 0, pr.Rules())


def test_daily_order_limit():
    assert "daily order limit" in pr.check_trade(500.0, 10_000, STATE, 20, pr.Rules())


def test_kill_switch_blocks_the_run(db):
    pr.set_paused(True)
    assert pr.check_account()["ok"] is False
    pr.set_paused(False)
    assert pr.check_account()["ok"] is True


def test_drawdown_stop(db):
    from backend.db import get_setting, set_setting

    set_setting(pr.HIGH_WATER_KEY, "1200000")  # equity high 12 lakh; account is ~10 lakh: -16%
    out = pr.check_account()
    assert out["ok"] is False and "drawdown" in out["reason"]
