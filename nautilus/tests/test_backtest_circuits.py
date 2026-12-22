"""Backtests must not fill in a stock that was locked at its circuit limit."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "nautilus")]

from india_nt import signals as sg                                # noqa: E402
from research import strategy_comparison as sc                    # noqa: E402


def day(closes, lock=None, start=600):
    n = len(closes)
    return {"m": list(range(start, start + n)), "o": closes, "h": closes, "l": closes, "c": closes, "v": [1] * n, "lock": lock}


def plan(side, ref, stop):
    return sg.Plan(side, ref, stop, None, 1.5, "t")


def test_no_entry_when_the_next_candle_is_locked_against_it():
    up = day([100, 105, 105, 105], [0, 1, 1, 1])
    assert sc.simulate(up, 0, plan("BUY", 100, 98), 1.5) is None
    assert sc.simulate(up, 0, plan("SELL", 100, 102), 1.5) is not None          # there are plenty of buyers to sell to
    down = day([100, 95, 95, 95], [0, -1, -1, -1])
    assert sc.simulate(down, 0, plan("SELL", 100, 102), 1.5) is None


def test_a_stop_waits_for_the_first_open_that_trades():
    d = day([100, 99.5, 95, 95, 95, 94, 94], [0, 0, -1, -1, -1, 0, 0])
    assert sc.simulate(d, 0, plan("BUY", 100, 98), 1.5) == (5, 94, "stop (locked)")
    assert sc.simulate({**d, "lock": None}, 0, plan("BUY", 100, 98), 1.5) == (2, 98, "stop")


def test_locked_to_the_close_gets_out_the_next_day():
    d = day([100, 99.5, 95, 95, 95], [0, 0, -1, -1, -1])
    later = [day([90, 90, 90], [-1, -1, -1]), day([86, 87, 88])]
    assert sc.simulate(d, 0, plan("BUY", 100, 98), 1.5, later) == (4, 86, "stop (locked)")


def test_replayed_candles_have_nobody_on_the_locked_side():
    from nautilus_trader.model.identifiers import InstrumentId

    from india_nt.backtest import candles_to_ticks

    row = lambda d, m, p, w=0.0: (f"2026-12-{d}T10:{m:02d}:00+05:30", p, p + w, p - w, p, 10)          # noqa: E731
    candles = [row(14, 0, 100, 0.5), row(14, 1, 100, 0.5), row(15, 0, 103, 0.5)] + [row(15, m, 105) for m in range(1, 5)]
    ticks = candles_to_ticks(InstrumentId.from_str("X.NSE"), candles, 0.02)
    assert [int(t.ask_size) for t in ticks[::4]] == [1000, 1000, 1000, 0, 0, 0, 0]
    assert all(int(t.bid_size) == 1000 for t in ticks)
