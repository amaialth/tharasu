"""Second round on the common engine (research/strategy_comparison.py): longer opening ranges, the retest entry, and bigger targets.
Variants were fixed before the run, taken from the video the user shared (60-min range, retest, time and range cuts) plus one bigger-target test.

Run from nautilus/:  .venv-naut/bin/python -m research.strategy_comparison_orb_ranges
"""
from __future__ import annotations

import json
from multiprocessing import Pool

import pandas as pd

from india_nt import signals as sg
from research import strategy_comparison as sc

M, OR_START = sc.M, sc.OR_START
VARIANTS = {   # name: (range end minute, mode, last entry minute, reward:risk, min range % of open, max range % of open, retest window min)
    "ORB 15-min (baseline)":                (M(9, 30), "first",  sc.ENTRY_END, 1.5, 0, 2.0, None),
    "ORB 30-min (baseline)":                (M(9, 45), "first",  sc.ENTRY_END, 1.5, 0, 2.0, None),
    "ORB 60-min first breakout":            (M(10, 15), "first", sc.ENTRY_END, 1.5, 0, 2.0, None),
    "ORB 30-min retest":                    (M(9, 45), "retest", sc.ENTRY_END, 1.5, 0, 2.0, None),
    "ORB 60-min retest":                    (M(10, 15), "retest", sc.ENTRY_END, 1.5, 0, 2.0, None),
    "ORB 30-min, entry before 12:00":       (M(9, 45), "first",  M(12, 0), 1.5, 0, 2.0, None),
    "ORB 60-min, range >0.5%, before 12:00": (M(10, 15), "first", M(12, 0), 1.5, 0.5, 2.0, None),
    "ORB 30-min retest, range <=0.5%, retest in 60 min": (M(9, 45), "retest", sc.ENTRY_END, 1.5, 0, 0.5, 60),
    "ORB 30-min, target 2.5R":              (M(9, 45), "first",  sc.ENTRY_END, 2.5, 0, 2.0, None),
    "ORB 60-min, target 2.5R":              (M(10, 15), "first", sc.ENTRY_END, 2.5, 0, 2.0, None),
}


def signal(day, end, mode, last, rr, lo_pct, hi_pct, win):
    k = (day["m"] >= OR_START) & (day["m"] < end)
    if not k.any():
        return None
    hi, lo = day["h"][k].max(), day["l"][k].min()
    width, open_px = hi - lo, day["o"][0]
    if width <= 0 or width / hi > hi_pct / 100 or width / open_px * 100 < lo_pct:
        return None
    c, m = day["c"], day["m"]
    first_i = state = side = None
    for i in range(len(m)):
        if m[i] < end or m[i] >= last:
            continue
        if mode == "first":
            if c[i] > hi:
                return i, sg.Plan("BUY", c[i], lo, None, rr, "orb")
            if c[i] < lo:
                return i, sg.Plan("SELL", c[i], hi, None, rr, "orb")
            continue
        # retest: break out, close back inside, close beyond the same side again
        if state is None:
            if c[i] > hi or c[i] < lo:
                state, side, first_i = "out", (1 if c[i] > hi else -1), i
        elif state == "out":
            if lo <= c[i] <= hi:
                state = "in"
        elif state == "in":
            if win is not None and m[i] - m[first_i] > win:
                return None
            if side > 0 and c[i] > hi:
                return i, sg.Plan("BUY", c[i], lo, None, rr, "retest")
            if side < 0 and c[i] < lo:
                return i, sg.Plan("SELL", c[i], hi, None, rr, "retest")
            if (side > 0 and c[i] < lo) or (side < 0 and c[i] > hi):
                return None                                    # it went through the other side: not a retest of the same break
    return None


def run_instrument(args):
    name, kind, csv, lot, spread, *_ = args
    days, daily, trades = sc.load_days(csv), [], []
    for day in days:
        for label, (end, mode, last, rr, lo_pct, hi_pct, win) in VARIANTS.items():
            hit = signal(day, end, mode, last, rr, lo_pct, hi_pct, win)
            if hit is None:
                continue
            i, plan = hit
            res = sc.simulate(day, i, plan, rr)
            if res is None:
                continue
            j, px_out, reason = res
            side = 1 if plan.side == "BUY" else -1
            qty = lot if kind == "idx" else max(1, int(sc.EQ_NOTIONAL // plan.ref))
            gross = side * (px_out - plan.ref)
            cost = sc.FEE[kind] * (plan.ref + px_out) + (spread if kind == "idx" else sc.EQ_SPREAD * plan.ref)
            trades.append((name, label, day["date"].isoformat(), int(day["m"][j]), plan.side, reason,
                           round(gross * qty, 2), round((gross - cost) * qty, 2), round((gross - cost) / abs(plan.ref - plan.stop), 4)))
        daily.append(day["date"])
    return trades


def main():
    with Pool(6) as pool:
        rows = [t for part in pool.map(run_instrument, sc.jobs()) for t in part]
    df = pd.DataFrame(rows, columns=["inst", "strategy", "date", "exit_m", "side", "reason", "gross", "net", "r"])
    df["year"] = df.date.str[:4]
    groups = {"NIFTY": df[df.inst == "NIFTY"], "BANKNIFTY": df[df.inst == "BANKNIFTY"], "10 CORE STOCKS (pooled)": df[~df.inst.isin(["NIFTY", "BANKNIFTY"])]}
    out = {}
    for g, d in groups.items():
        out[g] = {}
        for s in VARIANTS:
            x = d[d.strategy == s]
            out[g][s] = {"all": sc.metrics(x), "2022-24": sc.metrics(x[x.year <= "2024"]), "2025-26": sc.metrics(x[x.year >= "2025"]),
                         **{y: sc.metrics(x[x.year == y]) for y in sorted(df.year.unique())}}
    json.dump(out, open(sc.OUT / "strategy_comparison_orb_ranges.json", "w"), indent=1)
    for g, d in out.items():
        print(f"\n== {g}")
        for s, v in d.items():
            a = v["all"]
            if not a["n"]:
                print(f"  {s:52s} no trades")
                continue
            print(f"  {s:52s} n={a['n']:5d} win={a['win']:4.1f}% PF={a['pf']} expR={a['exp_r']:+.3f} t={a['t']} net={a['net']:+,} (gross {a['gross']:+,}) "
                  f"| 22-24 {v['2022-24'].get('net')} | 25-26 {v['2025-26'].get('net')} | by year {[v[y].get('net') for y in ('2022','2023','2024','2025','2026')]}")


if __name__ == "__main__":
    main()
