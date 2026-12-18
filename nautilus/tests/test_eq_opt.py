"""EquityIntradayORB and IndexOptionsORB under Nautilus's BacktestEngine with synthetic quotes."""
import importlib
import sqlite3
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "nautilus"))
sys.path.insert(0, str(ROOT))

from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig
from nautilus_trader.model.currencies import INR
from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import AccountType, OmsType
from nautilus_trader.model.identifiers import InstrumentId, Symbol
from nautilus_trader.model.instruments import Equity
from nautilus_trader.model.objects import Money, Price, Quantity

from india_nt.instruments import EQ_FEE, MIS_MARGIN, NSE
from india_nt.instruments_fno import NFO, load_index_futures
from india_nt.instruments_opt import load_index_options

DAY = "2026-12-15"
NOW_MS = datetime.fromisoformat("2026-12-14T00:00:00+05:30").timestamp() * 1000


def ist(hhmm):
    return datetime.fromisoformat(f"{DAY}T{hhmm}:00+05:30")


def q(inst_id, hhmm, bid, ask, sec=0, size=500):
    ns = int((ist(hhmm).timestamp() + sec) * 1e9)
    return QuoteTick(inst_id, Price(bid, 2), Price(ask, 2), Quantity.from_int(size), Quantity.from_int(size), ns, ns)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setenv("TRADING_AGENT_DB", str(path))
    import backend.paper_exits as px
    import india_nt.fno_store as fs
    import india_nt.orb_base as ob
    import india_nt.eq_orb as eq
    import india_nt.opt_orb as op
    for m in (px, fs, ob, eq, op):
        importlib.reload(m)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    # These tests pin the entry, sizing and base exit rules; the adaptive exits have their own tests.
    con.execute("INSERT INTO settings VALUES ('exit_mode','fixed')")
    con.commit(); con.close()
    return px, fs, eq, op, path


def sql(path, query):
    con = sqlite3.connect(path)
    rows = con.execute(query).fetchall()
    con.close()
    return rows


# ---------------- equity intraday ----------------
def equity(sym="RELIANCE"):
    return Equity(InstrumentId(Symbol(sym), NSE), Symbol(sym), INR, 2, Price(0.05, 2), Quantity.from_int(1), 0, 0,
                  margin_init=MIS_MARGIN, margin_maint=MIS_MARGIN, maker_fee=EQ_FEE, taker_fee=EQ_FEE)


def run_eq(eq, ticks_fn, symbols=("RELIANCE",)):
    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NSE, oms_type=OmsType.NETTING, account_type=AccountType.MARGIN, base_currency=INR,
                  starting_balances=[Money(1_000_000, INR)], default_leverage=Decimal(1))
    insts = {s: equity(s) for s in symbols}
    for i in insts.values():
        eng.add_instrument(i)
    data = [t for s, i in insts.items() for t in ticks_fn(i.id)]
    data.sort(key=lambda t: t.ts_init)
    eng.add_data(data)
    eng.add_strategy(eq.EquityIntradayORB(eq.EquityIntradayORBConfig(symbols=tuple(symbols))))
    eng.run()
    eng.dispose()


RANGE_EQ = lambda i: [q(i, "09:15", 2999.5, 3000.5), q(i, "09:20", 3019.5, 3020.5), q(i, "09:25", 2989.5, 2990.5), q(i, "09:29", 3000, 3001)]   # range 2989.5..3020.5 (31)


def test_equity_long_breakout_is_sized_by_risk_and_hits_target(env):
    px, fs, eq, op, path = env
    run_eq(eq, lambda i: RANGE_EQ(i) + [q(i, "09:40", 3024.5, 3025.5), q(i, "10:30", 3080, 3081)])
    side, units, entry, exit_, why, pnl = sql(path, "SELECT side, units, entry_price, exit_price, reason, pnl FROM eq_intraday_trades")[0]
    assert (side, why) == ("LONG", "target")
    assert units == int(1000 // 31) and pnl > 0                     # risk Rs 1,000 / range 31 = 32 shares


def test_equity_short_breakdown_stops_out(env):
    px, fs, eq, op, path = env
    run_eq(eq, lambda i: RANGE_EQ(i) + [q(i, "09:40", 2984, 2985), q(i, "10:30", 3030, 3031)])
    side, why, pnl = sql(path, "SELECT side, reason, pnl FROM eq_intraday_trades")[0]
    assert (side, why) == ("SHORT", "stop") and pnl < 0


def test_equity_squares_off_at_1515_and_trades_once_a_day(env):
    px, fs, eq, op, path = env
    run_eq(eq, lambda i: RANGE_EQ(i) + [q(i, "09:40", 3024.5, 3025.5), q(i, "11:00", 3030, 3031), q(i, "12:00", 2900, 2901), q(i, "15:16", 3035, 3036)])
    rows = sql(path, "SELECT reason, status FROM eq_intraday_trades")
    assert len(rows) == 1 and rows[0] in {("squareoff", "closed"), ("stop", "closed")}


def test_equity_max_three_positions_at_once(env):
    px, fs, eq, op, path = env
    syms = ("RELIANCE", "TCS", "INFY", "SBIN", "ITC")
    def ticks(i):
        return RANGE_EQ(i) + [q(i, "09:40", 3024.5, 3025.5)]
    run_eq(eq, ticks, syms)
    assert len(sql(path, "SELECT 1 FROM eq_intraday_trades")) == 3


def test_equity_disabled_switch(env):
    px, fs, eq, op, path = env
    con = sqlite3.connect(path); con.execute("INSERT INTO settings VALUES ('eq_enabled','0')"); con.commit(); con.close()
    run_eq(eq, lambda i: RANGE_EQ(i) + [q(i, "09:40", 3024.5, 3025.5)])
    assert sql(path, "SELECT 1 FROM eq_intraday_trades") == []


# ---------------- options ----------------
def run_opt(op, fut_quotes, opt_quotes_fn, underlying="NIFTY", preload_daily=False):
    futs = load_index_futures((underlying,), months=1, now_ms=NOW_MS)
    fc, _k, lot = next(iter(futs.values()))
    spot, width = (26000.0, 300) if underlying == "NIFTY" else (63500.0, 600)
    opts = load_index_options(spot, underlying, expiries=1, width=width, min_days=2, now_ms=NOW_MS)
    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NFO, oms_type=OmsType.NETTING, account_type=AccountType.MARGIN, base_currency=INR,
                  starting_balances=[Money(1_000_000, INR)], default_leverage=Decimal(1))
    eng.add_instrument(fc)
    for oc, _k, _l in opts.values():
        eng.add_instrument(oc)
    data = [q(fc.id, h, b, a) for h, b, a in fut_quotes]
    data += opt_quotes_fn(opts)
    data.sort(key=lambda t: t.ts_init)
    eng.add_data(data)
    strat = op.IndexOptionsORB(op.IndexOptionsORBConfig(underlying=underlying, preload_daily=preload_daily))
    eng.add_strategy(strat)
    eng.run()
    eng.dispose()
    return opts


FUT_RANGE = [("09:15", 25999.5, 26000.5), ("09:20", 26039.5, 26040.5), ("09:25", 25959.5, 25960.5), ("09:29", 26000, 26001)]
BANK_FUT_RANGE = [("09:15", 63499.5, 63500.5), ("09:20", 63539.5, 63540.5), ("09:25", 63459.5, 63460.5), ("09:29", 63500, 63501)]


def _daily_bars(closes, rng):
    return [(f"2026-11-{i + 1:02d}", c - 1, c + rng / 2, c - rng / 2, c) for i, c in enumerate(closes)]


def _set_settings(path, **values):
    con = sqlite3.connect(path)
    con.executemany("INSERT OR REPLACE INTO settings VALUES (?, ?)", values.items())
    con.commit()
    con.close()


@pytest.mark.parametrize(
    ("underlying", "opening_range", "down_break"),
    [
        ("NIFTY", FUT_RANGE, [("09:40", 25940, 25941)]),
        ("BANKNIFTY", BANK_FUT_RANGE, [("09:40", 63440, 63441)]),
    ],
)
def test_options_apply_the_daily_trend_filter_to_both_indices(env, monkeypatch, underlying, opening_range, down_break):
    px, fs, eq, op, path = env
    _set_settings(path, orb_filter_trend="1", orb_filter_narrow="0")
    from india_nt import daily_history as dh

    calls = []
    monkeypatch.setattr(dh, "load_days", lambda key: calls.append(key) or _daily_bars([25000 + 40 * i for i in range(25)], 300))
    run_opt(op, opening_range + down_break, lambda o: option_series(o, "PE", [("09:40", 100, 101)]),
            underlying=underlying, preload_daily=True)

    assert calls == [dh.INDEX_KEYS[underlying]]
    assert sql(path, "SELECT 1 FROM opt_paper_trades") == []


@pytest.mark.parametrize(
    ("underlying", "opening_range", "down_break"),
    [
        ("NIFTY", FUT_RANGE, [("09:40", 25940, 25941)]),
        ("BANKNIFTY", BANK_FUT_RANGE, [("09:40", 63440, 63441)]),
    ],
)
def test_options_apply_the_narrow_range_filter_to_both_indices(env, monkeypatch, underlying, opening_range, down_break):
    px, fs, eq, op, path = env
    _set_settings(path, orb_filter_trend="0", orb_filter_narrow="1")
    from india_nt import daily_history as dh

    calls = []
    monkeypatch.setattr(dh, "load_days", lambda key: calls.append(key) or _daily_bars([26000] * 25, 150))
    run_opt(op, opening_range + down_break, lambda o: option_series(o, "PE", [("09:40", 100, 101)]),
            underlying=underlying, preload_daily=True)

    assert calls == [dh.INDEX_KEYS[underlying]]
    assert sql(path, "SELECT 1 FROM opt_paper_trades") == []


def option_series(opts, kind, points):
    """quotes for every loaded option of `kind` at the given (hh:mm, bid, ask), starting a second after the signal."""
    out = []
    for sym, (oc, _k, _l) in opts.items():
        if sym.endswith(kind):
            out += [q(oc.id, h, b, a, 1) for h, b, a in points]
    return out


def test_up_break_buys_a_call_and_books_target(env):
    px, fs, eq, op, path = env
    run_opt(op, FUT_RANGE + [("09:40", 26060, 26061)], lambda o: option_series(o, "CE", [("09:40", 100, 101), ("10:00", 130, 131), ("10:30", 165, 166)]))
    inst, side, units, entry, exit_, why, pnl, status = sql(path, "SELECT instrument, side, units, entry_price, exit_price, reason, pnl, status FROM opt_paper_trades")[0]
    assert inst.endswith("CE.NFO") and side == "LONG" and status == "closed" and why == "target" and pnl > 0 and units == 65


def test_down_break_buys_a_put_and_stops_at_minus_30pct(env):
    px, fs, eq, op, path = env
    run_opt(op, FUT_RANGE + [("09:40", 25940, 25941)], lambda o: option_series(o, "PE", [("09:40", 100, 101), ("10:00", 65, 66)]))
    inst, why, pnl = sql(path, "SELECT instrument, reason, pnl FROM opt_paper_trades")[0]
    assert inst.endswith("PE.NFO") and why == "stop" and pnl < 0


def test_loss_is_capped_at_the_premium(env):
    px, fs, eq, op, path = env
    run_opt(op, FUT_RANGE + [("09:40", 26060, 26061)], lambda o: option_series(o, "CE", [("09:40", 100, 101), ("10:00", 1, 2)]))
    pnl, units, entry = sql(path, "SELECT pnl, units, entry_price FROM opt_paper_trades")[0]
    assert pnl >= -(entry * units) * 1.01                         # never worse than the premium paid (plus a hair of fees)


def test_wide_spread_or_dear_premium_is_skipped(env):
    px, fs, eq, op, path = env
    run_opt(op, FUT_RANGE + [("09:40", 26060, 26061)], lambda o: option_series(o, "CE", [("09:40", 80, 101)]))          # 23% spread
    assert sql(path, "SELECT 1 FROM opt_paper_trades") == []
    px2, fs2, eq2, op2, path2 = env
    run_opt(op2, FUT_RANGE + [("09:40", 26060, 26061)], lambda o: option_series(o, "CE", [("09:40", 399, 400)]))        # 400 x 65 = 26,000 > cap
    assert sql(path2, "SELECT 1 FROM opt_paper_trades") == []


def test_only_options_two_or_more_days_out(env):
    futs = load_index_options(26000.0, "NIFTY", expiries=1, width=300, min_days=2, now_ms=NOW_MS)
    exp = {o.expiration_ns for o, _k, _l in futs.values()}
    assert len(exp) == 1 and min(exp) > (NOW_MS + 2 * 86400_000) * 1e6          # tomorrow's (Dec 15) expiry is excluded


def test_no_broker_path_anywhere():
    for f in ("opt_orb.py", "eq_orb.py", "orb_base.py", "fno_orb.py"):
        src = (ROOT / "nautilus/india_nt" / f).read_text().lower()
        for banned in ("urllib", "requests", "api.upstox", "kiteconnect", "place_order"):
            assert banned not in src, (f, banned)
    live = (ROOT / "nautilus/india_nt/run_live.py").read_text()
    assert live.count("SandboxExecutionClientConfig(venue=") == 2 and 'venue="NFO"' in live and 'venue="NSE"' in live
    assert "KiteConnect" not in live and "/order" not in live


def test_futures_strategy_never_picks_an_option_contract(env):
    """Regression: options also carry underlying='NIFTY'; the futures strategy must still pick the FUTURE."""
    px, fs, eq, op, path = env
    import india_nt.fno_orb as fo
    importlib.reload(fo)
    futs = load_index_futures(("NIFTY",), months=1, now_ms=NOW_MS)
    fc, _k, lot = futs["NIFTY29DEC26"]
    opts = load_index_options(26000.0, "NIFTY", expiries=1, width=300, min_days=2, now_ms=NOW_MS)
    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NFO, oms_type=OmsType.NETTING, account_type=AccountType.MARGIN, base_currency=INR,
                  starting_balances=[Money(1_000_000, INR)], default_leverage=Decimal(1))
    eng.add_instrument(fc)
    for oc, _k2, _l in opts.values():
        eng.add_instrument(oc)
    eng.add_data([q(fc.id, "09:15", 25999.5, 26000.5)])
    strat = fo.IndexFutORB(fo.IndexFutORBConfig(underlyings=("NIFTY",)))
    eng.add_strategy(strat)
    eng.run()
    chosen = [str(i) for i in strat._st]
    eng.dispose()
    assert chosen == ["NIFTY29DEC26.NFO"]


def test_a_close_that_fills_only_the_quoted_size_is_finished_on_the_next_ticks(env):
    px, fs, eq, op, path = env
    # target is hit while only 1 share is quoted; the rest must be sent again once more size shows up
    run_eq(eq, lambda i: RANGE_EQ(i) + [q(i, "09:40", 3024.5, 3025.5), q(i, "10:30", 3080, 3081, size=1),
                                         q(i, "10:30", 3080, 3081, sec=3, size=500), q(i, "10:30", 3081, 3082, sec=6, size=500)])
    side, why, status = sql(path, "SELECT side, reason, status FROM eq_intraday_trades")[0]
    assert (side, why, status) == ("LONG", "target", "closed")


def test_equity_and_option_trades_record_their_strategy_and_exit_context(env):
    px, fs, eq, op, path = env
    run_eq(eq, lambda i: RANGE_EQ(i) + [q(i, "09:40", 3024.5, 3025.5), q(i, "10:30", 3080, 3081)])
    strategy, setup, mode, risk, r_mult, charges = sql(
        path, "SELECT strategy, setup, exit_mode, risk, r_multiple, charges FROM eq_intraday_trades")[0]
    assert "EquityIntradayORB" in strategy and "above" in setup and "2989.50-3020.50" in setup
    assert mode and risk > 0 and r_mult > 0 and charges > 0
    run_opt(op, FUT_RANGE + [("09:40", 26060, 26061)], lambda o: option_series(o, "CE", [("09:40", 100, 101), ("10:00", 130, 131), ("10:30", 165, 166)]))
    strategy, setup, mode, risk, r_mult = sql(path, "SELECT strategy, setup, exit_mode, risk, r_multiple FROM opt_paper_trades")[0]
    assert "IndexOptionsORB" in strategy and "call" in setup and mode and risk > 0 and r_mult > 0


# ---------------- Bank Nifty options ----------------
def test_bank_nifty_options_trade_their_own_breakout(env):
    """A second copy of the options strategy, on Bank Nifty: monthly options only, its own range, the Bank Nifty lot."""
    px, fs, eq, op, path = env
    futs = load_index_futures(("BANKNIFTY",), months=1, now_ms=NOW_MS)
    (fsym, (fc, _k, flot)), = futs.items()
    every = load_index_options(None, "BANKNIFTY", expiries=1, width=1e9, min_days=2, now_ms=NOW_MS)
    strikes = sorted({float(o.strike_price) for o, _k, _l in every.values()})
    spot = strikes[len(strikes) // 2]
    opts = load_index_options(spot, "BANKNIFTY", expiries=1, width=600, min_days=2, now_ms=NOW_MS)
    assert opts and all(o.underlying == "BANKNIFTY" for o, _k, _l in opts.values())
    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NFO, oms_type=OmsType.NETTING, account_type=AccountType.MARGIN, base_currency=INR,
                  starting_balances=[Money(1_000_000, INR)], default_leverage=Decimal(1))
    eng.add_instrument(fc)
    for oc, _k, _l in opts.values():
        eng.add_instrument(oc)
    s = spot
    data = [q(fc.id, h, b, a) for h, b, a in [("09:15", s - 0.5, s + 0.5), ("09:20", s + 99.5, s + 100.5), ("09:25", s - 100.5, s - 99.5),
                                              ("09:29", s, s + 1), ("09:40", s + 150, s + 151)]]
    data += option_series(opts, "CE", [("09:40", 300, 301), ("10:00", 400, 401), ("10:30", 500, 501)])
    data.sort(key=lambda t: t.ts_init)
    eng.add_data(data)
    strat = op.IndexOptionsORB(op.IndexOptionsORBConfig(underlying="BANKNIFTY", order_id_tag="OPTB"))
    eng.add_strategy(strat)
    eng.run()
    eng.dispose()
    inst, und, units, why, pnl = sql(path, "SELECT instrument, underlying, units, reason, pnl FROM opt_paper_trades")[0]
    lot = next(iter(opts.values()))[2]
    assert inst.startswith("BANKNIFTY") and inst.endswith("CE.NFO") and und == "BANKNIFTY"
    assert units == lot and why == "target" and pnl > 0


def test_options_strike_centre_without_an_index_price():
    every = load_index_options(None, "NIFTY", expiries=1, width=300, min_days=2, now_ms=NOW_MS)
    assert every and len({o.strike_price for o, _k, _l in every.values()}) > 1
