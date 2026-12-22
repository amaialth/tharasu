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


def _hold(*tickers, status="active"):
    from backend.db import get_db

    with get_db() as conn:
        conn.executemany(
            "INSERT INTO paper_trades (ticker, entry_price, direction, source, status) VALUES (?, 100, 'LONG', 'recommendation', ?)",
            [(t, status) for t in tickers])


THREE = pr.Rules(max_per_sector=3)


def test_default_sector_limit_is_five():
    assert pr.Rules().max_per_sector == 5


def test_a_full_sector_refuses_another_trade(db):
    _hold("TCS", "INFY")
    assert pr.check_sector("WIPRO", THREE) is None
    _hold("HCLTECH")
    reason = pr.check_sector("WIPRO", THREE)
    assert "IT" in reason and "3" in reason
    assert pr.check_sector("SUNPHARMA", THREE) is None


def test_closed_trades_free_their_place(db):
    _hold("TCS", "INFY")
    _hold("HCLTECH", status="closed")
    assert pr.check_sector("WIPRO", THREE) is None


def test_picks_not_saved_yet_count_once(db):
    _hold("TCS", "INFY")
    assert pr.check_sector("WIPRO", THREE, also_open=["INFY"]) is None
    assert pr.check_sector("WIPRO", THREE, also_open=["INFY", "HCLTECH"])


def test_stocks_without_a_known_sector_are_not_grouped(db):
    _hold("ZZONE", "ZZTWO", "ZZTHREE", "ZZFOUR")
    assert pr.check_sector("ZZFIVE", THREE) is None


def test_sector_limit_can_be_changed_in_settings(db):
    from backend.db import set_setting

    set_setting(pr.SETTING_KEY, '{"max_per_sector": 1}')
    _hold("TCS")
    assert pr.check_sector("WIPRO")
