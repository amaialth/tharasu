"""Swing ideas on daily candles, long only (delivery cannot be shorted overnight). Run with the app's venv (needs yfinance).
Rules were fixed before the first run; every rule is listed, with random-day entries through the same exits as the baseline.

  fills    entry at the next day's open; stop checked before target; a gap through either fills at the open; out after 20 days
  exits    stop = lowest low of the signal day and the 4 before it (skipped unless 1%..12% away), target 2R
  costs    0.30% a round trip (delivery taxes, fees and slippage, approximate)
  size     Rs 1000 risk / stop distance, at most Rs 2,00,000; one open trade per stock per rule
Universe is TODAY's Nifty 100, so stocks that fell out are missing (survivorship flatters every row, the baseline too).
"""
import os
import datetime as dtm, json, sys
import numpy as np, pandas as pd, yfinance as yf
sys.path.insert(0, "..")
from backend.scanner import NIFTY_100

COST, RISK, MAXN, HOLD = 0.003, 1000.0, 200000.0, 20


def indicators(d, index):
    d = d.copy()
    for n in (20, 50, 200):
        d[f"s{n}"] = d.c.rolling(n).mean()
    delta = d.c.diff()
    up, down = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean(), (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    d["rsi"] = 100 - 100 / (1 + up / down)
    d["green"] = d.c > d.o
    body = (d.c - d.o).abs()
    hammer = (np.minimum(d.o, d.c) - d.l >= 2 * body) & (body > 0) & (d.h - np.maximum(d.o, d.c) <= body)
    engulf = d.green & (d.c.shift(1) < d.o.shift(1)) & (body > (d.c.shift(1) - d.o.shift(1)).abs())
    d["candle"] = hammer | engulf
    d["rs"] = d.c.pct_change(60) - index.reindex(d.index).ffill().pct_change(60)
    w = d.c.resample("W-FRI").last()
    stretched = w < w.rolling(20).mean() - 2 * w.rolling(20).std(ddof=0)
    # usable only from the Monday after the week closed
    d["stretched"] = stretched.rolling(3).max().set_axis(w.index + pd.Timedelta(days=1)).reindex(d.index, method="ffill").fillna(0).astype(bool)
    return d


def signals(d):
    """name -> boolean Series: the rule fired at that day's close."""
    c, h, l = d.c, d.h, d.l
    out = {}
    up = (c > d.s50) & (d.s50 > d.s200)
    out["ma_pullback"] = up & (l <= d.s20) & (c > d.s20) & d.green & (c > c.shift(1))
    out["ma_cross_20_50"] = (d.s20 > d.s50) & (d.s20.shift(1) <= d.s50.shift(1))

    ceiling = h.rolling(20).max().shift(1)
    broke = c > ceiling
    retest = pd.Series(False, index=d.index)
    for i in np.flatnonzero(broke.values):
        lvl = ceiling.iat[i]
        for j in range(i + 2, min(i + 11, len(d))):
            if c.iat[j] < lvl * 0.97:
                break
            if l.iat[j] <= lvl * 1.01 and c.iat[j] > lvl and d.green.iat[j]:
                retest.iat[j] = True
                break
    out["breakout_retest"] = retest

    support = l.rolling(60).min().shift(5)
    out["support_bounce"] = (l <= support * 1.01) & (c > support) & d.green

    top = h.rolling(60).max()
    base = l.rolling(60).min()
    retr = (top - l) / (top - base)
    out["fib_pullback"] = (c > d.s200) & retr.between(0.382, 0.618) & d.candle

    prior_low = l.shift(5).rolling(25).min()
    prior_rsi = pd.Series([d.rsi.iloc[i - 29 + int(np.argmin(l.values[i - 29:i - 4]))] if i >= 29 else np.nan
                           for i in range(len(d))], index=d.index)
    diverged = (l < prior_low) & (d.rsi > prior_rsi) & (d.rsi < 40)
    out["rsi_divergence"] = (diverged.shift(1).rolling(3).max() == 1) & d.green & (c > h.shift(1))

    flag = pd.Series(False, index=d.index)
    for n in (3, 4, 5, 6, 7, 8):                       # flag length in days, between the pole and today
        pole_hi, pole_lo = h.shift(n + 1).rolling(10).max(), l.shift(n + 1).rolling(10).min()
        flag_hi, flag_lo = h.shift(1).rolling(n).max(), l.shift(1).rolling(n).min()
        flag |= (pole_hi / pole_lo >= 1.08) & (c.shift(n + 1) > c.shift(n + 11)) & (flag_hi <= pole_hi) \
            & (flag_lo >= pole_hi - 0.5 * (pole_hi - pole_lo)) & (c > flag_hi)
    out["flag"] = flag

    gap = (d.o >= c.shift(1) * 1.04) & (d.v >= 2 * d.v.rolling(50).mean().shift(1)) & (c > c.shift(1))
    catalyst = pd.Series(False, index=d.index)
    for i in np.flatnonzero(gap.values):
        for j in range(i + 6, min(i + 21, len(d))):
            if l.iloc[i + 1:j + 1].min() < l.iat[i]:
                break
            if c.iat[j] > h.iloc[i + 1:j].max() and d.rs.iat[j] > 0:
                catalyst.iat[j] = True
                break
    out["gap_base_rs"] = catalyst

    out["weekly_stretch_reversal"] = d.stretched & (c > h.shift(1).rolling(5).max())

    out["baseline_any_day"] = pd.Series(np.arange(len(d)) % 10 == 0, index=d.index)
    out["baseline_uptrend_day"] = up & out["baseline_any_day"]
    return out


def trades(d, fired):
    """(entry date, pnl rupees, R) for each signal taken, one at a time."""
    o, h, l, c = (d[x].values for x in "ohlc")
    low5 = d.l.rolling(5).min().values
    free, out = 0, []
    for i in np.flatnonzero(fired.values):
        e = i + 1
        if e < free or i < 200 or e + HOLD >= len(d):
            continue
        entry, stop = o[e], low5[i]
        risk = entry - stop
        if not 0.01 <= risk / entry <= 0.12:
            continue
        qty = int(min(RISK // risk, MAXN // entry))
        if qty < 1:
            continue
        target = entry + 2 * risk
        for j in range(e, e + HOLD):
            if j > e and (o[j] <= stop or o[j] >= target):
                exitp = o[j]; break
            if l[j] <= stop:
                exitp = stop; break
            if h[j] >= target:
                exitp = target; break
        else:
            j, exitp = e + HOLD - 1, c[e + HOLD - 1]
        free = j + 1
        pnl = (exitp - entry) * qty - COST * entry * qty
        out.append((d.index[e].date(), pnl, pnl / (risk * qty)))
    return out


def stats(rows):
    if not rows:
        return {"trades": 0, "net": 0, "pf": None, "win": None, "avg_r": None}
    a, r = np.array([x[1] for x in rows]), np.array([x[2] for x in rows])
    gp, gl = a[a > 0].sum(), -a[a < 0].sum()
    return {"trades": len(a), "net": round(float(a.sum())), "win": round(100 * float((a > 0).mean()), 1),
            "pf": round(float(gp / gl), 2) if gl else None, "avg_r": round(float(r.mean()), 3)}


def load():
    syms = [f"{s}.NS" for s in NIFTY_100]
    raw = yf.download(syms + ["^NSEI"], start="2020-01-01", auto_adjust=True, progress=False, group_by="ticker", threads=True)
    frame = lambda s: raw[s].rename(columns=str.lower).rename(columns={"open": "o", "high": "h", "low": "l", "close": "c", "volume": "v"}).dropna()
    index = frame("^NSEI").c
    return {s: indicators(frame(s), index) for s in syms if s in raw.columns.get_level_values(0) and len(frame(s)) > 300}


if __name__ == "__main__":
    data = load()
    print(f"{len(data)} stocks, {min(d.index[0] for d in data.values()).date()} to {max(d.index[-1] for d in data.values()).date()}")
    start, mid = dtm.date(2021, 1, 1), dtm.date(2023, 12, 31)
    every = {}
    for d in data.values():
        for name, fired in signals(d).items():
            every.setdefault(name, []).extend(trades(d, fired))
    rows = []
    for name, t in every.items():
        h1, h2 = stats([x for x in t if start <= x[0] <= mid]), stats([x for x in t if x[0] > mid])
        years = {y: stats([x for x in t if x[0].year == y])["avg_r"] for y in range(2021, 2027)}
        rows.append({"rule": name, "h1": h1, "h2": h2, "avg_r_by_year": years})
        print(f"{name:24s} | " + " | ".join(f"n={s['trades']:5d} win={s['win']} pf={s['pf']} avgR={s['avg_r']} net={s['net']:8d}" for s in (h1, h2))
              + " | yearly avgR " + " ".join(f"{v}" for v in years.values()), flush=True)
    json.dump(rows, open(os.path.expanduser("~/.tradingagents/research/swing_results.json"), "w"), indent=1)
