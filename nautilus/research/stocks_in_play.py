"""Opening-range breakout on "stocks in play" (Zarattini, Barbon and Aziz, 2024), on NSE stocks, 2022-2026.

Written down before any of its data was downloaded:

  universe  each year, the 100 NSE stocks with the highest median daily traded value in the year before
  in play   first 5 minutes' volume at least its own average over the previous 14 days (relative volume >= 1);
            the 5 highest that day
  entry     first 5-minute candle up: buy stop at its high. Down: sell stop at its low. Flat: no trade
  exit      stop, else out at 15:15. No target
  stop      "paper": 10% of the 14-day daily ATR (their setting). "wide": 50% of ATR. "range": other side of the candle
  size      Rs 1,000 risk, at most Rs 2,00,000 a position
  costs     a side: 0.03% charges plus 0.03% slippage. "gross" shows the same trades before any cost

A row passes only if it makes money after costs in 2022-23, in 2024-25 AND in 2026.

Run from nautilus/ (needs daily_history.py's cache):  .venv-naut/bin/python -m research.stocks_in_play
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from pathlib import Path
from statistics import median

import pandas as pd

from india_nt import history
from india_nt.instruments import instrument_rows

history.CACHE = Path("~/.tradingagents/cache/candles_long").expanduser()
DAILY = Path("~/.tradingagents/cache/daily").expanduser()
END = date(2026, 12, 16)
YEARS = range(2022, 2027)
RISK, MAX_NOTIONAL, FEE, SLIP, TOP = 1000.0, 200_000.0, 0.0003, 0.0003, 5
STOPS = ("paper", "wide", "range")
PERIODS = {"2022-23": ("2022", "2023"), "2024-25": ("2024", "2025"), "2026": ("2026", "2026")}


def universes() -> dict[int, list[str]]:
    value = {}
    for p in DAILY.glob("*.json"):
        if p.stem in ("NIFTY50", "NIFTYBEES"):
            continue
        value[p.stem] = [(d, v[0] * v[1]) for d, v in json.loads(p.read_text())]
    out = {}
    for y in YEARS:
        med = {}
        for s, rows in value.items():
            w = [x for d, x in rows if d[:4] == str(y - 1)]
            if len(w) >= 200:
                med[s] = median(w)
        out[y] = sorted(med, key=med.get, reverse=True)[:100]
    return out


def day_stats(bars, prior_atr, first_vols):
    """One stock-day -> (relative volume, {stop name: (gross rupees, net rupees)}) or None."""
    first = bars.iloc[:5]
    o, c, h, l, vol = first.o.iloc[0], first.c.iloc[-1], first.h.max(), first.l.min(), first.v.sum()
    if len(first_vols) < 14 or not prior_atr or c == o:
        return None
    base = sum(first_vols[-14:]) / 14
    if not base or vol / base < 1:
        return None
    side = 1 if c > o else -1
    level = h if side == 1 else l
    rest = bars.iloc[5:]
    rest = rest[rest.index.time < pd.Timestamp("15:15").time()]
    ho, lo, op, cl = rest.h.to_numpy(), rest.l.to_numpy(), rest.o.to_numpy(), rest.c.to_numpy()
    hit = (ho >= level) if side == 1 else (lo <= level)
    if not hit.any():
        return vol / base, {}
    i = int(hit.argmax())
    entry = max(level, op[i]) if side == 1 else min(level, op[i])
    out = {}
    for name in STOPS:
        dist = {"paper": 0.10 * prior_atr, "wide": 0.50 * prior_atr, "range": h - l}[name]
        if dist <= 0:
            continue
        stop = entry - side * dist
        worst = lo[i + 1:] if side == 1 else ho[i + 1:]          # the entry minute itself cannot stop the trade out
        stopped = (worst <= stop) if side == 1 else (worst >= stop)
        if stopped.any():
            j = i + 1 + int(stopped.argmax())
            exit_ = min(stop, op[j]) if side == 1 else max(stop, op[j])
        else:
            exit_ = cl[-1]
        qty = int(min(RISK / dist, MAX_NOTIONAL / entry))
        gross = (exit_ - entry) * side * qty
        out[name] = (gross, gross - (FEE + SLIP) * (entry + exit_) * qty)
    return vol / base, out


def stock_days(key, years):
    """{date: day_stats} for the years this stock is in the universe."""
    start = date(min(years) - 1, 12, 1)
    rows = history.load(key, start, min(date(max(years), 12, 31), END))
    if not rows:
        return {}
    d = pd.DataFrame(rows, columns=["ts", "o", "h", "l", "c", "v"])
    d["ts"] = pd.to_datetime(d.ts, utc=True).dt.tz_convert("Asia/Kolkata")
    d = d.set_index("ts").sort_index()
    out, trs, vols, prev = {}, [], [], None
    for day, bars in d.groupby(d.index.date):
        atr = sum(trs[-14:]) / 14 if len(trs) >= 14 else None
        if day.year in years:
            r = day_stats(bars, atr, vols)
            if r:
                out[day.isoformat()] = r
        h, l = bars.h.max(), bars.l.min()
        trs.append(h - l if prev is None else max(h - l, abs(h - prev), abs(l - prev)))
        vols.append(bars.v.iloc[:5].sum())
        prev = bars.c.iloc[-1]
    return out


def main():
    uni = universes()
    years_of = defaultdict(set)
    for y, names in uni.items():
        for s in names:
            years_of[s].add(y)
    keys = {r["trading_symbol"]: r["instrument_key"] for r in instrument_rows()
            if r.get("segment") == "NSE_EQ" and r.get("instrument_type") in ("EQ", "BE", "BZ")}
    print(f"{len(years_of)} stocks", flush=True)
    by_day, failed = defaultdict(list), []
    for n, (sym, years) in enumerate(sorted(years_of.items()), 1):
        try:
            for d, r in stock_days(keys[sym], years).items():
                by_day[d].append((r[0], sym, r[1]))
        except Exception as exc:                                  # noqa: BLE001 - report, don't lose the run
            failed.append(f"{sym} {type(exc).__name__}")
        if n % 25 == 0:
            print(f"  {n}/{len(years_of)}", flush=True)
    print(f"{len(by_day)} days; failed: {failed or 'none'}")
    passed = []
    for name in STOPS:
        trades = [(d, *res[name]) for d, picks in by_day.items()
                  for _rv, _s, res in sorted(picks, reverse=True)[:TOP] if name in res]
        cells, nets = [], []
        for period, (a, b) in PERIODS.items():
            r = [(g, x) for d, g, x in trades if a <= d[:4] <= b]
            net = [x for _g, x in r]
            gains, losses = sum(x for x in net if x > 0), -sum(x for x in net if x < 0)
            nets.append(sum(net))
            cells.append(f"{period}: n={len(r):5d} pf={gains / losses if losses else 0:4.2f} net={sum(net):+11,.0f} gross={sum(g for g, _x in r):+11,.0f}")
        if all(v > 0 for v in nets):
            passed.append(name)
        print(f"{name:6s} | " + " | ".join(cells))
    print("PASSED (money in all three periods):", passed or "none")


if __name__ == "__main__":
    main()
