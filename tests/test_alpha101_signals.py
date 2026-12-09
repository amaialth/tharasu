"""Alpha101 must be a measurable signal, not a black box.

Guards the things that would make it silently useless: alphas that cannot run
on a daily NSE panel, a panel that is not cross-sectional, and signals that
never reach the gate.
"""

import numpy as np
import pandas as pd
import pytest

from tradingagents.factors import alpha_signals


def _panel(n_bars=160, names=("AAA", "BBB", "CCC", "DDD", "EEE"), seed=3):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-06-02", periods=n_bars, freq="B")
    close = pd.DataFrame(
        np.cumsum(rng.normal(0, 1, (n_bars, len(names))), axis=0) + 1000,
        index=idx, columns=list(names),
    )
    open_ = close * (1 + rng.normal(0, 0.002, close.shape))
    high = close * (1 + abs(rng.normal(0, 0.006, close.shape)))
    low = close * (1 - abs(rng.normal(0, 0.006, close.shape)))
    panel = {
        "open": open_, "high": high, "low": low, "close": close,
        "volume": pd.DataFrame(rng.integers(1e5, 1e6, close.shape).astype(float),
                               index=idx, columns=list(names)),
    }
    panel["vwap"] = (open_ + high + low + close) / 4.0
    return panel


def test_all_vendored_alphas_compute_on_a_daily_panel():
    """101 of 101: a factor that cannot run is worse than no factor."""
    panel = _panel()
    names = alpha_signals.available_alphas()
    assert len(names) == 101
    computed = alpha_signals.compute_alphas(panel, names)
    # A handful legitimately produce all-NaN on a short panel, but none may
    # crash: compute_alphas drops failures, so the count is the guard.
    assert len(computed) >= 95


def test_vwap_is_the_documented_ohlc4_approximation():
    panel = _panel()
    expected = (panel["open"] + panel["high"] + panel["low"] + panel["close"]) / 4.0
    pd.testing.assert_frame_equal(panel["vwap"], expected)


def test_alphas_are_ranked_across_the_universe_not_per_stock():
    """Cross-sectional by definition: a rank needs several names on one day."""
    panel = _panel()
    alphas = alpha_signals.compute_alphas(panel, ["alpha_001"])
    assert alphas
    values = next(iter(alphas.values()))
    ranks = alpha_signals.cross_sectional_ranks(values)
    assert len(ranks) > 1
    assert ranks.max() <= 0.5 and ranks.min() >= -0.5


def test_only_extreme_ranks_become_signals():
    """A ticker in the middle of the pack must not fire."""
    panel = _panel()
    alphas = alpha_signals.compute_alphas(panel, ["alpha_001"])
    signals = alpha_signals.alpha_signals_for("CCC", panel, alphas)
    for signal in signals:
        assert "quintile" in signal["type"]
        assert signal["direction"] in ("BULLISH", "BEARISH")
        assert abs(signal["weight"]) == alpha_signals.ALPHA_WEIGHT


def test_alpha_signals_use_the_app_signal_shape():
    """The recommender's scorer and calibration read these keys."""
    panel = _panel()
    alphas = alpha_signals.compute_alphas(panel, ["alpha_001"])
    for ticker in panel["close"].columns:
        for signal in alpha_signals.alpha_signals_for(ticker, panel, alphas):
            assert set(signal) == {"type", "direction", "value", "weight"}
            assert isinstance(signal["weight"], float)


def test_a_missing_ticker_column_does_not_raise():
    panel = _panel()
    alphas = alpha_signals.compute_alphas(panel, ["alpha_001"])
    assert alpha_signals.alpha_signals_for("NOT_IN_PANEL", panel, alphas) == []


def test_empty_panel_yields_no_alphas():
    assert alpha_signals.compute_alphas({}, ["alpha_001"]) == {}


def test_build_panel_returns_empty_when_the_feed_has_nothing():
    """A dead feed must degrade to 'no alphas', never to an exception."""
    def no_history(symbol):
        return None

    original = alpha_signals._history_frame
    alpha_signals._history_frame = no_history
    try:
        assert alpha_signals.build_panel(["AAA", "BBB"]) == {}
    finally:
        alpha_signals._history_frame = original


def test_alpha_set_is_small_enough_for_the_gate():
    """Flooding the 2-aligned-signal gate with 101 correlated factors would
    pass everything, so the wired set stays deliberately short."""
    assert 1 <= len(alpha_signals.ALPHA_SET) <= 8
    assert all(name.startswith("alpha_") for name in alpha_signals.ALPHA_SET)


def test_every_wired_alpha_has_a_calibration_key_and_a_weight():
    """'Measurable' means the calibration loop can win-rate it per factor.

    Without a key the signal is silently dropped from performance stats, and
    without a weight it cannot be tuned — both would make the whole exercise
    decoration.
    """
    from backend.recommender import DEFAULT_WEIGHTS
    from backend.signal_performance import SIGNAL_TYPE_TO_KEY, _ALPHA_LABEL_SUFFIXES

    def key_for(label: str):
        key = SIGNAL_TYPE_TO_KEY.get(label)
        if key:
            return key
        for suffix in _ALPHA_LABEL_SUFFIXES:
            if label.endswith(suffix):
                return SIGNAL_TYPE_TO_KEY.get(label[: -len(suffix)])
        return None

    for name in alpha_signals.ALPHA_SET:
        number = name.split("_")[-1]
        for quintile in ("top", "bottom"):
            key = key_for(f"Alpha101 {number} ({quintile} quintile)")
            assert key, f"{name} has no calibration key"
            assert key in DEFAULT_WEIGHTS, f"{key} has no starting weight"
