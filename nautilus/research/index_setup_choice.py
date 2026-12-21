"""Which strategies, exits and parameters should each index's paper book use? Chosen on 2022-24, checked on 2025-26.

Decision rules, written before the run:
  * ORB on or off: judged on the whole book for the index (one strategy holds a contract at a time, as live). Off if the book without it
    does better in BOTH periods.
  * Exit mode and parameters: take the best t-statistic on 2022-24 (at least 100 trades). Move away from the current value only if that
    choice also beats the current one in 2025-26 AND makes money there. Otherwise keep the current value.
2025-26 has already been looked at for the current values, so it is a check, not a clean holdout.

Exits run the live code (backend/exit_manager) on each candle as four prices (up candle O,L,H,C; down candle O,H,L,C). Costs as in
strategy_comparison.py. "live" exits = adaptive with the scratch and time stop off, which is how the app is set.

Run from nautilus/:  .venv-naut/bin/python -m research.index_setup_choice
"""
from __future__ import annotations

import itertools
import json
from multiprocessing import Pool

import numpy as np

from research import strategy_comparison as sc, strategy_comparison_orb_ranges as rr      # first: it puts the repo root on sys.path
from backend import exit_manager as em
from india_nt import signals as sg

M = sc.M
EXITS = {"fixed": em.ExitRules(mode="fixed"), "live": em.ExitRules(mode="adaptive", time_stop_min=0, scratch_after_r=0),
         "trailing": em.ExitRules(mode="trailing")}
RETEST = list(itertools.product((0.4, 0.5, 0.6, 1.0), (30, 60, 120), (1.5, 2.0, 2.5)))        # max width %, window min, reward:risk
FAILED = list(itertools.product((10, 15, 30), (0.3, 0.4, 0.6), (1.5, 2.0, 3.0)))              # window min, stop cap x ATR, reward:risk
NOW = {"retest": (0.5, 60, 1.5), "failed": (15, 0.4, 2.0)}


def walk(day, i, plan, rules):
    """(exit index, exit price) using the live exit rules."""
    long, entry, risk = plan.side == "BUY", plan.ref, abs(plan.ref - plan.stop)
    sgn = 1 if long else -1
    if risk <= 0 or risk / entry > sc.MAX_RISK or sgn * (entry - plan.stop) <= 0:
        return None
    o, h, l, c, m = day["o"], day["h"], day["l"], day["c"], day["m"]
    pos = em.Position(long=long, entry=entry, stop=plan.stop, target=entry + sgn * plan.rr * risk, opened_min=float(m[i]))
    for j in range(i + 1, len(m)):
        if m[j] >= sc.SQUARE:
            return j, o[j]
        for k, p in enumerate((o[j], l[j], h[j], c[j]) if c[j] >= o[j] else (o[j], h[j], l[j], c[j])):
            why = em.update(pos, p, float(m[j]), rules, can_extend=m[j] < M(14, 45))
            if why:
                return j, (p if k == 0 else pos.target if why == "target" else pos.stop)      # a gap fills at the open, not at the level
    return len(m) - 1, c[-1]


def failed(day, atr, prev, window, cap, reward):
    if atr is None or prev is None:
        return None
    pdh, pdl, c, m, h, l = prev["h"].max(), prev["l"].min(), day["c"], day["m"], day["h"], day["l"]
    hits = np.flatnonzero((m >= sc.OR_END) & (m < M(13, 30)) & ((c > pdh) | (c < pdl)))
    if not len(hits):
        return None
    i = hits[0]
    up, ext = c[i] > pdh, (h[i] if c[i] > pdh else l[i])
    for j in range(i + 1, min(i + 1 + window, len(m))):
        ext = max(ext, h[j]) if up else min(ext, l[j])
        if (up and c[j] < pdh) or (not up and c[j] > pdl):
            R = min(abs(ext - c[j]), cap * atr)
            return (j, sg.Plan("SELL" if up else "BUY", c[j], c[j] + R if up else c[j] - R, None, reward, "")) if R > 0.05 * atr else None
    return None


def retest(day, width, window, reward):
    return rr.signal(day, M(9, 45), "retest", sc.ENTRY_END, reward, 0, width, window)


def orb_from(day, ds, start):
    """The live ORB with both filters, looking from candle `start` on (it waits while another strategy holds the contract)."""
    masked = dict(day, m=np.where((np.arange(len(day["m"])) < start) & (day["m"] >= sc.OR_END), 0, day["m"]))
    return sc.orb(masked, ds, sc.OR_END, ("trend", "narrow"))


_DAYS: dict = {}


def days_of(index):
    if index not in _DAYS:
        out, daily, prev = [], [], None
        for d in sc.load_days(sc.CACHE / sc.INDEX[index][0]):
            ds = sg.DailyStats()
            ds.days, ds.day, ds.o = daily[-40:], str(d["date"]), float(d["o"][0])
            out.append((d, ds, ds.atr(), prev))
            daily.append((str(d["date"]), float(d["o"][0]), float(d["h"].max()), float(d["l"].min()), float(d["c"][-1])))
            prev = d
        _DAYS[index] = out
    return _DAYS[index]


def book(index, day, plan, px_out):
    _f, lot, spread = sc.INDEX[index]
    g = (1 if plan.side == "BUY" else -1) * (px_out - plan.ref) - sc.FEE["idx"] * (plan.ref + px_out) - spread
    return str(day["date"]), g * lot, g / abs(plan.ref - plan.stop)


def grid(task):
    index, strat, ex = task
    rows = {}
    for p in (RETEST if strat == "retest" else FAILED):
        t = []
        for day, _ds, atr, prev in days_of(index):
            hit = retest(day, *p) if strat == "retest" else failed(day, atr, prev, *p)
            out = hit and walk(day, *hit, EXITS[ex])
            if out:
                t.append(book(index, day, hit[1], out[1]))
        rows[p] = t
    return task, rows


def setup(task):
    index, strat, ex = task
    res = {"ORB only": [], f"{strat} only": [], f"ORB + {strat}": []}
    for day, ds, atr, prev in days_of(index):
        n = retest(day, *NOW["retest"]) if strat == "retest" else failed(day, atr, prev, *NOW["failed"])
        nx = n and walk(day, *n, EXITS[ex])
        o = orb_from(day, ds, 0)
        ox = o and walk(day, *o, EXITS["live"])
        if ox:
            res["ORB only"].append(book(index, day, o[1], ox[1]))
        if nx:
            res[f"{strat} only"].append(book(index, day, n[1], nx[1]))
        both = res[f"ORB + {strat}"]
        if ox and nx and n[0] < o[0] <= nx[0]:                 # the new strategy was in first: ORB waits
            o = orb_from(day, ds, nx[0] + 1)
            ox = o and walk(day, *o, EXITS["live"])
        elif ox and nx and o[0] <= n[0] <= ox[0]:              # ORB was in first: the new signal is lost
            nx = None
        for plan, x in ((o, ox), (n, nx)):
            if x:
                both.append(book(index, day, plan[1], x[1]))
    return task, res


def stat(t, lo, hi):
    x = [(n, r) for d, n, r in t if lo <= d[:4] <= hi]
    if len(x) < 2:
        return {"n": len(x), "net": 0, "pf": None, "t": 0.0}
    n, r = np.array([a for a, _ in x]), np.array([b for _, b in x])
    loss = -n[n <= 0].sum()
    return {"n": len(n), "net": int(round(n.sum())), "pf": round(float(n[n > 0].sum() / loss), 2) if loss else None,
            "t": round(float(r.mean() / (r.std(ddof=1) / len(r) ** 0.5)), 2)}


def show(name, t):
    a, b = stat(t, "2022", "2024"), stat(t, "2025", "2026")
    print(f"  {name:44s} 2022-24 n={a['n']:4d} PF={a['pf']} t={a['t']:+.2f} net={a['net']:+9,} | 2025-26 n={b['n']:4d} PF={b['pf']} t={b['t']:+.2f} net={b['net']:+9,}")
    return {"2022-24": a, "2025-26": b}


def main():
    pairs = list(itertools.product(sc.INDEX, ("retest", "failed")))
    with Pool(8) as pool:
        g = pool.map_async(grid, [(i, s, e) for i, s in pairs for e in EXITS], chunksize=1)
        s = pool.map_async(setup, [(i, s, e) for i, s in pairs for e in ("fixed", "live")], chunksize=1)
        grids, setups = dict(g.get()), dict(s.get())
    out = {"setups": {}, "grid": {}}
    print("WHOLE BOOK PER INDEX (current parameters; ORB with live filters and exits)")
    for (index, strat, ex), res in setups.items():
        print(f" {index}, {strat} with {ex} exits")
        out["setups"][f"{index} {strat} {ex}"] = {k: show(k, v) for k, v in res.items()}
    print("\nPARAMETERS: best on 2022-24 against the current value")
    for index, strat in pairs:
        cells = {(e, p): t for e in EXITS for p, t in grids[(index, strat, e)].items()}
        early = {k: stat(t, "2022", "2024") for k, t in cells.items()}
        late = {k: stat(t, "2025", "2026") for k, t in cells.items()}
        ok = [k for k in cells if early[k]["n"] >= 100]
        print(f" {index} {strat}: {len(cells)} combinations; money made in 2022-24: {sum(early[k]['net'] > 0 for k in cells)}, in 2025-26: "
              f"{sum(late[k]['net'] > 0 for k in cells)}, in both: {sum(early[k]['net'] > 0 and late[k]['net'] > 0 for k in cells)}; "
              f"correlation of the two periods' t: {np.corrcoef([early[k]['t'] for k in cells], [late[k]['t'] for k in cells])[0, 1]:+.2f}")
        for e in EXITS:
            show(f"current params, {e}", cells[(e, NOW[strat])])
        for k in sorted(ok, key=lambda k: -early[k]["t"])[:3]:
            show(f"best on 22-24: {k[0]} {k[1]}", cells[k])
        out["grid"][f"{index} {strat}"] = [{"exit": k[0], "params": k[1], "2022-24": early[k], "2025-26": late[k]} for k in cells]
    json.dump(out, open(sc.OUT / "index_setup_choice.json", "w"), indent=1)


if __name__ == "__main__":
    main()
