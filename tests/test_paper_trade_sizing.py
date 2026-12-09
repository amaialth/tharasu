"""Paper trades carry a share count, an invested amount and a rupee P&L.

Uses a throwaway TRADINGAGENTS_HOME so the real SQLite file is never touched.
Price fetches are stubbed, so the tests are offline.
"""

from __future__ import annotations

import tempfile

import pandas as pd
import pytest

from backend.db import PAPER_TRADE_CAPITAL, paper_trade_quantity
from tradingagents.utils.india_costs import round_trip_cost


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("TRADINGAGENTS_HOME", tempfile.mkdtemp(prefix="ita-sizing-"))
    monkeypatch.setattr("backend.market_regime.get_current_regime", lambda: {"regime": "BULL"})
    from backend.db import ensure_db

    ensure_db()


def test_quantity_is_whole_shares_within_capital():
    assert paper_trade_quantity(308.55) == int(PAPER_TRADE_CAPITAL // 308.55)
    assert paper_trade_quantity(308.55) * 308.55 <= PAPER_TRADE_CAPITAL


def test_expensive_stock_still_gets_one_share():
    assert paper_trade_quantity(27405.0) == 1


def test_bad_price_gets_no_shares():
    assert paper_trade_quantity(0) == 0
    assert paper_trade_quantity(None) == 0


def test_open_paper_trade_stores_quantity_and_invested(db, monkeypatch):
    class FakeTicker:
        def __init__(self, symbol):
            pass

        def history(self, period):
            return pd.DataFrame({"Close": [480.0, 500.0]})

    monkeypatch.setattr("backend.simulation.yf.Ticker", FakeTicker)
    from backend.db import list_paper_trades
    from backend.simulation import open_paper_trade

    result = open_paper_trade(ticker="BPCL", source="recommendation", signal="BUY")
    assert result["quantity"] == 20
    assert result["invested"] == 10_000.0

    [trade] = list_paper_trades()
    assert trade["quantity"] == 20
    assert trade["invested"] == 10_000.0
    assert trade["pnl_5d_rs"] is None  # no 5-day price yet


def test_rupee_pnl_follows_percent_and_invested(db):
    from backend.db import add_paper_trade, list_paper_trades, update_paper_trade_prices

    trade_id = add_paper_trade({"ticker": "TCS", "entry_price": 100.0, "quantity": 50, "invested": 5000.0})
    update_paper_trade_prices(trade_id, {"price_5d": 104.0})

    [trade] = list_paper_trades()
    # Net of charges, costed on the 50 shares actually held.
    net = round_trip_cost(100.0, 104.0, 50)
    assert trade["pnl_5d_pct"] == round(net["net_pct"], 2)
    assert trade["pnl_5d_rs"] == pytest.approx(net["net_pnl"], abs=1.0)


def test_old_trades_are_backfilled_with_default_size(db):
    from backend.db import add_paper_trade, list_paper_trades

    add_paper_trade({"ticker": "INFY", "entry_price": 1500.0})  # opened before sizing existed
    [trade] = list_paper_trades()
    assert trade["quantity"] == 6
    assert trade["invested"] == 9000.0
