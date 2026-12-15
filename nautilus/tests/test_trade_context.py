"""Intraday trades record what picked them and how the exit went, so trades can be compared later."""
import json
import sqlite3
from types import SimpleNamespace

from test_fno_orb import DAY, RANGE, env, run   # noqa: F401  (env is a fixture)


def trade_row(path, table="fno_paper_trades"):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    row = con.execute(f"SELECT * FROM {table} ORDER BY id LIMIT 1").fetchone()
    con.close()
    return dict(row)


def test_old_tables_gain_the_new_columns_and_keep_their_rows(env):
    px, fs, orb, path = env
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE fno_paper_trades (
        id INTEGER PRIMARY KEY AUTOINCREMENT, instrument TEXT, underlying TEXT, side TEXT, units INTEGER, lots INTEGER,
        entry_ts TEXT, entry_price REAL, stop REAL, target REAL, exit_ts TEXT, exit_price REAL, reason TEXT,
        pnl REAL, fees REAL, status TEXT NOT NULL DEFAULT 'open', note TEXT)""")
    con.execute("INSERT INTO fno_paper_trades (instrument,side,units,entry_price,pnl,status) VALUES ('OLD','LONG',65,100,5,'closed')")
    con.commit(); con.close()
    fs.ensure()
    fs.ensure()                                            # running it again changes nothing
    row = trade_row(path)
    assert row["instrument"] == "OLD" and row["pnl"] == 5
    assert set(fs.CONTEXT_COLUMNS) <= set(row)
    assert row["strategy"] is None                         # old trades simply have no context


def test_a_closed_trade_says_what_picked_it_and_how_it_went(env):
    px, fs, orb, path = env
    con = sqlite3.connect(path)
    con.execute("INSERT INTO settings VALUES ('daily_verdict_latest', ?)", (json.dumps({"date": DAY, "verdict": "GREEN"}),))
    con.commit(); con.close()
    run(orb, RANGE + [("09:40", 26060), ("10:30", 26200)], path=path)
    t = trade_row(path)
    assert t["status"] == "closed" and t["reason"] == "target"
    assert "Opening-range breakout" in t["strategy"] and "IndexFutORB" in t["strategy"]
    assert "above" in t["setup"] and "25959.50-26040.50" in t["setup"]
    assert (t["or_low"], t["or_high"]) == (25959.5, 26040.5)
    assert t["verdict"] == "GREEN"
    assert t["exit_mode"] == "fixed" and json.loads(t["exit_rules"])["mode"] == "fixed"
    assert t["first_stop"] == 25959.5 and abs(t["risk"] - (t["entry_price"] - 25959.5)) < 0.01
    assert t["best_r"] >= 1 and t["r_multiple"] > 0 and t["worst_r"] <= 0
    gross = (t["exit_price"] - t["entry_price"]) * t["units"]
    assert t["charges"] > 0 and abs(t["charges"] - (gross - t["pnl"])) < 0.02     # pnl is net, charges are the difference
    assert t["fees"] == 0                                                          # untouched: pnl already includes them


def test_a_losing_short_has_a_negative_r_multiple(env):
    px, fs, orb, path = env
    run(orb, RANGE + [("09:40", 25940), ("10:30", 26060)], path=path)
    t = trade_row(path)
    assert t["side"] == "SHORT" and t["reason"] == "stop"
    assert "below" in t["setup"] and t["r_multiple"] < 0 and t["worst_r"] <= t["r_multiple"] + 0.01


def test_the_exit_mode_in_force_is_saved_with_the_trade(env):
    px, fs, orb, path = env
    run(orb, RANGE + [("09:40", 26060), ("10:00", 26170), ("10:30", 26060), ("11:00", 25950)],
        settings={"exit_mode": "adaptive"}, path=path)
    t = trade_row(path)
    assert t["exit_mode"] == "adaptive" and t["reason"] == "trailing stop"
    assert t["best_r"] >= 1                                # it reached +1R before coming back
    assert t["verdict"] is None                            # no verdict had been taken that day


def test_saving_context_never_raises(env, tmp_path, monkeypatch):
    px, fs, orb, path = env
    assert fs.set_context(1, "fno_paper_trades", not_a_column=5) is True     # ignored, nothing to write
    monkeypatch.setattr(fs, "DB_PATH", str(tmp_path))                        # a folder: every connect fails
    assert fs.set_context(1, "fno_paper_trades", strategy="x") is False
    assert fs.exit_summary(None, 100.0) == {}
    pos = SimpleNamespace(best_r=1.234, worst_r=-0.456, extensions=1, r=lambda p: 0.789)
    assert fs.exit_summary(pos, 100.0) == {"best_r": 1.23, "worst_r": -0.46, "extensions": 1, "r_multiple": 0.79}
