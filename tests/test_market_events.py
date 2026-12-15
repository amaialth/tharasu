"""Dates the event filter depends on."""

import unittest
from datetime import date

from backend.calendar_data import get_market_events_in_range, get_monthly_expiry_dates


class ExpiryTests(unittest.TestCase):
    def test_expiry_is_the_last_tuesday_since_september_2025(self):
        d = get_monthly_expiry_dates(2026)
        self.assertIn("2026-12-29", d)          # NIFTY29DEC26, the contract the futures book trades
        self.assertNotIn("2026-12-31", d)
        self.assertEqual(len(d), 12)

    def test_older_expiries_stay_on_thursday(self):
        d = get_monthly_expiry_dates(2025)
        self.assertIn("2025-07-31", d)
        self.assertIn("2025-09-30", d)

    def test_a_holiday_moves_expiry_to_the_trading_day_before(self):
        self.assertIn("2026-03-30", get_monthly_expiry_dates(2026))   # 31 Mar 2026 was Id-Ul-Fitr
        self.assertIn("2027-01-25", get_monthly_expiry_dates(2027))   # 26 Jan is Republic Day


class PolicyDateTests(unittest.TestCase):
    def _types(self, y, m, d):
        return {e["type"] for e in get_market_events_in_range(date(y, m, d), date(y, m, d))}

    def test_next_rbi_and_fed_decisions_are_listed(self):
        self.assertIn("FOMC", self._types(2027, 1, 27))
        self.assertIn("RBI_POLICY", self._types(2027, 2, 5))

    def test_the_fed_strategy_meeting_is_not_a_rate_decision(self):
        self.assertNotIn("FOMC", self._types(2027, 10, 27))


if __name__ == "__main__":
    unittest.main()
