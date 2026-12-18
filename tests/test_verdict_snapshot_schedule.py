"""The daily verdict is snapshotted after the close whether or not anyone opens the dashboard."""

import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


class VerdictSnapshotScheduleTests(unittest.TestCase):
    def run_periodic(self, when, seen=()):
        import backend.paper_scheduler as ps

        tokens = set(seen)

        def once(key, token):
            if (key, token) in tokens:
                return False
            tokens.add((key, token))
            return True

        with patch.object(ps, "_once", once), \
                patch("backend.verdict_calibration.snapshot_today") as snap, \
                patch("backend.verdict_calibration.backfill_outcomes") as backfill, \
                patch("backend.analysis_outcomes.auto_log_outcomes"), \
                patch("backend.swing_paper.run_today", return_value={}), \
                patch.object(ps, "notify"):
            out = ps.periodic(when)
        return out, snap.call_count, backfill.call_count

    def test_snapshot_after_the_close_on_a_trading_day(self):
        out, snaps, backfills = self.run_periodic(datetime(2026, 12, 15, 15, 50, tzinfo=IST))
        self.assertIn("verdict_snapshot", out)
        self.assertEqual((snaps, backfills), (1, 1))

    def test_not_before_the_close_or_on_a_sunday_or_twice(self):
        self.assertEqual(self.run_periodic(datetime(2026, 12, 15, 11, 0, tzinfo=IST))[1], 0)
        self.assertEqual(self.run_periodic(datetime(2026, 12, 13, 16, 0, tzinfo=IST))[1], 0)
        seen = {("verdict_snapshot_last", "2026-12-15")}
        self.assertEqual(self.run_periodic(datetime(2026, 12, 15, 16, 0, tzinfo=IST), seen)[1], 0)


if __name__ == "__main__":
    unittest.main()
