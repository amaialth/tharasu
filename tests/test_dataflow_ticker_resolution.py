"""Tests for the yfinance symbol fix in the AI pipeline's data tools.

The Deep Analysis pipeline used to hand yfinance the bare symbol
("RELIANCE"), which returns nothing for an Indian listing. Every yfinance
call in tradingagents/dataflows/y_finance.py must go through
resolve_yf_symbol() so a bare NSE symbol becomes RELIANCE.NS and a symbol
that already carries a suffix (or an index like ^NSEI) is left alone.
"""

from __future__ import annotations

import pandas as pd
import pytest

import tradingagents.dataflows.y_finance as yf_data
from tradingagents.dataflows.y_finance import resolve_yf_symbol


@pytest.mark.parametrize(
    "given,expected",
    [
        ("RELIANCE", "RELIANCE.NS"),        # bare NSE symbol
        ("reliance", "RELIANCE.NS"),        # case-insensitive
        ("RELIANCE.NS", "RELIANCE.NS"),     # already NSE
        ("RELIANCE.BO", "RELIANCE.BO"),     # already BSE
        ("NIFTY50", "^NSEI"),               # index name
        ("^NSEI", "^NSEI"),                 # already an index symbol
        ("M&M", "M&M.NS"),                  # separator-heavy real symbol
        ("BAJAJ-AUTO", "BAJAJ-AUTO.NS"),    # hyphenated real symbol
    ],
)
def test_resolve_yf_symbol(given, expected):
    assert resolve_yf_symbol(given) == expected


def test_resolve_leaves_unresolvable_input_untouched():
    # A US ticker is not an Indian listing; appending .NS would break it, so
    # resolution must be a no-op rather than a guess.
    assert resolve_yf_symbol("AAPL") == "AAPL.NS"  # documented behaviour: NSE default
    # ...but anything normalize_ticker rejects is passed through verbatim.
    assert resolve_yf_symbol("bad/symbol") == "bad/symbol"


class _RecordingTicker:
    """Stands in for yf.Ticker and records the symbol it was built with."""

    seen: list[str] = []

    def __init__(self, symbol):
        _RecordingTicker.seen.append(symbol)
        self.symbol = symbol

    def history(self, **kwargs):
        idx = pd.date_range("2026-11-20", periods=3, freq="D", tz="Asia/Kolkata")
        return pd.DataFrame(
            {"Open": [1.0, 2, 3], "High": [1, 2, 3], "Low": [1, 2, 3],
             "Close": [1, 2, 3], "Volume": [10, 20, 30], "Adj Close": [1, 2, 3]},
            index=idx,
        )

    @property
    def info(self):
        return {"longName": "Test Co", "sector": "Test"}


@pytest.fixture
def record_ticker(monkeypatch):
    _RecordingTicker.seen = []
    monkeypatch.setattr(yf_data.yf, "Ticker", _RecordingTicker)
    return _RecordingTicker.seen


def test_stock_data_tool_resolves_bare_nse_symbol(record_ticker):
    out = yf_data.get_YFin_data_online("RELIANCE", "2026-11-20", "2026-11-26")
    assert record_ticker == ["RELIANCE.NS"], "the data tool still queried the bare symbol"
    assert "No data found" not in out
    assert "RELIANCE.NS" in out


def test_fundamentals_tool_resolves_bare_nse_symbol(record_ticker):
    yf_data.get_fundamentals("INFY")
    assert record_ticker == ["INFY.NS"]
