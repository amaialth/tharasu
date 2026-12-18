"""Swing paper book (backend/swing_paper.py): the daily replay must trade exactly as the backtest it is testing forward."""

import random
import unittest
from datetime import date, timedelta

from backend import swing_backtest as sb
from tests._support import IsolatedStateTestCase


def random_data(n_stocks=5, n_days=700, seed=7):
    random.seed(seed)
    data = {}
    for k in range(n_stocks):
        d, p, bars = date(2023, 1, 2), 100.0 + 10 * k, []
        while len(bars) < n_days:
            if d.weekday() < 5:
                o = p * (1 + random.gauss(0, 0.008))
                c = o * (1 + random.gauss(0.0006, 0.016))
                h = max(o, c) * (1 + abs(random.gauss(0, 0.006)))
                lo = min(o, c) * (1 - abs(random.gauss(0, 0.006)))
                bars.append((d.isoformat(), o, h, lo, c, random.randint(50_000, 300_000)))
                p = c
            d += timedelta(days=1)
        data[f"S{k}"] = bars
    return data


def upto(data, day):
    return {s: [b for b in bars if b[0] <= day] for s, bars in data.items()}


class ReplayMatchesBacktestTests(unittest.TestCase):
    def test_day_by_day_replay_gives_the_backtests_trades(self):
        from backend import swing_paper as sp

        data = random_data()
        days = sorted({b[0] for bars in data.values() for b in bars})
        start = days[250]
        for rule in sp.RULES:
            cfg = sp.config(rule)
            expected = [t for t in sb.simulate(data, cfg, start=start) if t.reason != "end of data"]
            p = sp.Prepared(data, rule)
            open_, pending, closed = [], [], []
            for d in days:
                done, pending = sp.step(d, cfg, p, open_, pending, {}, enter=d >= start)
                closed += done
            got = sorted(closed, key=lambda t: (t.entry_date, t.symbol))
            self.assertGreater(len(expected), 3, rule)
            self.assertEqual([(t.symbol, t.entry_date, t.exit_date, t.reason, t.qty) for t in got],
                             [(t.symbol, t.entry_date, t.exit_date, t.reason, t.qty) for t in expected], rule)
            self.assertAlmostEqual(sum(t.net for t in got), sum(t.net for t in expected), places=2)

    def test_signals_only_use_earlier_bars(self):
        from backend import swing_paper as sp

        data = random_data(3, 600)
        days = sorted({b[0] for bars in data.values() for b in bars})
        cut = days[450]
        full, part = sp.Prepared(data, "pullback"), sp.Prepared(upto(data, cut), "pullback")
        for s in data:
            self.assertEqual({d: v for d, v in full.sigs[s].items() if d <= cut}, part.sigs[s])


class StoredBookTests(IsolatedStateTestCase, unittest.TestCase):
    def test_first_run_only_records_the_start_then_trades_from_the_next_open(self):
        from backend import swing_paper as sp
        from backend.db import get_setting

        data = random_data()
        days = sorted({b[0] for bars in data.values() for b in bars})
        first = sp.run(upto(data, days[400]))
        self.assertEqual((first["started"], first["opened"], first["closed"]), (days[400], [], []))
        self.assertEqual(get_setting(sp.LAST_KEY), days[400])
        for d in days[401:]:                                   # one run per day, as the scheduler does
            sp.run(upto(data, d))
        rows = sp.summary()
        expected = {rule: [t for t in sb.simulate(data, sp.config(rule), start=days[401])] for rule in sp.RULES}
        for rule in sp.RULES:
            closed = [t for t in expected[rule] if t.reason != "end of data"]
            self.assertEqual(rows["books"][rule]["closed"], len(closed), rule)
            self.assertEqual(rows["books"][rule]["net"], round(sum(t.net for t in closed)), rule)
            self.assertEqual(rows["books"][rule]["open"], len(expected[rule]) - len(closed), rule)

    def test_a_missed_day_is_replayed_from_the_bars_not_skipped(self):
        from backend import swing_paper as sp

        data = random_data()
        days = sorted({b[0] for bars in data.values() for b in bars})
        sp.run(upto(data, days[400]))
        for d in days[401:600:3]:                              # the job ran only every third day
            sp.run(upto(data, d))
        sp.run(upto(data, days[-1]))
        every_third = sp.summary()["books"]

        from backend.db import set_setting
        with __import__("backend.db", fromlist=["get_db"]).get_db() as c:
            c.execute(f"DELETE FROM {sp.TABLE}")
        for k in (sp.START_KEY, sp.LAST_KEY, sp.PENDING_KEY):
            set_setting(k, None)
        sp.run(upto(data, days[400]))
        for d in days[401:]:
            sp.run(upto(data, d))
        self.assertEqual(sp.summary()["books"], every_third)

    def test_switched_off_does_nothing(self):
        from backend import swing_paper as sp
        from backend.db import set_setting

        set_setting("swing_paper_enabled", "0")
        self.assertEqual(sp.run_today(), {"skipped": "switched off"})

    def test_scheduler_runs_it_once_a_day_and_retries_a_failed_fetch(self):
        from unittest.mock import patch

        from backend import paper_scheduler as ps

        day = date(2026, 12, 21)
        sent = []
        with patch.object(ps, "notify", side_effect=lambda t: sent.append(t) or True), \
                patch("backend.swing_paper.run_today", side_effect=[{"error": "no price data"},
                                                                    {"opened": ["pullback S1 10 @ 100.0"], "closed": []}]) as run:
            self.assertTrue(ps.swing_paper_step(day))          # the fetch failed: not marked done
            self.assertTrue(ps.swing_paper_step(day))          # tried again, and this time it ran
            self.assertFalse(ps.swing_paper_step(day))         # done for today
        self.assertEqual(run.call_count, 2)
        self.assertEqual(len(sent), 1)
        self.assertIn("opened pullback S1", sent[0])


if __name__ == "__main__":
    unittest.main()
