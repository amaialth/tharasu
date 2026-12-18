"""The app's Nifty option buying (opt_orb.py) on 2022-2026, with MODELLED option prices.

Upstox sells expired option history only on its Plus plan and Kite has none, so premiums here are Black-Scholes on the
real Nifty 1-minute path with yesterday's India VIX close as the volatility. That is an estimate, not traded prices:
it ignores how volatility moves within the day and how near-expiry options really quote.

Written down before running:
  app        buy the at-the-money call (put) when Nifty breaks the 09:15-09:30 range up (down), 09:30-14:30, nearest
             expiry at least 2 days away; premium stop -30%, target +60%, the app's adaptive exits; out at 15:15
  app fixed  the same with the plain fixed stop and target
  or30 hold  09:15-09:45 range, stop -30%, no target, held to 15:15
  noise      the noise-band signals of research/index_holdout.py, bought as options, closed when the signal closes

A row passes only if it makes money after costs in 2022-23, in 2024-25 AND in 2026.
One lot of 65. Costs: STT 0.15% of the premium sold, exchange 0.035% of premium a side, stamp 0.003% on the buy,
Rs 20 brokerage a side, 18% GST on brokerage and exchange, and 0.25% of premium a side for the spread.
Nifty expiry: Thursdays to August 2025, Tuesdays after; a holiday moves it to the trading day before.
A minute that touches both stop and target counts as the stop.

Run from nautilus/:  .venv-naut/bin/python -m research.options_model
"""
from __future__ import annotations

import math
import sys
import time
from bisect import bisect_left
from datetime import date, datetime, time as T, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend import exit_manager as em
from india_nt import history
from research import index_holdout as ih, orb_enhance as oe

LOT, SPREAD, STOP, TARGET, MAX_PREMIUM = 65, 0.0025, 0.30, 0.60, 15000
history.CACHE = ih.history.CACHE


def candles(name):
    d = pd.read_csv(history.CACHE / f"{history._slug(name)}_1m.csv", header=None, names=["ts", "o", "h", "l", "c", "v"], usecols=range(6))
    d["ts"] = pd.to_datetime(d.ts, utc=True).dt.tz_convert("Asia/Kolkata")
    return d.set_index("ts").sort_index()


def vix_closes() -> dict[date, float]:
    """India VIX daily close."""
    import json
    import urllib.parse
    import urllib.request
    token, out = history.read_token(), {}
    key = urllib.parse.quote("NSE_INDEX|India VIX", safe="")
    req = urllib.request.Request(f"{history.BASE}/{key}/days/1/2026-12-16/2021-12-01",
                                 headers={"Accept": "application/json", "User-Agent": history.UA, "Authorization": f"Bearer {token}"})
    time.sleep(1.5)
    with urllib.request.urlopen(req, timeout=60) as r:
        for c in json.load(r)["data"]["candles"]:
            out[date.fromisoformat(c[0][:10])] = float(c[4]) / 100
    return out


def expiries(trading_days: list[date]) -> list[date]:
    out, d = [], trading_days[0]
    while d <= trading_days[-1] + timedelta(days=21):
        if d.weekday() == (3 if d < date(2025, 9, 1) else 1):
            e = d
            while e <= trading_days[-1] and e not in set(trading_days):
                e -= timedelta(days=1)
            out.append(e)
        d += timedelta(days=1)
    return out


def price(spot, strike, years, vol, call, rate=0.065):
    n = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))          # noqa: E731
    sq = vol * math.sqrt(max(years, 1e-6))
    d1 = (math.log(spot / strike) + (rate + vol * vol / 2) * years) / sq
    c = spot * n(d1) - strike * math.exp(-rate * years) * n(d1 - sq)
    return c if call else c - spot + strike * math.exp(-rate * years)


def net(entry, exit_, gross_only=False):
    gross = (exit_ - entry) * LOT
    if gross_only:
        return gross
    exch = (entry + exit_) * LOT * 0.00035
    cost = exit_ * LOT * 0.0015 + exch + entry * LOT * 0.00003 + 40 + 0.18 * (40 + exch) + SPREAD * (entry + exit_) * LOT
    return gross - cost


class Option:
    def __init__(self, ts, spot, side, vol, exps):
        d = ts.date()
        self.expiry = exps[bisect_left(exps, d + timedelta(days=2))]
        self.end = datetime.combine(self.expiry, T(15, 30), tzinfo=ts.tzinfo)
        self.strike, self.call, self.vol = round(spot / 50) * 50, side == 1, vol

    def at(self, ts, spot):
        return price(spot, self.strike, (self.end - ts).total_seconds() / 86400 / 365, self.vol, self.call)


def breakout(day, or_end, vol, exps, mode):
    """(entry premium, exit premium) or None."""
    opening = day[day.index.time < or_end]
    if opening.empty:
        return None
    hi, lo = opening.h.max(), opening.l.min()
    if hi <= lo or (hi - lo) / hi > 0.02:
        return None
    rest = day[(day.index.time >= or_end) & (day.index.time < T(14, 30))]
    broke = rest[(rest.h > hi) | (rest.l < lo)]
    if broke.empty:
        return None
    ts, bar = broke.index[0], broke.iloc[0]
    side = 1 if bar.h > hi else -1
    level = max(hi, bar.o) if side == 1 else min(lo, bar.o)
    opt = Option(ts, level, side, vol, exps)
    entry = opt.at(ts, level)
    if entry * LOT > MAX_PREMIUM or entry < 5:
        return None
    stop, target = entry * (1 - STOP), entry * (1 + TARGET)
    rules = em.ExitRules.from_settings(lambda _k: None)
    pos = em.Position(long=True, entry=entry, stop=stop, target=target, opened_min=em.minutes(ts))
    last = entry
    for t, b in day[day.index > ts].iterrows():
        if t.time() >= T(15, 15):
            return entry, opt.at(t, b.o)
        worst, best = (b.l, b.h) if side == 1 else (b.h, b.l)
        low, high, last = opt.at(t, worst), opt.at(t, best), opt.at(t, b.c)
        if mode == "adaptive":
            for p in (low, high, last):                           # the unfavourable extreme first
                if em.update(pos, p, em.minutes(t), rules, can_extend=t.time() < T(14, 45)):
                    return entry, p
        else:
            if low <= stop:
                return entry, min(stop, opt.at(t, b.o))
            if mode == "fixed" and high >= target:
                return entry, target
    return entry, last


def noise_trades(days, vols, exps):
    """The signals of index_holdout.noise, replayed to get each trade's entry and exit times."""
    checks = [T(h, m) for h in range(10, 15) for m in (0, 30) if (h, m) <= (14, 30)]
    past, prev, out = [], None, []
    for d, day, *_ in days:
        op = day.o.iloc[0]
        move = {t: abs(c / op - 1) for t, c in zip(day.index.time, day.c)}
        vol = vols.get(d)
        if len(past) >= 14 and prev is not None and vol:
            mean, held = day.c.expanding().mean(), None
            for ts, c in day.c.items():
                t = ts.time()
                if t >= T(15, 15):
                    break
                if t not in checks:
                    continue
                m = [x[t] for x in past[-14:] if t in x]
                after = day[day.index > ts]
                if not m or after.empty:
                    continue
                s = sum(m) / len(m)
                up, dn = max(op, prev) * (1 + s), min(op, prev) * (1 - s)
                fill_ts, fill = after.index[0], after.o.iloc[0]
                if held and (c - (max(up, mean[ts]) if held[0] > 0 else min(dn, mean[ts]))) * held[0] < 0:
                    out.append((d, held[2], held[1].at(fill_ts, fill)))
                    held = None
                want = 1 if c > up else -1 if c < dn else 0
                if not held and want:
                    opt = Option(fill_ts, fill, want, vol, exps)
                    held = (want, opt, opt.at(fill_ts, fill))
            if held:
                late = day[day.index.time >= T(15, 15)]
                end_ts, end = (late.index[0], late.o.iloc[0]) if len(late) else (day.index[-1], day.c.iloc[-1])
                out.append((d, held[2], held[1].at(end_ts, end)))
        past.append(move)
        prev = day.c.iloc[-1]
    return out


def main():
    days = oe.days_of(candles("NSE_INDEX|Nifty 50"))
    vix = vix_closes()
    dates = [d for d, *_ in days]
    vols, last = {}, None
    for d in dates:                                               # yesterday's close: known before the trade
        vols[d] = last
        last = vix.get(d, last)
    exps = expiries(dates)
    rows = {}
    for label, or_end, mode in (("app", T(9, 30), "adaptive"), ("app fixed", T(9, 30), "fixed"), ("or30 hold", T(9, 45), "hold")):
        out = []
        for d, day, *_ in days:
            r = breakout(day, or_end, vols[d], exps, mode) if vols[d] else None
            if r:
                out.append((d, *r))
        rows[label] = out
    rows["noise"] = noise_trades(days, vols, exps)
    periods = {"2022-23": (2022, 2023), "2024-25": (2024, 2025), "2026": (2026, 2026)}
    passed = []
    for label, trades in rows.items():
        cells, nets = [], []
        for p, (a, b) in periods.items():
            sel = [(e, x) for d, e, x in trades if a <= d.year <= b]
            r = [net(e, x) for e, x in sel]
            gains, losses = sum(v for v in r if v > 0), -sum(v for v in r if v < 0)
            nets.append(sum(r))
            cells.append(f"{p}: n={len(r):4d} pf={gains / losses if losses else 0:4.2f} net={sum(r):+9,.0f} gross={sum(net(e, x, True) for e, x in sel):+9,.0f}")
        if all(v > 0 for v in nets):
            passed.append(label)
        print(f"{label:9s} | " + " | ".join(cells), flush=True)
    print("PASSED (money in all three periods):", passed or "none")


if __name__ == "__main__":
    main()
