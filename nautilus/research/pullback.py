"""Trend pullback from a Trading with Groww video (youtube.com/watch?v=s-nNC0idizE), on daily candles, long only.
Run with the app's venv from nautilus/. The video gives no numbers for most steps; these were fixed before the first run.

  trend    "the last big pivot is a life high": the all-time high (from 2005) was made in the last 252 sessions
  setup    weekly RSI(14) of a completed week was under the threshold within the last 4 weeks
  base     no new low for 5 sessions, with a hammer, bullish engulfing or bullish harami among them
  entry    first daily close above the base's high; filled at the next open
  stop     1 ATR(14) below the base low (skipped unless 1%..15% away)
  exit     "trail": highest high since entry minus 3 ATR (chandelier), no target, at most 250 sessions
           "2R":    target twice the risk, out after 60 sessions
  flag     the video's other entry: a daily flag (as research/swing.py) inside the same trend filter
  control  every 10th session in the same trend, same stop rule from the last 5 lows, same exits
Costs 0.30% a round trip, Rs 1000 risk (at most Rs 2,00,000), one open trade per stock per rule.
Universe is today's index members, which flatters every row, the control too.
"""
import os
import datetime as dtm, json, sys
import numpy as np, pandas as pd, yfinance as yf
sys.path.insert(0, "..")
sys.path.insert(0, ".")
from backend.scanner import NIFTY_100, BSE_250
from research import swing as W

RISK, MAXN, COST = W.RISK, W.MAXN, W.COST


def prepare(d):
    d = d.copy()
    pc = d.c.shift(1)
    d["atr"] = pd.concat([d.h - d.l, (d.h - pc).abs(), (d.l - pc).abs()], axis=1).max(axis=1).ewm(alpha=1 / 14, adjust=False).mean()
    peak = d.h.cummax()
    at_peak = pd.Series(np.where(d.h >= peak, np.arange(len(d)), np.nan), index=d.index).ffill()
    d["uptrend"] = (np.arange(len(d)) - at_peak <= 252) & (np.arange(len(d)) >= 500)
    wk = d.c.resample("W-FRI").last().dropna()
    delta = wk.diff()
    up, down = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean(), (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    low4 = (100 - 100 / (1 + up / down)).rolling(4).min()
    d["wrsi"] = low4.set_axis(low4.index + pd.Timedelta(days=1)).reindex(d.index, method="ffill")   # completed weeks only
    body, prev_body = d.c - d.o, d.c.shift(1) - d.o.shift(1)
    hammer = (np.minimum(d.o, d.c) - d.l >= 2 * body.abs()) & (body.abs() > 0) & (d.h - np.maximum(d.o, d.c) <= body.abs())
    engulf = (body > 0) & (prev_body < 0) & (body > prev_body.abs())
    harami = (body > 0) & (prev_body < 0) & (d.o > d.c.shift(1)) & (d.c < d.o.shift(1))
    d["reversal"] = hammer | engulf | harami
    return d


def base_signals(d, rsi_under):
    """(signal day index, stop) pairs: the first close above a 5-session base that held its low."""
    h, l, c, atr, rev = d.h.values, d.l.values, d.c.values, d.atr.values, d.reversal.values
    up, rsi = d.uptrend.values, d.wrsi.values
    out, i = [], 30
    while i < len(d):
        lo = l[i - 25:i].min()                         # the pullback's low
        held = l[i - 5:i].min() > lo                   # not reached again in the 5 sessions before today
        if up[i] and rsi[i] < rsi_under and held and rev[i - 5:i].any() and c[i] > h[i - 5:i].max():
            out.append((i, lo - atr[i]))
            i += 5
        else:
            i += 1
    return out


def flag_signals(d):
    fired = W.signals(W.indicators(d, d.c))["flag"] & d.uptrend      # the index series only feeds a column not used here
    low5 = d.l.rolling(5).min().values
    return [(i, low5[i] - d.atr.values[i]) for i in np.flatnonzero(fired.values)]


def control_signals(d):
    fired = d.uptrend.values & (np.arange(len(d)) % 10 == 0)
    low5 = d.l.rolling(5).min().values
    return [(i, low5[i] - d.atr.values[i]) for i in np.flatnonzero(fired)]


def trades(d, signals, exit_rule):
    o, h, l, c, atr = (d[x].values for x in ("o", "h", "l", "c", "atr"))
    hold = 250 if exit_rule == "trail" else 60
    free, out = 0, []
    for i, stop in signals:
        e = i + 1
        if e < free or e >= len(d) - 1:
            continue
        entry = o[e]
        risk = entry - stop
        if not 0.01 <= risk / entry <= 0.15 or int(min(RISK // risk, MAXN // entry)) < 1:
            continue
        qty = int(min(RISK // risk, MAXN // entry))
        target = None if exit_rule == "trail" else entry + 2 * risk
        st, top, exitp = stop, entry, None
        for j in range(e, min(e + hold, len(d))):
            if l[j] <= st:
                exitp = min(st, o[j]); break
            if target and h[j] >= target:
                exitp = max(target, o[j]); break
            if exit_rule == "trail":
                top = max(top, h[j])
                st = max(st, top - 3 * atr[j])          # moves only for the next session
        if exitp is None:
            exitp = c[j]                                # time limit, or still open at the last candle
        free = j + 1
        pnl = (exitp - entry) * qty - COST * entry * qty
        out.append((d.index[e].date(), pnl, pnl / (risk * qty)))
    return out


def load(symbols):
    syms = [f"{s}.NS" for s in symbols]
    raw = yf.download(syms, start="2005-01-01", auto_adjust=True, progress=False, group_by="ticker", threads=True)
    out = {}
    for s in syms:
        if s in raw.columns.get_level_values(0):
            d = raw[s].rename(columns=str.lower).rename(columns={"open": "o", "high": "h", "low": "l", "close": "c", "volume": "v"}).dropna()
            if len(d) > 800:
                out[s] = prepare(d)
    return out


RULES = {"pullback rsi<40": lambda d: base_signals(d, 40), "pullback rsi<35": lambda d: base_signals(d, 35),
         "pullback rsi<45": lambda d: base_signals(d, 45), "flag in uptrend": flag_signals, "control (uptrend)": control_signals}
PERIODS = {"2015-20": (dtm.date(2015, 1, 1), dtm.date(2020, 12, 31)), "2021-23": (dtm.date(2021, 1, 1), dtm.date(2023, 12, 31)),
           "2024-26": (dtm.date(2024, 1, 1), dtm.date(2026, 12, 31))}

if __name__ == "__main__":
    universes = {"Nifty 100": NIFTY_100, "BSE 250 outside Nifty 100": [s for s in BSE_250 if s not in set(NIFTY_100)]}
    saved = []
    for uname, symbols in universes.items():
        data = load(symbols)
        print(f"\n{uname}: {len(data)} stocks")
        for exit_rule in ("trail", "2R"):
            for rule, make in RULES.items():
                t = [x for d in data.values() for x in trades(d, make(d), exit_rule)]
                res = {p: W.stats([x for x in t if a <= x[0] <= b]) for p, (a, b) in PERIODS.items()}
                saved.append({"universe": uname, "exit": exit_rule, "rule": rule, **res})
                print(f"{exit_rule:5s} {rule:18s} | " + " | ".join(f"{p} n={s['trades']:5d} win={s['win']} pf={s['pf']} avgR={s['avg_r']}" for p, s in res.items()), flush=True)
    json.dump(saved, open(os.path.expanduser("~/.tradingagents/research/pullback_results.json"), "w"), indent=1)
