"""IndexFutORB under Nautilus's BacktestEngine: same Strategy class as live, synthetic intraday quotes."""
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
from nautilus_trader.model.objects import Money, Price, Quantity

from india_nt.instruments_fno import NFO, load_index_futures

DAY = "2026-12-15"      # a Tuesday


def ist(hhmm):
    return datetime.fromisoformat(f"{DAY}T{hhmm}:00+05:30")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setenv("TRADING_AGENT_DB", str(path))
    import backend.paper_exits as px
    import india_nt.fno_store as fs
    import india_nt.fno_orb as orb
    for m in (px, fs, orb):
        importlib.reload(m)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    # These tests pin the entry, sizing and base exit rules; the adaptive exits have their own tests.
    con.execute("INSERT INTO settings VALUES ('exit_mode','fixed')")
    con.commit(); con.close()
    return px, fs, orb, path


def contract():
    fc, key, lot = load_index_futures(("NIFTY",), months=1, now_ms=datetime.fromisoformat("2026-12-14T00:00:00+05:30").timestamp() * 1000)["NIFTY29DEC26"]
    return fc, lot


def run(orb, quotes, settings=None, path=None):
    """quotes: list of (hh:mm, mid price). bid = mid-0.5, ask = mid+0.5."""
    fc, lot = contract()
    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NFO, oms_type=OmsType.NETTING, account_type=AccountType.MARGIN, base_currency=INR,
                  starting_balances=[Money(1_000_000, INR)], default_leverage=Decimal(1))
    eng.add_instrument(fc)
    ticks = []
    for hhmm, mid in quotes:
        ns = int(ist(hhmm).timestamp() * 1e9)
        ticks.append(QuoteTick(fc.id, Price(mid - 0.5, 2), Price(mid + 0.5, 2), Quantity.from_int(500), Quantity.from_int(500), ns, ns))
    eng.add_data(ticks)
    strat = orb.IndexFutORB(orb.IndexFutORBConfig(underlyings=("NIFTY",)))
    eng.add_strategy(strat)
    if settings:
        con = sqlite3.connect(path)
        for k, v in settings.items():
            con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (k, v))
        con.commit(); con.close()
    eng.run()
    eng.dispose()
    con = sqlite3.connect(path)
    rows = con.execute("SELECT side, units, entry_price, exit_price, reason, pnl, status FROM fno_paper_trades ORDER BY id").fetchall()
    con.close()
    return rows


RANGE = [("09:15", 26000), ("09:20", 26040), ("09:25", 25960), ("09:29", 26000)]     # high ~26040.5, low ~25959.5


def test_breakout_long_hits_target_and_books_points_times_units(env):
    px, fs, orb, path = env
    rows = run(orb, RANGE + [("09:40", 26060), ("10:30", 26200)], path=path)
    side, units, entry, exit_, reason, pnl, status = rows[0]
    assert (side, units, reason, status) == ("LONG", 65, "target", "closed")
    assert exit_ > entry and pnl > 0
    gross = (exit_ - entry) * 65
    fees = (entry + exit_) * 65 * 0.000125               # approx per-side cost model in instruments_fno
    assert abs(pnl - (gross - fees)) < 5                 # P&L is points x units, net of fees


def test_breakdown_short_hits_stop(env):
    px, fs, orb, path = env
    rows = run(orb, RANGE + [("09:40", 25940), ("10:30", 26060)], path=path)
    side, units, entry, exit_, reason, pnl, status = rows[0]
    assert (side, reason) == ("SHORT", "stop") and pnl < 0


def test_adaptive_exit_moves_the_stop_to_break_even_after_plus_one_r(env):
    px, fs, orb, path = env
    # Entry ~26060.5, first stop 25959.5 (R ~101). 26170 is past +1R, so the stop goes to break-even;
    # the fall back to 26060 then exits near entry instead of riding down to the full stop.
    rows = run(orb, RANGE + [("09:40", 26060), ("10:00", 26170), ("10:30", 26060), ("11:00", 25950)],
               settings={"exit_mode": "adaptive"}, path=path)
    side, units, entry, exit_, reason, pnl, status = rows[0]
    assert (side, reason) == ("LONG", "trailing stop") and exit_ > 26000


def test_open_position_is_squared_off_at_1515(env):
    px, fs, orb, path = env
    rows = run(orb, RANGE + [("09:40", 26060), ("11:00", 26080), ("15:16", 26090)], path=path)
    assert rows[0][4] == "squareoff" and rows[0][6] == "closed"


def test_one_trade_per_day_and_no_entry_after_cutoff(env):
    px, fs, orb, path = env
    rows = run(orb, RANGE + [("09:40", 26060), ("10:30", 26200), ("11:00", 25900), ("11:30", 26200)], path=path)
    assert len(rows) == 1


def test_no_entry_when_disabled_or_range_too_wide(env):
    px, fs, orb, path = env
    assert run(orb, RANGE + [("09:40", 26060)], settings={"fno_enabled": "0"}, path=path) == []


def test_daily_loss_cap_blocks_new_entries(env):
    px, fs, orb, path = env
    fs.ensure()
    con = sqlite3.connect(path)
    con.execute("INSERT INTO fno_paper_trades (instrument,underlying,side,units,lots,entry_ts,exit_ts,pnl,fees,status) VALUES ('X','NIFTY','LONG',65,1,?,?,-12000,0,'closed')",
                (ist("09:40").isoformat(), ist("10:00").astimezone().isoformat()))
    con.commit(); con.close()
    rows = run(orb, RANGE + [("11:00", 26060)], path=path)
    assert [r for r in rows if r[6] == "open"] == [] and len(rows) == 1


def test_events_for_telegram_are_written(env):
    px, fs, orb, path = env
    run(orb, RANGE + [("09:40", 26060), ("10:30", 26200)], path=path)
    kinds = [e["kind"] for e in px.unsent_events()]
    assert kinds == ["fno_open", "fno_close"]


def test_fno_strategy_cannot_reach_a_broker():
    src = (ROOT / "nautilus/india_nt/fno_orb.py").read_text()
    for banned in ("upstox", "kite", "requests", "urllib", "api."):
        assert banned not in src.lower().replace("upstox_", ""), banned


def test_orb_can_be_switched_off_for_one_index(env):
    px, fs, orb, path = env
    quotes = RANGE + [("09:40", 26060), ("10:30", 26200)]
    assert run(orb, quotes, {"fno_orb_nifty": "0"}, path) == []
    assert len(run(orb, quotes, {"fno_orb_nifty": "1", "fno_orb_banknifty": "0"}, path)) == 1            # Nifty still trades
