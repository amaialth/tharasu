"""Exits: stop and target move while a trade wins; losers get their own rules."""

import unittest

from backend.exit_manager import ExitRules, Position, update

ADAPTIVE = ExitRules()
TRAILING = ExitRules(mode="trailing")
FIXED = ExitRules(mode="fixed")


def long_pos():
    # Entry 100, first stop 98 (R = 2), target 103 (+1.5R), opened at 09:40 (580 min).
    return Position(long=True, entry=100.0, stop=98.0, target=103.0, opened_min=580)


def run(pos, prices, rules, start=581):
    for i, p in enumerate(prices):
        why = update(pos, p, start + i, rules)
        if why:
            return why, p
    return None, None


class WinningTests(unittest.TestCase):
    def test_stop_goes_to_break_even_at_plus_one_r(self):
        pos = long_pos()
        update(pos, 102.0, 581, ADAPTIVE)
        self.assertAlmostEqual(pos.stop, 100.1)          # entry + 0.05R
        self.assertEqual(run(pos, [101.0, 100.05], ADAPTIVE), ("trailing stop", 100.05))

    def test_target_moves_out_and_the_trail_tightens_on_a_strong_move(self):
        pos = long_pos()
        why, _ = run(pos, [101, 102, 102.6], ADAPTIVE)
        self.assertIsNone(why)
        self.assertEqual(pos.extensions, 1)
        self.assertAlmostEqual(pos.target, 105.0)        # 1.5R + 1R
        self.assertAlmostEqual(pos.stop, 100.1)          # best 102.6 is 1.3R: under the 1.5R trail start, so break-even only
        update(pos, 104.0, 590, ADAPTIVE)                # best 2R: tight 0.5R trail -> 103
        self.assertAlmostEqual(pos.stop, 103.0)
        self.assertEqual(run(pos, [103.5, 102.9], ADAPTIVE, 591), ("trailing stop", 102.9))

    def test_extensions_stop_at_the_limit_and_the_target_then_fills(self):
        pos = long_pos()
        prices = [102.6, 104.6, 106.6, 107.0]             # two extensions, then 107 is the final target
        self.assertEqual(run(pos, prices, ADAPTIVE), ("target", 107.0))
        self.assertEqual(pos.extensions, 2)

    def test_no_extension_late_in_the_day(self):
        pos = long_pos()
        update(pos, 102.8, 900, ADAPTIVE, can_extend=False)
        self.assertEqual(pos.extensions, 0)
        self.assertEqual(update(pos, 103.0, 901, ADAPTIVE, can_extend=False), "target")


class LosingTests(unittest.TestCase):
    def test_scratch_after_going_well_under_water(self):
        pos = long_pos()
        self.assertEqual(run(pos, [99.0, 98.7, 99.4, 99.85], ADAPTIVE), ("scratch", 99.85))

    def test_small_dip_is_not_scratched(self):
        pos = long_pos()
        self.assertEqual(run(pos, [99.5, 99.9, 100.5], ADAPTIVE), (None, None))

    def test_time_stop_for_a_stale_loser(self):
        pos = long_pos()
        self.assertIsNone(update(pos, 99.5, 620, ADAPTIVE))           # 40 min in
        self.assertEqual(update(pos, 99.5, 640, ADAPTIVE), "time stop")  # 60 min in, still under entry

    def test_a_trade_that_was_working_is_not_time_stopped(self):
        pos = long_pos()
        update(pos, 101.2, 600, ADAPTIVE)                             # reached +0.6R
        self.assertIsNone(update(pos, 99.9, 650, ADAPTIVE))

    def test_full_stop_still_applies(self):
        self.assertEqual(run(long_pos(), [99.0, 97.9], ADAPTIVE), ("stop", 97.9))


class ShortAndModeTests(unittest.TestCase):
    def test_short_mirrors_long(self):
        # NIFTY29DEC26 short on 15 Dec 2026: entry 26015, stop 26113.9 (R = 98.9).
        pos = Position(long=False, entry=26015.0, stop=26113.9, target=25866.8, opened_min=570)
        update(pos, 25916.0, 600, ADAPTIVE)                           # +1R
        self.assertAlmostEqual(pos.stop, 26015.0 - 0.05 * 98.9)

    def test_fixed_and_trailing_modes(self):
        self.assertEqual(run(long_pos(), [102.9, 100.5, 103.0], FIXED), ("target", 103.0))
        pos = long_pos()
        self.assertEqual(run(pos, [102.8, 100.7], TRAILING), ("trailing stop", 100.7))
        self.assertAlmostEqual(pos.stop, 100.8)

    def test_option_premium_uses_the_same_rules(self):
        # NIFTY 26000 PE on 15 Dec 2026: entry 209.90, stop 146.93 (-30%), target 335.84 (+60%).
        pos = Position(long=True, entry=209.9, stop=146.93, target=335.84, opened_min=570)
        update(pos, 272.87, 600, ADAPTIVE)                            # +1R (+30% premium)
        self.assertGreater(pos.stop, 209.9)

    def test_rules_from_settings(self):
        store = {"exit_mode": "trailing", "exit_trail_r": "0.8", "exit_max_extensions": "3", "exit_time_stop_min": "bad"}
        rules = ExitRules.from_settings(store.get)
        self.assertEqual((rules.mode, rules.trail_r, rules.max_extensions, rules.time_stop_min), ("trailing", 0.8, 3, 60.0))
        self.assertEqual(ExitRules.from_settings({"exit_mode": "yolo"}.get).mode, "adaptive")


if __name__ == "__main__":
    unittest.main()
