"""The daily intraday watch list: picks from the recommender, stored for the node, built once each morning."""

import json
import unittest
from datetime import date, datetime
from unittest import mock
from zoneinfo import ZoneInfo

from backend import intraday_watchlist as wl

IST = ZoneInfo("Asia/Kolkata")
CORE = ["RELIANCE", "HDFCBANK"]


def rec(ticker, score, direction="BUY"):
    return {"ticker": ticker, "score": score, "direction": direction, "confidence": "HIGH"}


RECS = {
    "strong_buys": [rec("TATASTEEL.NS", 6.5, "STRONG BUY"), rec("RELIANCE.NS", 5.0, "STRONG BUY")],
    "buys": [rec("INFY.NS", 2.5), rec("WIPRO.NS", 2.1)],
    "sells": [rec("ZOMATO.NS", -2.4, "SELL")],
    "strong_sells": [rec("PAYTM.NS", -5.2, "STRONG SELL")],
}


class PickTests(unittest.TestCase):
    def test_ranks_by_strength_both_directions_and_skips_the_core_list(self):
        out = wl.pick(RECS, CORE, limit=10)
        self.assertEqual([p["symbol"] for p in out], ["TATASTEEL", "PAYTM", "INFY", "ZOMATO", "WIPRO"])
        self.assertEqual(out[1]["direction"], "STRONG SELL")           # a short idea is as watch-worthy as a long one
        self.assertNotIn("RELIANCE", [p["symbol"] for p in out])        # already watched

    def test_limit_keeps_the_strongest(self):
        self.assertEqual([p["symbol"] for p in wl.pick(RECS, CORE, limit=2)], ["TATASTEEL", "PAYTM"])
        self.assertEqual(wl.pick(RECS, CORE, limit=0), [])

    def test_bad_rows_and_duplicates_are_ignored(self):
        recs = {"buys": [rec("INFY.NS", 2.0), rec("INFY.NS", 1.0), {"score": 3.0}, {"ticker": None, "score": 3}, rec("BAD SYM.NS", 9)],
                "sells": [{"ticker": "SBIN.NS", "score": "x"}]}
        self.assertEqual([p["symbol"] for p in wl.pick(recs, [], limit=10)], ["INFY"])
        self.assertEqual(wl.pick({}, CORE, 5), [])


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.store = {}
        for name, fn in (("get_setting", lambda k: self.store.get(k)),
                         ("set_setting", lambda k, v: self.store.__setitem__(k, v))):
            p = mock.patch.object(wl, name, fn)
            p.start()
            self.addCleanup(p.stop)
        self.built = []
        self.calls = 0

    def build(self, day, limit=20):
        self.calls += 1
        return wl.save(day, wl.pick(RECS, CORE, limit), source="test")

    def at(self, hhmm, day="2026-12-16"):                                # a Wednesday
        h, m = map(int, hhmm.split(":"))
        d = date.fromisoformat(day)
        return datetime(d.year, d.month, d.day, h, m, tzinfo=IST)

    def test_save_then_load_only_returns_todays_list(self):
        self.build("2026-12-16")
        self.assertEqual(wl.load("2026-12-16")["symbols"][:2], ["TATASTEEL", "PAYTM"])
        self.assertIsNone(wl.load("2026-12-17"))                          # yesterday's list is never reused
        self.store["intraday_watchlist"] = "not json"
        self.assertIsNone(wl.load("2026-12-16"))

    def test_builds_once_in_the_morning_window_on_a_trading_day(self):
        kw = dict(build=self.build, is_trading_day=lambda d: True)
        self.assertEqual(wl.ensure_for_today(self.at("07:59"), **kw), "skip_too_early")
        self.assertEqual(wl.ensure_for_today(self.at("08:15"), **kw), "built")
        self.assertEqual(wl.ensure_for_today(self.at("08:30"), **kw), "skip_done")
        self.assertEqual(self.calls, 1)

    def test_too_late_or_not_a_trading_day_or_switched_off(self):
        self.assertEqual(wl.ensure_for_today(self.at("09:30"), build=self.build, is_trading_day=lambda d: True), "skip_too_late")
        self.assertEqual(wl.ensure_for_today(self.at("08:15"), build=self.build, is_trading_day=lambda d: False), "skip_not_trading_day")
        self.store["intraday_watch_enabled"] = "0"
        self.assertEqual(wl.ensure_for_today(self.at("08:15"), build=self.build, is_trading_day=lambda d: True), "skip_disabled")
        self.assertEqual(self.calls, 0)

    def test_a_failed_build_is_reported_and_retried_on_the_next_tick(self):
        def boom(day, limit=20):
            raise RuntimeError("yfinance down")
        out = wl.ensure_for_today(self.at("08:15"), build=boom, is_trading_day=lambda d: True)
        self.assertTrue(out.startswith("error"))
        self.assertEqual(wl.ensure_for_today(self.at("08:30"), build=self.build, is_trading_day=lambda d: True), "built")

    def test_saved_json_has_the_day_the_symbols_and_the_reasons(self):
        self.build("2026-12-16")
        saved = json.loads(self.store["intraday_watchlist"])
        self.assertEqual(saved["date"], "2026-12-16")
        self.assertEqual(saved["picks"][0], {"symbol": "TATASTEEL", "direction": "STRONG BUY", "score": 6.5})
        self.assertEqual(saved["source"], "test")


if __name__ == "__main__":
    unittest.main()
