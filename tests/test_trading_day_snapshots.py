"""Verdict and shadow-trade snapshots use India's date and skip non-trading days.

A snapshot on Sunday 29 Nov 2026 repeated Friday's close, showed a fake 0.00%
1-day move and double-counted that session in the accuracy figures.
"""

import unittest
from datetime import date
from unittest.mock import patch


class TradingDaySnapshotTests(unittest.TestCase):
    def test_trading_day_strings(self):
        from tradingagents.utils.market_calendar import is_trading_day_str

        self.assertTrue(is_trading_day_str("2026-11-27"))       # Friday
        self.assertFalse(is_trading_day_str("2026-11-29"))      # Sunday
        self.assertFalse(is_trading_day_str("2026-12-25"))      # Christmas
        self.assertFalse(is_trading_day_str("not a date"))

    def test_verdict_snapshot_skips_a_sunday(self):
        import backend.verdict_calibration as vc

        with patch.object(vc, "today_ist", lambda: date(2026, 11, 29)):
            out = vc.snapshot_today()
        self.assertEqual((out["status"], out["reason"]), ("skipped", "not an NSE trading day"))

    def test_shadow_trades_are_not_recorded_on_a_sunday(self):
        import backend.shadow_trades as sh

        with patch.object(sh, "today_ist", lambda: date(2026, 11, 29)):
            out = sh.record_shadow_trades_from_recommendations({"strong_buys": [{"ticker": "TCS", "confidence": "HIGH"}]})
        self.assertEqual((out["recorded"], out["reason"]), (0, "not an NSE trading day"))


if __name__ == "__main__":
    unittest.main()
