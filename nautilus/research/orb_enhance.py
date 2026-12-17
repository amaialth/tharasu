"""Index opening-range breakout with the enhancements the user pasted, one at a time and together. Nifty and Bank Nifty spot
candles stand in for the futures. Vectorised model, not the live strategy: compare rows with each other, not with the Nautilus run.

  base      09:15-09:30 range; first 5-minute close outside it; entry at the next 1-minute open; stop at the other side of the
            range; no target; out at 15:15; one trade a day
  width     skip if the range is over 0.65 x the 14-day ATR
  gap       skip a breakout in the direction of an opening gap over 0.9%
  retest    after the breakout close, enter only if price comes back to the range edge within 30 minutes
  tight     stop = the nearer of the range midpoint and 1.2 x 5-minute ATR(5)
  partial   half off at 1.5R, stop to entry, rest out on a 5-minute close beyond the 9 EMA
  both      a second trade allowed in the other direction
  or30      09:15-09:45 range
  all       width + gap + tight + partial + both
The videos' volume and VWAP rule cannot be tested: index candles carry no volume.
Costs: 0.0125% fees a side (the app's assumption) plus slippage a side of 1 point Nifty, 2 points Bank Nifty. 1 lot (65 / 30).
"""
import datetime as dtm, json
from pathlib import Path
from datetime import time as T
import pandas as pd

CACHE = Path("~/.tradingagents/cache/candles").expanduser()
INDICES = {"NIFTY": ("NSE_INDEX_Nifty_50_1m.csv", 65, 1.0), "BANKNIFTY": ("NSE_INDEX_Nifty_Bank_1m.csv", 30, 2.0)}
FEE = 0.000125


def load(name):
    d = pd.read_csv(CACHE / name, header=None, names=["ts", "o", "h", "l", "c", "v", "oi"])
    d["ts"] = pd.to_datetime(d.ts, utc=True).dt.tz_convert("Asia/Kolkata")
    return d.set_index("ts").sort_index()


def days_of(d):
    """(date, 1-minute, 5-minute with ema9 and atr5, 14-day ATR of earlier days, previous close)."""
    five = d.resample("5min").agg({"o": "first", "h": "max", "l": "min", "c": "last"}).dropna()
    five["ema9"] = five.c.ewm(span=9, adjust=False).mean()
    pc = five.c.shift(1)
    five["atr5"] = pd.concat([five.h - five.l, (five.h - pc).abs(), (five.l - pc).abs()], axis=1).max(axis=1).rolling(5).mean()
    daily = d.groupby(d.index.date).agg(h=("h", "max"), l=("l", "min"), c=("c", "last"))
    dpc = daily.c.shift(1)
    atr14 = pd.concat([daily.h - daily.l, (daily.h - dpc).abs(), (daily.l - dpc).abs()], axis=1).max(axis=1).rolling(14, min_periods=5).mean()
    groups5 = dict(tuple(five.groupby(five.index.date)))
    out = []
    for date, day in d.groupby(d.index.date):
        out.append((date, day, groups5[date], atr14.shift(1).get(date), dpc.get(date)))
    return out


def one_day(day, b, atr, prev, opt, slip):
    """List of (points per unit of one lot, exit reason) for the day."""
    or_end = T(9, 45) if "or30" in opt else T(9, 30)
    rng = day[day.index.time < or_end]
    if rng.empty or pd.isna(atr) or pd.isna(prev):
        return []
    hi, lo = rng.h.max(), rng.l.min()
    if "width" in opt and hi - lo > 0.65 * atr:
        return []
    gap = (day.o.iloc[0] - prev) / prev
    trades, free, done = [], None, set()
    for ts, row in b.iterrows():
        close_at = ts + pd.Timedelta(minutes=5)
        if close_at.time() <= or_end or close_at.time() > T(14, 30) or (free is not None and close_at < free):
            continue
        side = 1 if row.c > hi else -1 if row.c < lo else 0
        if not side or side in done or ("gap" in opt and gap * side > 0.009):
            continue
        after = day[day.index >= close_at]
        if "retest" in opt:
            edge = hi if side == 1 else lo
            window = after[after.index < close_at + pd.Timedelta(minutes=30)]
            back = window[window.l <= edge] if side == 1 else window[window.h >= edge]
            if back.empty:
                continue
            after = after[after.index >= back.index[0]]
            entry = edge
        else:
            if after.empty:
                continue
            entry = after.o.iloc[0]
        entry += side * slip
        stop = lo if side == 1 else hi
        if "tight" in opt:
            mid, vol_stop = (hi + lo) / 2, entry - side * 1.2 * row.atr5
            stop = max(stop, mid, vol_stop) if side == 1 else min(stop, mid, vol_stop)
        risk = (entry - stop) * side
        if risk <= 0:
            continue
        trade, free = manage(after.iloc[1:], b, side, entry, stop, risk, "partial" in opt, slip)
        trades.append(trade)
        done.add(side)
        if "both" not in opt or len(done) == 2:
            break
    return trades


def manage(after, b, side, entry, stop, risk, partial, slip):
    booked, left, st, last, when = 0.0, 1.0, stop, entry, None
    emas = b.ema9
    for ts, r in after.iterrows():
        last, when = r.c, ts
        if ts.time() >= T(15, 15):
            last, why = r.o, "squareoff"
            break
        worst, best = (r.l, r.h) if side == 1 else (r.h, r.l)
        if (worst - st) * side <= 0:
            last, why = (min(st, r.o) if side == 1 else max(st, r.o)), "stop"
            break
        if partial and left == 1.0 and (best - (entry + side * 1.5 * risk)) * side >= 0:
            booked, left, st = 0.5 * 1.5 * risk - 0.5 * (slip + FEE * 2 * entry), 0.5, entry
        elif partial and left < 1.0 and ts.minute % 5 == 4:          # this minute closes a 5-minute candle
            candle = ts.floor("5min")
            if (r.c - emas.loc[candle]) * side < 0:
                last, why = r.c, "ema"
                break
    else:
        why = "squareoff"
    exit_px = last - side * slip
    points = booked + left * ((exit_px - entry) * side - FEE * (entry + exit_px))
    return (points, why), (when if when is not None else after.index.max())


def stats(pts, lot):
    r = pd.Series([p * lot for p in pts], dtype=float)
    if r.empty:
        return {"trades": 0, "net": 0, "pf": None, "win": None}
    gp, gl = r[r > 0].sum(), -r[r < 0].sum()
    return {"trades": len(r), "net": round(float(r.sum())), "pf": round(float(gp / gl), 2) if gl else None, "win": round(100 * float((r > 0).mean()), 1)}


VARIANTS = {"base": (), "width": ("width",), "gap": ("gap",), "retest": ("retest",), "tight": ("tight",), "partial": ("partial",),
            "both": ("both",), "or30": ("or30",), "all": ("width", "gap", "tight", "partial", "both")}

if __name__ == "__main__":
    mid = dtm.date(2026, 9, 7)
    saved = []
    for name, (file, lot, slip) in INDICES.items():
        days = days_of(load(file))
        print(f"\n{name}")
        for label, opt in VARIANTS.items():
            halves = [[], []]
            for date, day, b, atr, prev in days:
                halves[date > mid].extend(p for p, _ in one_day(day, b, atr, prev, opt, slip))
            h1, h2 = stats(halves[0], lot), stats(halves[1], lot)
            saved.append({"index": name, "variant": label, "h1": h1, "h2": h2})
            print(f"{label:8s} | " + " | ".join(f"n={s['trades']:3d} win={s['win']} pf={s['pf']} net={s['net']:8d}" for s in (h1, h2)), flush=True)
    json.dump(saved, open(Path("~/.tradingagents/research/orb_enhance_results.json").expanduser(), "w"), indent=1)
