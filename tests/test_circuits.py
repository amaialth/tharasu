"""Finding locked stocks in price history, and not filling swing trades in them."""

from backend.circuits import locked_day, locked_minutes


def flat(p, n):
    return [p] * n


def test_a_flat_run_at_the_days_high_is_locked_up():
    highs = [101, 103] + flat(105, 5)
    lows = [100, 101] + flat(105, 5)
    assert locked_minutes(highs, lows, 100) == [0, 0, 1, 1, 1, 1, 1]


def test_a_flat_run_at_the_days_low_is_locked_down():
    assert locked_minutes([99, 97] + flat(95, 3), [97, 95.5] + flat(95, 3), 100) == [0, 0, -1, -1, -1]


def test_short_quiet_or_small_moves_are_not_locks():
    assert locked_minutes([101, 105, 105], [100, 105, 105], 100) == [0, 0, 0]              # two flat minutes
    assert locked_minutes([101, 105, 105], [100, 105, 105], 100, min_run=1) == [0, 1, 1]
    assert locked_minutes(flat(101, 5), flat(101, 5), 100) == [0] * 5                      # quiet, only 1% up
    assert locked_minutes([106] + flat(104, 4), [103] + flat(104, 4), 100) == [0] * 5      # flat, but below the day's high
    assert locked_minutes(flat(105, 5), flat(105, 5), None) == [0] * 5


def test_a_lock_that_opens_and_closes_again_is_two_runs():
    highs = flat(105, 3) + [105] + flat(105, 3)
    lows = flat(105, 3) + [104] + flat(105, 3)
    assert locked_minutes(highs, lows, 100) == [1, 1, 1, 0, 1, 1, 1]


def test_locked_day():
    assert locked_day(110, 110, 100) == 1 and locked_day(90, 90, 100) == -1
    assert locked_day(110, 109, 100) == 0 and locked_day(100, 100, 100) == 0 and locked_day(110, 110, None) == 0


def _bars(tail):
    """80 quiet days, a 20-day breakout on volume, then `tail` as (open, high, low, close)."""
    from datetime import date, timedelta

    rows = [(100 + i * 0.1, 101 + i * 0.1, 99 + i * 0.1, 100 + i * 0.1, 1000) for i in range(80)] + [(108, 112, 107, 111, 5000)] + [(*r, 1000) for r in tail]
    return [((date(2026, 1, 1) + timedelta(days=i)).isoformat(), *map(float, r)) for i, r in enumerate(rows)]


def _run(tail, circuits):
    from backend import swing_backtest as sb

    return sb.simulate({"X": _bars(tail)}, sb.Config(rule="breakout", circuits=circuits))


def test_swing_does_not_buy_on_a_day_locked_at_the_upper_limit():
    tail = [(122, 122, 122, 122), (130, 131, 129, 130), (130, 131, 129, 130)]
    assert [t.entry_date for t in _run(tail, False)][:1] == ["2026-03-23"]
    assert not [t for t in _run(tail, True) if t.entry_date == "2026-03-23"]


def test_swing_does_not_sell_on_a_day_locked_at_the_lower_limit():
    tail = [(111, 112, 110, 111), (100, 100, 100, 100), (90, 91, 88, 89), (89, 90, 88, 89)]
    old, new = _run(tail, False)[0], _run(tail, True)[0]
    assert old.exit_date == "2026-03-24" and new.exit_date == "2026-03-25"
    assert new.exit < old.exit and new.net < old.net
