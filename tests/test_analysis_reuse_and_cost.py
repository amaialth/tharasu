"""Repeat analyses are handed back instead of paid for again, and screens quote measured costs."""

import unittest

from tests._support import IsolatedStateTestCase


class AnalysisReuseAndCostTests(IsolatedStateTestCase, unittest.TestCase):
    def test_recent_analysis_of_the_same_ticker_and_date_is_found(self):
        self.db.save_analysis("a1", {"ticker": "RELIANCE.NS", "trade_date": "2026-11-27", "signal": "BUY"})
        found = self.db.find_recent_analysis("RELIANCE.NS", "2026-11-27")
        self.assertEqual(found["task_id"], "a1")
        self.assertIsNone(self.db.find_recent_analysis("RELIANCE.NS", "2026-11-28"))
        self.assertIsNone(self.db.find_recent_analysis("TCS.NS", "2026-11-27"))

    def test_old_analyses_are_not_reused(self):
        self.db.save_analysis("a1", {"ticker": "TCS.NS", "trade_date": "2026-11-27"})
        with self.db.get_db() as conn:
            conn.execute("UPDATE analysis_history SET created_at = datetime('now', '-13 hours') WHERE task_id = 'a1'")
        self.assertIsNone(self.db.find_recent_analysis("TCS.NS", "2026-11-27"))

    def test_recent_costs_come_from_saved_stats(self):
        for i, cost in enumerate([31.2, 0, None, 28.4]):
            stats = {"cost_inr": cost} if cost is not None else {}
            self.db.save_analysis(f"c{i}", {"ticker": "TCS.NS", "trade_date": "2026-11-27", "stats": stats or None})
        self.assertEqual(sorted(self.db.recent_analysis_costs()), [28.4, 31.2])


if __name__ == "__main__":
    unittest.main()
