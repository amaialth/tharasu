import sqlite3
from datetime import date

import pytest

from backend import paper_exits as px

R = {"mode": "alert", "stop_pct": -5.0, "target_pct": 8.0, "max_days": 10}


def test_evaluate_stop_target_time_none():
    d = date(2026, 12, 15)
    assert px.evaluate(100, 94.9, "2026-12-14", d, R, quantity=100) == "stop"
    assert px.evaluate(100, 95.0, "2026-12-14", d, R, quantity=100) == "stop"
    assert px.evaluate(100, 108.5, "2026-12-14", d, R, quantity=100) == "target"
    assert px.evaluate(100, 101, "2026-12-01", d, R, quantity=100) == "time"
    assert px.evaluate(100, 101, "2026-12-14", d, R, quantity=100) is None
    assert px.evaluate(0, 101, "2026-12-14", d, R) is None


def test_stop_uses_pnl_after_charges_like_the_page():
    # HEROMOTOCO on 15 Dec 2026: the page showed -5.03% (after charges) while
    # the raw price move was -4.81%, so a price-only stop never fired.
    d = date(2026, 12, 15)
    assert round(100.0 * (5254 - 5519.5) / 5519.5, 2) == -4.81
    assert round(px.pnl_pct(5519.5, 5254, 1), 2) == -5.03
    assert px.evaluate(5519.5, 5254, "2026-12-09", d, R, quantity=1) == "stop"
    # A raw +8.0% move is under +8% after charges, so it is not yet a target.
    assert px.evaluate(100, 108.0, "2026-12-14", d, R, quantity=100) is None


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setattr(px, "DB_PATH", str(path))
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    con.execute("CREATE TABLE paper_trades (id INTEGER PRIMARY KEY, ticker TEXT, direction TEXT, entry_price REAL, quantity INTEGER, entry_date TEXT, status TEXT, notes TEXT, updated_at TEXT)")
    con.execute("INSERT INTO paper_trades VALUES (1,'TCS','LONG',1000,10,'2026-12-14','active','',NULL)")
    con.commit(); con.close()
    return path


def test_defaults_to_alert_mode_and_bad_value_falls_back(db):
    assert px.rules()["mode"] == "alert"
    con = sqlite3.connect(db); con.execute("INSERT INTO settings VALUES ('reactor_mode','yolo')"); con.commit(); con.close()
    assert px.rules()["mode"] == "alert"


def test_event_is_recorded_once_and_flagged_sent(db):
    assert px.record_event(1, "TCS", "stop", 940.0, "x") is True
    assert px.record_event(1, "TCS", "stop", 930.0, "x") is False
    ev = px.unsent_events()
    assert len(ev) == 1 and "STOP: TCS" in px.format_event(ev[0])
    px.mark_sent([e["id"] for e in ev])
    assert px.unsent_events() == []


def test_close_is_idempotent_and_computes_pnl(db):
    assert px.close_trade_at(1, 940.0, "stop") is True
    assert px.close_trade_at(1, 930.0, "stop") is False
    con = sqlite3.connect(db)
    assert con.execute("SELECT status FROM paper_trades WHERE id=1").fetchone()[0] == "exited"
    exit_price, pnl_pct, pnl_amount = con.execute("SELECT exit_price, pnl_pct, pnl_amount FROM paper_exits").fetchone()
    assert exit_price == 940.0
    assert pnl_pct < -6.0 and pnl_amount < -600.0      # the -6% price move, minus the round-trip charges
    assert round(pnl_pct, 2) == round(px.pnl_pct(1000, 940, 10), 2)
