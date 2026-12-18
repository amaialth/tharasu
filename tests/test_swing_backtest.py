"""Swing backtest (backend/swing_backtest.py) on made-up daily bars: signals, fills, exits, limits and costs."""

import sqlite3
import unittest
from datetime import date, timedelta

from backend import swing_backtest as sb


def days(n, start=date(2024, 1, 1)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def series(closes, vols=None, spread=1.0, opens=None, highs=None, lows=None):
    ds = days(len(closes))
    vols = vols or [100_000] * len(closes)
    return [(ds[i], (opens or closes)[i], (highs[i] if highs else closes[i] + spread), (lows[i] if lows else closes[i] - spread),
             closes[i], vols[i]) for i in range(len(closes))]


def uptrend_then(tail, n=90, start=100.0, step=0.5):
    return [start + step * i for i in range(n)] + tail


class SignalTests(unittest.TestCase):
    def test_breakout_needs_a_new_high_and_volume(self):
        closes = uptrend_then([], 80) + [139.0] * 10 + [145.0]
        vols = [100_000] * 90 + [200_000]
        bars = series(closes, vols)
        self.assertIn(bars[-1][0], sb.signals(bars, "breakout"))
        quiet = series(closes, [100_000] * 91)
        self.assertNotIn(bars[-1][0], sb.signals(quiet, "breakout"))

    def test_pullback_needs_an_uptrend_and_a_sharp_dip(self):
        closes = uptrend_then([142.0, 140.0])                 # two down days after a steady rise, still above the 50-day average
        bars = series(closes)
        self.assertIn(bars[-1][0], sb.signals(bars, "pullback"))
        falling = series([200 - 0.5 * i for i in range(90)] + [150.0, 146.0, 143.0])
        self.assertEqual(sb.signals(falling, "pullback"), {})

    def test_rsi_and_sma(self):
        self.assertEqual(sb.sma([1, 2, 3, 4], 2), [None, 1.5, 2.5, 3.5])
        r = sb.rsi([1, 2, 3, 4, 5, 6], 2)
        self.assertEqual(r[-1], 100.0)


class SimulationTests(unittest.TestCase):
    def breakout_data(self, after):
        """A breakout signal on bar 90; `after` is a list of (open, high, low, close) for the following days."""
        closes = uptrend_then([], 80) + [139.0] * 10 + [145.0]
        vols = [100_000] * 90 + [300_000]
        bars = series(closes, vols, spread=0.5)
        ds = days(len(bars) + len(after))
        for j, (o, h, l, c) in enumerate(after):
            bars.append((ds[len(closes) + j], o, h, l, c, 100_000))
        return {"AAA": bars}

    def test_entry_at_next_open_sized_by_risk_and_target_hit(self):
        data = self.breakout_data([(146, 147, 145.5, 146.5), (147, 170, 146.8, 168)])
        cfg = sb.Config(rule="breakout", slippage=0.0, costs=False)
        (t,) = sb.simulate(data, cfg)
        self.assertEqual((t.entry, t.reason), (146.0, "target"))
        risk = t.entry - t.stop
        self.assertEqual(t.qty, int(min(2000 / risk, 100_000 / 146.0)))
        self.assertAlmostEqual(t.exit, round(t.entry + 2 * risk, 2), places=1)
        self.assertGreater(t.net, 0)

    def test_gap_below_stop_exits_at_the_open(self):
        data = self.breakout_data([(146, 146.5, 145.5, 146), (120, 121, 119, 120)])
        (t,) = sb.simulate(data, sb.Config(rule="breakout", slippage=0.0, costs=False))
        self.assertEqual((t.reason, t.exit), ("stop (gap)", 120))

    def test_day_touching_stop_and_target_counts_as_the_stop(self):
        data = self.breakout_data([(146, 146.5, 145.8, 146), (146, 190, 100, 150)])
        (t,) = sb.simulate(data, sb.Config(rule="breakout", slippage=0.0, costs=False))
        self.assertEqual(t.reason, "stop")

    def test_time_exit_after_ten_days(self):
        flat = [(146.2, 146.6, 145.9, 146.3)] * 12
        data = self.breakout_data([(146, 146.5, 145.8, 146.2)] + flat)
        (t,) = sb.simulate(data, sb.Config(rule="breakout", slippage=0.0, costs=False))
        self.assertEqual((t.reason, t.held), ("time", 10))

    def test_costs_and_slippage_reduce_net(self):
        data = self.breakout_data([(146, 147, 145.5, 146.5), (147, 170, 146.8, 168)])
        (free,) = sb.simulate(data, sb.Config(rule="breakout", slippage=0.0, costs=False))
        (paid,) = sb.simulate(data, sb.Config(rule="breakout"))
        self.assertLess(paid.net, free.net)
        self.assertLess(paid.net, paid.gross)

    def test_position_and_sector_limits(self):
        one = self.breakout_data([(146, 147, 145.5, 146.5)] * 3)["AAA"]
        data = {f"S{i}": list(one) for i in range(8)}
        cfg = sb.Config(rule="breakout", slippage=0.0, costs=False)
        self.assertEqual(len(sb.simulate(data, cfg)), 5)                         # 5 open positions at most
        same = {s: "Banks" for s in data}
        self.assertEqual(len(sb.simulate(data, cfg, sectors=same)), 2)           # 2 per sector

    def test_trailing_raises_the_stop(self):
        up = [(146 + 3 * k, 147 + 3 * k, 145.8 + 3 * k, 146.5 + 3 * k) for k in range(5)] + [(160, 160.5, 150, 151)]
        data = self.breakout_data(up)
        (t,) = sb.simulate(data, sb.Config(rule="breakout", slippage=0.0, costs=False, trailing=True, target_r=50))
        self.assertEqual(t.reason, "trailing stop")
        self.assertGreater(t.stop, t.first_stop)

    def test_summary_and_halves(self):
        rows = []
        base = uptrend_then([], 80) + [139.0] * 10
        for k in range(6):                                        # a breakout roughly every 30 days
            base += [145.0 + k] + [146.0 + k] * 29
        bars = series(base, [100_000] * len(base))
        bars = [(d, o, h, l, c, 300_000 if c in (145.0 + k for k in range(6)) else v) for d, o, h, l, c, v in bars]
        res = sb.run_rule({"AAA": bars}, "breakout")
        self.assertTrue({"full period", "first half", "second half", "exits: trailing stop", "before costs"} <= set(res))
        full = res["full period"]
        self.assertGreater(full["trades"], 0)
        self.assertGreaterEqual(res["before costs"]["net"], full["net"])
        self.assertEqual(full["long_short"]["short"], 0)
        del rows

class UsualExitTests(unittest.TestCase):
    def pullback_data(self, after):
        closes = uptrend_then([142.0, 140.0])                  # the dip that signals on the last bar
        bars = series(closes, spread=0.5)
        ds = days(len(bars) + len(after))
        for j, (o, h, l, c) in enumerate(after):
            bars.append((ds[len(closes) + j], o, h, l, c, 100_000))
        return {"AAA": bars}

    def test_pullback_sells_the_bounce_above_the_5_day_average(self):
        data = self.pullback_data([(140, 140.5, 139.5, 140), (140, 141, 139.8, 140.5), (141, 146, 140.8, 145.5)])
        cfg = sb.Config(rule="pullback", slippage=0.0, costs=False).usual()
        (t,) = sb.simulate(data, cfg)
        self.assertEqual(t.reason, "close above 5-day average")
        self.assertEqual(t.exit, 145.5)
        self.assertEqual(cfg.stop_atr, 3.0)

    def test_breakout_rides_until_a_close_below_the_10_day_low(self):
        closes = uptrend_then([], 80) + [139.0] * 10 + [145.0]
        vols = [100_000] * 90 + [300_000]
        bars = series(closes, vols, spread=0.5)
        trend = [146 + k for k in range(25)]                    # a long climb: no fixed target to cap it
        fall = [170 - 3 * k for k in range(8)]
        ds = days(len(bars) + len(trend) + len(fall))
        for j, c in enumerate(trend + fall):
            bars.append((ds[len(closes) + j], c, c + 0.3, c - 0.3, c, 100_000))
        cfg = sb.Config(rule="breakout", slippage=0.0, costs=False).usual()
        (t,) = sb.simulate({"AAA": bars}, cfg)
        self.assertEqual(t.reason, "close below 10-day low")
        self.assertGreater(t.held, 10)                          # longer than the old 10-day limit
        self.assertGreater(t.exit, t.entry)
        self.assertEqual((cfg.stop_atr, cfg.max_hold), (2.0, 60))

    def test_report_has_the_usual_exit_rows(self):
        base = uptrend_then([], 80) + [139.0] * 10
        for k in range(6):
            base += [145.0 + k] + [146.0 + k] * 29
        bars = series(base, [100_000] * len(base))
        bars = [(d, o, h, l, c, 300_000 if c in (145.0 + k for k in range(6)) else v) for d, o, h, l, c, v in bars]
        res = sb.run_rule({"AAA": bars}, "breakout")
        for name in ("usual exits: full period", "usual exits: first half", "usual exits: second half", "usual exits: before costs"):
            self.assertIn(name, res)


def engulfing_bars(prefix=None, after=()):
    """A steady rise, a 6-day fall to the 20-day low, then a bullish engulfing on the last bar (index -1 before `after`)."""
    closes = prefix or [100.0 + 0.5 * i for i in range(80)]
    top = closes[-1]
    rows = [(c, c + 0.5, c - 0.5, c) for c in closes]                     # (open, high, low, close)
    for k in range(6):                                                    # red days down to the low
        o = top - 2 * k
        rows.append((o, o + 0.2, o - 2.2, o - 2.0))
    o0, c0 = rows[-1][0], rows[-1][3]                                     # yesterday: red, body 2
    o1, c1 = c0 - 0.5, o0 + 2.0                                           # today opens below, closes above: body 4.5
    rows.append((o1, c1 + 0.2, o1 - 0.3, c1))
    rows += list(after)
    ds = days(len(rows))
    return [(ds[i], o, h, l, c, 100_000) for i, (o, h, l, c) in enumerate(rows)]


class EngulfingAndTrendFilterTests(unittest.TestCase):
    def test_engulfing_at_support_after_a_fall(self):
        bars = engulfing_bars()
        self.assertIn(bars[-1][0], sb.signals(bars, "engulfing"))
        small = bars[:-1] + [(bars[-1][0], bars[-2][4] - 0.1, bars[-2][1], bars[-2][4] - 0.2, bars[-2][1] + 0.05, 100_000)]
        self.assertNotIn(small[-1][0], sb.signals(small, "engulfing"))   # covers yesterday's body only just: not 1.5x

    def test_engulfing_far_above_support_does_not_count(self):
        bars = engulfing_bars()
        lifted = bars[:-7] + [(d, o + 20, h + 20, l + 20, c + 20, v) for d, o, h, l, c, v in bars[-7:]]
        self.assertEqual(sb.signals(lifted, "engulfing"), {})

    def test_engulfing_stop_is_the_engulfing_days_low(self):
        bars = engulfing_bars(after=[(130.0, 131.0, 129.5, 130.5)] + [(131.0, 160.0, 130.8, 150.0)])
        (t,) = sb.simulate({"AAA": bars}, sb.Config(rule="engulfing", slippage=0.0, costs=False))
        self.assertEqual(t.entry, 130.0)
        self.assertEqual(t.first_stop, round(bars[-3][3], 2))
        self.assertEqual(t.reason, "target")

    def test_200_day_filter_keeps_signals_in_long_uptrends_only(self):
        up = uptrend_then([], 260, 100.0, 0.5) + [227.0, 224.5]          # a sharp dip in a long uptrend
        bars = series(up)
        self.assertIn(bars[-1][0], sb.signals(bars, "pullback", trend200=True))
        short = series(uptrend_then([142.0, 140.0]))                       # under 200 days of history: no 200-day average
        self.assertIn(short[-1][0], sb.signals(short, "pullback"))
        self.assertEqual(sb.signals(short, "pullback", trend200=True), {})

    def test_200_day_filter_sells_when_the_50_day_falls_below_the_200_day(self):
        closes = uptrend_then([227.0, 224.5], 260, 100.0, 0.5) + [224.0 - 1.5 * k for k in range(140)]
        bars = series(closes)
        cfg = sb.Config(rule="pullback", trend200=True, max_hold=500, stop_atr=150.0, slippage=0.0, costs=False)
        (t,) = sb.simulate({"AAA": bars}, cfg)
        self.assertEqual(t.reason, "50-day below 200-day")
        s50, s200 = sb.sma(closes, 50), sb.sma(closes, 200)
        k = [b[0] for b in bars].index(t.exit_date)
        self.assertLess(s50[k], s200[k])
        self.assertGreaterEqual(s50[k - 1], s200[k - 1])

    def test_report_rows_for_the_new_rule_and_filter(self):
        bars = engulfing_bars(prefix=[100.0 + 0.5 * i for i in range(200)], after=[(199.0, 200.0, 198.5, 199.5)] * 30)
        res = sb.run_rule({"AAA": bars}, "engulfing")
        for name in ("full period", "first half", "second half", "200-day filter: full period", "200-day filter: second half"):
            self.assertIn(name, res)
        self.assertNotIn("usual exits: full period", res)                  # no customary exit of its own
        self.assertIn("engulfing", sb.RULES)


class PicksRecordTests(unittest.TestCase):
    def test_record_from_logged_paper_trades(self):
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.execute("CREATE TABLE paper_trades (id INTEGER PRIMARY KEY, pnl_5d_pct REAL, pnl_pct REAL)")
        con.executemany("INSERT INTO paper_trades VALUES (?,?,?)", [(1, 2.0, None), (2, -1.0, None), (3, None, 3.0), (4, None, None)])
        rec = sb.picks_record(con)
        self.assertEqual((rec["trades"], rec["win_rate"], rec["avg_pct"]), (3, 66.7, 1.33))
        self.assertIn("Not a replay", rec["note"])
        self.assertEqual(sb.picks_record(sqlite3.connect(":memory:"))["trades"], 0)


if __name__ == "__main__":
    unittest.main()
