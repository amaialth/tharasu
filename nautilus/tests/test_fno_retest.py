"""30-minute range retest: the candle-by-candle rule, then the strategy under Nautilus's BacktestEngine (same class as live)."""
import sqlite3
from datetime import datetime
from decimal import Decimal

import pytest

from test_fno_pdh import ist
from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig
from nautilus_trader.model.currencies import INR
from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import AccountType, OmsType
from nautilus_trader.model.objects import Money, Price, Quantity
from india_nt.instruments_fno import NFO, load_index_futures

RANGE = [(f"09:{m}", 26000 + (40 if m == 20 else -40 if m == 25 else 0)) for m in range(15, 45)]       # 25960-26040, 0.31% wide
SIGNAL = [("09:45", 26000), ("09:46", 26050), ("09:47", 26030), ("09:48", 26052), ("09:49", 26053)]    # out, back in, out again


def feed(candles):
    from india_nt import fno_retest as r
    st = {}
    for hhmm, c in candles:
        t = ist(hhmm)
        side, why = r.step(st, t.hour * 60 + t.minute, c, c, c)
        if side or why:
            return hhmm, side, why
    return None, None, None


def test_retest_of_either_side_gives_a_signal():
    assert feed(RANGE + SIGNAL) == ("09:48", "BUY", None)
    assert feed(RANGE + [("09:46", 25950), ("09:47", 25970), ("09:48", 25948)]) == ("09:48", "SELL", None)


def test_first_break_alone_does_nothing():
    assert feed(RANGE + [("09:46", 26050), ("09:47", 26060), ("10:30", 26100)]) == (None, None, None)


@pytest.mark.parametrize("after, reason", [
    ([("09:46", 26050), ("09:47", 26030), ("10:47", 26050)], "within 60 minutes"),
    ([("09:46", 26050), ("09:47", 26030), ("09:48", 25950)], "other side"),
    ([("14:30", 26050)], "before 14:30"),
])
def test_day_ends_without_a_trade(after, reason):
    _, side, why = feed(RANGE + after)
    assert side is None and reason in why


def test_wide_or_incomplete_range_is_refused():
    assert "wide" in feed([(t, 26000 + (200 if t == "09:20" else 0)) for t, _ in RANGE] + SIGNAL)[2]
    assert "were seen" in feed(RANGE[:10] + SIGNAL)[2]


@pytest.fixture()
def path(tmp_path, monkeypatch):
    p = tmp_path / "t.db"
    monkeypatch.setenv("TRADING_AGENT_DB", str(p))
    import backend.paper_exits as px
    monkeypatch.setattr(px, "DB_PATH", str(p))
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    con.commit(); con.close()
    yield p
    from india_nt import status
    status.CLAIMS.clear()                                # a trade still open when the replay ends must not block later tests


def run(path, quotes, settings, orb=False):
    import importlib
    import backend.paper_exits as px
    import india_nt.fno_store as fs
    import india_nt.orb_base as ob
    import india_nt.fno_orb as fo
    import india_nt.fno_pdh as pdh
    import india_nt.fno_retest as r
    for m in (px, fs, ob, fo, pdh, r):
        importlib.reload(m)
    fc = load_index_futures(("NIFTY",), months=1, now_ms=datetime.fromisoformat("2026-12-14T00:00:00+05:30").timestamp() * 1000)["NIFTY29DEC26"][0]
    con = sqlite3.connect(path)
    con.executemany("INSERT OR REPLACE INTO settings VALUES (?,?)", list(settings.items()))
    con.commit(); con.close()
    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NFO, oms_type=OmsType.NETTING, account_type=AccountType.MARGIN, base_currency=INR,
                  starting_balances=[Money(1_000_000, INR)], default_leverage=Decimal(1))
    eng.add_instrument(fc)
    q = Quantity.from_int(500)
    eng.add_data([QuoteTick(fc.id, Price(p - 0.5, 2), Price(p + 0.5, 2), q, q, ns, ns) for t, p in quotes for ns in [int(ist(t).timestamp() * 1e9)]])
    if orb:
        eng.add_strategy(fo.IndexFutORB(fo.IndexFutORBConfig(underlyings=("NIFTY",), order_id_tag="ORB")))
    eng.add_strategy(r.IndexFutRetest(r.IndexFutRetestConfig(underlyings=("NIFTY",), order_id_tag="RTST")))
    eng.run(); eng.dispose()
    con = sqlite3.connect(path)
    rows = con.execute("SELECT strategy, side, entry_price, first_stop, reason, status, exit_mode FROM fno_paper_trades ORDER BY id").fetchall()
    con.close()
    return rows


def test_trade_uses_fixed_exits_and_reaches_its_target(path):
    rows = run(path, RANGE + SIGNAL + [("11:00", 26150), ("12:00", 26200)], {"retest_nifty": "1", "exit_mode": "adaptive"})
    assert len(rows) == 1
    name, side, entry, stop, reason, status, mode = rows[0]
    assert "30-min range retest" in name and (side, reason, status, mode) == ("LONG", "target", "closed", "fixed")
    assert entry == pytest.approx(26053.5) and stop == pytest.approx(25960)


def test_off_by_default_and_not_switched_on_by_the_other_index(path):
    assert run(path, RANGE + SIGNAL, {"retest_banknifty": "1"}) == []


def test_node_started_after_the_open_does_not_trade(path):
    assert run(path, RANGE[3:] + SIGNAL, {"retest_nifty": "1"}) == []


def test_skipped_while_the_orb_book_holds_the_contract(path):
    rows = run(path, RANGE + SIGNAL, {"retest_nifty": "1"}, orb=True)
    assert len(rows) == 1 and "Opening-range breakout" in rows[0][0]
