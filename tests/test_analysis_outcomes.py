"""AI analyses get their 5-trading-day outcome logged without anyone typing it."""

import unittest
from unittest.mock import patch

from tests._support import IsolatedStateTestCase


class AnalysisOutcomeTests(IsolatedStateTestCase, unittest.TestCase):
    def test_buy_and_sell_calls_are_scored_and_hold_is_skipped(self):
        from backend import analysis_outcomes as ao

        self.db.save_analysis("b1", {"ticker": "TCS.NS", "trade_date": "2026-11-27", "signal": "BUY"})
        self.db.save_analysis("s1", {"ticker": "LUPIN.NS", "trade_date": "2026-11-27", "signal": "SELL"})
        self.db.save_analysis("h1", {"ticker": "INFY.NS", "trade_date": "2026-11-27", "signal": "HOLD"})
        prices = {"TCS.NS": (2640.0, 2500.0), "LUPIN.NS": (2016.0, 2100.0)}
        out = ao.auto_log_outcomes(closes=lambda sym, start, n: prices.get(sym))
        self.assertEqual(out, {"logged": 2, "skipped": 1})
        b1, s1 = self.db.get_analysis("b1"), self.db.get_analysis("s1")
        self.assertEqual((b1["pnl_status"], b1["pnl_pct"]), ("loss", -5.3))
        self.assertEqual((s1["pnl_status"], s1["pnl_pct"]), ("loss", -4.17))   # a SELL loses when price rises
        self.assertEqual(self.db.get_analysis("h1")["pnl_status"], "pending")

    def test_recent_analyses_wait_for_their_horizon(self):
        from backend import analysis_outcomes as ao

        with self.db.get_db() as conn:
            conn.execute("INSERT INTO analysis_history (task_id, ticker, trade_date, signal) VALUES ('n1','TCS.NS', date('now'), 'BUY')")
        out = ao.auto_log_outcomes(closes=lambda *a: (1.0, 2.0))
        self.assertEqual(out["logged"], 0)


if __name__ == "__main__":
    unittest.main()
