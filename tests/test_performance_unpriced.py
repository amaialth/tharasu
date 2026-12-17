from __future__ import annotations

import pandas as pd

from backend import performance as perf


class HoleTicker:
    """Yahoo's latest session has volume but no prices."""

    def __init__(self, symbol):
        pass

    def history(self, period="3mo"):
        closes = [100.0] * 39 + [float("nan")]
        return pd.DataFrame({"Open": closes, "High": closes, "Low": closes, "Close": closes, "Volume": [10] * 40},
                            index=pd.date_range("2026-10-01", periods=40))


def test_history_leaves_out_bars_without_a_close(monkeypatch):
    monkeypatch.setattr(perf.yf, "Ticker", HoleTicker)
    hist = perf._fetch_history("TCS")["hist"]
    assert len(hist) == 39 and not hist["Close"].isna().any()
