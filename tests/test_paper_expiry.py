"""Paper trades expire only once their 10-trading-day close is recorded.

They used to expire on calendar day 11, before the 10th trading day had a
close, and expired trades were never refreshed again, so pnl_10d_pct stayed
empty for every trade (10D horizon: 0 closed out of 48).
"""

import unittest
from datetime import date
from unittest.mock import patch


def trade(tid, entry_date, status="active", **prices):
    return {"id": tid, "ticker": "TCS", "entry_date": entry_date, "status": status, **prices}


class PaperExpiryTests(unittest.TestCase):
    def setUp(self):
        import backend.simulation as sim

        self.sim = sim
        self.state = {"active": [], "expired": [], "prices": {}, "updates": [], "status": []}
        s = self.state
        patches = [
            patch.object(sim, "list_paper_trades", lambda status=None: list(s[status]) if status else s["active"] + s["expired"]),
            patch.object(sim, "_price_n_days_later", lambda sym, d, n: s["prices"].get(n)),
            patch.object(sim, "update_paper_trade_prices", lambda tid, p: s["updates"].append((tid, dict(p)))),
            patch.object(sim, "update_paper_trade_status", lambda tid, st: s["status"].append((tid, st))),
            patch.object(sim, "today_ist", lambda: date(2026, 12, 15)),
            patch("backend.shadow_trades.refresh_shadow_prices", lambda: None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_day_11_without_a_10_day_close_stays_active(self):
        self.state["active"] = [trade(1, "2026-12-04", price_1d=1, price_3d=1, price_5d=1)]  # ~7 trading days
        self.sim.refresh_paper_trade_prices()
        self.assertEqual(self.state["status"], [])

    def test_expires_once_the_10_day_close_arrives(self):
        self.state["active"] = [trade(1, "2026-12-01", price_1d=1, price_3d=1, price_5d=1)]
        self.state["prices"] = {10: 2700.0}
        self.sim.refresh_paper_trade_prices()
        self.assertEqual(self.state["updates"], [(1, {"price_10d": 2700.0})])
        self.assertEqual(self.state["status"], [(1, "expired")])

    def test_safety_net_expires_after_21_days_without_prices(self):
        self.state["active"] = [trade(1, "2026-11-20")]
        self.sim.refresh_paper_trade_prices()
        self.assertEqual(self.state["status"], [(1, "expired")])

    def test_already_expired_trades_get_their_10_day_close_backfilled(self):
        self.state["expired"] = [trade(7, "2026-11-27", "expired", price_1d=1, price_3d=1, price_5d=1),
                                 trade(8, "2026-11-27", "expired", price_10d=5.0),   # already complete
                                 trade(9, "2026-09-01", "expired")]                  # too old to chase
        self.state["prices"] = {10: 5100.0}
        self.sim.refresh_paper_trade_prices()
        self.assertEqual(self.state["updates"], [(7, {"price_10d": 5100.0})])
        self.assertEqual(self.state["status"], [])


if __name__ == "__main__":
    unittest.main()
