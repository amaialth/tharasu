"""Closed stock paper trades: realised P&L counts, horizons keep filling, and no price is saved before the close."""

import os
import tempfile
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

import pandas as pd

from tradingagents.utils.market_calendar import IST


class _Base(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        env = patch.dict(os.environ, {"TRADINGAGENTS_HOME": self.home.name,
                                      "TRADINGAGENTS_DB_PATH": os.path.join(self.home.name, "t.db")})
        env.start()
        self.addCleanup(env.stop)
        from backend import db
        db.ensure_db()
        self.db = db

    def trade(self, direction="LONG", days_ago=0, price=1000.0, qty=10):
        tid = self.db.add_paper_trade({"ticker": "TCS", "source": "manual", "direction": direction, "entry_price": price,
                                       "quantity": qty, "invested": price * qty})
        entry = (date.today() - timedelta(days=days_ago)).isoformat()
        with self.db.get_db() as c:
            c.execute("UPDATE paper_trades SET entry_date=? WHERE id=?", (entry, tid))
        return tid


class RealisedPnlTests(_Base):
    def _close(self, tid, price):
        from backend import simulation
        bars = pd.DataFrame({"Close": [price]}, index=pd.DatetimeIndex([pd.Timestamp.now(tz="Asia/Kolkata")]))
        with patch.object(simulation.yf, "Ticker") as ticker, patch.object(simulation, "refresh_paper_trade_prices"):
            ticker.return_value.history.return_value = bars
            return simulation.close_paper_trade(tid)

    def test_a_closed_loss_reaches_the_account_and_the_drawdown_stop(self):
        from backend.paper_rules import account_state
        out = self._close(self.trade(), 900.0)
        self.assertTrue(out["ok"])
        self.assertLess(out["pnl_pct"], -10.0)                  # after charges, as everywhere else
        st = account_state()
        self.assertEqual(st["invested"], 0)
        self.assertLess(st["pnl"], -1000.0)                     # used to be 0: the loss vanished from equity

    def test_closing_twice_keeps_the_first_exit(self):
        tid = self.trade()
        self.assertTrue(self._close(tid, 900.0)["ok"])
        self.assertFalse(self._close(tid, 1500.0)["ok"])

    def test_a_reactor_exit_counts_the_exit_not_the_later_price(self):
        from backend import paper_exits as px
        from backend.paper_rules import account_state
        tid = self.trade()
        with patch.object(px, "DB_PATH", self.db.get_db_path()):
            px.close_trade_at(tid, 950.0, "stop")
        self.db.update_paper_trade_prices(tid, {"price_5d": 1200.0})
        self.assertLess(account_state()["pnl"], -500.0)

    def test_a_losing_short_lowers_equity(self):
        from backend.paper_rules import account_state
        self.db.update_paper_trade_prices(self.trade("SHORT"), {"price_1d": 1100.0})
        self.assertAlmostEqual(account_state()["pnl"], -1000.0)  # the stored % is already signed; it was flipped again


class HorizonTests(_Base):
    def test_exited_trades_keep_their_signal_outcome(self):
        """A stopped-out trade used to lose its 5-day result, so signal win rates only saw the survivors."""
        from backend import simulation
        ids = {}
        for status in ("exited", "manually_closed"):
            ids[status] = self.trade(days_ago=8)
            self.db.update_paper_trade_status(ids[status], status)
        with patch.object(simulation, "_price_n_days_later", return_value=950.0), \
                patch("backend.shadow_trades.refresh_shadow_prices", return_value=None):
            simulation.refresh_paper_trade_prices()
        rows = {t["id"]: t for t in self.db.list_paper_trades()}
        for status, tid in ids.items():
            self.assertEqual(rows[tid]["price_5d"], 950.0)
            self.assertEqual(rows[tid]["status"], status)

    def _nth(self, hour):
        from backend import simulation
        now = IST.localize(datetime(2026, 12, 15, hour, 0))
        bars = pd.DataFrame({"Close": [100.0, 111.0]}, index=pd.DatetimeIndex(["2026-12-14", "2026-12-15"], tz="Asia/Kolkata"))
        with patch.object(simulation.yf, "Ticker") as ticker, patch.object(simulation, "now_ist", return_value=now):
            ticker.return_value.history.return_value = bars
            return simulation._price_n_days_later("TCS.NS", "2026-12-14", 1)

    def test_an_unfinished_day_is_not_saved_as_a_close(self):
        self.assertIsNone(self._nth(11))
        self.assertEqual(self._nth(16), 111.0)


class HolidayListTests(unittest.TestCase):
    def test_a_year_without_a_holiday_list_is_reported(self):
        from tradingagents.utils.market_calendar import holidays_known_for
        self.assertTrue(holidays_known_for(2026))
        self.assertFalse(holidays_known_for(2099))


if __name__ == "__main__":
    unittest.main()
