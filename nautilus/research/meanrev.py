"""Intraday mean reversion: fade a close outside the 5-minute Bollinger band. Same candles, costs, sizing, split and fill model as
research/screen.py (first half, then second half). Rules below were fixed before the first run; every configuration is listed.

  band     20 bars of 5-minute closes within the day (at least 12, so the first signal is about 10:15), k standard deviations
  entry    "outside": the bar closes beyond the band. "back": the previous bar did and this one closes back inside.
  stop     1 x 5-minute ATR(14) beyond the extreme of the signal bar ("back": of the last two bars)
  target   "mean": the middle band at the signal. "1R": one times the risk.
  regime   "range": only when the day's efficiency ratio (net move / total bar-to-bar movement) is under 0.25.
"""
import os
import datetime as dtm, itertools, json, sys
from datetime import time as T
import numpy as np, pandas as pd
sys.path.insert(0, ".")
from research import screen as S

MAX_ER = 0.25


def prep(data):
    """Per stock-day: the 1-minute candles and 5-minute bars with their indicators (each uses only bars up to its own)."""
    days = []
    for df in data.values():
        for dt, day in df.groupby(df.index.date):
            if len(day) < 200:
                continue
            b = S.five(day)
            roll = b.c.rolling(20, min_periods=12)
            b["mid"], b["sd"] = roll.mean(), roll.std(ddof=0)
            pc = b.c.shift(1)
            b["atr"] = pd.concat([b.h - b.l, (b.h - pc).abs(), (b.l - pc).abs()], axis=1).max(axis=1).rolling(14, min_periods=6).mean()
            b["er"] = (b.c - b.c.iloc[0]).abs() / b.c.diff().abs().cumsum()
            days.append((dt, day, b))
    return days


def signal(b, k, entry, regime):
    """First (entry_time, side, stop, mid) of the day, or None."""
    up, lo_ = (b["mid"] + k * b.sd).values, (b["mid"] - k * b.sd).values
    c, h, low, mid, atr, er = (b[x].values for x in ("c", "h", "l", "mid", "atr", "er"))
    for i in range(1, len(b)):
        tc = b.index[i] + pd.Timedelta(minutes=5)
        if tc.time() > T(14, 30) or np.isnan(up[i]) or np.isnan(atr[i]):
            continue
        if regime == "range" and not er[i] < MAX_ER:
            continue
        if entry == "outside":
            side = 1 if c[i] < lo_[i] else -1 if c[i] > up[i] else 0
            first = i
        else:
            side = 1 if c[i - 1] < lo_[i - 1] and c[i] >= lo_[i] else -1 if c[i - 1] > up[i - 1] and c[i] <= up[i] else 0
            first = i - 1
        if side:
            stop = low[first:i + 1].min() - atr[i] if side == 1 else h[first:i + 1].max() + atr[i]
            return tc, side, stop, mid[i]
    return None


def backtest(days, k, entry, target, regime, d0, d1):
    pnls, reasons = [], {}
    for dt, day, b in days:
        if not d0 <= dt <= d1:
            continue
        s = signal(b, k, entry, regime)
        if not s:
            continue
        tc, side, stop, mid = s
        after = day[day.index >= tc]
        if len(after) < 2:
            continue
        px = after.o.iloc[0] * (1 + side * S.HALF)
        risk = abs(px - stop)
        if (px - stop) * side <= 0:                      # gapped through the stop before the fill
            continue
        rr = 1.0 if target == "1R" else (mid - px) * side / risk
        if rr <= 0:                                      # already back at the mean: nothing left to trade
            continue
        r = S.run_trade(day, tc, side, stop, rr, 0)
        if r:
            pnls.append(r[0]); reasons[r[1]] = reasons.get(r[1], 0) + 1
    a = np.array(pnls)
    if not len(a):
        return {"trades": 0, "net": 0, "pf": None, "win": None}
    gp, gl = a[a > 0].sum(), -a[a < 0].sum()
    return {"trades": int(len(a)), "net": round(float(a.sum())), "win": round(100 * float((a > 0).mean()), 1),
            "pf": round(float(gp / gl), 2) if gl else None, "avg": round(float(a.mean()), 1), "exits": reasons}


if __name__ == "__main__":
    days = prep(S.load())
    start, mid, end = dtm.date(2026, 6, 1), dtm.date(2026, 9, 7), dtm.date(2026, 12, 11)
    costs = (S.FEE, S.HALF)
    rows = []
    for k, entry, target, regime in itertools.product((2.0, 2.5), ("outside", "back"), ("mean", "1R"), ("any", "range")):
        res = {}
        for name, d0, d1 in (("h1", start, mid), ("h2", mid + dtm.timedelta(days=1), end)):
            S.FEE, S.HALF = costs
            res[name] = backtest(days, k, entry, target, regime, d0, d1)
            S.FEE, S.HALF = 0.0, 0.0                     # the same rules with no costs: is there any edge at all?
            res[name + "_gross"] = backtest(days, k, entry, target, regime, d0, d1)
        rows.append({"k": k, "entry": entry, "target": target, "regime": regime, **res})
        print(f"k={k} {entry:7s} {target:4s} {regime:5s} | "
              + " | ".join(f"{h} n={res[h]['trades']:4d} win={res[h]['win']} net={res[h]['net']:8d} pf={res[h]['pf']} (no costs {res[h + '_gross']['pf']})"
                           for h in ("h1", "h2")), flush=True)
    S.FEE, S.HALF = costs
    json.dump(rows, open(os.path.expanduser("~/.tradingagents/research/meanrev_results.json"), "w"), indent=1)
