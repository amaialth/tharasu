"""Yahoo can leave the newest session without prices for hours. Its 5-minute bars have it; daily history must too."""

import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pandas as pd

from backend import market_cache as mc

IST = ZoneInfo("Asia/Kolkata")
TUESDAY_EARLY = datetime(2026, 12, 22, 4, 30, tzinfo=IST)      # Monday 21 Dec is the newest session
MONDAY_MIDDAY = datetime(2026, 12, 21, 12, 0, tzinfo=IST)


def daily(*rows):
    return pd.DataFrame([r[1:] for r in rows], columns=["Open", "High", "Low", "Close", "Volume"],
                        index=pd.DatetimeIndex([pd.Timestamp(r[0], tz=IST) for r in rows]), dtype=float)


NAN = float("nan")
FRI = ("2026-12-18", 100, 105, 99, 104, 1000)
MON_UNPRICED = ("2026-12-21", NAN, NAN, NAN, NAN, 5000)
MON = ("2026-12-21", 103, 104, 97, 98, 5000)
BARS = pd.DataFrame({"Open": [103.0, 101], "High": [104.0, 102], "Low": [100.0, 97], "Close": [101.0, 98], "Volume": [40, 60]},
                    index=pd.DatetimeIndex([pd.Timestamp("2026-12-21 09:15", tz=IST), pd.Timestamp("2026-12-21 15:25", tz=IST)]))


class Ticker:
    def __init__(self, hist, bars=BARS, ticker="X.NS"):
        self.ticker, self.hist, self.bars, self.intraday_calls = ticker, hist, bars, 0

    def history(self, period=None, interval="1d", **_):
        if interval == "5m":
            self.intraday_calls += 1
            if isinstance(self.bars, Exception):
                raise self.bars
            return self.bars
        return self.hist


class LateDailyPrices(unittest.TestCase):
    def setUp(self):
        mc.reset()

    def load(self, ticker, now=TUESDAY_EARLY, **kwargs):
        with patch.object(mc, "now_ist", return_value=now):
            return mc.daily_history(ticker, **(kwargs or {"period": "5d"}))

    def test_missing_session_is_built_from_intraday_bars(self):
        hist = self.load(Ticker(daily(FRI, MON_UNPRICED)))
        last = hist.iloc[-1]
        self.assertEqual(hist.index[-1], pd.Timestamp("2026-12-21", tz=IST))
        self.assertEqual((last["Open"], last["High"], last["Low"], last["Close"]), (103, 104, 97, 98))
        self.assertEqual(last["Volume"], 5000)              # the day's own volume, not the smaller 5-minute sum
        self.assertEqual(len(hist), 2)

    def test_volume_falls_back_to_the_bars(self):
        self.assertEqual(self.load(Ticker(daily(FRI))).iloc[-1]["Volume"], 100)

    def test_complete_history_makes_no_extra_request(self):
        t = Ticker(daily(FRI, MON))
        self.assertEqual(len(self.load(t)), 2)
        self.assertEqual(t.intraday_calls, 0)

    def test_intraday_bars_are_reused(self):
        t = Ticker(daily(FRI))
        self.load(t)
        self.load(t)
        self.assertEqual(t.intraday_calls, 1)

    def test_a_finished_session_is_fetched_once_for_the_night(self):
        t = Ticker(daily(FRI))
        self.load(t)
        with patch.object(mc.time, "time", return_value=mc.time.time() + 6 * 3600):
            self.load(t)
        self.assertEqual(t.intraday_calls, 1)

    def test_a_running_session_or_a_miss_is_asked_again_after_ten_minutes(self):
        for bars in (BARS.iloc[:1], RuntimeError("429")):
            mc.reset()
            t = Ticker(daily(FRI), bars)
            self.load(t)
            with patch.object(mc.time, "time", return_value=mc.time.time() + mc.TTL_SECONDS + 1):
                self.load(t)
            self.assertEqual(t.intraday_calls, 2)

    def test_before_the_open_yesterday_is_the_newest_session(self):
        t = Ticker(daily(FRI))
        self.assertEqual(len(self.load(t, now=MONDAY_MIDDAY.replace(hour=8))), 1)
        self.assertEqual(t.intraday_calls, 0)

    def test_failed_or_empty_intraday_request_keeps_the_daily_history(self):
        for bars in (RuntimeError("429"), pd.DataFrame()):
            mc.reset()
            self.assertEqual(len(self.load(Ticker(daily(FRI, MON_UNPRICED), bars))), 1)

    def test_other_intervals_are_left_alone(self):
        t = Ticker(daily(FRI))
        self.load(t, period="5d", interval="1wk")
        self.assertEqual(t.intraday_calls, 0)

    def test_shared_cache_serves_the_filled_history(self):
        with patch.object(mc.yf, "Ticker", side_effect=lambda s: Ticker(daily(FRI, MON_UNPRICED), ticker=s)), \
             patch.object(mc, "now_ist", return_value=TUESDAY_EARLY):
            self.assertEqual(mc.history("X.NS", "1y").iloc[-1]["Close"], 98)


if __name__ == "__main__":
    unittest.main()
