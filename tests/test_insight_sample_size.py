"""Learning insights need enough trades before they call anything an edge."""

import unittest


class InsightSampleSizeTests(unittest.TestCase):
    def test_three_winning_trades_is_only_an_early_sign(self):
        from backend.insights import _classify_insight, _compute_group_stats

        group = [{"id": i, "outcome": "win", "pnl_pct": 2.9} for i in range(3)]
        stats = _compute_group_stats(group)
        kind, label = _classify_insight(stats, 45.0)
        self.assertEqual(kind, "neutral")
        self.assertIn("Early sign", label)
        self.assertLess(stats["win_rate_low"], stats["win_rate"])   # a range, not a certainty

    def test_a_strong_edge_needs_the_low_end_of_the_range_above_55(self):
        from backend.insights import _classify_insight, _compute_group_stats

        def group(wins, n, pnl):
            return [{"id": i, "outcome": "win" if i < wins else "loss", "pnl_pct": pnl} for i in range(n)]

        self.assertEqual(_classify_insight(_compute_group_stats(group(28, 40, 1.5)), 45.0)[0], "strength")
        self.assertEqual(_classify_insight(_compute_group_stats(group(13, 20, 1.5)), 45.0)[0], "positive")
        self.assertEqual(_classify_insight(_compute_group_stats(group(5, 25, -0.5)), 45.0)[0], "weakness")


if __name__ == "__main__":
    unittest.main()
