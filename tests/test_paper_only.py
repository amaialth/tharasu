"""Tharasu is a paper trading app. These checks fail if code that could place a real order is added."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ("backend", "tradingagents", "nautilus/india_nt", "cli")
# Records what an order would look like, and Upstox's sandbox, which is not a trading account.
ALLOWED = {"backend/execution/payloads.py", "backend/execution/upstox_sandbox.py"}
ORDER_CALLS = re.compile(
    r"\.(place|modify|cancel|exit)_(gtt|order|smart_order)\w*\("     # broker SDKs
    r"|/orders/|/order/|/gtt/"                                       # broker REST paths
    r"|api-hft\.upstox\.com", re.IGNORECASE)


class PaperOnlyTests(unittest.TestCase):
    def test_no_code_calls_a_brokers_order_api(self):
        files = [p for folder in FOLDERS for p in (ROOT / folder).rglob("*.py")]
        self.assertGreater(len(files), 100)                    # the folders are really being read
        found = [f"{p.relative_to(ROOT)}:{n}: {line.strip()}"
                 for p in files if p.relative_to(ROOT).as_posix() not in ALLOWED
                 for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if ORDER_CALLS.search(line)]
        self.assertEqual(found, [])

    def test_the_check_would_catch_a_real_order(self):
        for line in ("kite.place_order(variety='regular')", "groww.place_smart_order(x)", 'self._call("POST", f"/orders/{variety}", p)',
                     '"https://api-hft.upstox.com/v3/order/place"'):
            self.assertTrue(ORDER_CALLS.search(line), line)

    def test_the_sandbox_sender_refuses_other_addresses(self):
        from backend.execution import payloads, upstox_sandbox

        self.assertEqual(upstox_sandbox.SANDBOX_HOST, "https://api-sandbox.upstox.com")
        with self.assertRaises(ValueError):
            upstox_sandbox.send("POST", "https://api.upstox.com/v2/order/place", {}, "token", opener=self.fail)
        source = Path(payloads.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(source, r"import (urllib|requests|httpx|http)")   # builds requests, can't send them

    def test_there_is_no_live_mode(self):
        from fastapi import HTTPException

        from backend.execution import router
        from backend.routers import execution

        self.assertEqual(router.MODES, ("paper", "shadow", "sandbox"))
        with self.assertRaises(HTTPException):
            execution.set_mode(execution.ModeUpdate(book="equity", mode="live"))


if __name__ == "__main__":
    unittest.main()
