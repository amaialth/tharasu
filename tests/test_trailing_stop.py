"""Stops follow the price once a trade is in profit, and never move back."""

import unittest

from backend.trailing_stop import better, option_stop, orb_stop


class TrailingStopTests(unittest.TestCase):
    def test_long_moves_to_break_even_at_one_r_then_follows(self):
        # Entry 100, first stop 98 (R = 2), trail 1R.
        self.assertEqual(orb_stop(True, 100, 98, 98, 101.5, 1.0), 98)       # under +1R: unchanged
        self.assertEqual(orb_stop(True, 100, 98, 98, 102.0, 1.0), 100)      # +1R: break-even
        self.assertEqual(orb_stop(True, 100, 98, 100, 105.0, 1.0), 103)     # follows 1R behind the best
        self.assertEqual(orb_stop(True, 100, 98, 103, 104.0, 1.0), 103)     # never loosens

    def test_short_is_the_mirror_image(self):
        # NIFTY29DEC26 short on 15 Dec 2026: entry 26015, first stop 26113.9 (R = 98.9).
        self.assertEqual(orb_stop(False, 26015, 26113.9, 26113.9, 25937.9, 1.0), 26113.9)   # +77 points, under 1R
        self.assertAlmostEqual(orb_stop(False, 26015, 26113.9, 26113.9, 25900.0, 1.0), 25998.9, places=6)

    def test_off_when_zero(self):
        self.assertEqual(orb_stop(True, 100, 98, 98, 120, 0), 98)
        self.assertEqual(option_stop(209.9, 146.93, 300, 0), 146.93)

    def test_option_stop_follows_the_best_premium(self):
        # NIFTY 26000 PE on 15 Dec 2026: entry 209.90, stop 146.93 (-30%), premium reached 262.95.
        self.assertAlmostEqual(option_stop(209.9, 146.93, 262.95, 30), 184.065, places=3)
        self.assertEqual(option_stop(209.9, 146.93, 200.0, 30), 146.93)      # not above entry yet

    def test_best_price_tracks_the_right_side(self):
        self.assertEqual(better(True, 101, 99), 101)
        self.assertEqual(better(False, 99, 101), 99)
        self.assertEqual(better(True, None, 50), 50)


if __name__ == "__main__":
    unittest.main()
