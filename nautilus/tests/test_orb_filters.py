"""ORB filters inside the real strategy: daily-trend and narrow-range gates, failing closed without history."""
import sqlite3

import pytest

from test_fno_orb import RANGE, env, run  # noqa: F401  (same engine, same helpers as the base ORB tests)

BREAK_UP = RANGE + [("09:40", 26060), ("10:30", 26200)]
BREAK_DOWN = RANGE + [("09:40", 25940), ("10:30", 25800)]


def history(closes, rng):
    return [(f"2026-11-{i + 1:02d}", c - 1, c + rng / 2, c - rng / 2, c) for i, c in enumerate(closes)]


UP = history([25000 + 40 * i for i in range(25)], rng=300)           # rising closes, ATR about 300
DOWN = history([26000 - 40 * i for i in range(25)], rng=300)


def with_history(orb, bars):
    orb.IndexFutORB._preload = lambda self, inst, s: s["ds"].load(bars)


def filters(**kw):
    base = {"orb_filter_trend": "0", "orb_filter_narrow": "0"}
    base.update(kw)
    return base


def test_trend_filter_on_without_history_takes_no_trade(env):
    px, fs, orb, path = env
    assert run(orb, BREAK_UP, settings=filters(orb_filter_trend="1"), path=path) == []


def test_trend_filter_lets_a_long_through_in_an_uptrend_and_blocks_a_short(env):
    px, fs, orb, path = env
    with_history(orb, UP)
    assert [r[0] for r in run(orb, BREAK_UP, settings=filters(orb_filter_trend="1"), path=path)] == ["LONG"]


def test_trend_filter_blocks_a_short_against_an_uptrend(env):
    px, fs, orb, path = env
    with_history(orb, UP)
    assert run(orb, BREAK_DOWN, settings=filters(orb_filter_trend="1"), path=path) == []


def test_trend_filter_allows_the_short_in_a_downtrend(env):
    px, fs, orb, path = env
    with_history(orb, DOWN)
    assert [r[0] for r in run(orb, BREAK_DOWN, settings=filters(orb_filter_trend="1"), path=path)] == ["SHORT"]


def test_narrow_range_filter_needs_the_opening_range_small_against_atr(env):
    px, fs, orb, path = env
    with_history(orb, history([26000] * 25, rng=300))                # 0.4 x ATR = 120 > the 81-point range: narrow day
    assert len(run(orb, BREAK_UP, settings=filters(orb_filter_narrow="1"), path=path)) == 1


def test_narrow_range_filter_refuses_a_wide_range_day(env):
    px, fs, orb, path = env
    with_history(orb, history([26000] * 25, rng=150))                # 0.4 x ATR = 60 < 81: wide day
    assert run(orb, BREAK_UP, settings=filters(orb_filter_narrow="1"), path=path) == []


def test_filters_off_by_default_change_nothing(env):
    px, fs, orb, path = env
    with_history(orb, DOWN)                                          # a downtrend must not matter when the filter is off
    assert len(run(orb, BREAK_UP, path=path)) == 1
