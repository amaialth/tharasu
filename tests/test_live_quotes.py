from backend import live_quotes as lq


def setup_function(_):
    lq.reset()


def test_prefers_kite_and_falls_back_to_yahoo(monkeypatch):
    monkeypatch.setattr(lq, "_kite_ltp", lambda syms: {s: 100.0 for s in syms if s == "TCS"})
    monkeypatch.setattr(lq, "_yahoo_last", lambda s: 50.0)
    q = lq.quotes(["TCS", "INFY"], now=1000.0)
    assert q["TCS"].source == "kite-live" and q["TCS"].price == 100.0
    assert q["INFY"].source == "yahoo-delayed" and q["INFY"].price == 50.0


def test_kite_quote_is_cached_briefly(monkeypatch):
    calls = []
    monkeypatch.setattr(lq, "_kite_ltp", lambda syms: calls.append(list(syms)) or {s: 10.0 for s in syms})
    monkeypatch.setattr(lq, "_yahoo_last", lambda s: None)
    lq.quotes(["TCS"], now=1000.0)
    lq.quotes(["TCS"], now=1005.0)
    lq.quotes(["TCS"], now=1030.0)
    assert len(calls) == 2


def test_missing_price_is_left_out_not_guessed(monkeypatch):
    monkeypatch.setattr(lq, "_kite_ltp", lambda syms: {})
    monkeypatch.setattr(lq, "_yahoo_last", lambda s: None)
    assert lq.quotes(["XYZ"], now=1.0) == {}


def test_mark_to_market(monkeypatch):
    monkeypatch.setattr(lq, "_kite_ltp", lambda syms: {"A": 110.0})
    monkeypatch.setattr(lq, "_yahoo_last", lambda s: None)
    r = lq.mark_to_market([{"ticker": "A", "entry_price": 100.0, "quantity": 10},
                           {"ticker": "B", "entry_price": 50.0, "quantity": 2}], now=1.0)
    assert r["pnl"] == 100.0 and r["priced"] == 1 and r["live"] == 1 and r["count"] == 2
    assert r["rows"][1]["price"] is None


def test_no_order_api_is_referenced():
    import inspect
    src = inspect.getsource(lq)
    for word in ("place_order", "modify_order", "cancel_order", "gtt"):
        assert word not in src
