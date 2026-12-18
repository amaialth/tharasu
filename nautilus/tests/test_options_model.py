from datetime import date
import unittest

import pandas as pd

from india_nt import signals
from research import options_model


def daily_stats(trend, daily_range=300):
    bars = []
    for i in range(25):
        close = 25000 + i * 40 if trend == "up" else 26000
        bars.append((date(2026, 11, 1 + i).isoformat(),
                     close, close + daily_range / 2, close - daily_range / 2, close))
    stats = signals.DailyStats()
    stats.load(bars)
    return stats


def intraday_breakout(side):
    times = ["09:15", "09:29", "09:30", "09:31"]
    if side == "BUY":
        rows = [
            (26000, 26040, 25960, 26000),
            (26000, 26020, 25980, 26000),
            (26000, 26050, 26000, 26045),
            (26045, 26055, 26040, 26050),
        ]
    else:
        rows = [
            (26000, 26040, 25960, 26000),
            (26000, 26020, 25980, 26000),
            (26000, 26010, 25950, 25955),
            (25955, 25960, 25940, 25945),
        ]
    index = pd.DatetimeIndex(
        [pd.Timestamp(f"2026-12-15 {time}", tz="Asia/Kolkata") for time in times]
    )
    return pd.DataFrame(rows, index=index, columns=["o", "h", "l", "c"])


class OptionsModelFilterTests(unittest.TestCase):
    def run_breakout(self, side, stats, use_filters=True):
        return options_model.breakout(
            intraday_breakout(side),
            pd.Timestamp("2026-12-15 09:30", tz="Asia/Kolkata").time(),
            0.14,
            [date(2026, 12, 22)],
            "adaptive",
            daily_stats=stats,
            use_filters=use_filters,
        )

    def test_trend_filter_rejects_counter_trend_option(self):
        self.assertIsNone(self.run_breakout("SELL", daily_stats("up")))

    def test_narrow_range_filter_rejects_wide_opening_range(self):
        self.assertIsNone(self.run_breakout("BUY", daily_stats("flat", daily_range=150)))

    def test_aligned_trend_and_narrow_range_allow_main_setup(self):
        self.assertIsNotNone(self.run_breakout("BUY", daily_stats("up")))

    def test_filters_off_preserves_counter_trend_setup(self):
        self.assertIsNotNone(self.run_breakout("SELL", daily_stats("up"), use_filters=False))

    def test_banknifty_strike_rounding_uses_100_point_step(self):
        ts = pd.Timestamp("2026-12-15 09:30", tz="Asia/Kolkata")
        option = options_model.Option(ts, 63478, 1, 0.2, [date(2026, 12, 22)], strike_step=100)
        self.assertEqual(option.strike, 63500)


if __name__ == "__main__":
    unittest.main()
