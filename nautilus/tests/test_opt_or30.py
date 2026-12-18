"""OptionsOR30, the paper test rule, alone and beside IndexOptionsORB."""
import importlib

from test_eq_opt import (BacktestEngine, BacktestEngineConfig, Decimal, INR, AccountType, LoggingConfig, Money, NFO, NOW_MS, OmsType,
                         env, load_index_futures, load_index_options, q, sql)  # noqa: F401

# the 30-minute range is 25959.5..26100.5; 09:40 is inside it (above the 15-minute range), 09:50 breaks it
FUT = [("09:15", 25999.5, 26000.5), ("09:25", 25959.5, 25960.5), ("09:31", 26039.5, 26040.5), ("09:40", 26099.5, 26100.5),
       ("09:50", 26129.5, 26130.5)]


def run(op, or30, quotes, both=False):
    fc, _k, _lot = load_index_futures(("NIFTY",), months=1, now_ms=NOW_MS)["NIFTY29DEC26"]
    opts = load_index_options(26000.0, "NIFTY", expiries=1, width=300, min_days=2, now_ms=NOW_MS)
    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NFO, oms_type=OmsType.NETTING, account_type=AccountType.MARGIN, base_currency=INR,
                  starting_balances=[Money(1_000_000, INR)], default_leverage=Decimal(1))
    eng.add_instrument(fc)
    for oc, _k, _l in opts.values():
        eng.add_instrument(oc)
    data = [q(fc.id, h, b, a) for h, b, a in FUT]
    for sym, (oc, _k, _l) in opts.items():
        if sym.endswith("CE"):
            data += [q(oc.id, h, b, a, 1) for h, b, a in quotes]
    eng.add_data(sorted(data, key=lambda t: t.ts_init))
    eng.add_strategy(or30.OptionsOR30(op.IndexOptionsORBConfig(underlying="NIFTY", order_id_tag="OPT30")))
    if both:
        eng.add_strategy(op.IndexOptionsORB(op.IndexOptionsORBConfig(underlying="NIFTY", order_id_tag="OPT")))
    eng.run()
    eng.dispose()


def load(op):
    import india_nt.opt_or30 as or30
    or30 = importlib.reload(or30)
    or30.px.DEFAULTS["opt30_enabled"] = "1"     # off by default since 13931b5; these tests opt in (a stored '0' still wins)
    return or30


def rows(path):
    return sql(path, "SELECT strategy, entry_price, exit_price, reason, pnl, status, setup, substr(entry_ts,12,5) FROM opt_paper_trades ORDER BY id")


def test_waits_for_the_30_minute_range_and_holds_past_any_target(env):
    px, fs, eq, op, path = env
    or30 = load(op)
    run(op, or30, [("09:50", 100, 101), ("11:00", 200, 201), ("12:00", 110, 111), ("15:16", 150, 151)])
    [(name, entry, exit_, why, pnl, status, setup, at)] = rows(path)
    assert "OptionsOR30" in name and why == "squareoff" and status == "closed" and pnl > 0 and exit_ == 150
    assert "09:15-09:45" in setup and at == "04:20"               # 09:50 IST, not the 09:31 break of the 15-minute range


def test_stops_at_minus_30_percent(env):
    px, fs, eq, op, path = env
    run(op, load(op), [("09:50", 100, 101), ("11:00", 65, 66), ("15:16", 150, 151)])
    [(_n, _e, exit_, why, pnl, *_)] = rows(path)
    assert why == "stop" and exit_ == 65 and pnl < 0


def test_switch_turns_it_off(env):
    px, fs, eq, op, path = env
    or30 = load(op)
    import sqlite3
    with sqlite3.connect(path) as c:
        c.execute("INSERT INTO settings VALUES ('opt30_enabled','0')")
    run(op, or30, [("09:50", 100, 101)])
    fs.ensure()
    assert rows(path) == []


def test_never_sends_anything_to_the_execution_router(env, monkeypatch):
    px, fs, eq, op, path = env
    or30 = load(op)
    sent = []
    monkeypatch.setattr(op.xr, "send", lambda *a, **k: sent.append(a))
    run(op, or30, [("09:50", 100, 101), ("11:00", 65, 66)])
    assert sent == [] and len(rows(path)) == 1


def test_runs_beside_the_current_rule_on_the_same_contract(env):
    """Both buy the same call. Each closes only its own, and the test rule's loss leaves the current rule's cap alone."""
    px, fs, eq, op, path = env
    or30 = load(op)
    import sqlite3
    with sqlite3.connect(path) as c:
        c.execute("INSERT INTO settings VALUES ('opt_target_pct','500')")
    # FUT breaks the 15-minute range at 09:31 (the current rule) and the 30-minute range at 09:50 (the test rule)
    run(op, or30, [("09:31", 100, 101), ("09:50", 100, 101), ("11:00", 110, 111), ("15:16", 120, 121)], both=True)
    got = rows(path)
    assert len(got) == 2 and all(r[5] == "closed" and r[2] == 120 and r[3] == "squareoff" for r in got), got
    day = "2026-12-15"
    with sqlite3.connect(path) as c:
        c.execute("UPDATE opt_paper_trades SET pnl=-9000 WHERE instr(strategy,'OptionsOR30')>0")
    total = fs.realised_today_ist(day, "opt_paper_trades")
    assert total < -7000 and fs.realised_today_ist(day, "opt_paper_trades", without="OptionsOR30") > 0
