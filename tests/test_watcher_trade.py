import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pandas as pd

from tests._support import IsolatedStateTestCase

DAY = "2026-12-17"


def at(h, m):
    return datetime(2026, 12, 17, h, m, tzinfo=ZoneInfo("Asia/Kolkata"))


class Base(IsolatedStateTestCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from backend import watcher, watcher_store
        self.w, self.s = watcher, watcher_store
        self.s.ensure_tables()
        self.said, self.opened, self.ids = [], [], 0
        self.price = 500.0
        self.status = "running"
        for target, fake in (("backend.market_cache.history", self._history),
                             ("backend.simulation.open_paper_trade", self._open),
                             ("backend.red_flags.tag_paper_trade", lambda *a: None)):
            p = patch(target, fake)
            p.start()
            self.addCleanup(p.stop)
        self.db.set_setting("watcher_trade", "1")

    def _history(self, symbol, period="3mo"):
        return None if self.price is None else pd.DataFrame({"Close": [self.price]})

    def _open(self, **kw):
        self.opened.append(kw)
        return {"ok": True, "trade_id": 1, "entry_price": self.price}

    def post(self, symbol, trade_date):
        self.ids += 1
        return f"task-{symbol}"

    def queue(self, *symbols):
        for i, sym in enumerate(symbols):
            self.s.enqueue(DAY, sym, "news", "order win", 100 - i)

    def finish(self, symbol, signal):
        with self.db.get_db() as conn:
            conn.execute("INSERT INTO analysis_history (task_id, ticker, trade_date, signal) VALUES (?, ?, ?, ?)",
                         (f"task-{symbol}", symbol, DAY, signal))

    def entry(self, symbol):
        return next(e for e in self.s.entries(DAY) if e["symbol"] == symbol)

    def start(self, when):
        return self.w.start_next(when, post=self.post, say=self.said.append)

    def collect(self, when):
        self.w.collect_finished(when, say=self.said.append, status=lambda task_id: self.status)


class StartTests(Base):
    def test_cutoff_cap_and_one_at_a_time(self):
        self.queue("AAA", "BBB")
        self.assertIsNone(self.start(at(15, 0)))
        self.assertEqual(self.start(at(14, 59)), "AAA")
        self.assertIsNone(self.start(at(14, 59)))
        self.finish("AAA", "HOLD")
        self.collect(at(14, 59))
        self.db.set_setting("watcher_daily_cap", "1")
        self.assertIsNone(self.start(at(14, 59)))

    def test_stale_run_fails_and_is_not_retried(self):
        self.queue("AAA")
        self.start(at(10, 0))
        self.collect(at(10, 19))
        self.assertEqual(self.entry("AAA")["state"], "running")
        self.collect(at(10, 21))
        self.assertEqual(self.entry("AAA")["state"], "failed")
        self.assertIsNone(self.start(at(10, 22)))

    def test_three_failures_stop_the_day_and_say_so_once(self):
        self.queue("AAA", "BBB", "CCC", "DDD")
        for sym in ("AAA", "BBB", "CCC"):
            self.s.update(DAY, sym, state="failed", started_at=at(9, 30).isoformat())
        self.assertIsNone(self.start(at(11, 0)))
        self.assertIsNone(self.start(at(11, 5)))
        self.assertEqual(sum("3 analyses failed" in m for m in self.said), 1)

    def test_backend_down_or_refusing_leaves_entry_queued(self):
        self.queue("AAA")

        def down(symbol, trade_date):
            raise OSError("401")
        self.assertIsNone(self.w.start_next(at(10, 0), post=down, say=self.said.append))
        self.assertIsNone(self.w.start_next(at(10, 5), post=down, say=self.said.append))
        self.assertEqual(self.entry("AAA")["state"], "queued")
        self.assertEqual(len(self.said), 1)


    def test_backend_error_fails_at_once_and_a_restart_is_not_a_model_failure(self):
        for symbol, status, state in (("AAA", "error", "failed"), ("BBB", "lost", "lost")):
            self.queue(symbol)
            self.start(at(10, 0))
            self.status = status
            self.collect(at(10, 1))
            self.assertEqual(self.entry(symbol)["state"], state)
        self.assertEqual(self.s.count_failed(DAY), 1)

    def test_unreachable_backend_after_the_timeout_is_not_a_model_failure(self):
        self.queue("AAA")
        self.start(at(10, 0))
        self.status = None
        self.collect(at(10, 5))
        self.assertEqual(self.entry("AAA")["state"], "running")
        self.collect(at(10, 30))
        self.assertEqual(self.entry("AAA")["state"], "lost")

    def test_yesterdays_result_is_never_traded(self):
        self.queue("AAA")
        self.start(at(14, 58))
        self.finish("AAA", "BUY")
        self.collect(datetime(2026, 12, 18, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata")))
        self.assertEqual((self.entry("AAA")["state"], self.opened), ("skipped", []))
        self.assertIn("earlier day", self.entry("AAA")["outcome"])

    def test_login_required_is_named(self):
        import urllib.error
        self.queue("AAA")

        def refused(symbol, trade_date):
            raise urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)
        self.w.start_next(at(10, 0), post=refused, say=self.said.append)
        self.assertIn("login", self.said[0])


class TradeTests(Base):
    def test_a_decorated_rating_is_read(self):
        for i, signal in enumerate(("BUY.", "**BUY**", "Rating: buy")):
            self.queue(f"D{i}")
            self.start(at(11, 0))
            self.finish(f"D{i}", signal)
            self.collect(at(11, 1))
            self.assertEqual(self.entry(f"D{i}")["state"], "bought", signal)

    def test_only_buy_opens_a_trade(self):
        for i, signal in enumerate(("OVERWEIGHT", "HOLD", "UNDERWEIGHT", "SELL", "", "BUY")):
            sym = f"S{i}"
            self.queue(sym)
            self.start(at(11, 0))
            self.finish(sym, signal)
            self.collect(at(11, 5))
            self.assertEqual(self.entry(sym)["state"], "bought" if signal == "BUY" else "skipped", signal)
        self.assertEqual([o["ticker"] for o in self.opened], ["S5"])
        self.assertEqual((self.opened[0]["source"], self.opened[0]["signal"]), ("agent_watcher", "BUY"))
        self.assertEqual(len(self.said), 6)
        self.assertIn("order win", self.said[-1])

    def refused(self, when, words):
        state, reason = self.w.trade("AAA", when)
        self.assertEqual(state, "skipped")
        self.assertIn(words, reason)
        self.assertEqual(self.opened, [])

    def test_trading_off(self):
        self.db.set_setting("watcher_trade", "0")
        self.refused(at(11, 0), "trading is off")

    def test_market_closed(self):
        self.refused(at(15, 31), "market closed")

    def test_kill_switch(self):
        from backend import paper_rules
        paper_rules.set_paused(True)
        self.refused(at(11, 0), "paused")

    def test_already_held(self):
        with patch("backend.paper_runner._already_open", lambda t: True):
            self.refused(at(11, 0), "already")

    def test_no_price(self):
        self.price = None
        self.refused(at(11, 0), "no price")

    def test_full_sector(self):
        with patch("backend.paper_rules.check_sector", lambda symbol, rules: "IT already has 3 open trades (limit 3)"):
            self.refused(at(11, 0), "IT already has 3")

    def test_safety_rule(self):
        self.price = 30000.0
        self.refused(at(11, 0), "per-share cap")
