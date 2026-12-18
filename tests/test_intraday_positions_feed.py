"""The positions feed carries what Mission control needs to pop trades up and track them."""

import unittest
from unittest.mock import patch

from tests._support import IsolatedStateTestCase


class IntradayPositionsFeedTests(IsolatedStateTestCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        with self.db.get_db() as conn:
            conn.execute("""CREATE TABLE fno_paper_trades (id INTEGER PRIMARY KEY AUTOINCREMENT, instrument TEXT, underlying TEXT,
                side TEXT, units INTEGER, lots INTEGER, entry_ts TEXT, entry_price REAL, stop REAL, target REAL, exit_ts TEXT,
                exit_price REAL, reason TEXT, pnl REAL, fees REAL, status TEXT, note TEXT, first_stop REAL, exit_mode TEXT,
                strategy TEXT, extensions INTEGER)""")
            conn.execute("""INSERT INTO fno_paper_trades (instrument, side, units, entry_ts, entry_price, stop, target, status,
                first_stop, exit_mode) VALUES ('NIFTY29DEC26.NFO','SHORT',65, datetime('now'), 26015, 26010, 25866.8,'open',
                26113.9,'adaptive')""")
            conn.execute("""INSERT INTO fno_paper_trades (instrument, side, units, entry_ts, entry_price, stop, target, status,
                exit_ts, exit_price, reason, pnl, first_stop, extensions) VALUES ('BANKNIFTY29DEC26.NFO','SHORT',30, datetime('now'),
                64586, 64500, 63986,'closed', datetime('now'), 64490, 'trailing stop', 2880, 65000, 1)""")

    def test_open_rows_have_an_id_and_their_first_stop_and_closed_rows_their_exit(self):
        from backend.routers import intraday

        with patch.object(intraday.Path, "read_text", side_effect=OSError):
            out = intraday.positions()
        (open_row,) = out["positions"]
        self.assertEqual(open_row["id"], "futures:1")
        self.assertEqual((open_row["stop"], open_row["first_stop"]), (26010, 26113.9))   # the stop has trailed
        (closed,) = out["closed_today"]
        self.assertEqual((closed["id"], closed["reason"], closed["extensions"]), ("futures:2", "trailing stop", 1))

    def test_a_hedge_in_the_same_contract_reads_its_own_live_position(self):
        import json
        from backend.routers import intraday

        with self.db.get_db() as conn:
            conn.execute("""CREATE TABLE hedge_paper_trades (id INTEGER PRIMARY KEY AUTOINCREMENT, instrument TEXT, underlying TEXT,
                side TEXT, units INTEGER, lots INTEGER, entry_ts TEXT, entry_price REAL, stop REAL, target REAL, exit_ts TEXT,
                exit_price REAL, reason TEXT, pnl REAL, fees REAL, status TEXT, note TEXT, strategy TEXT)""")
            conn.execute("""INSERT INTO hedge_paper_trades (instrument, side, units, entry_ts, entry_price, status, strategy)
                VALUES ('NIFTY29DEC26.NFO','SHORT',65, datetime('now'), 26020, 'open', 'Market hedge (Nifty futures)')""")
        snap = {"ts": __import__("time").time(), "positions": [
            {"id": "NIFTY29DEC26.NFO", "unrealized": 325.0, "strategy": "IndexFutORB-ORB"},
            {"id": "NIFTY29DEC26.NFO", "unrealized": -130.0, "strategy": "MarketHedge-HDG"}]}
        with patch.object(intraday.Path, "read_text", return_value=json.dumps(snap)):
            out = intraday.positions()
        by_book = {r["book"]: r for r in out["positions"]}
        self.assertEqual(by_book["futures"]["unrealized"], 325.0)
        self.assertEqual(by_book["hedges"]["unrealized"], -130.0)
        self.assertIsNone(by_book["hedges"]["stop"])

    def test_hedge_settings_are_off_by_default_and_validated(self):
        from backend.routers import intraday

        rules = intraday._rules()
        self.assertEqual((rules["hedge_mkt_enabled"], rules["hedge_opt_enabled"]), ("0", "0"))
        with self.assertRaises(intraday.HTTPException):
            intraday.update_rule(intraday.RuleUpdate(key="hedge_mkt_ratio", value="5"))


if __name__ == "__main__":
    unittest.main()
