"""Sandbox mode: Upstox books send shadow orders to Upstox's sandbox. The network is mocked; nothing leaves the test."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
import urllib.error
import urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.execution import symbols, upstox_sandbox
from backend.execution.orders import OrderIntent

IST = ZoneInfo("Asia/Kolkata")
OPEN = datetime(2026, 12, 15, 10, 0, tzinfo=IST)
TOKEN = "sandbox-header.eyJleHAiOiA0MTAyNDQ0ODAwfQ.signature"      # exp in 2100


class _Resp:
    def __init__(self, body: dict, status: int = 200):
        self._raw, self.status = json.dumps(body).encode(), status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, *a):
        return self._raw


class FakeSandbox:
    """Answers like Upstox's sandbox: an order id for each place, the same id back for modify and cancel."""

    def __init__(self, reject_place: str | None = None):
        self.calls, self.n, self.reject_place = [], 0, reject_place

    def __call__(self, req, timeout):
        body = json.loads(req.data) if req.data else None
        self.calls.append({"method": req.get_method(), "url": req.full_url, "body": body,
                           "auth": req.get_header("Authorization")})
        path = urllib.parse.urlsplit(req.full_url).path
        if path == "/v2/order/place":
            if self.reject_place:
                raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(json.dumps(
                    {"status": "error", "errors": [{"errorCode": "UDAPI1026", "message": self.reject_place}]}).encode()))
            self.n += 1
            return _Resp({"status": "success", "data": {"order_id": f"SBX{self.n}"}})
        oid = body["order_id"] if body else urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)["order_id"][0]
        return _Resp({"status": "success", "data": {"order_id": oid}})


class SandboxModeTests(unittest.TestCase):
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
        self.fake = FakeSandbox()
        # Send synchronously through the fake instead of the background thread.
        self._enqueue = upstox_sandbox.enqueue
        upstox_sandbox.enqueue = lambda row_id: upstox_sandbox.process(row_id, opener=self.fake)

    def tearDown(self):
        upstox_sandbox.enqueue = self._enqueue
        self.px.DB_PATH = self._old
        os.remove(self.path)

    def put(self, key, value):
        con = sqlite3.connect(self.path)
        con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, value))
        con.commit()
        con.close()

    def row(self, row_id):
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        r = dict(con.execute("SELECT * FROM shadow_orders WHERE id=?", (row_id,)).fetchone())
        con.close()
        return r

    def intent(self, kind="ENTRY", **kw):
        return OrderIntent("equity", "ITC.NSE", kind, kw.pop("side", "SELL"), kw.pop("quantity", 526), trade_ref="equity:7", **kw)

    def upstox_sandbox_book(self):
        self.put("exec_mode_equity", "sandbox")
        self.put("exec_broker_equity", "upstox")
        self.put(upstox_sandbox.TOKEN_KEY, TOKEN)

    def test_entry_stop_move_and_cancel_reach_the_sandbox_in_order(self):
        self.upstox_sandbox_book()
        entry = self.xr.send(self.intent(), OPEN, price_hint=300.35)
        stop = self.xr.send(self.intent("STOP", side="BUY", order_type="SL-M", trigger_price=302.3), OPEN)
        move = self.xr.send(self.intent("STOP_MODIFY", side="BUY", order_type="SL-M", trigger_price=300.0), OPEN)
        cancel = self.xr.send(self.intent("CANCEL_STOP", side="BUY", quantity=0), OPEN)

        rows = [self.row(r["id"]) for r in (entry, stop, move, cancel)]
        self.assertEqual([r["sandbox_status"] for r in rows], ["accepted"] * 4)
        self.assertEqual([r["sandbox_order_id"] for r in rows], ["SBX1", "SBX2", "SBX2", "SBX2"])
        self.assertEqual([c["method"] for c in self.fake.calls], ["POST", "POST", "PUT", "DELETE"])
        # The move and cancel use the sandbox's id for the stop, not the shadow id.
        self.assertEqual(self.fake.calls[2]["body"]["order_id"], "SBX2")
        self.assertIn("order_id=SBX2", self.fake.calls[3]["url"])
        self.assertEqual(self.fake.calls[0]["body"]["instrument_token"], "NSE_EQ|INE154A01025")
        self.assertNotIn("call", self.fake.calls[0]["body"])

    def test_every_request_goes_to_the_sandbox_host_only(self):
        self.upstox_sandbox_book()
        self.xr.send(self.intent(), OPEN, price_hint=300)
        self.xr.send(self.intent("STOP", side="BUY", order_type="SL-M", trigger_price=302.3), OPEN)
        for call in self.fake.calls:
            self.assertTrue(call["url"].startswith("https://api-sandbox.upstox.com/v2/order/"), call["url"])
            self.assertEqual(call["auth"], f"Bearer {TOKEN}")
        with self.assertRaises(ValueError):
            upstox_sandbox.send("POST", "https://api.upstox.com/v2/order/place", {}, TOKEN, opener=self.fake)

    def test_rejection_is_recorded_with_upstoxs_reason(self):
        self.upstox_sandbox_book()
        self.fake.reject_place = "Invalid instrument key"
        row = self.xr.send(self.intent(), OPEN, price_hint=300)
        saved = self.row(row["id"])
        self.assertEqual(saved["status"], "would_place")
        self.assertEqual(saved["sandbox_status"], "rejected")
        self.assertIn("UDAPI1026 Invalid instrument key", saved["sandbox_message"])

    def test_move_without_an_accepted_stop_is_not_sent(self):
        self.upstox_sandbox_book()
        move = self.xr.send(self.intent("STOP_MODIFY", side="BUY", order_type="SL-M", trigger_price=300.0), OPEN)
        self.assertEqual(self.row(move["id"])["sandbox_status"], "not_sent")
        self.assertEqual(self.fake.calls, [])

    def test_no_token_records_not_sent(self):
        self.put("exec_mode_equity", "sandbox")
        self.put("exec_broker_equity", "upstox")
        row = self.xr.send(self.intent(), OPEN, price_hint=300)
        saved = self.row(row["id"])
        self.assertEqual((saved["sandbox_status"], saved["sandbox_message"]), ("not_sent", "no sandbox token saved"))
        self.assertEqual(self.fake.calls, [])

    def test_kite_book_in_sandbox_mode_is_shadow_only(self):
        self.put("exec_mode_equity", "sandbox")
        self.put(upstox_sandbox.TOKEN_KEY, TOKEN)
        row = self.xr.send(self.intent(), OPEN, price_hint=300)
        self.assertIn("Kite has no sandbox", row["note"])
        self.assertIsNone(self.row(row["id"])["sandbox_status"])
        self.assertEqual(self.fake.calls, [])

    def test_blocked_entry_is_not_sent(self):
        self.upstox_sandbox_book()
        self.put("exec_limits", json.dumps({"max_orders_per_day": 0}))
        row = self.xr.send(self.intent(), OPEN, price_hint=300)
        self.assertEqual(row["status"], "blocked")
        self.assertEqual(self.fake.calls, [])

    def test_sandbox_is_a_mode_and_the_token_is_never_returned(self):
        self.upstox_sandbox_book()
        st = self.xr.status_today(OPEN)
        self.assertEqual(st["modes"]["equity"], "sandbox")
        self.assertTrue(st["sandbox_token"]["configured"])
        self.assertNotIn(TOKEN, json.dumps(st))
        self.assertEqual(st["sandbox_token"]["expires"], "2100-01-01")

    def test_background_thread_sends_without_blocking_the_caller(self):
        self.upstox_sandbox_book()
        upstox_sandbox.enqueue = self._enqueue                     # the real background sender
        old = upstox_sandbox.urllib.request.urlopen
        upstox_sandbox.urllib.request.urlopen = self.fake
        try:
            row = self.xr.send(self.intent(), OPEN, price_hint=300)
            self.assertEqual(row["sandbox_status"], "queued")      # the caller returns before the request
            upstox_sandbox._QUEUE.join()
        finally:
            upstox_sandbox.urllib.request.urlopen = old
        self.assertEqual(self.row(row["id"])["sandbox_status"], "accepted")

    def test_token_checks(self):
        with self.assertRaises(upstox_sandbox.SandboxConfigError):
            upstox_sandbox.save_token("short")
        self.put(upstox_sandbox.LIVE_TOKEN_KEY, TOKEN)
        with self.assertRaises(upstox_sandbox.SandboxConfigError):
            upstox_sandbox.save_token(TOKEN)                  # the market-data token is refused
        self.assertFalse(upstox_sandbox.token_status()["configured"])

if __name__ == "__main__":
    unittest.main()
