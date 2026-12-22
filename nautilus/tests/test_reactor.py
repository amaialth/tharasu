"""Reactor under Nautilus's BacktestEngine: the same Strategy class that runs live, fed synthetic quotes."""
import importlib
import os
import sqlite3
import sys
from datetime import datetime, timezone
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

from india_nt.instruments import NSE


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setenv("TRADING_AGENT_DB", str(path))
    import backend.paper_exits as px
    importlib.reload(px)
    import india_nt.reactor as rx
    importlib.reload(rx)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    con.execute("""CREATE TABLE paper_trades (id INTEGER PRIMARY KEY, ticker TEXT, direction TEXT, entry_price REAL,
                   quantity INTEGER, entry_date TEXT, status TEXT, notes TEXT, updated_at TEXT)""")
    con.execute("INSERT INTO paper_trades VALUES (1,'TCS','LONG',1000.0,10,'2026-12-14','active','',NULL)")
    con.execute("INSERT INTO paper_trades VALUES (2,'INFY','LONG',1000.0,10,'2026-12-14','active','',NULL)")
    con.commit()
    con.close()
    return px, rx, path


def run(rx, ticks_by_symbol, force_hours=True):
    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NSE, oms_type=OmsType.NETTING, account_type=AccountType.CASH, base_currency=INR,
                  starting_balances=[Money(1_000_000, INR)])
    for sym in ticks_by_symbol:
        eng.add_instrument(Equity(InstrumentId(Symbol(sym), NSE), Symbol(sym), INR, 2, Price(0.05, 2), Quantity.from_int(1),
                                  isin=None, ts_event=0, ts_init=0))
    data = []
    for sym, rows in ticks_by_symbol.items():
        for ts, bid, *bid_size in rows:                     # a third value sets the bid quantity (0 = no buyers)
            ns = int(ts.timestamp() * 1e9)
            data.append(QuoteTick(InstrumentId(Symbol(sym), NSE), Price(bid, 2), Price(bid + 0.1, 2),
                                  Quantity.from_int(bid_size[0] if bid_size else 100), Quantity.from_int(100), ns, ns))
    data.sort(key=lambda d: d.ts_init)
    eng.add_data(data)
    strat = rx.Reactor(rx.ReactorConfig(force_market_hours=force_hours))
    eng.add_strategy(strat)
    eng.run()
    eng.dispose()
    return strat


def ist(h, m):  # 2026-12-15 is a Tuesday; IST = UTC+5:30
    return datetime.fromisoformat(f"2026-12-15T{h:02d}:{m:02d}:00+05:30")


def events(path):
    con = sqlite3.connect(path)
    rows = con.execute("SELECT trade_id, ticker, kind FROM paper_events ORDER BY id").fetchall()
    con.close()
    return rows


def test_stop_and_target_fire_in_alert_mode_without_closing(db):
    px, rx, path = db
    run(rx, {"TCS": [(ist(10, 0), 990.0), (ist(10, 1), 940.0)], "INFY": [(ist(10, 0), 1090.0)]})
    assert sorted(events(path)) == [(1, "TCS", "stop"), (2, "INFY", "target")]
    con = sqlite3.connect(path)
    assert [r[0] for r in con.execute("SELECT status FROM paper_trades ORDER BY id")] == ["active", "active"]


def test_each_event_fires_once(db):
    px, rx, path = db
    run(rx, {"TCS": [(ist(10, 0), 940.0), (ist(10, 1), 930.0), (ist(10, 2), 920.0)]})
    assert events(path) == [(1, "TCS", "stop")]


def test_auto_mode_closes_the_paper_trade_at_the_bid(db):
    px, rx, path = db
    con = sqlite3.connect(path)
    con.execute("INSERT INTO settings VALUES ('reactor_mode','auto')")
    con.commit()
    con.close()
    run(rx, {"TCS": [(ist(10, 0), 940.0)]})
    con = sqlite3.connect(path)
    assert con.execute("SELECT status FROM paper_trades WHERE id=1").fetchone()[0] == "exited"
    assert con.execute("SELECT exit_price, reason FROM paper_exits WHERE trade_id=1").fetchone() == (940.0, "stop")
    assert con.execute("SELECT status FROM paper_trades WHERE id=2").fetchone()[0] == "active"


def test_nothing_happens_outside_market_hours(db):
    px, rx, path = db
    run(rx, {"TCS": [(ist(20, 0), 900.0)]})
    assert events(path) == []


def test_no_move_no_event(db):
    px, rx, path = db
    run(rx, {"TCS": [(ist(10, 0), 1010.0), (ist(10, 5), 970.0)]})
    assert events(path) == []


def test_equity_reactor_and_data_client_place_no_orders_and_only_sandbox_executes():
    for f in ("reactor.py", "data.py"):
        src = (ROOT / "nautilus/india_nt" / f).read_text()
        for word in ("submit_order", "order_factory", "place_order", "cancel_order", "/order/"):
            assert word not in src, (f, word)
    live = (ROOT / "nautilus/india_nt/run_live.py").read_text()
    assert "SandboxLiveExecClientFactory" in live and live.count("SandboxExecutionClientConfig(venue=") == 2
    for banned in ("upstox.com/v2/order", "api.upstox.com/v3/order", "KiteConnect"):
        assert banned not in live


def test_decode_feed_reads_protobuf():
    from upstox_client.feeder.proto import MarketDataFeedV3_pb2 as pb
    from india_nt.data import decode_feed
    m = pb.FeedResponse()
    f = m.feeds["NSE_EQ|INE467B01029"]
    f.fullFeed.marketFF.ltpc.ltp = 2614.5
    q = f.fullFeed.marketFF.marketLevel.bidAskQuote.add()
    q.bidP, q.askP, q.bidQ, q.askQ = 2614.4, 2614.6, 50, 70
    g = m.feeds["NSE_EQ|NOLTP"]
    g.fullFeed.marketFF.ltpc.ltp = 0
    out = decode_feed(m.SerializeToString())
    assert out == {"NSE_EQ|INE467B01029": (2614.4, 2614.6, 50, 70, 0)}


def test_adaptive_exits_trail_a_winner_in_auto_mode(db):
    px, rx, path = db
    con = sqlite3.connect(path)
    con.executemany("INSERT INTO settings VALUES (?,?)", [("reactor_mode", "auto"), ("stock_exit_mode", "trailing")])
    con.commit()
    con.close()
    # TCS runs to about +7% after charges, then falls back: the trailing stop (1R = 5 points behind) closes it near +2%,
    # where the fixed rules would have held on to the -5% stop. INFY never moves enough to trail.
    run(rx, {"TCS": [(ist(10, 0), 1030.0), (ist(10, 1), 1075.0), (ist(10, 2), 1040.0), (ist(10, 3), 1018.0)],
             "INFY": [(ist(10, 0), 1010.0)]})
    assert events(path) == [(1, "TCS", "trailing_stop")]
    con = sqlite3.connect(path)
    assert con.execute("SELECT status FROM paper_trades WHERE id=1").fetchone()[0] == "exited"
    assert con.execute("SELECT exit_price, reason FROM paper_exits WHERE trade_id=1").fetchone() == (1018.0, "trailing_stop")
    assert con.execute("SELECT status FROM paper_trades WHERE id=2").fetchone()[0] == "active"


def test_fixed_exits_are_unchanged_by_default(db):
    px, rx, path = db
    run(rx, {"TCS": [(ist(10, 0), 1075.0), (ist(10, 1), 1018.0)]})
    assert events(path) == []                       # no target at +7%, no stop at +1.6%: fixed rules only
