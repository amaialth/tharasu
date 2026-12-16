"""Phase 1 of live trading: shadow orders. Nothing here contacts a broker."""

import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.execution import payloads, symbols
from backend.execution.limits import Limits, check
from backend.execution.orders import OrderIntent

IST = ZoneInfo("Asia/Kolkata")
OPEN = datetime(2026, 12, 15, 10, 0, tzinfo=IST)          # a Tuesday, mid-session


class SymbolTests(unittest.TestCase):
    def setUp(self):
        symbols._reset_for_tests()

    def test_kite_symbols(self):
        self.assertEqual(symbols.broker_symbol("RELIANCE.NSE").kite_symbol, "RELIANCE")
        self.assertEqual(symbols.broker_symbol("NIFTY29DEC26.NFO").kite_symbol, "NIFTY26DECFUT")
        self.assertEqual(symbols.broker_symbol("BANKNIFTY29DEC26.NFO").kite_exchange, "NFO")
        # 22 Dec is not the month's last expiry once 29 Dec is known: weekly format
        symbols.register("NIFTY29DEC2626000PE.NFO", "NSE_FO|111")
        symbols.register("NIFTY22DEC2626000PE.NFO", "NSE_FO|222")
        self.assertEqual(symbols.broker_symbol("NIFTY22DEC2626000PE.NFO").kite_symbol, "NIFTY26D2226000PE")
        self.assertEqual(symbols.broker_symbol("NIFTY29DEC2626000PE.NFO").kite_symbol, "NIFTY26DEC26000PE")
        self.assertEqual(symbols.broker_symbol("NIFTY22DEC2626000PE.NFO").upstox_key, "NSE_FO|222")

    def test_calendar_fallback_and_unknown(self):
        self.assertIn("DEC", symbols.broker_symbol("NIFTY29DEC2626000CE.NFO").kite_symbol)      # last week: monthly
        self.assertEqual(symbols.broker_symbol("NIFTY08DEC2626000CE.NFO").kite_symbol, "NIFTY26D0826000CE")
        self.assertIsNone(symbols.broker_symbol("WEIRD.XYZ").kite_symbol)


class PayloadTests(unittest.TestCase):
    def test_kite_and_upstox_requests(self):
        sym = symbols.BrokerSymbol("NSE", "ITC", "NSE_EQ|INE154A01025")
        stop = OrderIntent("equity", "ITC.NSE", "STOP", "BUY", 526, "SL-M", trigger_price=302.33)
        k = payloads.kite(stop, sym)
        self.assertEqual((k["call"], k["exchange"], k["tradingsymbol"], k["transaction_type"], k["product"], k["order_type"]),
                         ("place_order", "NSE", "ITC", "BUY", "MIS", "SL-M"))
        self.assertEqual(k["trigger_price"], 302.35)                               # rounded to the 0.05 tick
        self.assertNotIn("price", k)
        u = payloads.upstox(stop, sym)
        self.assertEqual((u["instrument_token"], u["product"], u["order_type"], u["trigger_price"]), ("NSE_EQ|INE154A01025", "I", "SL-M", 302.35))
        mod = payloads.kite(OrderIntent("equity", "ITC.NSE", "STOP_MODIFY", "BUY", 526, "SL-M", trigger_price=301.0), sym, "shadow-1")
        self.assertEqual((mod["call"], mod["order_id"], mod["trigger_price"]), ("modify_order", "shadow-1", 301.0))
        self.assertEqual(payloads.missing("upstox", symbols.BrokerSymbol("NSE", "ITC", None))[:10], "no Upstox ")


class LimitTests(unittest.TestCase):
    def entry(self, **kw):
        base = dict(book="equity", instrument="ITC.NSE", kind="ENTRY", side="SELL", quantity=526)
        base.update(kw)
        return OrderIntent(**base)

    def test_entries_pass_or_are_refused_with_a_reason(self):
        lim = Limits()
        ok = dict(orders_today=0, open_positions=0, realised_today=0)
        self.assertIsNone(check(self.entry(), lim, OPEN, price_hint=300.35, **ok))
        self.assertIn("entry window", check(self.entry(), lim, OPEN.replace(hour=15, minute=10), price_hint=300, **ok))
        self.assertIn("daily loss", check(self.entry(), lim, OPEN, price_hint=300, orders_today=0, open_positions=0, realised_today=-10_001))
        self.assertIn("open positions", check(self.entry(), lim, OPEN, price_hint=300, orders_today=0, open_positions=4, realised_today=0))
        self.assertIn("order value", check(self.entry(quantity=1000), lim, OPEN, price_hint=300, **ok))
        self.assertIn("lot", check(self.entry(book="futures", instrument="NIFTY29DEC26.NFO", quantity=130), lim, OPEN, lot_size=65, **ok))

    def test_protective_orders_are_never_refused(self):
        late = OPEN.replace(hour=15, minute=25)
        for kind in ("STOP", "STOP_MODIFY", "EXIT", "CANCEL_STOP"):
            intent = OrderIntent("equity", "ITC.NSE", kind, "BUY", 526 if kind != "CANCEL_STOP" else 0)
            self.assertIsNone(check(intent, Limits(), late, orders_today=999, open_positions=99, realised_today=-1e9))

    def test_limits_from_settings(self):
        self.assertEqual(Limits.from_json('{"max_daily_loss": 5000, "nope": 1}').max_daily_loss, 5000)
        self.assertEqual(Limits.from_json("not json"), Limits())


class RouterTests(unittest.TestCase):
    def setUp(self):
        from backend import paper_exits
        from backend.execution import router

        self.px, self.xr = paper_exits, router
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self._old = paper_exits.DB_PATH
        paper_exits.DB_PATH = self.path
        con = sqlite3.connect(self.path)
        con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
        con.commit()
        con.close()
        symbols._reset_for_tests()
        symbols.register("ITC.NSE", "NSE_EQ|INE154A01025")

    def tearDown(self):
        self.px.DB_PATH = self._old
        os.remove(self.path)

    def put(self, key, value):
        con = sqlite3.connect(self.path)
        con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, value))
        con.commit()
        con.close()

    def intent(self, kind="ENTRY", **kw):
        return OrderIntent("equity", "ITC.NSE", kind, kw.pop("side", "SELL"), kw.pop("quantity", 526), trade_ref="equity:7", **kw)

    def test_paper_mode_records_nothing(self):
        self.assertIsNone(self.xr.send(self.intent(), OPEN, price_hint=300))

    def test_shadow_records_entry_stop_and_a_stop_move_against_the_shadow_stop(self):
        self.put("exec_mode_equity", "shadow")
        entry = self.xr.send(self.intent(), OPEN, price_hint=300.35)
        stop = self.xr.send(self.intent("STOP", side="BUY", order_type="SL-M", trigger_price=302.3), OPEN)
        move = self.xr.send(self.intent("STOP_MODIFY", side="BUY", order_type="SL-M", trigger_price=300.0), OPEN)
        self.assertEqual([r["status"] for r in (entry, stop, move)], ["would_place"] * 3)
        self.assertEqual(json.loads(move["payload"])["order_id"], stop["shadow_order_id"])
        self.assertEqual(json.loads(entry["payload"])["tradingsymbol"], "ITC")             # Kite is the default broker
        self.assertEqual(len(self.xr.recent()), 3)

    def test_upstox_broker_and_blocked_entry(self):
        self.put("exec_mode_equity", "shadow")
        self.put("exec_broker_equity", "upstox")
        self.put("exec_limits", json.dumps({"max_daily_loss": 100}))
        con = sqlite3.connect(self.path)
        con.execute("CREATE TABLE eq_intraday_trades (id INTEGER PRIMARY KEY, status TEXT, pnl REAL, exit_ts TEXT)")
        con.execute("INSERT INTO eq_intraday_trades VALUES (1, 'closed', -500, ?)", (OPEN.isoformat(),))
        con.commit()
        con.close()
        row = self.xr.send(self.intent(), OPEN, price_hint=300)
        self.assertEqual((row["status"], row["broker"]), ("blocked", "upstox"))
        self.assertIn("daily loss", row["reason"])

    def test_live_mode_records_and_queues_a_kite_order(self):
        from backend.execution import live

        queued = []
        old = live.enqueue
        live.enqueue = queued.append                          # the Kite worker is tested in test_execution_live.py
        try:
            self.put("exec_mode_equity", "live")
            row = self.xr.send(self.intent(), OPEN, price_hint=300)
        finally:
            live.enqueue = old
        self.assertEqual((row["status"], row["live_status"]), ("would_place", "queued"))
        self.assertEqual(queued[0]["kind"], "ENTRY")
        self.assertEqual(self.xr.status_today(OPEN)["modes"]["equity"], "live")
        self.assertTrue(self.xr.status_today(OPEN)["live_available"])

    def test_upstox_book_in_live_mode_is_shadow_only(self):
        from backend.execution import live

        queued = []
        old = live.enqueue
        live.enqueue = queued.append
        try:
            self.put("exec_mode_equity", "live")
            self.put("exec_broker_equity", "upstox")
            row = self.xr.send(self.intent(), OPEN, price_hint=300)
        finally:
            live.enqueue = old
        self.assertIn("live Upstox orders aren't built yet", row["note"])
        self.assertEqual(queued, [])

if __name__ == "__main__":
    unittest.main()
