"""One round of adjustments to research/stocks_in_play.py, chosen on 2022-23 alone.

Written down before running (the plain rule's 2024-26 totals had already been seen):
  grid     relative volume at least 1, 2 or 3; the best 3, 5 or 10 a day; stop paper / wide / range;
           with or without "only in the direction of the Nifty's own first candle": 54 settings
  choice   the highest 2022-23 profit factor after costs with at least 300 trades
  verdict  only the chosen setting counts. It passes if it makes money after costs in 2024-25 and in 2026, and also
           in all three periods on the stocks ranked 101-200 by traded value, which have never been downloaded

Run from nautilus/:  .venv-naut/bin/python -m research.sip_tune            (the top 100)
                     .venv-naut/bin/python -m research.sip_tune --next     (ranks 101-200, chosen setting only)
"""
from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from datetime import date
from itertools import product
from statistics import median

import pandas as pd

from india_nt import history
from india_nt.instruments import instrument_rows
from research import stocks_in_play as sip

CHOSEN = history.CACHE.parent / "sip_chosen.json"


def next_universe() -> dict[int, list[str]]:
    value = {p.stem: json.loads(p.read_text()) for p in sip.DAILY.glob("*.json") if p.stem not in ("NIFTY50", "NIFTYBEES")}
    out = {}
    for y in sip.YEARS:
        med = {}
        for s, rows in value.items():
            w = [v[0] * v[1] for d, v in rows if d[:4] == str(y - 1)]
            if len(w) >= 200:
                med[s] = median(w)
        out[y] = sorted(med, key=med.get, reverse=True)[100:200]
    return out


def frame(key, years):
    """Cached candles, fetching only if the file does not reach the period (history.load re-asks for every holiday)."""
    start, end = date(min(years) - 1, 12, 1), min(date(max(years), 12, 31), sip.END)
    path = history.CACHE / f"{history._slug(key)}_1m.csv"
    have = False
    if path.exists():
        with open(path) as f:
            days = [row[0][:10] for row in csv.reader(f)]
        have = bool(days) and days[-1] >= min(end.isoformat(), "2026-12-15") if max(years) == 2026 else bool(days) and days[-1][:4] >= str(max(years))
    if not have:
        history.load(key, start, end)
    d = pd.read_csv(path, header=None, names=["ts", "o", "h", "l", "c", "v"])
    d["ts"] = pd.to_datetime(d.ts, utc=True).dt.tz_convert("Asia/Kolkata")
    return d.set_index("ts").sort_index()


def records(uni):
    """[(date, relative volume, symbol, side, {stop: (gross, net)})] for every in-play stock-day."""
    years_of = defaultdict(set)
    for y, names in uni.items():
        for s in names:
            years_of[s].add(y)
    keys = {r["trading_symbol"]: r["instrument_key"] for r in instrument_rows()
            if r.get("segment") == "NSE_EQ" and r.get("instrument_type") in ("EQ", "BE", "BZ")}
    out, failed = [], []
    for n, (sym, years) in enumerate(sorted(years_of.items()), 1):
        try:
            d = frame(keys[sym], years)
        except Exception as exc:                                  # noqa: BLE001
            failed.append(f"{sym} {type(exc).__name__}")
            continue
        trs, vols, prev = [], [], None
        for day, bars in d.groupby(d.index.date):
            atr = sum(trs[-14:]) / 14 if len(trs) >= 14 else None
            if day.year in years:
                r = sip.day_stats(bars, atr, vols)
                if r:
                    side = 1 if bars.c.iloc[4] > bars.o.iloc[0] else -1
                    out.append((day.isoformat(), r[0], sym, side, r[1]))
            h, l = bars.h.max(), bars.l.min()
            trs.append(h - l if prev is None else max(h - l, abs(h - prev), abs(l - prev)))
            vols.append(bars.v.iloc[:5].sum())
            prev = bars.c.iloc[-1]
        if n % 25 == 0:
            print(f"  {n}/{len(years_of)}", flush=True)
    print(f"{len(years_of)} stocks; failed: {failed or 'none'}", flush=True)
    return out


def market_side() -> dict[str, int]:
    """date -> direction of the Nifty's first five minutes."""
    path = history.CACHE / "NSE_INDEX_Nifty_50_1m.csv"
    d = pd.read_csv(path, header=None, names=["ts", "o", "h", "l", "c", "v"], usecols=range(6))
    d["ts"] = pd.to_datetime(d.ts, utc=True).dt.tz_convert("Asia/Kolkata")
    d = d.set_index("ts").sort_index()
    return {day.isoformat(): 1 if b.c.iloc[min(4, len(b) - 1)] > b.o.iloc[0] else -1 for day, b in d.groupby(d.index.date)}


def trades(recs, market, rvol, top, stop, aligned):
    by_day = defaultdict(list)
    for d, rv, sym, side, res in recs:
        if rv >= rvol and (not aligned or market.get(d) == side):
            by_day[d].append((rv, sym, res))
    return [(d, *res[stop]) for d, picks in by_day.items() for _rv, _s, res in sorted(picks, reverse=True)[:top] if stop in res]


def score(rows, a, b):
    r = [x for d, _g, x in rows if a <= d[:4] <= b]
    gains, losses = sum(x for x in r if x > 0), -sum(x for x in r if x < 0)
    return {"n": len(r), "net": sum(r), "pf": gains / losses if losses else 0.0}


def show(label, rows):
    cells = [f"{p}: n={s['n']:5d} pf={s['pf']:4.2f} net={s['net']:+11,.0f}" for p, s in ((p, score(rows, *v)) for p, v in sip.PERIODS.items())]
    print(f"{label} | " + " | ".join(cells), flush=True)


def main():
    market = market_side()
    if "--next" in sys.argv:
        history.REQUEST_GAP = 1.4          # the live paper node shares Upstox's limits once the market opens
        cfg = json.loads(CHOSEN.read_text())
        rows = trades(records(next_universe()), market, **cfg)
        show(f"ranks 101-200 {cfg}", rows)
        print("PASSED" if all(score(rows, *v)["net"] > 0 for v in sip.PERIODS.values()) else "FAILED")
        return
    recs = records(sip.universes())
    grid = [dict(rvol=a, top=b, stop=c, aligned=d) for a, b, c, d in product((1, 2, 3), (3, 5, 10), sip.STOPS, (False, True))]
    results = [(score(trades(recs, market, **g), "2022", "2023"), g) for g in grid]
    results = sorted((r for r in results if r[0]["n"] >= 300), key=lambda r: r[0]["pf"], reverse=True)
    print("2022-23 only, best five of", len(results))
    for s, g in results[:5]:
        print(f"  {g} n={s['n']} pf={s['pf']:.2f} net={s['net']:+,.0f}")
    best = results[0][1]
    CHOSEN.write_text(json.dumps(best))
    show(f"chosen {best}", trades(recs, market, **best))


if __name__ == "__main__":
    main()
