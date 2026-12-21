"""The daily verdict is a risk gauge: only expected market movement sets the colour and the size."""

import unittest
from datetime import date, timedelta
from unittest.mock import patch

import pandas as pd

from backend import daily_verdict as dv, market_risk as mr, verdict_calibration as vc

DAY = date(2026, 12, 22)


def market(range_pct=1.0, vix=14.0, sessions=40, last=date(2026, 12, 21)):
    days, d = [], last
    while len(days) < sessions:
        if d.weekday() < 5:
            days.insert(0, d)
        d -= timedelta(days=1)
    n = pd.DataFrame({"High": 25000 * (1 + range_pct / 200), "Low": 25000 * (1 - range_pct / 200), "Close": 25000.0}, index=days)
    return n, pd.Series(vix, index=days, dtype=float)


class RiskRuleTests(unittest.TestCase):
    def test_colour_and_size_follow_the_expected_range(self):
        calm = mr.assess(DAY, *market(0.8, 13))
        self.assertEqual((calm["verdict"], calm["position_size"]), ("GREEN", 1.0))
        mid = mr.assess(DAY, *market(1.6, 22))
        self.assertEqual(mid["verdict"], "YELLOW")
        self.assertTrue(0.6 < mid["position_size"] < 1)
        rough = mr.assess(DAY, *market(3.5, 45))
        self.assertEqual(rough["verdict"], "RED")
        self.assertTrue(0 < rough["position_size"] < 0.6)                # smaller, never zero

    def test_only_sessions_before_the_day_count(self):
        n, v = market(0.8, 13)
        before = mr.assess(DAY, n, v)
        n.loc[DAY] = {"High": 26500, "Low": 23000, "Close": 23100}       # the day itself turns out wild
        v.loc[DAY] = 60.0
        self.assertEqual(mr.assess(DAY, n, v), before)
        self.assertAlmostEqual(mr.daily_table(n, v).loc[DAY, "expected"], before["expected_range_pct"], places=2)     # scoring uses the same number

    def test_missing_vix_still_works_but_old_prices_do_not(self):
        n, v = market(1.0)
        r = mr.assess(DAY, n, v.iloc[:0])
        self.assertIsNone(r["vix"])
        self.assertAlmostEqual(r["expected_range_pct"], 0.95, places=2)
        self.assertIsNone(mr.assess(DAY, *market(last=date(2026, 12, 7))))

    def test_budget_day_is_wider(self):
        d = date(2027, 2, 1)
        r = mr.assess(d, *market(1.0, 16, last=date(2027, 1, 29)))
        self.assertAlmostEqual(r["expected_range_pct"], 0.95 * 1.5, places=2)

    def test_a_late_daily_bar_is_filled_from_whole_intraday_sessions_only(self):
        daily, _ = market(last=date(2026, 12, 18))
        idx = [pd.Timestamp("2026-12-21 09:15") + pd.Timedelta(minutes=5 * i) for i in range(75)] + [pd.Timestamp("2026-12-22 09:15")]
        bars = pd.DataFrame({"High": 101.0, "Low": 99.0, "Close": 100.0}, index=idx)
        out = mr._fill_late_days(daily, bars)
        self.assertEqual(out.index[-1], date(2026, 12, 21))
        self.assertEqual(tuple(out.iloc[-1][["High", "Low", "Close"]]), (101.0, 99.0, 100.0))


class VerdictTests(unittest.TestCase):
    def run_verdict(self, data, **kw):
        with patch.object(dv, "today_ist", lambda: DAY), patch.object(mr, "load_market", lambda: data), patch("backend.db.set_setting") as save:
            return dv.compute_daily_verdict(**kw), save

    def test_notes_never_change_the_colour(self):
        crowded = [{"source": "paper_trade", "sector": "IT", "position_value": 200000}] * 5
        with patch("backend.fii_dii.get_market_bias", return_value={"today_fii_net": -9430, "today_dii_net": 7655}), \
                patch("backend.calendar_data.get_market_events_in_range", return_value=[{"type": "FOMC", "date": DAY.isoformat()}]), \
                patch("backend.concentration.get_open_positions", return_value=crowded), \
                patch("backend.recommender.recommend", return_value={"strong_buys": [], "buys": [], "sells": []}):
            out, save = self.run_verdict(market(0.8, 13))
        self.assertEqual((out["verdict"], out["recommended_position_size_pct"]), ("GREEN", 1.0))
        text = " ".join(n["text"] for n in out["notes"])
        for part in ("-9,430", "Fed decision today", "IT 200%", "0 buy and 0 sell"):
            self.assertIn(part, text)
        self.assertIn('"GREEN"', save.call_args[0][1])

    def test_real_holdings_and_paper_trades_are_kept_apart(self):
        rows = [{"source": "local_position", "sector": "Auto", "position_value": 100}, {"source": "paper_trade", "sector": "IT", "position_value": 10000}]
        with patch("backend.concentration.get_open_positions", return_value=rows):
            notes = dict(dv._concentration_notes())
        self.assertIn("Auto 100%", notes["Real holdings"])
        self.assertIn("no sector over", notes["Paper trades"])

    def test_no_prices_is_unknown_and_is_not_saved(self):
        out, save = self.run_verdict((pd.DataFrame(columns=["High", "Low", "Close"]), pd.Series(dtype=float)), with_notes=False)
        self.assertEqual((out["verdict"], out["recommended_position_size_pct"]), ("UNKNOWN", None))
        save.assert_not_called()

    def test_calibration_scores_expected_against_actual_range(self):
        with patch.object(vc, "today_ist", lambda: DAY), patch.object(mr, "load_market", lambda: market(1.0, 16)):
            out = vc.compute_calibration(30)
        self.assertEqual(out["recent"][0]["date"], "2026-12-21")
        self.assertEqual(out["by_verdict"]["GREEN"]["n"], out["sessions"])
        self.assertAlmostEqual(out["actual_vs_expected"], 1.05, places=1)


if __name__ == "__main__":
    unittest.main()
