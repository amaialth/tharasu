"""Trailing and adaptive exits for the swing stock book (backend/stock_exits.py), in P&L-percent units."""

import os
import sqlite3
import tempfile
import unittest

from backend import paper_exits as px
from backend import stock_exits as sx
from backend.exit_manager import ExitRules


class StockExitTests(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self._old = px.DB_PATH
        px.DB_PATH = self.path
        con = sqlite3.connect(self.path)
        con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
        con.commit()
        con.close()

    def tearDown(self):
        px.DB_PATH = self._old
        os.remove(self.path)

    def put(self, key, value):
        con = sqlite3.connect(self.path)
        con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, value))
        con.commit()
        con.close()

    def walk(self, rules, pnls, trade_id=1):
        pos = sx.load(trade_id, -5.0, 8.0)
        for p in pnls:
            kind = sx.step(trade_id, p, pos, rules)
            if kind:
                return kind, p, pos
        return None, None, pos

    def test_default_is_fixed_with_no_time_stop(self):
        r = sx.rules()
        self.assertEqual(r.mode, "fixed")
        self.assertEqual(r.time_stop_min, 0.0)

    def test_settings_are_read_under_their_own_names(self):
        self.put("stock_exit_mode", "adaptive")
        self.put("stock_exit_trail_r", "0.8")
        self.put("exit_trail_r", "3")                       # the intraday setting does not leak in
        r = sx.rules()
        self.assertEqual((r.mode, r.trail_r), ("adaptive", 0.8))
        self.put("stock_exit_mode", "nonsense")
        self.assertEqual(sx.rules().mode, "fixed")

    def test_fixed_closes_at_the_stop_and_target_only(self):
        rules = ExitRules(mode="fixed", time_stop_min=0)
        self.assertEqual(self.walk(rules, [3, 7, 2, -4.9, -5.1])[:2], ("stop", -5.1))
        self.assertEqual(self.walk(rules, [3, 8.2], trade_id=2)[:2], ("target", 8.2))

    def test_trailing_locks_in_a_winner(self):
        # +7% best; trail 1R = 5 points, so the stop sits at +2% and a fall to +1.9% closes.
        kind, at, pos = self.walk(ExitRules(mode="trailing", time_stop_min=0), [2, 5, 7, 4, 2.1, 1.9])
        self.assertEqual((kind, at), ("trailing_stop", 1.9))
        self.assertAlmostEqual(pos.stop, 2.0)

    def test_adaptive_moves_the_stop_to_break_even_once_up_one_r(self):
        kind, at, pos = self.walk(ExitRules(mode="adaptive", time_stop_min=0), [3, 5.2, 3, 0.3, 0.1])
        self.assertEqual(kind, "trailing_stop")                  # break-even stop at +0.25%
        self.assertAlmostEqual(pos.stop, 0.25)
        self.assertEqual(at, 0.1)

    def test_adaptive_moves_the_target_out_on_a_strong_push(self):
        kind, at, pos = self.walk(ExitRules(mode="adaptive", time_stop_min=0), [4, 7, 7.8, 9, 12])
        self.assertIsNone(kind)                                  # +12% didn't close at the old +8% target
        self.assertEqual(pos.extensions, 2)
        self.assertAlmostEqual(pos.target, 18.0)                 # 8 + 2 x 5
        self.assertGreater(pos.stop, 7.0)                        # trail tightened to 0.5R behind +12%

    def test_adaptive_scratches_a_loser_that_recovers(self):
        kind, at, _ = self.walk(ExitRules(mode="adaptive", time_stop_min=0), [-1, -3.2, -1.5, -0.4])
        self.assertEqual((kind, at), ("scratch", -0.4))

    def test_state_survives_a_restart(self):
        rules = ExitRules(mode="trailing", time_stop_min=0)
        self.walk(rules, [3, 7, 6])                              # stop now +2%
        again = sx.load(1, -5.0, 8.0)                            # what a restarted node loads
        self.assertAlmostEqual(again.stop, 2.0)
        self.assertAlmostEqual(again.best_r, 1.4)
        self.assertEqual(sx.step(1, 1.5, again, rules), "trailing_stop")
        sx.forget([1])
        self.assertAlmostEqual(sx.load(1, -5.0, 8.0).stop, -5.0)


if __name__ == "__main__":
    unittest.main()
