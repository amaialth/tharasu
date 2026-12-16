"""The node applies the daily watch list: extra stocks are added at runtime, traded like the core list, and dropped on a new day."""
import json

import pytest

from test_extra_strategies import DAY, GAP_UP_RANGE, PREV_DAY, at, env, minutes  # noqa: F401 (same engine and helpers)
from india_nt import watchlist as nwl


def test_read_returns_symbols_only_for_the_same_day_and_never_raises():
    raw = json.dumps({"date": "2026-12-15", "symbols": ["SBIN", "INFY"]})
    assert nwl.symbols(raw, "2026-12-15") == ["SBIN", "INFY"]
    assert nwl.symbols(raw, "2026-12-16") == []
    for bad in (None, "", "{", "[1]", json.dumps({"date": "2026-12-15", "symbols": "SBIN"}), json.dumps({"date": "2026-12-15", "symbols": [1, None, "OK"]})):
        assert isinstance(nwl.symbols(bad, "2026-12-15"), list)
    assert nwl.symbols(json.dumps({"date": "2026-12-15", "symbols": [1, None, "OK", "bad sym", "m&m", "M&M"]}), "2026-12-15") == ["OK", "M&M"]


def test_plan_adds_missing_and_drops_extras_that_left_the_list():
    add, drop = nwl.plan(want=["SBIN", "INFY"], have_extra=["INFY", "TCS"])
    assert add == ["SBIN"] and drop == ["TCS"]
    assert nwl.plan([], []) == ([], [])


def _run_two(env, quotes_by_symbol, settings, strategies=None):
    """Run the equity ORB with RELIANCE as core and whatever the watch list adds. quotes_by_symbol: {sym: [(day, hh:mm, mid)]}."""
    import sqlite3
    import sys
    from decimal import Decimal
    from nautilus_trader.backtest.engine import BacktestEngine
    from nautilus_trader.config import BacktestEngineConfig, LoggingConfig
    from nautilus_trader.model.currencies import INR
    from nautilus_trader.model.data import QuoteTick
    from nautilus_trader.model.enums import AccountType, OmsType
    from nautilus_trader.model.objects import Money, Price, Quantity
    from india_nt.instruments import NSE, load_equities
    ex, eq, path = env
    con = sqlite3.connect(path)
    for k, v in settings.items():
        con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (k, str(v)))
    con.commit(); con.close()
    insts = load_equities(list(quotes_by_symbol))
    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NSE, oms_type=OmsType.NETTING, account_type=AccountType.MARGIN, base_currency=INR,
                  starting_balances=[Money(10_000_000, INR)], default_leverage=Decimal(1))
    ticks = []
    for sym, quotes in quotes_by_symbol.items():
        inst = insts[sym][0]
        eng.add_instrument(inst)
        for d, hhmm, mid in quotes:
            ns = int(at(d, hhmm).timestamp() * 1e9)
            ticks.append(QuoteTick(inst.id, Price(mid - 0.01, 2), Price(mid + 0.01, 2), Quantity.from_int(5000), Quantity.from_int(5000), ns, ns))
    ticks.sort(key=lambda t: t.ts_init)
    eng.add_data(ticks)
    cls = (strategies or [eq.EquityIntradayORB])[0]
    eng.add_strategy(cls(getattr(sys.modules[cls.__module__], cls.__name__ + "Config")(symbols=("RELIANCE",))))
    eng.run(); eng.dispose()
    con = sqlite3.connect(path)
    rows = [r[0] for r in con.execute("SELECT instrument FROM eq_intraday_trades ORDER BY id")]
    con.close()
    return rows


def morning(day, base):          # a quiet 09:15-09:30 range, then a break up at 09:40 and a run to the target
    return [(day, "09:15", base), (day, "09:20", base + 0.3), (day, "09:25", base - 0.3), (day, "09:29", base),
            (day, "09:40", base + 1.2), (day, "10:30", base + 5.0)]


def test_a_stock_on_the_watch_list_is_traded_even_though_it_is_not_in_the_core_list(env):
    wl = json.dumps({"date": DAY, "symbols": ["SBIN"]})
    quiet = [(DAY, "09:15", 1000.0), (DAY, "10:30", 1000.0)]                 # core stock does nothing
    rows = _run_two(env, {"RELIANCE": quiet, "SBIN": morning(DAY, 100.0)}, {"intraday_watchlist": wl})
    assert rows == ["SBIN.NSE"]


def test_without_a_list_or_when_switched_off_only_the_core_stocks_are_traded(env):
    quiet = [(DAY, "09:15", 1000.0), (DAY, "10:30", 1000.0)]
    q = {"RELIANCE": quiet, "SBIN": morning(DAY, 100.0)}
    assert _run_two(env, q, {}) == []
    wl = json.dumps({"date": DAY, "symbols": ["SBIN"]})
    assert _run_two(env, q, {"intraday_watchlist": wl, "intraday_watch_enabled": "0"}) == []


def test_yesterdays_list_is_not_used_today(env):
    stale = json.dumps({"date": PREV, "symbols": ["SBIN"]})
    quiet = [(DAY, "09:15", 1000.0), (DAY, "10:30", 1000.0)]
    assert _run_two(env, {"RELIANCE": quiet, "SBIN": morning(DAY, 100.0)}, {"intraday_watchlist": stale}) == []


PREV = "2026-12-14"
