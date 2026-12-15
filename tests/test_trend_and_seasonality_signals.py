"""Trend and seasonality signals do what their labels say (network-free).

Both used to be computed from a 6-month fetch. 200-day averages never had 200
bars, and the "historical" month average was this month's own daily average.
"""

from __future__ import annotations

import unittest
from datetime import date
from unittest.mock import patch

import numpy as np
import pandas as pd

from backend import cyclical, market_cache, recommender, simulation

TODAY = date(2026, 12, 15)
BARS_BEFORE = {"6mo": 182, "1y": 365, "5y": 5 * 365 + 1, "6y": 6 * 365 + 1, "10y": 10 * 365 + 2}


def frame(closes: pd.Series) -> pd.DataFrame:
    return pd.DataFrame({
        "Open": closes, "High": closes * 1.005, "Low": closes * 0.995,
        "Close": closes, "Volume": 1_000_000.0,
    })


def series(daily_return, start="2015-01-01", end=TODAY) -> pd.DataFrame:
    """Daily bars whose return on each day is daily_return(day)."""
    days = pd.bdate_range(start, end, tz="Asia/Kolkata")
    return frame(pd.Series(100 * np.cumprod([1 + daily_return(d) for d in days]), index=days))


def december(past, this_year=0.0):
    """Flat except in December: `past` per day in earlier years, `this_year` in 2026."""
    return lambda d: 0.0 if d.month != 12 else (this_year if d.year == 2026 else past)


class FakeYahoo:
    """Answers history() the way Yahoo does: only the requested window."""

    def __init__(self, data):
        self.data = data
        self.calls = []
        self.failing_period = None

    def __call__(self, symbol):
        self.symbol = symbol
        return self

    def history(self, period=None, start=None, end=None):
        self.calls.append(period or start)
        if isinstance(self.data, Exception):
            raise self.data
        if period and period == self.failing_period:
            raise ConnectionError("feed down")
        idx = self.data.index
        if period:
            first = pd.Timestamp(TODAY, tz=idx.tz) - pd.Timedelta(days=BARS_BEFORE[period])
            return self.data[idx >= first].copy()
        return self.data[(idx >= pd.Timestamp(start, tz=idx.tz)) & (idx < pd.Timestamp(end, tz=idx.tz))].copy()


class SignalTestCase(unittest.TestCase):
    def setUp(self):
        market_cache.reset()
        cyclical.reset_month_cache()
        self.addCleanup(market_cache.reset)
        self.addCleanup(cyclical.reset_month_cache)
        for p in (patch.object(cyclical, "today_ist", lambda: TODAY),
                  patch.object(recommender, "_ACTIVE_WEIGHTS", dict(recommender.DEFAULT_WEIGHTS))):
            p.start()
            self.addCleanup(p.stop)

    def yahoo(self, data) -> FakeYahoo:
        fake = FakeYahoo(data)
        p = patch("yfinance.Ticker", fake)
        p.start()
        self.addCleanup(p.stop)
        return fake

    def signals(self):
        result = recommender._analyze_stock("TESTCO")
        self.assertIsNotNone(result)
        return {s["type"]: s for s in result["signals"]}


class TrendSignalTests(SignalTestCase):
    def test_steady_rise_is_a_strong_uptrend(self):
        self.yahoo(series(lambda d: 0.001))
        signals = self.signals()
        self.assertEqual(signals["Strong Uptrend"]["weight"], 1.0)
        self.assertNotIn("Strong Downtrend", signals)

    def test_steady_fall_is_a_strong_downtrend(self):
        self.yahoo(series(lambda d: -0.001))
        signals = self.signals()
        self.assertEqual(signals["Strong Downtrend"]["weight"], -1.0)
        self.assertNotIn("Strong Uptrend", signals)

    def test_stock_listed_for_under_200_days_has_no_trend_signal(self):
        self.yahoo(series(lambda d: 0.001, start="2026-05-01"))
        self.assertFalse({"Strong Uptrend", "Strong Downtrend"} & set(self.signals()))


class SeasonalitySignalTests(SignalTestCase):
    def test_strong_past_decembers_are_bullish_even_if_this_one_is_weak(self):
        self.yahoo(series(december(past=0.004, this_year=-0.004)))
        signals = self.signals()
        self.assertIn("Cyclical (Bullish Month)", signals)
        self.assertIn("5 yrs", signals["Cyclical (Bullish Month)"]["value"])
        self.assertNotIn("Cyclical (Bearish Month)", signals)

    def test_weak_past_decembers_are_bearish_even_if_this_one_is_strong(self):
        self.yahoo(series(december(past=-0.004, this_year=0.004)))
        signals = self.signals()
        self.assertIn("Cyclical (Bearish Month)", signals)
        self.assertNotIn("Cyclical (Bullish Month)", signals)

    def test_a_strong_current_month_alone_is_not_seasonality(self):
        self.yahoo(series(december(past=0.0, this_year=0.01)))
        self.assertFalse([t for t in self.signals() if t.startswith("Cyclical")])

    def test_one_huge_year_does_not_make_a_bullish_month(self):
        self.yahoo(series(lambda d: 0.02 if (d.year, d.month) == (2023, 12) else 0.0))
        self.assertFalse([t for t in self.signals() if t.startswith("Cyclical")])

    def test_two_past_years_are_too_few(self):
        self.yahoo(series(december(past=0.004), start="2024-06-03"))
        self.assertFalse([t for t in self.signals() if t.startswith("Cyclical")])

    def test_repeat_scans_download_the_long_history_once(self):
        fake = self.yahoo(series(december(past=0.004)))
        now = 1_000_000.0
        for scan in range(3):  # far enough apart that the 10-minute bar cache has expired
            with patch.object(market_cache.time, "time", lambda: now + scan * 3600):
                self.signals()
        self.assertEqual(fake.calls.count("6y"), 1)

    def test_a_scan_five_minutes_later_downloads_nothing(self):
        fake = self.yahoo(series(lambda d: 0.001))
        for now in (1_000_000.0, 1_000_300.0):
            with patch.object(market_cache.time, "time", lambda: now):
                self.signals()
        self.assertEqual(sorted(fake.calls), ["1y", "6y"])

    def test_failed_download_is_retried_on_the_next_scan(self):
        fake = self.yahoo(ConnectionError("feed down"))
        self.assertIsNone(cyclical.month_seasonality("TESTCO.NS"))
        fake.data = series(december(past=0.004))
        self.assertEqual(cyclical.month_seasonality("TESTCO.NS")["signal"], "BULLISH")

    def test_failed_long_download_does_not_drop_the_stock(self):
        fake = self.yahoo(series(lambda d: 0.001))
        fake.failing_period = "6y"
        self.assertIn("Strong Uptrend", self.signals())

    def test_as_of_a_past_date_ignores_that_month_and_later_years(self):
        self.yahoo(series(lambda d: 0.0 if d.month != 12 else (0.004 if d.year < 2025 else -0.02)))
        stats = cyclical.month_seasonality("TESTCO.NS", date(2025, 12, 10))
        self.assertEqual((stats["signal"], stats["win_rate"], stats["sample_years"]), ("BULLISH", 100.0, 4))


class ReplayTests(SignalTestCase):
    """The historical replay scores the same two signals as the live engine."""

    TARGET = date(2026, 11, 10)

    def replay_score(self, past_november=0.0, start="2015-01-01"):
        """A 2026 rally that breaks out on 3x volume on the target day.

        Volume spike +2.0, confirmed breakout +3.0, near resistance -1.5 = 3.5
        before the trend and seasonality signals.
        """
        data = series(lambda d: 0.006 if d.year == 2026 else (past_november if d.month == 11 else 0.0), start=start)
        data.loc[data.index.date == self.TARGET, "Volume"] *= 3
        self.yahoo(data)
        return simulation._analyze_stock_at_date("TESTCO", self.TARGET)["score"]

    def test_recent_listing_gets_neither_signal(self):
        self.assertEqual(self.replay_score(start="2026-05-01"), 3.5)

    def test_uptrend_adds_its_weight(self):
        self.assertEqual(self.replay_score(), 3.5 + 1.0)

    def test_bullish_month_adds_its_weight(self):
        self.assertEqual(self.replay_score(past_november=0.004), 3.5 + 1.0 + 1.5)


if __name__ == "__main__":
    unittest.main()
