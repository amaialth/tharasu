"""PDH/PDL failed-breakout book: the pure decision function, then the strategy under Nautilus's BacktestEngine (same class as live)."""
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
from nautilus_trader.model.objects import Money, Price, Quantity

from india_nt.instruments_fno import NFO, load_index_futures

DAY = "2026-12-15"                                   # a Tuesday
PDH, PDL = 24300.0, 24100.0                          # yesterday
# six completed days, each 200 wide, ending with yesterday's 24100-24300 (ATR about 200)
HISTORY = [(f"2026-12-{d:02d}", 24150.0, 24300.0, 24100.0, 24200.0) for d in (7, 8, 9, 10, 11, 14)]


def ist(hhmm):
    return datetime.fromisoformat(f"{DAY}T{hhmm}:00+05:30")


# ---------------------------------------------------------------- the decision rule
def test_decide_fades_a_failed_break_above_yesterdays_high():
    from india_nt import fno_pdh as p
    exc, plan, why = p.decide(PDH, PDL, 200, None, 9 * 60 + 31, 24310, 24312, 24305, 24309.5, 24310.5)
    assert exc == {"up": True, "start": 9 * 60 + 31, "ext": 24312} and plan is None and why is None
    exc, plan, why = p.decide(PDH, PDL, 200, exc, 9 * 60 + 33, 24290, 24316, 24288, 24289.5, 24290.5)
    assert plan.side == "SELL" and plan.ref == 24289.5 and plan.rr == 2.0
    assert plan.stop == pytest.approx(24289.5 + 26.5)           # the extreme 24316 is 26.5 above the entry, under the 0.4 x ATR cap of 80


def test_decide_caps_the_stop_and_rejects_a_stop_that_is_too_tight():
    from india_nt import fno_pdh as p
    exc = {"up": False, "start": 9 * 60 + 40, "ext": 24000.0}        # fell 100 below PDL, then closed back inside
    _, plan, _ = p.decide(PDH, PDL, 200, exc, 9 * 60 + 44, 24105, 24110, 24090, 24104.5, 24105.5)
    assert plan.side == "BUY" and plan.stop == pytest.approx(24105.5 - 80)   # capped at 0.4 x ATR
    exc = {"up": False, "start": 9 * 60 + 40, "ext": 24100.0}
    _, plan, why = p.decide(PDH, PDL, 200, exc, 9 * 60 + 41, 24105, 24110, 24099, 24104.5, 24105.5)
    assert plan is None and "under 0.05 x ATR" in why


def test_decide_gives_up_after_15_minutes_and_ignores_breaks_outside_the_window():
    from india_nt import fno_pdh as p
    exc = {"up": True, "start": 9 * 60 + 31, "ext": 24320.0}
    _, plan, why = p.decide(PDH, PDL, 200, exc, 9 * 60 + 47, 24330, 24335, 24325, 24329, 24331)
    assert plan is None and "15 minutes" in why
    assert p.decide(PDH, PDL, 200, None, 9 * 60 + 29, 24310, 24312, 24305, 24309, 24311)[0] is None   # before 09:30
    assert p.decide(PDH, PDL, 200, None, 13 * 60 + 30, 24310, 24312, 24305, 24309, 24311)[0] is None  # after 13:30
    assert p.decide(PDH, PDL, 200, None, 10 * 60, 24200, 24210, 24190, 24199, 24201)[0] is None       # inside yesterday's range


# ---------------------------------------------------------------- under the engine
@pytest.fixture()
def env(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setenv("TRADING_AGENT_DB", str(path))
    import backend.paper_exits as px
    import india_nt.fno_store as fs
    import india_nt.orb_base as ob
    import india_nt.fno_orb as orb
    import india_nt.fno_pdh as pdh
    for m in (px, fs, ob, orb, pdh):
        importlib.reload(m)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    con.execute("INSERT INTO settings VALUES ('exit_mode','fixed')")
    con.commit(); con.close()
    return pdh, path


def run(pdh, path, quotes, settings=None, history=HISTORY):
    fc, _key, _lot = load_index_futures(("NIFTY",), months=1, now_ms=datetime.fromisoformat("2026-12-14T00:00:00+05:30").timestamp() * 1000)["NIFTY29DEC26"]

    class Seeded(pdh.IndexFutPdhFail):
        def _preload(self, inst, s):
            s["ds"].load(history)

    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NFO, oms_type=OmsType.NETTING, account_type=AccountType.MARGIN, base_currency=INR,
                  starting_balances=[Money(1_000_000, INR)], default_leverage=Decimal(1))
    eng.add_instrument(fc)
    ticks = []
    for hhmm, mid in quotes:
        ns = int(ist(hhmm).timestamp() * 1e9)
        ticks.append(QuoteTick(fc.id, Price(mid - 0.5, 2), Price(mid + 0.5, 2), Quantity.from_int(500), Quantity.from_int(500), ns, ns))
    eng.add_data(ticks)
    eng.add_strategy(Seeded(pdh.IndexFutPdhFailConfig(underlyings=("NIFTY",))))
    con = sqlite3.connect(path)
    for k, v in (settings or {}).items():
        con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (k, str(v)))
    con.commit(); con.close()
    eng.run(); eng.dispose()
    con = sqlite3.connect(path)
    rows = con.execute("SELECT side, entry_price, exit_price, reason, status, strategy FROM fno_paper_trades ORDER BY id").fetchall()
    con.close()
    return rows


FAILED_UP = [("09:15", 24200), ("09:31", 24310), ("09:32", 24314), ("09:33", 24290), ("09:34", 24288), ("09:36", 24260), ("09:40", 24225), ("09:41", 24226)]


def test_failed_break_above_the_high_opens_a_short_that_reaches_its_target(env):
    pdh, path = env
    rows = run(pdh, path, FAILED_UP, {"pdhf_nifty": 1})
    assert len(rows) == 1
    side, entry, exit_px, reason, status, strategy = rows[0]
    assert side == "SHORT" and status == "closed" and reason == "target"
    assert entry == pytest.approx(24287.5, abs=1.0) and exit_px < entry - 40
    assert "PDH/PDL failed breakout" in strategy


def test_it_is_off_until_switched_on(env):
    pdh, path = env
    assert run(pdh, path, FAILED_UP) == []


def test_no_daily_history_means_no_trade(env):
    pdh, path = env
    assert run(pdh, path, FAILED_UP, {"pdhf_nifty": 1}, history=[]) == []


def test_a_break_that_keeps_going_is_not_faded(env):
    pdh, path = env
    quotes = [("09:15", 24200), ("09:31", 24310), ("09:32", 24330), ("09:50", 24360), ("10:30", 24400), ("11:00", 24420)]
    assert run(pdh, path, quotes, {"pdhf_nifty": 1}) == []


def test_each_index_has_its_own_switch(env):
    pdh, path = env
    assert run(pdh, path, FAILED_UP, {"pdhf_banknifty": 1}) == []        # only Bank Nifty is on; this test trades Nifty
    assert len(run(pdh, path, FAILED_UP, {"pdhf_nifty": 1, "pdhf_banknifty": 0})) == 1


def test_a_node_started_after_0930_does_not_trade(env):
    pdh, path = env
    assert run(pdh, path, FAILED_UP[1:], {"pdhf_nifty": 1}) == []            # the first break may have happened unseen


def test_bank_nifty_has_its_own_window_stop_cap_and_target():
    from india_nt import fno_pdh as p
    exc = {"up": True, "start": 9 * 60 + 31, "ext": 24500.0}
    args = (PDH, PDL, 200, exc, 9 * 60 + 56, 24290, 24292, 24288, 24289.5, 24290.5)         # back inside after 25 minutes
    assert p.decide(*args, p.PARAMS["NIFTY"])[1] is None
    plan = p.decide(*args, p.PARAMS["BANKNIFTY"])[1]
    assert plan.side == "SELL" and plan.rr == 3.0 and plan.stop == pytest.approx(24289.5 + 60)


def test_no_trade_when_the_last_trading_day_is_missing(env):
    pdh, path = env
    assert run(pdh, path, FAILED_UP, {"pdhf_nifty": 1}, history=[("2026-12-04", 24150.0, 24300.0, 24100.0, 24200.0)] + HISTORY[:-1]) == []


def test_history_day_is_indian_time_and_todays_session_counts_once_it_is_over():
    from datetime import date
    from india_nt import daily_history as dh
    assert dh.session_day(datetime.fromisoformat("2026-12-21T16:43:00-05:00")) == date(2026, 12, 22)      # 03:13 IST on the 22nd
    assert dh.session_day(datetime.fromisoformat("2026-12-22T12:00:00+05:30")) == date(2026, 12, 22)
    assert dh.session_day(datetime.fromisoformat("2026-12-22T17:00:00+05:30")) == date(2026, 12, 23)


def test_a_day_loaded_from_history_is_not_replaced_by_after_hours_quotes():
    from india_nt import signals as sg
    ds = sg.DailyStats()
    ds.load(HISTORY)
    ds.update("2026-12-14", 24210.0)                 # one quote after the close
    ds.update("2026-12-15", 24220.0)
    assert ds.days[-1] == HISTORY[-1] and len(ds.days) == len(HISTORY)


def test_levels_come_from_the_futures_contract_not_the_spot_index(monkeypatch):
    from types import SimpleNamespace
    from nautilus_trader.model.identifiers import InstrumentId
    from india_nt import daily_history as dh, fno_pdh as p, signals as sg
    asked = []
    monkeypatch.setattr(dh, "load_days", lambda key: asked.append(key) or HISTORY)
    s = {"ds": sg.DailyStats(), "und": "BANKNIFTY"}
    me = SimpleNamespace(config=SimpleNamespace(preload_daily=True), log=SimpleNamespace(info=lambda m: None))
    monkeypatch.setattr(dh, "future_key", lambda sym, und: f"FUT:{sym}")
    p.IndexFutPdhFail._preload(me, SimpleNamespace(id=InstrumentId.from_str("BANKNIFTY29DEC26.NFO")), s)
    assert asked == ["FUT:BANKNIFTY29DEC26"] and s["ds"].days
