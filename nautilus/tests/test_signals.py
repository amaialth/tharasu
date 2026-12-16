"""Pure signal logic for the extra intraday strategies: daily context, ORB gates, gap plans, EMA-cross trend, VWAP.
Rules were fixed before any backtest was run; these tests pin them down."""

from india_nt import signals as sg


def days(closes, rng=2.0):
    """Daily bars (day, o, h, l, c) whose close is `c`, each `rng` wide, oldest first."""
    return [(f"2026-11-{i + 1:02d}", c - 0.5, c + rng / 2, c - rng / 2, c) for i, c in enumerate(closes)]


def ctx(closes, rng=2.0):
    ds = sg.DailyStats()
    ds.load(days(closes, rng))
    return ds


# ---- DailyStats ----
def test_day_rolls_into_history_and_tracks_ohlc():
    ds = sg.DailyStats()
    for px in (100, 104, 98, 101):
        ds.update("2026-12-14", px)
    ds.update("2026-12-15", 103)
    assert ds.days == [("2026-12-14", 100, 104, 98, 101)]
    assert ds.prev_close == 101 and (ds.o, ds.h, ds.l, ds.c) == (103, 103, 103, 103)


def test_preload_drops_days_not_before_today_and_keeps_order():
    ds = sg.DailyStats()
    ds.update("2026-12-15", 100)
    ds.load([("2026-12-12", 1, 2, 0.5, 1.5), ("2026-12-15", 9, 9, 9, 9), ("2026-12-11", 1, 1, 1, 1)])
    assert [d[0] for d in ds.days] == ["2026-12-11", "2026-12-12"]


def test_atr_is_the_mean_true_range_and_needs_enough_days():
    assert ctx([100] * 3).atr(14) is None                      # too little history: unknown, never a guess
    ds = ctx([100.0] * 20, rng=2.0)
    assert ds.atr(14) == 2.0


def test_trend_is_close_versus_its_ema_and_zero_when_unknown():
    assert ctx(list(range(100, 125))).trend(10) == 1
    assert ctx(list(range(125, 100, -1))).trend(10) == -1
    assert ctx([100, 101, 102]).trend(10) == 0                  # fewer than 10 days


# ---- ORB gates ----
CFG = {"trend": True, "narrow": False, "trend_days": 10, "narrow_mult": 0.4}


def test_gates_off_always_pass():
    ok, why = sg.orb_gate("BUY", sg.DailyStats(), 5.0, {"trend": False, "narrow": False})
    assert ok and why == ""


def test_trend_gate_allows_only_with_the_daily_trend():
    up = ctx(list(range(100, 125)))
    assert sg.orb_gate("BUY", up, 1.0, CFG)[0] is True
    ok, why = sg.orb_gate("SELL", up, 1.0, CFG)
    assert not ok and "trend" in why


def test_trend_gate_fails_closed_without_history():
    ok, why = sg.orb_gate("BUY", sg.DailyStats(), 1.0, CFG)
    assert not ok and "history" in why


def test_narrow_gate_needs_the_opening_range_small_against_atr():
    ds = ctx([100.0] * 20, rng=10.0)                            # ATR 10
    cfg = {"trend": False, "narrow": True, "narrow_mult": 0.4}
    assert sg.orb_gate("BUY", ds, 3.9, cfg)[0] is True
    ok, why = sg.orb_gate("BUY", ds, 4.1, cfg)
    assert not ok and "narrow" in why
    assert not sg.orb_gate("BUY", sg.DailyStats(), 1.0, cfg)[0]    # no ATR: fail closed


# ---- gap ----
GAP = {"min_gap": 0.5, "max_gap": 3.0, "fade_min": 1.0, "rr": 1.5}


def test_gap_percent():
    assert round(sg.gap_pct(101.0, 100.0), 4) == 1.0
    assert sg.gap_pct(99.0, 100.0) == -1.0
    assert sg.gap_pct(100.0, None) is None and sg.gap_pct(100.0, 0) is None


def test_gap_follow_goes_with_a_gap_up_breaking_the_range_high():
    p = sg.gap_plan("follow", 1.2, open_px=101.2, prev_close=100.0, hi=102.0, lo=101.0, bid=102.0, ask=102.1, cfg=GAP)
    assert p and p.side == "BUY" and p.stop == 101.0 and p.target is None and p.rr == 1.5
    assert "gap" in p.setup.lower()


def test_gap_follow_ignores_small_huge_and_wrong_side_moves():
    kw = dict(open_px=101.2, prev_close=100.0, hi=102.0, lo=101.0, cfg=GAP)
    assert sg.gap_plan("follow", 0.3, bid=102.0, ask=102.1, **kw) is None       # gap too small
    assert sg.gap_plan("follow", 4.0, bid=102.0, ask=102.1, **kw) is None       # gap too large: news, not a pattern
    assert sg.gap_plan("follow", 1.2, bid=101.4, ask=101.5, **kw) is None       # no breakout yet
    assert sg.gap_plan("follow", 1.2, bid=100.5, ask=100.6, **kw) is None       # broke DOWN against a gap up: not this setup


def test_gap_down_follow_shorts_the_range_low_break():
    p = sg.gap_plan("follow", -1.2, open_px=98.8, prev_close=100.0, hi=99.5, lo=98.5, bid=98.4, ask=98.5, cfg=GAP)
    assert p and p.side == "SELL" and p.stop == 99.5


def test_gap_fade_shorts_a_gap_up_that_loses_the_open_and_targets_the_fill():
    p = sg.gap_plan("fade", 2.0, open_px=102.0, prev_close=100.0, hi=102.6, lo=101.8, bid=101.6, ask=101.7, cfg=GAP)
    assert p and p.side == "SELL" and p.stop == 102.6 and p.target == 100.0
    # the fill target is only 0.3 away against 1.0 of risk: not worth taking
    assert sg.gap_plan("fade", 1.0, open_px=100.4, prev_close=100.0, hi=101.4, lo=100.2, bid=100.3, ask=100.35, cfg=GAP) is None
    assert sg.gap_plan("fade", 0.6, open_px=100.6, prev_close=100.0, hi=101.0, lo=100.4, bid=100.3, ask=100.4, cfg=GAP) is None   # below fade_min


# ---- bars, EMA cross ----
def test_bar_builder_closes_a_bar_when_the_next_one_starts():
    b = sg.BarBuilder(5)
    t0 = 1_700_000_100                                  # an exact 5-minute boundary
    assert b.update(t0 + 10, 100.0) is None
    assert b.update(t0 + 120, 103.0) is None
    assert b.update(t0 + 200, 99.0) is None
    done = b.update(t0 + 305, 101.0)
    assert done == (t0, 100.0, 103.0, 99.0, 99.0)


def test_cross_trend_signals_once_when_fast_crosses_slow_after_warmup():
    ct = sg.CrossTrend(fast=3, slow=6, atr_n=4, bar_minutes=1)
    t = 1_700_000_100
    prices = [100.0] * 10 + [99.0, 98.0, 97.0, 96.0, 97.0, 99.0, 101.0, 103.0, 105.0, 107.0]
    sigs = []
    for i, p in enumerate(prices):
        sigs.append(ct.update(t + i * 60, p) or ct.update(t + i * 60 + 59, p))
    fired = [s for s in sigs if s]
    assert len(fired) == 1 and fired[0]["side"] == "BUY" and fired[0]["atr"] > 0


def test_cross_trend_is_silent_before_warmup_and_in_a_flat_market():
    ct = sg.CrossTrend(fast=3, slow=6, atr_n=4, bar_minutes=1)
    t = 1_700_000_100
    assert all(ct.update(t + i * 60, 100.0) is None for i in range(30))


def test_cross_plan_uses_atr_for_the_stop():
    p = sg.cross_plan({"side": "SELL", "close": 100.0, "atr": 2.0, "fast": 99.0, "slow": 100.0}, bid=100.0, ask=100.1, cfg={"atr_mult": 1.5, "rr": 2.0})
    assert p.side == "SELL" and p.stop == 103.0 and p.rr == 2.0
    q = sg.cross_plan({"side": "BUY", "close": 100.0, "atr": 2.0, "fast": 101.0, "slow": 100.0}, bid=100.0, ask=100.1, cfg={"atr_mult": 1.5, "rr": 2.0})
    assert q.side == "BUY" and abs(q.stop - 97.1) < 1e-9


# ---- VWAP ----
def test_vwap_is_volume_weighted_from_cumulative_volume():
    v = sg.Vwap()
    assert v.value is None
    v.update(100.0, 1000)                       # first reading: all 1000 traded around 100
    v.update(102.0, 1500)                       # 500 more at 102
    assert round(v.value, 4) == round((100 * 1000 + 102 * 500) / 1500, 4)
    v.update(110.0, 1500)                       # no new volume: unchanged
    assert round(v.value, 4) == round((100 * 1000 + 102 * 500) / 1500, 4)


def test_vwap_ignores_a_volume_reset_and_new_day_starts_clean():
    v = sg.Vwap()
    v.update(100.0, 1000)
    v.update(101.0, 400)                        # cumulative volume went DOWN: a reset, not trades
    assert round(v.value, 4) == 100.0
    v.reset()
    assert v.value is None


def test_vwap_pullback_buys_a_touch_of_rising_vwap_in_an_up_day():
    cfg = {"touch_pct": 0.05, "rr": 1.5, "atr_mult": 1.0, "min_above": 0.7}
    p = sg.vwap_plan(side_bias=1, vwap=100.0, vwap_slope=0.05, pct_above=0.9, bid=100.02, ask=100.05, atr=0.4, cfg=cfg)
    assert p and p.side == "BUY" and abs(p.stop - 99.65) < 1e-9
    assert sg.vwap_plan(side_bias=1, vwap=100.0, vwap_slope=0.05, pct_above=0.9, bid=100.6, ask=100.65, atr=0.4, cfg=cfg) is None   # not at VWAP yet
    assert sg.vwap_plan(side_bias=1, vwap=100.0, vwap_slope=-0.05, pct_above=0.9, bid=100.02, ask=100.05, atr=0.4, cfg=cfg) is None   # VWAP falling
    assert sg.vwap_plan(side_bias=1, vwap=100.0, vwap_slope=0.05, pct_above=0.4, bid=100.02, ask=100.05, atr=0.4, cfg=cfg) is None    # not a trending day
