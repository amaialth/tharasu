"""The day-trader skills (.claude/skills) on the Indian market.

The clock is IST (UTC+5:30, no daylight time), the session is 9:15 to 15:30,
day trades are flat by 15:15, new entries stop at 14:50, and closed days come
from the NSE holiday list. Symbols keep their .NS suffix.
"""

import datetime as dt
import importlib.util
import os
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".claude", "skills")

# .claude/ is git-ignored, so a fresh clone (CI) does not have these skills: skip there rather than fail to import.
if not os.path.isdir(ROOT):
    raise unittest.SkipTest("the local day-trader skills (.claude/skills) are not installed")


def load(folder, name):
    path = os.path.join(ROOT, folder, name + ".py")
    spec = importlib.util.spec_from_file_location("india_" + name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


entry = load("trader-entry", "entry")
exit_ = load("trader-exit", "exit")
alerts = load("trader-alerts", "alerts")
scan = load("trader-scanner", "scan")
timemachine = load("trader-timemachine", "timemachine")


class Clock(unittest.TestCase):
    def test_india_is_plus_five_thirty_all_year(self):
        for mod in (entry, exit_, alerts, scan, timemachine):
            with self.subTest(mod=mod.__name__):
                self.assertEqual(mod.ist_offset(dt.datetime(2026, 1, 15)), 5.5)
                self.assertEqual(mod.ist_offset(dt.datetime(2026, 7, 15)), 5.5)

    def test_round_trip_through_utc(self):
        local = dt.datetime(2026, 12, 1, 9, 15)
        utc = entry.ist_to_utc(local)
        self.assertEqual(utc, dt.datetime(2026, 12, 1, 3, 45))
        self.assertEqual(entry.to_ist(utc), local)


class Session(unittest.TestCase):
    def test_open_and_close(self):
        day = dt.date(2026, 12, 1)  # a Tuesday
        for mod in (entry, exit_, alerts, scan):
            with self.subTest(mod=mod.__name__):
                self.assertEqual(mod.session(day), (dt.time(9, 15), dt.time(15, 30)))

    def test_nse_holiday_and_weekend_are_closed(self):
        self.assertIsNone(entry.session(dt.date(2026, 1, 26)))  # Republic Day
        self.assertIsNone(entry.session(dt.date(2026, 12, 5)))  # Saturday

    def test_no_early_close_days(self):
        self.assertEqual(entry.EARLY_CLOSE, {})
        self.assertEqual(alerts.EARLY_CLOSE, {})

    def test_holiday_list_is_the_2026_nse_list(self):
        self.assertEqual(len(entry.NSE_HOLIDAYS), 16)
        self.assertEqual(entry.NSE_HOLIDAYS["2026-10-20"], "Dussehra")
        self.assertEqual(entry.CALENDAR_YEARS, (2026,))


class Limits(unittest.TestCase):
    def test_flat_by_is_1515(self):
        self.assertEqual(exit_.DEFAULTS["flat_by"], "15:15")

    def test_entries_stop_at_1450_and_open_at_0945(self):
        self.assertEqual(entry.DEFAULTS["no_entries_after"], "14:50")
        self.assertEqual(entry.DEFAULTS["no_entries_before"], "09:45")

    def test_time_machine_replays_the_75_bars_of_the_session(self):
        self.assertEqual(timemachine.SESSION_BARS, 75)  # 9:15 to 15:30 in 5-minute bars


class Symbols(unittest.TestCase):
    def test_universe_download_refuses_for_nse(self):
        with self.assertRaises(scan.ScanError):
            scan.cmd_universe(type("A", (), {"offline": None, "pause": 0, "out": "x"})())


class Money(unittest.TestCase):
    def test_limits_are_named_in_inr(self):
        import json
        path = os.path.join(ROOT, "trader-budget", "config.example.json")
        with open(path, encoding="utf-8") as fh:
            cfg = json.load(fh)
        for key in ("max_order_inr", "min_order_inr", "max_loss_per_trade_inr", "max_daily_loss_inr"):
            self.assertIn(key, cfg)
        self.assertFalse([k for k in cfg if k.endswith("_usd")])

    def test_amounts_print_in_rupees(self):
        budget = load("trader-budget", "size")
        self.assertTrue(budget.money(1234.5).startswith("Rs."))
        self.assertNotIn("$", budget.money(1234.5))


if __name__ == "__main__":
    unittest.main()
