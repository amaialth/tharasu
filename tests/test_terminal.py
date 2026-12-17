"""Mission control's Terminal view data (backend/terminal.py): only the app's own records, summed correctly."""

import sqlite3
import unittest

from backend import terminal


def _db():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    for table in terminal.TABLES.values():
        con.execute(f"""CREATE TABLE {table} (id INTEGER PRIMARY KEY, instrument TEXT, side TEXT, units INTEGER, entry_ts TEXT,
                        entry_price REAL, stop REAL, target REAL, exit_ts TEXT, exit_price REAL, reason TEXT, pnl REAL,
                        status TEXT, strategy TEXT, setup TEXT)""")
    rows = [  # (day, pnl): two winning days, one losing day
        ("2026-12-14", 500.0), ("2026-12-14", -200.0), ("2026-12-15", -600.0), ("2026-12-16", 900.0), ("2026-12-16", 100.0)]
    for i, (day, pnl) in enumerate(rows, 1):
        con.execute("INSERT INTO eq_intraday_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (i, "ITC.NSE", "LONG", 10, f"{day}T04:00:00+00:00", 300, 295, 310, f"{day}T05:00:00+00:00",
                     300 + pnl / 10, "target" if pnl > 0 else "stop", pnl, "closed", "EquityIntradayORB", "broke above 299-301"))
    con.execute("INSERT INTO opt_paper_trades VALUES (1,'NIFTY22DEC2626000CE.NFO','LONG',65,'2026-12-17T04:10:00+00:00',100,70,160,"
                "NULL,NULL,NULL,NULL,'open','IndexOptionsORB','call')")
    con.execute("""CREATE TABLE shadow_orders (id INTEGER PRIMARY KEY, ts TEXT, book TEXT, kind TEXT, broker TEXT, instrument TEXT,
                   broker_symbol TEXT, side TEXT, quantity INTEGER, order_type TEXT, trigger_price REAL, status TEXT, reason TEXT,
                   sandbox_status TEXT, sandbox_ts TEXT, live_status TEXT, live_message TEXT, live_ts TEXT)""")
    con.execute("INSERT INTO shadow_orders VALUES (1,'2026-12-17T04:10:00.000+00:00','equity','ENTRY','kite','ITC.NSE','ITC','BUY',1,"
                "'MARKET',NULL,'would_place','entry',NULL,NULL,'filled','bought 1 at 300.0','2026-12-17T04:10:00.245+00:00')")
    con.execute("CREATE TABLE paper_events (id INTEGER PRIMARY KEY, ts TEXT, trade_id INTEGER, ticker TEXT, kind TEXT, price REAL, detail TEXT)")
    con.execute("INSERT INTO paper_events VALUES (1,'2026-12-17T04:20:00+00:00',3,'TCS','stop',990,'bid Rs 990')")
    return con


class TerminalTests(unittest.TestCase):
    def setUp(self):
        self._status = terminal.STATUS
        terminal.STATUS = terminal.Path("/nonexistent/live_status.json")

    def tearDown(self):
        terminal.STATUS = self._status

    def test_stats_from_closed_trades(self):
        data = terminal.build(_db())
        st = data["stats"]
        self.assertEqual((st["closed"], st["wins"], st["win_rate"], st["net_pnl"]), (5, 3, 60.0, 700.0))
        self.assertEqual(st["equity"], [500.0, 300.0, -300.0, 600.0, 700.0])
        self.assertEqual(st["max_drawdown"], -800.0)                     # from +500 down to -300
        self.assertEqual(st["profit_factor"], round(1500 / 800, 2))
        self.assertEqual(st["days"], 3)
        self.assertIsNotNone(st["sharpe"])
        self.assertEqual(data["by_book"]["equity"]["closed"], 5)
        self.assertEqual(data["by_book"]["futures"]["closed"], 0)

    def test_monte_carlo_bands_wrap_the_realised_path(self):
        mc = terminal.build(_db())["montecarlo"]
        self.assertEqual((mc["trades"], mc["paths"]), (5, 400))
        self.assertEqual(mc["steps"][-1], 5)
        self.assertEqual(mc["realised"][-1], 700.0)
        for i in range(len(mc["steps"])):
            self.assertLessEqual(mc["p5"][i], mc["p50"][i])
            self.assertLessEqual(mc["p50"][i], mc["p95"][i])
        self.assertTrue(0 <= mc["p_positive"] <= 1)
        self.assertIsNone(terminal.montecarlo([1.0, 2.0]))                # too few trades to resample

    def test_orders_show_how_long_the_broker_took(self):
        o = terminal.build(_db())["orders"][0]
        self.assertEqual((o["kind"], o["symbol"], o["live"], o["answer_ms"]), ("ENTRY", "ITC", "filled", 245))

    def test_fills_and_log_are_newest_first(self):
        data = terminal.build(_db())
        self.assertEqual(data["fills"][0]["instrument"], "NIFTY22DEC2626000CE.NFO")    # the open option, entered last
        kinds = {i["kind"] for i in data["log"]}
        self.assertEqual(kinds, {"entry", "exit", "order", "alert"})
        self.assertEqual(len(data["open"]), 1)
        self.assertFalse(data["node"]["running"])                          # no status file: node not running

    def test_empty_database(self):
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        data = terminal.build(con)
        self.assertEqual(data["stats"]["closed"], 0)
        self.assertIsNone(data["montecarlo"])
        self.assertEqual(data["orders"], [])

    def test_histogram_and_luck_p_value(self):
        mc = terminal.build(_db())["montecarlo"]
        self.assertEqual(sum(mc["hist"]["counts"]), mc["paths"])
        self.assertTrue(0 < mc["p_value"] <= 1)
        steady = terminal.montecarlo([100.0 + (i % 3) for i in range(40)])          # a clear edge: hard to get by luck
        noisy = terminal.montecarlo([(-1) ** i * 500.0 for i in range(40)])        # no edge at all
        self.assertLess(steady["p_value"], 0.05)
        self.assertGreater(noisy["p_value"], 0.2)

    def test_execution_stats_and_live_slippage(self):
        con = _db()
        con.execute("""CREATE TABLE live_orders (id INTEGER PRIMARY KEY, trade_ref TEXT, kind TEXT, side TEXT, order_type TEXT,
                       status TEXT, filled_qty INTEGER, avg_price REAL)""")
        con.execute("INSERT INTO live_orders VALUES (1,'equity:5','ENTRY','BUY','MARKET','COMPLETE',1,300.3)")   # paper entry 300
        con.execute("INSERT INTO live_orders VALUES (2,'equity:9','ENTRY','BUY','MARKET','OPEN',0,0)")
        ex = terminal.build(con)["execution_stats"]
        self.assertEqual((ex["answers"], ex["p50_ms"], ex["max_ms"]), (1, 245, 245))
        self.assertEqual(ex["waiting"], 1)
        self.assertEqual((ex["live_fills"], ex["slippage_bps"]), (1, 10.0))      # paid 0.30 over 300 = 10 bps

    def test_latest_signal_and_strategy_record(self):
        sig = terminal.build(_db())["signal"]
        self.assertEqual((sig["book"], sig["status"], sig["entry"]), ("options", "open", 100))
        self.assertEqual(sig["record"]["trades"], 0)                               # no closed options trades yet

    def test_order_book_summary(self):
        b = terminal.books({"ITC.NSE": {"bids": [[299.9, 300], [299.85, 100]], "asks": [[300.0, 100], [300.05, 100]], "ts": 1}})["ITC.NSE"]
        self.assertEqual(b["spread"], 0.1)
        self.assertEqual(b["imbalance"], round((400 - 200) / 600, 3))
        self.assertEqual(b["micro"], round((300.0 * 300 + 299.9 * 100) / 400, 2))   # leans toward the offer: more size bid
        self.assertEqual(terminal.books({"X": {"bids": [], "asks": [[1, 1]]}}), {})


if __name__ == "__main__":
    unittest.main()
