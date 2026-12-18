"""MarketHedge and OptionProtect (india_nt/hedge.py) under Nautilus's BacktestEngine with synthetic quotes.

Instruments are built here, not read from Upstox's instrument file, so these tests run without network access.
"""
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
from nautilus_trader.model.enums import AccountType, AssetClass, OmsType, OptionKind
from nautilus_trader.model.identifiers import InstrumentId, Symbol, Venue
from nautilus_trader.model.instruments import Equity, FuturesContract, OptionContract
from nautilus_trader.model.objects import Money, Price, Quantity

NFO, NSE = Venue("NFO"), Venue("NSE")
DAY = "2026-12-15"                     # a Tuesday
LOT = 65
EXPIRY_NS = int(datetime.fromisoformat("2026-12-29T15:30:00+05:30").timestamp() * 1e9)
FEE = Decimal("0.0001")


def ist(hhmm):
    return datetime.fromisoformat(f"{DAY}T{hhmm}:00+05:30")


def q(iid, hhmm, bid, ask, sec=0):
    ns = int((ist(hhmm).timestamp() + sec) * 1e9)
    return QuoteTick(iid, Price(bid, 2), Price(ask, 2), Quantity.from_int(100000), Quantity.from_int(100000), ns, ns)


def future():
    sym = Symbol("NIFTY29DEC26")
    return FuturesContract(instrument_id=InstrumentId(sym, NFO), raw_symbol=sym, asset_class=AssetClass.INDEX, currency=INR,
                           price_precision=2, price_increment=Price(0.05, 2), multiplier=Quantity.from_int(1),
                           lot_size=Quantity.from_int(LOT), underlying="NIFTY", activation_ns=0, expiration_ns=EXPIRY_NS,
                           ts_event=0, ts_init=0, margin_init=Decimal("0.12"), margin_maint=Decimal("0.12"), maker_fee=FEE, taker_fee=FEE)


def option(strike, kind):
    sym = Symbol(f"NIFTY29DEC26{strike}{'CE' if kind == OptionKind.CALL else 'PE'}")
    return OptionContract(instrument_id=InstrumentId(sym, NFO), raw_symbol=sym, asset_class=AssetClass.INDEX, currency=INR,
                          price_precision=2, price_increment=Price(0.05, 2), multiplier=Quantity.from_int(1),
                          lot_size=Quantity.from_int(LOT), underlying="NIFTY", option_kind=kind, strike_price=Price(strike, 2),
                          activation_ns=0, expiration_ns=EXPIRY_NS, ts_event=0, ts_init=0,
                          margin_init=Decimal("1"), margin_maint=Decimal("1"), maker_fee=FEE, taker_fee=FEE)


def equity(sym):
    return Equity(InstrumentId(Symbol(sym), NSE), Symbol(sym), INR, 2, Price(0.05, 2), Quantity.from_int(1), 0, 0,
                  margin_init=Decimal("0.2"), margin_maint=Decimal("0.2"), maker_fee=FEE, taker_fee=FEE)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setenv("TRADING_AGENT_DB", str(path))
    import backend.paper_exits as px
    import india_nt.fno_store as fs
    import india_nt.orb_base as ob
    import india_nt.eq_orb as eq
    import india_nt.fno_orb as fo
    import india_nt.hedge as hg
    for m in (px, fs, ob, eq, fo, hg):
        importlib.reload(m)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    con.execute("INSERT INTO settings VALUES ('exit_mode','fixed')")
    con.commit(); con.close()

    def settings(**kv):
        con = sqlite3.connect(path)
        for k, v in kv.items():
            con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (k, str(v)))
        con.commit(); con.close()
    return eq, fo, hg, path, settings


def sql(path, query):
    con = sqlite3.connect(path)
    try:
        return con.execute(query).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        con.close()


def engine():
    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    for v in (NSE, NFO):
        eng.add_venue(venue=v, oms_type=OmsType.NETTING, account_type=AccountType.MARGIN, base_currency=INR,
                      starting_balances=[Money(100_000_000, INR)], default_leverage=Decimal(1))
    return eng


# ---------------- pure rules ----------------
def test_hedge_lots_offsets_the_lean_in_whole_lots():
    from india_nt.hedge import hedge_lots
    lot_value = 26000 * LOT                                               # Rs 16.9 lakh
    assert hedge_lots(1_900_000, 26000, LOT, 1.0, 300_000, 2) == -1      # net long: sell one lot
    assert hedge_lots(-1_900_000, 26000, LOT, 1.0, 300_000, 2) == 1      # net short: buy one lot
    assert hedge_lots(0.4 * lot_value, 26000, LOT, 1.0, 300_000, 2) == 0  # under half a lot rounds to nothing
    assert hedge_lots(250_000, 26000, LOT, 1.0, 300_000, 2) == 0         # below the minimum lean
    assert hedge_lots(10 * lot_value, 26000, LOT, 1.0, 300_000, 2) == -2  # capped at max lots
    assert hedge_lots(1.0 * lot_value, 26000, LOT, 0.5, 300_000, 2) == -1  # half of one lot rounds up to one


def test_protect_strike_sits_just_beyond_the_stop():
    from india_nt.hedge import protect_strike
    strikes = [25900.0, 25950.0, 26000.0, 26050.0, 26100.0]
    assert protect_strike(True, 25959.5, strikes) == 25950.0             # long: put at or below the stop
    assert protect_strike(False, 26040.5, strikes) == 26050.0            # short: call at or above the stop
    assert protect_strike(True, 25800.0, strikes) is None


# ---------------- market hedge ----------------
EQ_RANGE = lambda i: [q(i, "09:15", 2999.5, 3000.5), q(i, "09:20", 3019.5, 3020.5), q(i, "09:25", 2989.5, 2990.5), q(i, "09:29", 3000, 3001)]


def run_market(eq, hg, eq_ticks, fut_mids):
    fut = future()
    eng = engine()
    eng.add_instrument(fut)
    stock = equity("RELIANCE")
    eng.add_instrument(stock)
    data = eq_ticks(stock.id) + [q(fut.id, h, m - 0.5, m + 0.5) for h, m in fut_mids]
    data.sort(key=lambda t: t.ts_init)
    eng.add_data(data)
    eng.add_strategy(eq.EquityIntradayORB(eq.EquityIntradayORBConfig(symbols=("RELIANCE",))))
    eng.add_strategy(hg.MarketHedge(hg.MarketHedgeConfig()))
    eng.run()
    eng.dispose()


FUT_DAY = [("09:16", 26000), ("09:41", 26010), ("09:43", 26005), ("10:00", 26020), ("15:16", 26030)]
BIG_LONG = lambda i: EQ_RANGE(i) + [q(i, "09:40", 3024.5, 3025.5), q(i, "15:16", 3030, 3031)]


def test_market_hedge_sells_nifty_against_a_long_stock_book_and_closes_at_1515(env):
    eq, fo, hg, path, settings = env
    # Rs 20,000 risk / 31 range = 645 shares x ~3,025 = ~Rs 19.5 lakh long, more than half of one Nifty lot (~Rs 16.9 lakh)
    settings(hedge_mkt_enabled=1, eq_risk_rupees=20000, eq_max_notional=3000000)
    run_market(eq, hg, BIG_LONG, FUT_DAY)
    rows = sql(path, "SELECT side, units, lots, reason, status, strategy FROM hedge_paper_trades")
    assert len(rows) == 1
    side, units, lots, reason, status, strategy = rows[0]
    assert (side, units, lots, status) == ("SHORT", LOT, 1, "closed")
    assert reason == "squareoff" and strategy.startswith("Market hedge")
    assert sql(path, "SELECT side FROM eq_intraday_trades") == [("LONG",)]


def test_market_hedge_is_off_by_default(env):
    eq, fo, hg, path, settings = env
    settings(eq_risk_rupees=20000, eq_max_notional=3000000)
    run_market(eq, hg, BIG_LONG, FUT_DAY)
    assert sql(path, "SELECT 1 FROM hedge_paper_trades") == []


def test_a_small_stock_book_is_not_hedged(env):
    eq, fo, hg, path, settings = env
    settings(hedge_mkt_enabled=1)                                         # default sizing: 32 shares, about Rs 1 lakh
    run_market(eq, hg, BIG_LONG, FUT_DAY)
    assert sql(path, "SELECT 1 FROM hedge_paper_trades") == []


def test_hedge_closes_when_the_stock_trade_closes(env):
    eq, fo, hg, path, settings = env
    settings(hedge_mkt_enabled=1, eq_risk_rupees=20000, eq_max_notional=3000000)
    run_market(eq, hg, lambda i: EQ_RANGE(i) + [q(i, "09:40", 3024.5, 3025.5), q(i, "10:30", 3080, 3081)],   # target hit at 10:30
               [("09:16", 26000), ("09:41", 26010), ("10:31", 26020), ("10:33", 26015), ("11:00", 26020)])
    assert sql(path, "SELECT reason FROM eq_intraday_trades") == [("target",)]
    assert sql(path, "SELECT side, reason, status FROM hedge_paper_trades") == [("SHORT", "lean gone", "closed")]


# ---------------- options protection ----------------
FUT_RANGE = [("09:15", 26000), ("09:20", 26040), ("09:25", 25960), ("09:29", 26000)]     # range ~25959.5 .. 26040.5


def run_protect(fo, hg, fut_mids, put_quotes, call_quotes=()):
    fut = future()
    eng = engine()
    eng.add_instrument(fut)
    opts = {}
    for k in range(25800, 26250, 50):
        for kind in (OptionKind.PUT, OptionKind.CALL):
            oc = option(k, kind)
            opts[(k, kind)] = oc
            eng.add_instrument(oc)
    data = [q(fut.id, h, m - 0.5, m + 0.5) for h, m in fut_mids]
    for (k, kind), oc in opts.items():
        src = put_quotes if kind == OptionKind.PUT else call_quotes
        data += [q(oc.id, h, b, a, 1) for h, b, a in src]
    data.sort(key=lambda t: t.ts_init)
    eng.add_data(data)
    eng.add_strategy(fo.IndexFutORB(fo.IndexFutORBConfig(underlyings=("NIFTY",))))
    eng.add_strategy(hg.OptionProtect(hg.OptionProtectConfig(underlyings=("NIFTY",))))
    eng.run()
    eng.dispose()


def test_long_futures_trade_buys_a_put_beyond_its_stop_and_sells_it_on_exit(env):
    eq, fo, hg, path, settings = env
    settings(hedge_opt_enabled=1)
    run_protect(fo, hg, FUT_RANGE + [("09:40", 26060), ("09:41", 26065), ("10:30", 26200), ("10:31", 26200), ("10:32", 26201)],
                [("09:41", 40, 41), ("10:00", 30, 31), ("10:31", 12, 13), ("10:33", 12, 13)])
    assert sql(path, "SELECT side, reason FROM fno_paper_trades") == [("LONG", "target")]
    rows = sql(path, "SELECT instrument, side, units, entry_price, reason, status, pnl FROM hedge_paper_trades")
    assert len(rows) == 1
    inst, side, units, entry, reason, status, pnl = rows[0]
    assert inst == "NIFTY29DEC2625950PE.NFO"                              # highest put strike at or below the 25959.5 stop
    assert (side, units, status, reason) == ("LONG", LOT, "closed", "futures trade closed") and pnl < 0


def test_short_futures_trade_buys_a_call(env):
    eq, fo, hg, path, settings = env
    settings(hedge_opt_enabled=1)
    run_protect(fo, hg, FUT_RANGE + [("09:40", 25940), ("09:41", 25935), ("15:16", 25930), ("15:17", 25930)],
                [], [("09:41", 40, 41), ("15:17", 30, 31)])
    rows = sql(path, "SELECT instrument, side FROM hedge_paper_trades")
    assert rows == [("NIFTY29DEC2626050CE.NFO", "LONG")]                  # lowest call strike at or above the 26040.5 stop


def test_protection_is_skipped_when_it_costs_too_much_or_is_off(env):
    eq, fo, hg, path, settings = env
    settings(hedge_opt_enabled=1, hedge_opt_max_cost=1000)                # 65 x 41 = Rs 2,665 > Rs 1,000
    run_protect(fo, hg, FUT_RANGE + [("09:40", 26060), ("09:41", 26065), ("10:30", 26200)], [("09:41", 40, 41)])
    assert sql(path, "SELECT 1 FROM hedge_paper_trades") == []
    assert sql(path, "SELECT side FROM fno_paper_trades") == [("LONG",)]  # the futures trade itself is unaffected


def test_protection_is_off_by_default(env):
    eq, fo, hg, path, settings = env
    run_protect(fo, hg, FUT_RANGE + [("09:40", 26060), ("09:41", 26065), ("10:30", 26200)], [("09:41", 40, 41)])
    assert sql(path, "SELECT 1 FROM hedge_paper_trades") == []


def test_hedges_never_reach_a_broker():
    src = (ROOT / "nautilus" / "india_nt" / "hedge.py").read_text()
    assert "backend.execution" not in src.replace("(backend/execution)", "") and "xr.send" not in src


def test_hedge_and_futures_book_keep_separate_positions_in_the_same_contract(env):
    eq, fo, hg, path, settings = env
    settings(hedge_mkt_enabled=1, eq_risk_rupees=20000, eq_max_notional=3000000)
    fut = future()
    eng = engine()
    eng.add_instrument(fut)
    stock = equity("RELIANCE")
    eng.add_instrument(stock)
    fut_mids = FUT_RANGE + [("09:40", 26060), ("09:41", 26065), ("09:43", 26066), ("10:00", 26070), ("15:16", 26080), ("15:17", 26080)]
    data = BIG_LONG(stock.id) + [q(fut.id, h, m - 0.5, m + 0.5) for h, m in fut_mids]
    data.sort(key=lambda t: t.ts_init)
    eng.add_data(data)
    eng.add_strategy(eq.EquityIntradayORB(eq.EquityIntradayORBConfig(symbols=("RELIANCE",))))
    eng.add_strategy(fo.IndexFutORB(fo.IndexFutORBConfig(underlyings=("NIFTY",))))
    eng.add_strategy(hg.MarketHedge(hg.MarketHedgeConfig()))
    eng.run()
    eng.dispose()
    # the futures book went long one lot and the hedge sold one lot: two trades, not one cancelling the other
    assert sql(path, "SELECT side, units, status FROM fno_paper_trades") == [("LONG", LOT, "closed")]
    assert sql(path, "SELECT side, units, status FROM hedge_paper_trades") == [("SHORT", LOT, "closed")]
