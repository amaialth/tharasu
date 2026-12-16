import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

from tests._support import IsolatedStateTestCase

IST = ZoneInfo("Asia/Kolkata")


def at(h, m, day=17):
    return datetime(2026, 12, day, h, m, tzinfo=IST)


def item(url, title, hours_old=1, now=None):
    when = ((now or at(10, 0)).astimezone(timezone.utc) - timedelta(hours=hours_old)).strftime("%Y-%m-%d %H:%M")
    return {"url": url, "title": title, "summary": "", "published_at": when}


def strong(symbol, score):
    return lambda **kw: {"strong_buys": [{"ticker": symbol, "score": score}]}


NONE = lambda **kw: {"strong_buys": []}


class TickTests(IsolatedStateTestCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from backend import watcher, watcher_screen, watcher_store
        self.w, self.s, self.Down = watcher, watcher_store, watcher_screen.ScreenerDown
        self.s.ensure_tables()
        self.said, self.screened = [], []

    def yes(self, symbol):
        def screen(title, summary, universe):
            self.screened.append(title)
            return {"symbol": symbol, "reason": title}
        return screen

    def collect(self, news=(), recs=NONE, screen=None, when=None):
        return self.w.collect(when or at(10, 0), news=lambda: list(news), recs=recs,
                              screen=screen or self.yes("TCS"), say=self.said.append)

    def entry(self, symbol="TCS"):
        return next(e for e in self.s.entries("2026-12-17") if e["symbol"] == symbol)

    def test_news_and_signal_become_one_ranked_entry(self):
        self.collect([item("u1", "TCS wins order")], strong("TCS", 5.0))
        self.assertEqual((self.entry()["rank"], self.entry()["source"]), (15.0, "news+signal"))

    def test_news_alone_and_signal_alone(self):
        self.collect([item("u1", "Infosys deal")], strong("TCS", 5.0), self.yes("INFY"))
        self.assertEqual((self.entry("INFY")["rank"], self.entry("TCS")["rank"]), (1.0, 7.0))

    def test_recommender_runs_at_most_every_30_minutes(self):
        calls = []

        def recs(**kw):
            calls.append(1)
            return {"strong_buys": [{"ticker": "TCS", "score": 5.0}]}
        for when in (at(10, 0), at(10, 5), at(10, 29)):
            self.collect(recs=recs, when=when)
        self.assertEqual(len(calls), 1)
        self.collect(recs=recs, when=at(10, 31))
        self.assertEqual(len(calls), 2)

    def test_held_stock_is_not_queued(self):
        with patch("backend.paper_runner._already_open", lambda t: True):
            self.assertEqual(self.collect([item("u1", "t")], strong("TCS", 5.0)), 0)

    def test_seen_items_are_not_screened_again(self):
        self.collect([item("u1", "a")])
        self.collect([item("u1", "a")])
        self.assertEqual(self.screened, ["a"])

    def test_screener_down_keeps_item_unseen_queues_signals_and_says_once(self):
        def down(*a):
            raise self.Down("refused")
        for _ in range(2):
            self.collect([item("u1", "a")], strong("TCS", 5.0), down)
        self.assertFalse(self.s.seen("u1"))
        self.assertEqual(self.entry()["source"], "signal")
        self.assertEqual(sum("local model" in m for m in self.said), 1)

    def test_old_items_ignored_and_at_most_30_screened(self):
        news = [item("old", "old", hours_old=25)] + [item(f"u{i}", f"n{i}", hours_old=i / 10) for i in range(40)]
        self.collect(news)
        self.assertEqual(len(self.screened), 30)
        self.assertEqual(self.screened[0], "n0")
        self.assertNotIn("old", self.screened)

    def run_tick(self, when):
        calls = []
        with patch.object(self.w, "collect_finished", lambda *a, **k: calls.append("finished")), \
             patch.object(self.w, "collect", lambda *a, **k: calls.append("collect")), \
             patch.object(self.w, "morning_brief", lambda *a, **k: calls.append("brief")), \
             patch.object(self.w, "start_next", lambda *a, **k: calls.append("start")):
            self.w.tick(when)
        return calls

    def test_tick_does_nothing_off_days_off_hours_or_when_disabled(self):
        self.assertEqual(self.run_tick(at(10, 0)), [])
        self.db.set_setting("watcher_enabled", "1")
        for when in (at(10, 0, day=19), at(10, 0, day=25), at(7, 59), at(15, 46)):
            self.assertEqual(self.run_tick(when), [], when)

    def test_tick_order_and_no_start_before_open(self):
        self.db.set_setting("watcher_enabled", "1")
        self.assertEqual(self.run_tick(at(9, 0)), ["finished", "collect", "brief"])
        self.assertEqual(self.run_tick(at(9, 15)), ["finished", "collect", "brief", "start"])

    def test_morning_brief_once_a_day_in_its_window(self):
        self.s.enqueue("2026-12-17", "TCS", "news", "wins order", 1)
        for when in (at(8, 44), at(8, 45), at(9, 0), at(9, 15)):
            self.w.morning_brief(when, say=self.said.append)
        self.assertEqual(len(self.said), 1)
        self.assertIn("TCS: wins order", self.said[0])
