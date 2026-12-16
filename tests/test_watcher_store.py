import unittest

from tests._support import IsolatedStateTestCase


class WatcherStoreTests(IsolatedStateTestCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from backend import watcher_store
        self.s = watcher_store
        self.s.ensure_tables()

    def test_one_entry_per_stock_per_day(self):
        self.assertTrue(self.s.enqueue("2026-12-17", "TCS", "news", "order win", 1.0))
        self.assertFalse(self.s.enqueue("2026-12-17", "TCS", "signal", "STRONG BUY", 9.0))
        self.assertEqual(len(self.s.entries("2026-12-17")), 1)
        self.assertTrue(self.s.enqueue("2026-12-18", "TCS", "news", "x", 1.0))

    def test_next_is_highest_rank_then_oldest(self):
        for sym, rank in (("AAA", 1), ("BBB", 5), ("CCC", 5)):
            self.s.enqueue("d", sym, "news", "r", rank)
        self.assertEqual(self.s.next_queued("d")["symbol"], "BBB")

    def test_second_source_raises_rank_of_a_queued_entry_only(self):
        self.s.enqueue("d", "TCS", "news", "r", 1.0)
        self.s.enqueue("d", "TCS", "signal", "r2", 9.0)
        self.assertEqual(self.s.entries("d")[0]["rank"], 9.0)
        self.s.update("d", "TCS", state="running")
        self.s.enqueue("d", "TCS", "signal", "r3", 20.0)
        self.assertEqual(self.s.entries("d")[0]["rank"], 9.0)

    def test_counts_and_running(self):
        self.s.enqueue("d", "AAA", "news", "r", 1)
        self.s.enqueue("d", "BBB", "news", "r", 1)
        self.s.update("d", "AAA", state="failed", started_at="t")
        self.s.update("d", "BBB", state="running", started_at="t")
        self.assertEqual((self.s.count_started("d"), self.s.count_failed("d")), (2, 1))
        self.assertEqual(self.s.running()["symbol"], "BBB")

    def test_seen(self):
        self.assertFalse(self.s.seen("u"))
        self.s.mark_seen("u")
        self.s.mark_seen("u")
        self.assertTrue(self.s.seen("u"))
