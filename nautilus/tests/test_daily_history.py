"""Daily bars from 1-minute candles for the ORB filters and the gap rule."""
from india_nt import daily_history as dh


def c(ts, o, h, l, cl):
    return (ts, o, h, l, cl, 100.0)


def test_candles_collapse_to_one_bar_per_day_and_today_is_left_out():
    candles = [c("2026-12-10T09:15:00+05:30", 100, 101, 99, 100.5), c("2026-12-10T09:16:00+05:30", 100.5, 103, 100, 102),
               c("2026-12-10T15:29:00+05:30", 102, 102.5, 98, 99),
               c("2026-12-11T09:15:00+05:30", 99, 100, 98.5, 99.5),
               c("2026-12-15T09:15:00+05:30", 200, 201, 199, 200)]
    assert dh.aggregate(candles, before="2026-12-15") == [("2026-12-10", 100.0, 103.0, 98.0, 99.0), ("2026-12-11", 99.0, 100.0, 98.5, 99.5)]


def test_empty_input_is_empty():
    assert dh.aggregate([], before="2026-12-15") == []


def test_load_days_returns_nothing_when_history_fails(monkeypatch):
    from india_nt import history
    monkeypatch.setattr(history, "load", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no network")))
    assert dh.load_days("NSE_EQ|X") == []
