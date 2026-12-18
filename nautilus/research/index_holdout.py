"""Index intraday rules on years nothing here has looked at (2022-2025), then 2026, at today's futures costs.

Written down before the 2022-2025 data was downloaded:

  orb rows    the variants in research/orb_enhance.py, unchanged
  noise       intraday momentum from Zarattini, Aziz and Barbon (2024), their settings: at each half hour from 10:00 to
              14:30, long if price is above max(open, previous close) x (1 + sigma), short if below min(...) x (1 - sigma),
              where sigma is the average absolute move from the open at that minute over the last 14 days. Held until a half
              hour check finds it back inside the band or across the day's average price, else out at 15:15
  lastleg     at 14:45 trade in the direction of the first half hour (09:45 close against the previous close), out at 15:15

A rule passes on an index only if it makes money after costs in 2022-23, in 2024-25 AND in 2026.
Costs a side: 0.030% (STT 0.05% on the sale since April 2026, exchange, stamp, GST, brokerage) plus 1 point Nifty,
2 points Bank Nifty of slippage. Spot candles stand in for futures; one lot (65 / 30).

Run from nautilus/:  .venv-naut/bin/python -m research.index_holdout
"""
from __future__ import annotations

from datetime import date, time as T
from pathlib import Path

import pandas as pd

from india_nt import history
from research import orb_enhance as oe

history.CACHE = Path("~/.tradingagents/cache/candles_long").expanduser()     # leaves the other research scripts' data alone
oe.FEE = FEE = 0.0003
INDEX = {"NIFTY": ("NSE_INDEX|Nifty 50", 65, 1.0), "BANKNIFTY": ("NSE_INDEX|Nifty Bank", 30, 2.0)}
PERIODS = {"2022-23": (date(2022, 1, 1), date(2023, 12, 31)), "2024-25": (date(2024, 1, 1), date(2025, 12, 31)),
           "2026": (date(2026, 1, 1), date(2026, 12, 16))}


def frame(key):
    d = pd.DataFrame(history.load(key, date(2022, 1, 1), date(2026, 12, 16)), columns=["ts", "o", "h", "l", "c", "v"])
    d["ts"] = pd.to_datetime(d.ts, utc=True).dt.tz_convert("Asia/Kolkata")
    return d.set_index("ts").sort_index()


def trade(entry, exit_, side, slip):
    entry, exit_ = entry + side * slip, exit_ - side * slip
    return (exit_ - entry) * side - FEE * (entry + exit_)


def noise(days, slip):
    checks = [T(h, m) for h in range(10, 15) for m in (0, 30) if (h, m) <= (14, 30)]
    history_, prev = [], None
    out = []
    for day_date, day, *_ in days:
        op = day.o.iloc[0]
        move = {t: abs(c / op - 1) for t, c in zip(day.index.time, day.c)}
        if len(history_) >= 14 and prev is not None:
            mean = day.c.expanding().mean()
            pos = entry = 0
            for ts, c in day.c.items():
                t = ts.time()
                if t >= T(15, 15):
                    break
                if t not in checks:
                    continue
                past = [m[t] for m in history_[-14:] if t in m]
                if not past:
                    continue
                s = sum(past) / len(past)
                up, dn = max(op, prev) * (1 + s), min(op, prev) * (1 - s)
                price = day.o[day.index > ts].iloc[0] if (day.index > ts).any() else c     # filled on the next minute
                if pos and (c - (max(up, mean[ts]) if pos > 0 else min(dn, mean[ts]))) * pos < 0:
                    out.append((day_date, trade(entry, price, pos, slip)))
                    pos = 0
                want = 1 if c > up else -1 if c < dn else 0
                if not pos and want:
                    pos, entry = want, price
            if pos:
                late = day[day.index.time >= T(15, 15)]
                out.append((day_date, trade(entry, late.o.iloc[0] if len(late) else day.c.iloc[-1], pos, slip)))
        history_.append(move)
        prev = day.c.iloc[-1]
    return out


def lastleg(days, slip):
    out = []
    for day_date, day, _b, _atr, prev in days:
        first = day[day.index.time < T(9, 45)]
        a, b = day[day.index.time >= T(14, 45)], day[day.index.time >= T(15, 15)]
        if first.empty or a.empty or b.empty or pd.isna(prev):
            continue
        side = 1 if first.c.iloc[-1] > prev else -1
        out.append((day_date, trade(a.o.iloc[0], b.o.iloc[0], side, slip)))
    return out


def main():
    passed = []
    for name, (key, lot, slip) in INDEX.items():
        d = frame(key)
        days = oe.days_of(d)
        print(f"\n{name}: {days[0][0]} to {days[-1][0]}, {len(days)} days")
        rows = {label: [(dd, p) for dd, day, b, atr, prev in days for p, _ in oe.one_day(day, b, atr, prev, opt, slip)]
                for label, opt in oe.VARIANTS.items()}
        rows["noise"], rows["lastleg"] = noise(days, slip), lastleg(days, slip)
        for label, trades in rows.items():
            cells, nets = [], []
            for period, (a, b) in PERIODS.items():
                r = [p * lot for dd, p in trades if a <= dd <= b]
                gains, losses = sum(x for x in r if x > 0), -sum(x for x in r if x < 0)
                nets.append(sum(r))
                cells.append(f"{period}: n={len(r):4d} pf={gains / losses if losses else 0:4.2f} net={sum(r):+10,.0f}")
            if all(n > 0 for n in nets):
                passed.append(f"{name} {label}")
            print(f"  {label:8s} | " + " | ".join(cells), flush=True)
    print("\nPASSED (money in all three periods):", passed or "none")


if __name__ == "__main__":
    main()
