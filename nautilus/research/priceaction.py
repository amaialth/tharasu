"""Intraday price-action ideas: EMA 5/15 rejection, Bollinger reversal, previous-day high/low. Same candles, costs, sizing, split and
fills as research/screen.py. Rules were fixed before the first run; every configuration is listed.

  trigger  a signal candle arms a level (its high for a long, its low for a short). A 1-minute close beyond it within 3 candles'
           first 15 minutes enters at the next 1-minute open.
  ema      5-minute. EMA5 above EMA15, both rising over 3 bars; the candle touches EMA5, closes above EMA15, and is a hammer or
           bullish engulfing. Stop: candle low. Target 2R. Shorts mirrored.
  boll     15-minute, 20 bars, 1.5 sd. Candle low at or below the lower band, high above it, green. Stop: candle low.
           Target: middle band, or 2R.
  pdl      15-minute. Candle low within 0.2% of yesterday's low (or through it), closes back above it, hammer or engulfing.
           Stop: lower of candle low and yesterday's low. Target: yesterday's high (at least 2R), or plain 2R. Shorts at yesterday's high.
  pdbreak  5-minute. First close beyond yesterday's high / low, entered at the next minute (no trigger). Stop 1 x ATR(14). Target 2R.
  vol      signal candle volume at least 1.0 x the average of the 12 before it.
"""
import os
import datetime as dtm, itertools, json, sys
from datetime import time as T
import numpy as np, pandas as pd
sys.path.insert(0, ".")
from research import screen as S

FRAMES = {"ema": 5, "boll": 15, "pdl": 15, "pdbreak": 5}


def bars(df, minutes):
    """Continuous n-minute bars across days, each day anchored at 09:15, with indicators that use only bars up to their own."""
    out = pd.concat([day.resample(f"{minutes}min", origin=day.index[0].normalize() + pd.Timedelta(hours=9, minutes=15)).agg(
        {"o": "first", "h": "max", "l": "min", "c": "last", "v": "sum"}).dropna() for _, day in df.groupby(df.index.date)])
    out["e5"], out["e15"] = out.c.ewm(span=5, adjust=False).mean(), out.c.ewm(span=15, adjust=False).mean()
    roll = out.c.rolling(20)
    out["mid"], out["sd"] = roll.mean(), roll.std(ddof=0)
    pc = out.c.shift(1)
    out["atr"] = pd.concat([out.h - out.l, (out.h - pc).abs(), (out.l - pc).abs()], axis=1).max(axis=1).rolling(14).mean()
    out["volr"] = out.v / out.v.rolling(12).mean().shift(1)
    return out


def reversal(x, p, side):
    """Hammer (side 1) / shooting star (side -1), or an engulfing candle in that direction."""
    body = abs(x.c - x.o)
    wick = min(x.o, x.c) - x.l if side == 1 else x.h - max(x.o, x.c)
    other = x.h - max(x.o, x.c) if side == 1 else min(x.o, x.c) - x.l
    hammer = body > 0 and wick >= 2 * body and other <= body
    engulf = (x.c - x.o) * side > 0 and (p.c - p.o) * side < 0 and body > abs(p.c - p.o)
    return hammer or engulf


def candidates(kind, b, i, prev):
    """(side, stop, target) for bar i of the whole series; target None means 2R. prev = (yesterday high, low, today's open)."""
    x, p = b[i], b[i - 1]
    for side in (1, -1):
        ext = x.l if side == 1 else x.h
        if kind == "ema":
            trend = (x.e5 - x.e15) * side > 0 and (x.e5 - b[i - 3].e5) * side > 0 and (x.e15 - b[i - 3].e15) * side > 0
            if trend and (ext - x.e5) * side <= 0 and (x.c - x.e15) * side > 0 and reversal(x, p, side):
                yield side, ext, None
        elif kind == "boll":
            band = x.mid - side * 1.5 * x.sd
            far = x.h if side == 1 else x.l
            if (ext - band) * side <= 0 and (far - band) * side > 0 and (x.c - x.o) * side > 0:
                yield side, ext, x.mid
        elif kind in ("pdl", "pdbreak"):
            ph, pl, today_open = prev
            if kind == "pdl":
                lvl = pl if side == 1 else ph
                if (today_open - lvl) * side <= 0:                 # gapped through the level: it is not support / resistance today
                    continue
                if (ext - lvl * (1 + side * 0.002)) * side <= 0 and (x.c - lvl) * side > 0 and reversal(x, p, side):
                    yield side, min(ext, lvl) if side == 1 else max(ext, lvl), ph if side == 1 else pl
            else:
                lvl = ph if side == 1 else pl
                if (x.c - lvl) * side > 0 and (p.c - lvl) * side <= 0:
                    yield side, x.c - side * x.atr, None


def prep(data):
    out = []
    for df in data.values():
        days = {d: g for d, g in df.groupby(df.index.date) if len(g) >= 200}
        frames = {m: bars(df, m) for m in (5, 15)}
        rows = {m: list(f.itertuples()) for m, f in frames.items()}
        idx = {m: {} for m in (5, 15)}
        for m, f in frames.items():
            for i, d in enumerate(f.index.date):
                idx[m].setdefault(d, []).append(i)
        dates = sorted(days)
        for prev, d in zip(dates, dates[1:]):
            out.append((d, days[d], rows, idx, (days[prev].h.max(), days[prev].l.min(), days[d].o.iloc[0])))
    return out


def trade(kind, target, vol, day, rows, idx, prev, d):
    m = FRAMES[kind]
    b = rows[m]
    for i in idx[m].get(d, []):
        x = b[i]
        tc = x.Index + pd.Timedelta(minutes=m)
        if i < 20 or tc.time() <= T(9, 30) or tc.time() > T(14, 30) or (vol and not x.volr >= 1.0):
            continue
        for side, stop, level in candidates(kind, b, i, prev):
            entry_at = tc
            if kind != "pdbreak":
                trig = x.h if side == 1 else x.l
                win = day[(day.index >= tc) & (day.index < tc + pd.Timedelta(minutes=15))]
                hit = win[(win.c - trig) * side > 0]
                if hit.empty:
                    continue
                entry_at = hit.index[0] + pd.Timedelta(minutes=1)
            after = day[day.index >= entry_at]
            if len(after) < 2 or entry_at.time() > T(14, 45):
                continue
            px = after.o.iloc[0] * (1 + side * S.HALF)
            risk = (px - stop) * side
            if risk <= 0:
                continue
            rr = 2.0
            if target == "level":
                rr = (level - px) * side / risk
                if kind == "pdl":
                    rr = max(rr, 2.0)
                if rr <= 0:
                    continue
            r = S.run_trade(day, entry_at, side, stop, rr, 0)
            if r:
                return r
    return None


def stats(pnls):
    a = np.array(pnls)
    if not len(a):
        return {"trades": 0, "net": 0, "pf": None, "win": None}
    gp, gl = a[a > 0].sum(), -a[a < 0].sum()
    return {"trades": int(len(a)), "net": round(float(a.sum())), "win": round(100 * float((a > 0).mean()), 1),
            "pf": round(float(gp / gl), 2) if gl else None}


if __name__ == "__main__":
    days = prep(S.load())
    start, mid, end = dtm.date(2026, 6, 1), dtm.date(2026, 9, 7), dtm.date(2026, 12, 11)
    costs = (S.FEE, S.HALF)
    configs = list(itertools.product(("ema",), ("2R",), (False, True))) + list(itertools.product(("boll", "pdl"), ("level", "2R"), (False, True))) \
        + list(itertools.product(("pdbreak",), ("2R",), (False, True)))
    rows_out = []
    for kind, target, vol in configs:
        res = {}
        for name, d0, d1 in (("h1", start, mid), ("h2", mid + dtm.timedelta(days=1), end)):
            for suffix, (S.FEE, S.HALF) in (("", costs), ("_gross", (0.0, 0.0))):
                pnls = [r[0] for d, day, rows, idx, prev in days if d0 <= d <= d1
                        for r in [trade(kind, target, vol, day, rows, idx, prev, d)] if r]
                res[name + suffix] = stats(pnls)
        rows_out.append({"kind": kind, "target": target, "vol": vol, **res})
        print(f"{kind:7s} {target:5s} vol={vol!s:5s} | " + " | ".join(
            f"{h} n={res[h]['trades']:4d} win={res[h]['win']} net={res[h]['net']:8d} pf={res[h]['pf']} (no costs {res[h + '_gross']['pf']})"
            for h in ("h1", "h2")), flush=True)
    S.FEE, S.HALF = costs
    json.dump(rows_out, open(os.path.expanduser("~/.tradingagents/research/priceaction_results.json"), "w"), indent=1)
