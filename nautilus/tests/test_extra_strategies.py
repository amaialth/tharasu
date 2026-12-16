"""Gap, trend-cross and VWAP-pullback strategies in Nautilus's BacktestEngine (same classes as live), plus the shared-instrument claim."""
import importlib
import sqlite3
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "nautilus"))
sys.path.insert(0, str(ROOT))

from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig
from nautilus_trader.model.currencies import INR
from nautilus_trader.model.data import CustomData, QuoteTick
from nautilus_trader.model.enums import AccountType, OmsType
from nautilus_trader.model.identifiers import ClientId
from nautilus_trader.model.objects import Money, Price, Quantity

PREV, DAY = "2026-12-14", "2026-12-15"          # Monday, Tuesday


def at(day, hhmm):
    return datetime.fromisoformat(f"{day}T{hhmm}:00+05:30")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setenv("TRADING_AGENT_DB", str(path))
    import backend.paper_exits as px
    import india_nt.fno_store as fs
    import india_nt.orb_base as ob
    import india_nt.eq_orb as eq
    import india_nt.extra_strategies as ex
    for m in (px, fs, ob, eq, ex):
        importlib.reload(m)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    con.execute("INSERT INTO settings VALUES ('exit_mode','fixed')")
    con.commit(); con.close()
    return ex, eq, path


def run(env, strategies, quotes, volumes=(), settings=None, symbols=("RELIANCE",)):
    """quotes: (day, hh:mm, mid). Spread is 0.02. volumes: (day, hh:mm, cumulative volume) for the VWAP strategy."""
    ex, eq, path = env
    from india_nt.instruments import NSE, load_equities
    from india_nt import volume
    insts = load_equities(list(symbols))
    inst = insts[symbols[0]][0]
    if settings:
        con = sqlite3.connect(path)
        for k, v in settings.items():
            con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (k, str(v)))
        con.commit(); con.close()
    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NSE, oms_type=OmsType.NETTING, account_type=AccountType.MARGIN, base_currency=INR,
                  starting_balances=[Money(10_000_000, INR)], default_leverage=Decimal(1))
    eng.add_instrument(inst)
    ticks = []
    for day, hhmm, mid in quotes:
        ns = int(at(day, hhmm).timestamp() * 1e9)
        ticks.append(QuoteTick(inst.id, Price(mid - 0.01, 2), Price(mid + 0.01, 2), Quantity.from_int(5000), Quantity.from_int(5000), ns, ns))
    eng.add_data(ticks)
    if volumes:
        eng.add_data([CustomData(volume.DATA_TYPE, volume.VolumeUpdate(inst.id, v, int(at(d, h).timestamp() * 1e9) + 1)) for d, h, v in volumes],
                     client_id=ClientId("VOL"))
    for cls in strategies:
        eng.add_strategy(cls(getattr(sys.modules[cls.__module__], cls.__name__ + "Config")(symbols=tuple(symbols))))
    eng.run()
    eng.dispose()
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute("SELECT * FROM eq_intraday_trades ORDER BY id")]
    con.close()
    return rows


def minutes(day, start, end, f, step=1):
    """(day, hh:mm, f(minute index)) every `step` minutes from start to end inclusive."""
    t, i, out = at(day, start), 0, []
    while t <= at(day, end):
        out.append((day, t.strftime("%H:%M"), f(i)))
        t += timedelta(minutes=step)
        i += 1
    return out


PREV_DAY = minutes(PREV, "09:15", "15:29", lambda i: 100.0, step=15)
GAP_UP_RANGE = [(DAY, "09:15", 101.2), (DAY, "09:20", 101.6), (DAY, "09:25", 101.1), (DAY, "09:29", 101.4)]       # high ~101.61, low ~101.09


def test_nothing_trades_by_default(env):
    ex = env[0]
    assert run(env, [ex.GapStrategy], PREV_DAY + GAP_UP_RANGE + [(DAY, "09:40", 102.2), (DAY, "11:00", 104.0)]) == []


def test_gap_follow_buys_a_gap_up_that_breaks_the_range_high(env):
    ex = env[0]
    rows = run(env, [ex.GapStrategy], PREV_DAY + GAP_UP_RANGE + [(DAY, "09:40", 102.2), (DAY, "10:30", 104.5)], settings={"gap_enabled": 1})
    assert len(rows) == 1 and rows[0]["side"] == "LONG" and rows[0]["status"] == "closed"
    assert "Gap +1.2" in rows[0]["setup"] and "GapStrategy" in rows[0]["strategy"]
    assert rows[0]["reason"] == "target" and rows[0]["pnl"] > 0


def test_gap_needs_a_prior_close(env):
    ex = env[0]
    rows = run(env, [ex.GapStrategy], GAP_UP_RANGE + [(DAY, "09:40", 102.2), (DAY, "10:30", 104.5)], settings={"gap_enabled": 1})
    assert rows == []


def test_gap_ignores_a_gap_outside_its_band(env):
    ex = env[0]
    huge = [(DAY, "09:15", 106.0), (DAY, "09:20", 106.4), (DAY, "09:25", 105.9), (DAY, "09:29", 106.2)]      # +6%
    assert run(env, [ex.GapStrategy], PREV_DAY + huge + [(DAY, "09:40", 107.0)], settings={"gap_enabled": 1}) == []


def test_gap_fade_shorts_a_gap_up_that_loses_its_open(env):
    ex = env[0]
    up = [(DAY, "09:15", 102.0), (DAY, "09:20", 102.6), (DAY, "09:25", 101.9), (DAY, "09:29", 102.1)]          # gap +2%, open 102.0
    rows = run(env, [ex.GapStrategy], PREV_DAY + up + [(DAY, "09:40", 101.5), (DAY, "10:30", 99.5)], settings={"gap_enabled": 1, "gap_mode": "fade"})
    assert len(rows) == 1 and rows[0]["side"] == "SHORT" and "fade" in rows[0]["setup"].lower()


def test_trend_cross_buys_after_the_fast_ema_crosses_above(env):
    ex = env[0]
    # flat, a dip, then a steady climb: the fast EMA crosses above the slow one on the way up
    def path(i):
        if i < 60: return 100.0
        if i < 90: return 100.0 - 0.1 * (i - 60)
        return 97.0 + 0.1 * (i - 90)
    rows = run(env, [ex.TrendCrossStrategy], minutes(DAY, "09:15", "14:00", path), settings={"trend_enabled": 1})
    assert rows and rows[0]["side"] == "LONG" and "EMA" in rows[0]["setup"]
    assert len(rows) == 1                                           # one trade per instrument per day


def test_trend_cross_stays_flat_in_a_flat_market(env):
    ex = env[0]
    assert run(env, [ex.TrendCrossStrategy], minutes(DAY, "09:15", "14:00", lambda i: 100.0), settings={"trend_enabled": 1}) == []


def vwap_day():
    quotes = minutes(DAY, "09:15", "10:15", lambda i: 100.0 + 0.05 * i)                        # climbs 100 -> 103 above its own VWAP
    quotes += minutes(DAY, "10:16", "12:00", lambda i: max(101.0, 103.0 - 0.04 * i))           # then eases back to VWAP, slowly enough to be seen there
    vols = [(d, h, 1000 * (n + 1)) for n, (d, h, _p) in enumerate(quotes)]
    return quotes, vols


def test_vwap_pullback_buys_the_touch_of_a_rising_vwap_on_an_up_day(env):
    ex = env[0]
    quotes, vols = vwap_day()
    rows = run(env, [ex.VwapPullbackStrategy], quotes, volumes=vols, settings={"vwap_enabled": 1})
    assert rows and rows[0]["side"] == "LONG" and "VWAP" in rows[0]["setup"]


def test_vwap_does_nothing_without_volume(env):
    ex = env[0]
    quotes, _ = vwap_day()
    assert run(env, [ex.VwapPullbackStrategy], quotes, settings={"vwap_enabled": 1}) == []


def test_two_strategies_never_hold_the_same_stock_at_once(env):
    ex, eq, _ = env
    # the gap rule and the plain ORB both want this breakout; whoever enters first owns the stock, the other stands aside
    quotes = PREV_DAY + GAP_UP_RANGE + [(DAY, "09:40", 102.2), (DAY, "10:30", 104.5)]
    rows = run(env, [ex.GapStrategy, eq.EquityIntradayORB], quotes, settings={"gap_enabled": 1})
    assert len(rows) == 1
