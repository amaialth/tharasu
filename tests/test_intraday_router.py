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
