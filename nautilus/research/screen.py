"""Fast vectorised screen of intraday equity setups on cached Upstox 1-minute candles (paper research only).

Purpose: reject ideas cheaply before spending Nautilus runs. Tune on the FIRST half of the period, then report the SECOND half
untouched. Every configuration tried is listed, because trying many and quoting the best is how backtests lie.

Model: signals on 5-minute bars, entry at the next 1-minute open, exits on 1-minute highs/lows (stop first if both touch in one bar),
square-off 15:15. Cost per round trip = 2 x 0.027% fees + 2 x 0.015% half-spread = 0.084% of notional. Size = Rs 1000 risk / stop distance,
max Rs 2,00,000 per position. One trade per stock per day. No max-open-positions cap (Nautilus caps at 3), so totals are not comparable
with the Nautilus equity result, only the variants against each other.
"""
from __future__ import annotations
import os
import glob, itertools, json, sys
from datetime import time as T
import numpy as np, pandas as pd

CAND = os.path.expanduser("~/.tradingagents/cache/candles/NSE_EQ_*_1m.csv")
FEE, HALF = 0.00027, 0.00015
RISK, MAXN = 1000.0, 200000.0

def load():
    out = {}
    for f in sorted(glob.glob(CAND)):
        df = pd.read_csv(f, header=None, names=["ts","o","h","l","c","v"])
        df["ts"] = pd.to_datetime(df["ts"], utc=True).dt.tz_convert("Asia/Kolkata")
        df = df.set_index("ts").sort_index()
        out[f.split("NSE_EQ_")[1][:12]] = df
    return out

def vwap(day):
    tp = (day.h + day.l + day.c) / 3
    return (tp * day.v).cumsum() / day.v.cumsum().replace(0, np.nan)

def five(day):
    b = day.resample("5min", origin=day.index[0].normalize() + pd.Timedelta(hours=9, minutes=15), label="left", closed="left").agg(
        {"o": "first", "h": "max", "l": "min", "c": "last", "v": "sum"}).dropna()
    b["vwap"] = vwap(day).resample("5min", origin=day.index[0].normalize() + pd.Timedelta(hours=9, minutes=15), label="left", closed="left").last().reindex(b.index)
    b["volr"] = b.v / b.v.rolling(12, min_periods=4).mean().shift(1)
    return b

def signal(kind, p, day, b, prev_close):
    """first (entry_time, side, stop) for the day, or None. entry_time = close of the signal 5-minute bar."""
    for i in range(len(b)):
        t0 = b.index[i]; tc = t0 + pd.Timedelta(minutes=5)
        if tc.time() <= T(9, 30) or tc.time() > T(14, 30): continue
        row = b.iloc[i]
        orb = b[b.index.time < T(9, 30)]
        hi, lo = orb.h.max(), orb.l.min()
        if kind == "orb":
            if row.c > hi: side, stop = 1, lo
            elif row.c < lo: side, stop = -1, hi
            else: continue
        elif kind == "orb_filt":
            rng = (hi - lo) / row.c
            if rng > p["maxrng"] or (row.volr or 0) < p["vol"]: continue
            if row.c > hi and row.c > row.vwap: side, stop = 1, lo
            elif row.c < lo and row.c < row.vwap: side, stop = -1, hi
            else: continue
            if p["trend"] and ((side == 1) != (row.c > prev_close)): continue
        elif kind == "vwap":
            if tc.time() < T(9, 45) or i < 3: continue
            pr = b.iloc[i - 1]
            if (row.volr or 0) < p["vol"]: continue
            lows = b.l.iloc[max(0, i - 6):i + 1].min(); highs = b.h.iloc[max(0, i - 6):i + 1].max()
            if pr.c <= pr.vwap and row.c > row.vwap: side, stop = 1, lows
            elif pr.c >= pr.vwap and row.c < row.vwap: side, stop = -1, highs
            else: continue
            if p["trend"] and ((side == 1) != (row.c > prev_close)): continue
        else: raise ValueError(kind)
        return tc, side, stop
    return None

def run_trade(day, tc, side, stop, rr, trail):
    after = day[day.index >= tc]
    if len(after) < 2: return None
    entry = after.o.iloc[0] * (1 + side * HALF)
    risk = abs(entry - stop)
    if risk <= 0 or risk / entry > 0.03 or risk / entry < 0.0015: return None
    qty = int(min(RISK // risk, MAXN // entry))
    if qty < 1: return None
    target = entry + side * rr * risk if rr else None
    st = stop; why = "squareoff"; exitp = None
    for ts, r in after.iloc[1:].iterrows():
        if ts.time() >= T(15, 15): exitp = r.o; break
        if side == 1:
            if r.l <= st: exitp, why = min(st, r.o), "stop"; break
            if target and r.h >= target: exitp, why = max(target, r.o), "target"; break
            if trail: st = max(st, r.h - trail * risk)
        else:
            if r.h >= st: exitp, why = max(st, r.o), "stop"; break
            if target and r.l <= target: exitp, why = min(target, r.o), "target"; break
            if trail: st = min(st, r.l + trail * risk)
    if exitp is None: exitp = after.c.iloc[-1]
    exitp *= (1 - side * HALF)
    pnl = (exitp - entry) * side * qty - FEE * (entry + exitp) * qty
    return pnl, why

def backtest(data, kind, p, rr, trail, d0, d1):
    pnls = []; reasons = {}
    for sym, df in data.items():
        dates = sorted(set(df.index.date)); prev = None
        for dt in dates:
            day = df[df.index.date == dt]
            if len(day) < 200: prev = day.c.iloc[-1] if len(day) else prev; continue
            if prev is not None and d0 <= dt <= d1:
                b = five(day); s = signal(kind, p, day, b, prev)
                if s:
                    r = run_trade(day, *s, rr, trail)
                    if r: pnls.append(r[0]); reasons[r[1]] = reasons.get(r[1], 0) + 1
            prev = day.c.iloc[-1]
    a = np.array(pnls)
    if not len(a): return {"trades": 0, "net": 0, "pf": None, "win": None}
    gp, gl = a[a > 0].sum(), -a[a < 0].sum()
    return {"trades": int(len(a)), "net": round(float(a.sum())), "win": round(100 * float((a > 0).mean()), 1),
            "pf": round(float(gp / gl), 2) if gl else None, "avg": round(float(a.mean()), 1), "exits": reasons}

CONFIGS = []
for rr, trail in ((1.0, 0), (1.5, 0), (2.0, 0), (0, 1.0), (0, 1.5)):
    CONFIGS.append(("orb", {}, rr, trail))
for vol, trend, rr, trail in itertools.product((0, 1.5), (False, True), (1.5, 2.0), (0,)):
    CONFIGS.append(("vwap", {"vol": vol, "trend": trend}, rr, trail))
for maxrng, vol, trend, rr in itertools.product((0.01, 0.02), (0, 1.5), (False, True), (1.5, 2.0)):
    CONFIGS.append(("orb_filt", {"maxrng": maxrng, "vol": vol, "trend": trend}, rr, 0))
CONFIGS.append(("orb_filt", {"maxrng": 0.02, "vol": 1.5, "trend": True}, 0, 1.0))
CONFIGS.append(("vwap", {"vol": 1.5, "trend": True}, 0, 1.0))

if __name__ == "__main__":
    import datetime as dtm
    data = load()
    start, mid, end = dtm.date(2026, 6, 1), dtm.date(2026, 9, 7), dtm.date(2026, 12, 11)
    rows = []
    for kind, p, rr, trail in CONFIGS:
        h1 = backtest(data, kind, p, rr, trail, start, mid)
        h2 = backtest(data, kind, p, rr, trail, mid + dtm.timedelta(days=1), end)
        rows.append({"kind": kind, "params": p, "rr": rr, "trail": trail, "h1": h1, "h2": h2})
        print(f"{kind:9s} {json.dumps(p):55s} rr={rr} trail={trail} | H1 n={h1['trades']:4d} net={h1['net']:8d} pf={h1['pf']} | H2 n={h2['trades']:4d} net={h2['net']:8d} pf={h2['pf']}", flush=True)
    json.dump(rows, open(os.path.expanduser("~/.tradingagents/research/screen_results.json"), "w"), indent=1)
