"""Open paper positions must show a live price, not only fixed horizons.

The bug this guards: the table read price_1d/3d/5d/10d, which are NULL until
each horizon elapses. An open position therefore showed its entry price and
nothing else, and looked like no price existed at all.
"""

from unittest.mock import patch

import pytest

from backend import simulation


def _trade(**over):
    row = {
        "id": 1,
        "ticker": "MARICO",
        "entry_price": 100.0,
        "entry_date": "2026-11-27",
        "status": "active",
        "price_1d": None,
        "pnl_1d_pct": None,
    }
    row.update(over)
    return row


@pytest.fixture
def two_trades():
    return [
        _trade(id=1, ticker="MARICO", entry_price=100.0),
        _trade(id=2, ticker="LUPIN", entry_price=200.0),
    ]


def test_open_positions_carry_a_live_price_and_unrealised_pnl(two_trades):
    quotes = {
        "MARICO.NS": {"current_price": 110.0, "current_price_date": "2026-11-28"},
        "LUPIN.NS": {"current_price": 190.0, "current_price_date": "2026-11-28"},
    }
    with patch.object(simulation, "list_paper_trades", return_value=two_trades), \
         patch.object(simulation, "_latest_closes", return_value=quotes):
        rows = simulation.open_positions_with_live_pnl()

    assert [r["ticker"] for r in rows] == ["MARICO", "LUPIN"]
    assert rows[0]["current_price"] == 110.0
    # Net of the round trip: a ₹100 → ₹110 move is ₹10 gross, minus charges.
    assert rows[0]["unrealized_pnl"] < 10.0
    assert rows[0]["unrealized_pnl"] > 9.5
    assert rows[0]["unrealized_pnl_pct"] < 10.0
    # A loss is negative, not an absolute move, and charges make it worse.
    assert rows[1]["unrealized_pnl"] < -10.0
    assert rows[1]["unrealized_pnl_pct"] < -5.0
    # The charges are reported, so the gap from gross is explainable.
    assert rows[0]["charges"] > 0


def test_missing_quote_leaves_nulls_instead_of_guessing(two_trades):
    with patch.object(simulation, "list_paper_trades", return_value=two_trades), \
         patch.object(simulation, "_latest_closes", return_value={}):
        rows = simulation.open_positions_with_live_pnl()

    for row in rows:
        assert row["current_price"] is None
        assert row["unrealized_pnl"] is None
        assert row["unrealized_pnl_pct"] is None


def test_malformed_ticker_does_not_break_the_other_rows(two_trades):
    two_trades[0]["ticker"] = "!!"
    quotes = {"LUPIN.NS": {"current_price": 210.0, "current_price_date": "2026-11-28"}}
    with patch.object(simulation, "list_paper_trades", return_value=two_trades), \
         patch.object(simulation, "_latest_closes", return_value=quotes):
        rows = simulation.open_positions_with_live_pnl()

    assert len(rows) == 2
    assert rows[0]["current_price"] is None       # unusable ticker
    assert rows[1]["current_price"] == 210.0      # still priced


def test_no_open_trades_returns_empty_without_a_fetch():
    with patch.object(simulation, "list_paper_trades", return_value=[]), \
         patch.object(simulation, "_latest_closes") as closes:
        assert simulation.open_positions_with_live_pnl() == []
        closes.assert_not_called()


def test_latest_closes_survives_a_failed_download():
    with patch.object(simulation.yf, "download", side_effect=RuntimeError("yahoo down")):
        assert simulation._latest_closes(["MARICO.NS"]) == {}


def test_latest_closes_reads_the_last_bar_for_one_symbol():
    import pandas as pd

    frame = pd.DataFrame(
        {"Close": [100.0, 101.5, 103.25]},
        index=pd.to_datetime(["2026-11-25", "2026-11-26", "2026-11-27"]),
    )
    with patch.object(simulation.yf, "download", return_value=frame):
        out = simulation._latest_closes(["MARICO.NS"])
    assert out["MARICO.NS"]["current_price"] == 103.25
    assert out["MARICO.NS"]["current_price_date"] == "2026-11-27"
