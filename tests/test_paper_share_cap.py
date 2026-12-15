"""The stock book skips stocks where one share costs more than the per-share cap."""

import unittest

STATE = {"equity": 1_000_000.0, "cash": 900_000.0}


class ShareCapTests(unittest.TestCase):
    def test_boschltd_at_57700_is_refused_and_a_normal_stock_is_not(self):
        from backend import paper_rules as pr

        self.assertIn("per-share cap", pr.check_trade(57_700.0, 57_700.0, STATE, 0, pr.Rules()))
        self.assertIsNone(pr.check_trade(985.6, 9_856.0, STATE, 0, pr.Rules()))

    def test_cap_is_a_setting(self):
        from backend import paper_rules as pr

        self.assertIsNone(pr.check_trade(57_700.0, 57_700.0, STATE, 0, pr.Rules(max_one_share_inr=60_000.0)))


if __name__ == "__main__":
    unittest.main()
