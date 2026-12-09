"""Alpha101 factors as cross-sectional signals the recommender can score.

The point is not to trust these factors. It is to make them **measurable**: each
one becomes a signal with a weight the existing calibration loop can win-rate
like any hand-written rule, so a factor that never pays is visible instead of
assumed to work.

Why a panel and not per-stock analysis: Alpha101 is defined cross-sectionally
(`rank` is across the universe on a given day). Ranking each stock against
itself would compute something else entirely, so the whole universe is fetched
once, aligned into wide DataFrames, and every alpha is computed on that panel.

Honesty about the data: a daily bar from Yahoo has no published VWAP for NSE, so
`vwap` is the OHLC4 typical price — the same approximation upstream Vibe-Trading
documents. It is labelled in the result so nobody mistakes it for a real VWAP.
"""

from __future__ import annotations

import importlib
import pkgutil
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

# Enough history for the longest warm-up in the library, with slack.
PANEL_PERIOD = "1y"
MIN_BARS = 120


def _history_frame(symbol: str) -> pd.DataFrame | None:
    """Daily OHLCV for one symbol, or None if the feed has nothing usable."""
    import yfinance as yf

    try:
        hist = yf.Ticker(symbol).history(period=PANEL_PERIOD)
        if hist.empty or len(hist) < MIN_BARS:
            return None
        return hist[["Open", "High", "Low", "Close", "Volume"]].copy()
    except Exception:
        return None


def build_panel(tickers: list[str], symbol_for=None) -> dict[str, pd.DataFrame]:
    """Wide OHLCV panel keyed by field, columns = tickers.

    ``symbol_for`` maps a bare NSE ticker to its Yahoo symbol; the default keeps
    the app's existing convention of appending ``.NS``.
    """
    symbol_for = symbol_for or (lambda t: f"{t}.NS")

    frames: dict[str, pd.DataFrame] = {}
    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = {executor.submit(_history_frame, symbol_for(t)): t for t in tickers}
        for future in as_completed(futures):
            ticker = futures[future]
            frame = future.result()
            if frame is not None:
                frames[ticker] = frame

    if not frames:
        return {}

    # Inner-join the dates so every alpha sees the same cross-section per day.
    common_index = None
    for frame in frames.values():
        common_index = frame.index if common_index is None else common_index.intersection(frame.index)
    if common_index is None or len(common_index) < MIN_BARS:
        return {}

    def field(name: str) -> pd.DataFrame:
        return pd.DataFrame(
            {ticker: frame[name].reindex(common_index) for ticker, frame in frames.items()}
        )

    panel = {
        "open": field("Open"),
        "high": field("High"),
        "low": field("Low"),
        "close": field("Close"),
        "volume": field("Volume"),
    }
    # NSE daily bars carry no VWAP; OHLC4 is the documented approximation.
    panel["vwap"] = (panel["open"] + panel["high"] + panel["low"] + panel["close"]) / 4.0
    return panel


def available_alphas() -> list[str]:
    """Module names of every vendored alpha."""
    import tradingagents.factors.vendor.alpha101 as pkg

    return sorted(
        m.name for m in pkgutil.iter_modules(pkg.__path__) if m.name.startswith("alpha_")
    )


def compute_alphas(panel: dict[str, pd.DataFrame], names: list[str] | None = None) -> dict[str, pd.DataFrame]:
    """Compute each requested alpha; a broken one is skipped, not fatal."""
    names = names or available_alphas()
    out: dict[str, pd.DataFrame] = {}
    for name in names:
        try:
            module = importlib.import_module(
                f"tradingagents.factors.vendor.alpha101.{name}"
            )
            result = module.compute(panel)
            if isinstance(result, pd.DataFrame) and not result.empty:
                out[getattr(module, "ALPHA_ID", name)] = result
        except Exception:
            continue
    return out


def cross_sectional_ranks(alpha_values: pd.DataFrame) -> pd.Series:
    """Today's rank of each ticker within the universe, in [-0.5, 0.5]."""
    last = alpha_values.iloc[-1].dropna()
    if last.empty:
        return pd.Series(dtype=float)
    return (last.rank(pct=True) - 0.5).sort_values(ascending=False)


# How far from the middle a ticker must sit before an alpha counts as a signal.
# 0.4 of 0.5 means it is in the top (or bottom) fifth of the universe.
RANK_THRESHOLD = 0.4

# The alphas wired into the daily scan. Kept short on purpose: each one adds a
# signal per stock, and the gate needs 2 aligned signals — flooding it with 101
# correlated factors would pass everything. These are a starting set, not a
# claim that they work; the calibration loop decides that.
ALPHA_SET = ["alpha_001", "alpha_003", "alpha_006", "alpha_012", "alpha_101"]

# Weight per alpha signal. Deliberately small: these are untested here, and the
# calibration loop should earn them more weight, not start them at par with the
# hand-written rules that have been measured.
ALPHA_WEIGHT = 0.5


def alpha_signals_for(ticker: str, panel: dict[str, pd.DataFrame],
                      alphas: dict[str, pd.DataFrame]) -> list[dict]:
    """The alpha signals that fire for one ticker today.

    Returns the app's signal shape, so the recommender can score these exactly
    like any other rule and the calibration table can win-rate them.
    """
    signals: list[dict] = []
    for alpha_id, values in alphas.items():
        if ticker not in values.columns:
            continue
        ranks = cross_sectional_ranks(values)
        if ticker not in ranks.index:
            continue
        rank = float(ranks[ticker])
        if abs(rank) < RANK_THRESHOLD:
            continue
        signals.append({
            "type": f"Alpha101 {alpha_id.split('_')[-1]} ({'top' if rank > 0 else 'bottom'} quintile)",
            "direction": "BULLISH" if rank > 0 else "BEARISH",
            "value": f"rank {rank:+.2f} of {len(ranks)} names",
            "weight": ALPHA_WEIGHT if rank > 0 else -ALPHA_WEIGHT,
        })
    return signals
