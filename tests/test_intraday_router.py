from backend.routers import intraday as r


def test_rules_whitelist_and_bounds(monkeypatch):
    store = {}
    monkeypatch.setattr(r, "get_setting", lambda k: store.get(k))
    monkeypatch.setattr(r, "set_setting", lambda k, v: store.__setitem__(k, v))
    assert r.update_rule(r.RuleUpdate(key="reactor_mode", value="auto"))["rules"]["reactor_mode"] == "auto"
    assert store["fno_lots"] if "fno_lots" in store else True
    for key, bad in (("reactor_mode", "yolo"), ("fno_lots", "50"), ("eq_risk_rupees", "abc"), ("not_a_setting", "1"),
                     ("upstox_analytics_token", "x"), ("reactor_stop_pct", "5")):
        try:
            r.update_rule(r.RuleUpdate(key=key, value=bad))
        except Exception as exc:                       # HTTPException 400
            assert getattr(exc, "status_code", None) == 400
        else:
            raise AssertionError(f"{key}={bad} was accepted")
    assert "upstox_analytics_token" not in store


def test_defaults_cover_every_rule():
    assert set(r.RULES) <= set(r.DEFAULTS)


def test_no_order_words_in_router():
    import inspect
    src = inspect.getsource(r)
    for w in ("place_order", "submit_order", "kite", "/order"):
        assert w not in src.lower()


def test_backtests_skips_files_that_are_not_backtests(tmp_path, monkeypatch):
    import json
    good = {"name": "a", "title": "A", "start": "x", "end": "y", "generated": "z", "limits": [], "results": {"full period": {"trades": 1}}}
    (tmp_path / "a.json").write_text(json.dumps(good))
    (tmp_path / "list.json").write_text("[1, 2]")
    (tmp_path / "bad.json").write_text("{")
    monkeypatch.setattr(r, "BACKTESTS", tmp_path)
    assert [b["name"] for b in r.backtests()["backtests"]] == ["a"]


def test_new_strategy_settings_are_editable_validated_and_off_by_default(monkeypatch):
    store = {}
    monkeypatch.setattr(r, "get_setting", lambda k: store.get(k))
    monkeypatch.setattr(r, "set_setting", lambda k, v: store.__setitem__(k, v))
    rules = r._rules()
    for k in ("gap_enabled", "trend_enabled", "vwap_enabled", "orb_filter_trend", "orb_filter_narrow"):
        assert rules[k] == "0", f"{k} must start off so existing books are unchanged"
    assert r.update_rule(r.RuleUpdate(key="gap_mode", value="fade"))["rules"]["gap_mode"] == "fade"
    assert r.update_rule(r.RuleUpdate(key="vwap_touch_pct", value="0.1"))["rules"]["vwap_touch_pct"] == "0.1"
    for key, bad in (("gap_mode", "sideways"), ("gap_min", "0"), ("trend_fast", "1"), ("vwap_min_above", "0.2"), ("orb_narrow_mult", "9")):
        try:
            r.update_rule(r.RuleUpdate(key=key, value=bad))
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 400
        else:
            raise AssertionError(f"{key}={bad} was accepted")


def test_watchlist_endpoint_shows_core_and_only_todays_list(monkeypatch):
    from backend import intraday_watchlist as wl
    store = {}
    monkeypatch.setattr(wl, "get_setting", lambda k: store.get(k))
    monkeypatch.setattr(wl, "set_setting", lambda k, v: store.__setitem__(k, v))
    out = r.watchlist()
    assert out["core"][0] == "RELIANCE" and out["today"] is None and out["enabled"] is True and out["max"] == 20
    wl.save(out["date"], [{"symbol": "INFY", "direction": "BUY", "score": 2.5}], "test")
    assert r.watchlist()["today"]["symbols"] == ["INFY"]
    wl.save("2000-01-01", [{"symbol": "OLD", "direction": "BUY", "score": 1}], "test")      # a stale list must not show as today's
    assert r.watchlist()["today"] is None


def test_watchlist_settings_are_validated(monkeypatch):
    store = {}
    monkeypatch.setattr(r, "get_setting", lambda k: store.get(k))
    monkeypatch.setattr(r, "set_setting", lambda k, v: store.__setitem__(k, v))
    assert r.update_rule(r.RuleUpdate(key="intraday_watch_max", value="15"))["rules"]["intraday_watch_max"] == "15"
    for key, bad in (("intraday_watch_max", "500"), ("intraday_watch_enabled", "maybe")):
        try:
            r.update_rule(r.RuleUpdate(key=key, value=bad))
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 400
        else:
            raise AssertionError(f"{key}={bad} was accepted")


def test_pnl_lists_closed_trades_by_indian_day_and_reports_unusable_ones(monkeypatch):
    import sqlite3
    from contextlib import contextmanager
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE fno_paper_trades (exit_ts, pnl, strategy, underlying, instrument, status)")
    con.executemany("INSERT INTO fno_paper_trades VALUES (?,?,?,?,?,?)", [
        ("2026-12-21T19:00:00+00:00", 100.0, "A", "NIFTY", "NIFTY29DEC26.NFO", "closed"),      # 00:30 IST on the 22nd
        ("2026-12-21T05:00:00", -50.0, None, None, "X", "closed"),
        ("2026-12-21T05:00:00", None, None, None, "X", "closed"),
        (None, None, "A", "NIFTY", "X", "open")])
    con.execute("CREATE TABLE paper_exits (trade_id, ticker, exit_ts, pnl_amount)")
    con.execute("CREATE TABLE paper_trades (id, source)")
    con.execute("INSERT INTO paper_exits VALUES (1,'TCS','2026-12-17T03:45:00+00:00',-417.85)")

    @contextmanager
    def db():
        yield con
    monkeypatch.setattr(r, "get_db", db)
    out = r.closed_pnl()                                     # the equity, options and hedge tables don't exist here
    assert out["skipped"] == 1
    assert [(t["day"], t["book"], t["symbol"], t["pnl"]) for t in out["trades"]] == [
        ("2026-12-22", "futures", "NIFTY", 100.0), ("2026-12-21", "futures", "X", -50.0), ("2026-12-17", "stocks", "TCS", -417.85)]
