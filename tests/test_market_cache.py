from __future__ import annotations

import pandas as pd

from backend import market_cache as mc


class FakeTicker:
    calls = 0

    def __init__(self, symbol):
        self.symbol = symbol

    def history(self, period="3mo"):
        FakeTicker.calls += 1
        if self.symbol.startswith("DEAD"):
            return pd.DataFrame()
        return pd.DataFrame({"Close": [1.0, 2.0]})


def setup_function():
    mc.reset()
    FakeTicker.calls = 0


def test_ttl_cache_reuses_bars(monkeypatch):
    monkeypatch.setattr(mc.yf, "Ticker", FakeTicker)
    mc.history("TCS.NS", now=1000.0)
    mc.history("TCS.NS", now=1100.0)
    assert FakeTicker.calls == 1
    mc.history("TCS.NS", now=1000.0 + mc.TTL_SECONDS + 1)
    assert FakeTicker.calls == 2


def test_dead_symbol_is_not_retried_until_window_passes(monkeypatch):
    monkeypatch.setattr(mc.yf, "Ticker", FakeTicker)
    assert mc.history("DEADCO.NS", now=0.0) is None
    assert mc.history("DEADCO.NS", now=60.0) is None
    assert FakeTicker.calls == 1
    mc.history("DEADCO.NS", now=mc.DEAD_TTL_SECONDS + 1)
    assert FakeTicker.calls == 2
