"""One common backtest of every intraday strategy in the app, on 5 years of 1-minute candles (2022-2026).

Run from nautilus/:  .venv-naut/bin/python -m research.strategy_comparison                 # skips fills in locked stocks
                     .venv-naut/bin/python -m research.strategy_comparison --circuits off   # fills anyway, as before 22 Dec 2026
                     .venv-naut/bin/python -m research.strategy_comparison --compare        # both, on the core and on every cached stock

Why a separate engine: replaying 5 years of ticks through Nautilus for every strategy would take many hours. This engine reuses the
app's own pure signal code (india_nt/signals.py: orb_gate, gap_plan, CrossTrend, Vwap, vwap_plan) so the entry rules are the live
ones, and applies ONE exit and cost model to all of them, so the numbers can be compared. It is NOT the live exit manager.

Common rules (fixed before the run, nothing tuned):
  * Signals are read on the CLOSE of each 1-minute candle and entered at that close (the live node enters on the next quote).
  * One trade per instrument per day. A filter that refuses a breakout does not end the day: a later breakout can still trade.
  * Exit: stop or target, whichever the later candles touch first (stop first when one candle touches both), else 15:15 at the close.
  * Stop and target: the strategy's own (opening-range edge, ATR multiple, ...); target = reward:risk x risk unless the plan gives one.
  * A plan whose stop is more than 3% from the entry is refused (as live).
  * Costs: the app's own fee rates per side (futures 0.0125%, equity 0.027%) plus a flat spread (Nifty 1 pt, BankNifty 2 pt, equity 0.03%).
  * Index = spot index as a proxy for the futures, current lot sizes (Nifty 65, BankNifty 30). Equity = Rs 1,00,000 notional per trade.
  * Circuits: no entry while the next candle is locked against it (nobody selling to a buyer, or buying from a short), and an exit
    waits for the first candle that isn't locked and takes its open, the next day if need be. backend/circuits.py finds the locks.
  * Equity trades of the 10 CORE stocks are pooled; the live cap of 3 open positions is NOT applied, so counts are higher than live.
"""
from __future__ import annotations

import json
import sys
import warnings
from datetime import date, datetime
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "nautilus"))
from backend.circuits import MIN_RUN, locked_minutes   # noqa: E402
from india_nt import signals as sg                     # noqa: E402

CACHE = Path("~/.tradingagents/cache/candles_long").expanduser()
OUT = Path("~/.tradingagents/research").expanduser()
INDEX = {"NIFTY": ("NSE_INDEX_Nifty_50_1m.csv", 65, 1.0), "BANKNIFTY": ("NSE_INDEX_Nifty_Bank_1m.csv", 30, 2.0)}
CORE = ("RELIANCE", "HDFCBANK", "ICICIBANK", "INFY", "TCS", "SBIN", "BHARTIARTL", "ITC", "LT", "AXISBANK")
FEE = {"idx": 0.000125, "eq": 0.00027}
EQ_SPREAD, EQ_NOTIONAL, MAX_RISK = 0.0003, 100_000, 0.03
M = lambda h, m: h * 60 + m                              # noqa: E731
OR_START, OR_END, OR30_END, ENTRY_END, SQUARE = M(9, 15), M(9, 30), M(9, 45), M(14, 30), M(15, 15)

STRATEGIES = ["ORB 15-min", "ORB + trend filter", "ORB + narrow filter", "ORB + both filters", "ORB 30-min",
              "PDH/PDL breakout", "PDH/PDL failed breakout", "Gap follow", "Gap fade", "EMA trend (5-min 9/21)", "VWAP pullback"]


# ------------------------------------------------------------------ data
def load_days(csv: Path, min_run: int | None = MIN_RUN) -> list[dict]:
    """Sessions, oldest first. "lock" is None when min_run is None (fill in locked stocks too)."""
    d = pd.read_csv(csv, header=None, usecols=range(6), names=["ts", "o", "h", "l", "c", "v"])
    ts = pd.to_datetime(d.ts.str[:19])
    d["day"], d["m"] = ts.dt.date, ts.dt.hour * 60 + ts.dt.minute
    out, prev_close = [], None
    for day, g in d.groupby("day"):
        g = g[(g.m >= OR_START) & (g.m <= M(15, 29))]
        if len(g) < 300:                                       # half sessions / bad days
            continue
        lock = None
        if min_run is not None and prev_close is not None:
            lock = locked_minutes(g.h.values.tolist(), g.l.values.tolist(), prev_close, min_run)
            lock = lock if any(lock) else None
        prev_close = float(g.c.values[-1])
        out.append({"lock": lock, "date": day, "m": g.m.values, "o": g.o.values, "h": g.h.values, "l": g.l.values, "c": g.c.values, "v": g.v.values})
    return out


# ------------------------------------------------------------------ trade simulation
def can_enter(day: dict, i: int, side: int) -> bool:
    """An order sent at the close of candle i fills in the next one: is anyone on the other side there?"""
    lock = day.get("lock")
    return lock is None or lock[min(i + 1, len(lock) - 1)] != side


def get_out(day: dict, j: int, price: float, reason: str, side: int, later: list[dict]) -> tuple[int, float, str]:
    """The exit due in candle j, or the first open after it when the stock was locked against us."""
    lock = day.get("lock")
    if lock is None or lock[j] != -side:
        return j, price, reason
    for n, d in enumerate([day, *later]):
        lk = d.get("lock")
        for k in range(j + 1 if n == 0 else 0, len(d["m"])):
            if lk is None or lk[k] != -side:
                return (k if n == 0 else len(day["m"]) - 1), d["o"][k], f"{reason} (locked)"
    return j, price, reason                                    # still locked when the data ends


def simulate(day: dict, i: int, plan: sg.Plan, default_rr: float, later: list[dict] | None = None) -> tuple[int, float, str] | None:
    entry, stop = plan.ref, plan.stop
    side = 1 if plan.side == "BUY" else -1
    risk = abs(entry - stop)
    if risk <= 0 or risk / entry > MAX_RISK or side * (entry - stop) <= 0:
        return None
    rr = plan.rr or default_rr
    target = entry + side * rr * risk
    if plan.target is not None and side * (plan.target - entry) >= risk:
        target = plan.target
    if not can_enter(day, i, side):
        return None
    out = lambda j, price, why: get_out(day, j, price, why, side, later or [])     # noqa: E731
    h, l, c, m = day["h"], day["l"], day["c"], day["m"]
    for j in range(i + 1, len(m)):
        if side > 0:
            if l[j] <= stop:
                return out(j, stop, "stop")
            if h[j] >= target:
                return j, target, "target"
        else:
            if h[j] >= stop:
                return out(j, stop, "stop")
            if l[j] <= target:
                return j, target, "target"
        if m[j] >= SQUARE:
            return out(j, c[j], "time")
    return out(len(m) - 1, c[-1], "time")


# ------------------------------------------------------------------ entry rules (pure signals reused from the app)
def rng_of(day: dict, end: int):
    k = (day["m"] >= OR_START) & (day["m"] < end)
    return (day["h"][k].max(), day["l"][k].min()) if k.any() else (None, None)


def orb(day, ds, end, filters):
    hi, lo = rng_of(day, end)
    if hi is None or hi - lo <= 0 or (hi - lo) / hi > 0.02:
        return None
    cfg = {"trend": "trend" in filters, "narrow": "narrow" in filters, "trend_days": 10, "narrow_mult": 0.4}
    c, m = day["c"], day["m"]
    for i in range(len(m)):
        if m[i] < end or m[i] >= ENTRY_END:
            continue
        if c[i] > hi:
            word, plan = "BUY", sg.Plan("BUY", c[i], lo, None, 1.5, "orb")
        elif c[i] < lo:
            word, plan = "SELL", sg.Plan("SELL", c[i], hi, None, 1.5, "orb")
        else:
            continue
        if filters and not sg.orb_gate(word, ds, hi - lo, cfg)[0]:
            continue                                            # refused: a later breakout can still trade
        return i, plan
    return None


def pdh_breakout(day, ds, prev):
    atr = ds.atr()
    if atr is None or prev is None:
        return None
    pdh, pdl, R = prev["h"].max(), prev["l"].min(), 0.25 * atr
    c, m = day["c"], day["m"]
    for i in range(len(m)):
        if m[i] < OR_END or m[i] >= M(14, 0):
            continue
        if c[i] > pdh:
            return i, sg.Plan("BUY", c[i], c[i] - R, None, 2.0, "pdh")
        if c[i] < pdl:
            return i, sg.Plan("SELL", c[i], c[i] + R, None, 2.0, "pdl")
    return None


def pdh_failed(day, ds, prev):
    atr = ds.atr()
    if atr is None or prev is None:
        return None
    pdh, pdl = prev["h"].max(), prev["l"].min()
    c, m, h, l = day["c"], day["m"], day["h"], day["l"]
    for i in range(len(m)):
        if m[i] < OR_END or m[i] >= M(13, 30) or not (c[i] > pdh or c[i] < pdl):
            continue
        up = c[i] > pdh
        ext = h[i] if up else l[i]
        for j in range(i + 1, min(i + 16, len(m))):
            ext = max(ext, h[j]) if up else min(ext, l[j])
            if (up and c[j] < pdh) or (not up and c[j] > pdl):
                R = min(abs(ext - c[j]), 0.4 * atr)
                if R > 0.05 * atr:
                    side = "SELL" if up else "BUY"
                    return j, sg.Plan(side, c[j], c[j] + R if up else c[j] - R, None, 2.0, "failed")
                return None
        return None                                             # first excursion only, as in the earlier test
    return None


def gap(day, ds, mode):
    g = sg.gap_pct(ds.o, ds.prev_close)
    hi, lo = rng_of(day, OR_END)
    if g is None or hi is None:
        return None
    cfg = {"rr": 1.5, "min_gap": 0.5, "max_gap": 3.0, "fade_min": 1.0}
    c, m = day["c"], day["m"]
    for i in range(len(m)):
        if m[i] < OR_END or m[i] >= ENTRY_END:
            continue
        p = sg.gap_plan(mode, g, ds.o, ds.prev_close, hi, lo, c[i], c[i], cfg)
        if p is not None:
            return i, p
    return None


def ema_trend(day):
    ct, c, m = sg.CrossTrend(9, 21, 14, 5), day["c"], day["m"]
    for i in range(len(m)):
        sig = ct.update(float(m[i] * 60), float(c[i]))
        if sig is not None and M(9, 45) <= m[i] < ENTRY_END:
            return i, sg.cross_plan(sig, c[i], c[i], {"atr_mult": 1.5, "rr": 2.0})
    return None


def vwap_pullback(day):
    if not (day["v"] > 0).any():
        return None                                              # indices carry no volume, as in the live node
    vw, ct, c, m, v = sg.Vwap(), sg.CrossTrend(9, 21, 14, 5), day["c"], day["m"], day["v"]
    hist, above, bars = [], 0, 0
    cfg = {"touch_pct": 0.05, "min_above": 0.7, "atr_mult": 1.0, "rr": 1.5}
    for i in range(len(m)):
        ts = float(m[i] * 60)
        before = ct.count
        ct.update(ts, float(c[i]))
        vw.update(float(c[i]), float(v[: i + 1].sum()))
        if vw.value:
            hist.append((ts, vw.value))
        if ct.count > before and vw.value:
            bars += 1
            above += 1 if ct.prev_close > vw.value else 0
        if not (M(10, 0) <= m[i] < ENTRY_END) or vw.value is None or not ct.atr or bars < 6 or not hist or ts - hist[0][0] < 900:
            continue
        old = next((x for t, x in hist if t >= ts - 900), None)
        if old is None:
            continue
        slope, share = (vw.value - old) / old * 100, above / bars
        bias, pct = (1, share) if share >= 0.5 else (-1, 1 - share)
        p = sg.vwap_plan(bias, vw.value, slope, pct, c[i], c[i], ct.atr, cfg)
        if p is not None:
            return i, p
    return None


# ------------------------------------------------------------------ one instrument
def run_instrument(args):
    name, kind, csv, qty_rule, spread, min_run, only = args
    days = load_days(csv, min_run)
    daily: list[tuple] = []
    trades = []
    for n, day in enumerate(days):
        ds = sg.DailyStats()
        ds.days = daily[-40:]
        ds.day, ds.o = day["date"].isoformat(), float(day["o"][0])
        prev = days[n - 1] if n else None
        sigs = {
            "ORB 15-min": lambda: orb(day, ds, OR_END, ()),
            "ORB + trend filter": lambda: orb(day, ds, OR_END, ("trend",)),
            "ORB + narrow filter": lambda: orb(day, ds, OR_END, ("narrow",)),
            "ORB + both filters": lambda: orb(day, ds, OR_END, ("trend", "narrow")),
            "ORB 30-min": lambda: orb(day, ds, OR30_END, ()),
            "PDH/PDL breakout": lambda: pdh_breakout(day, ds, prev),
            "PDH/PDL failed breakout": lambda: pdh_failed(day, ds, prev),
            "Gap follow": lambda: gap(day, ds, "follow"),
            "Gap fade": lambda: gap(day, ds, "fade"),
            "EMA trend (5-min 9/21)": lambda: ema_trend(day),
            "VWAP pullback": lambda: vwap_pullback(day),
        }
        for strat, fn in sigs.items():
            if only and strat not in only:
                continue
            try:
                hit = fn()
                if hit is None:
                    continue
                i, plan = hit
                res = simulate(day, i, plan, 1.5, days[n + 1:n + 11])
                if res is None:
                    continue
                j, px_out, reason = res
                side = 1 if plan.side == "BUY" else -1
                qty = qty_rule if kind == "idx" else max(1, int(EQ_NOTIONAL // plan.ref))
                gross = side * (px_out - plan.ref)
                cost = FEE[kind] * (plan.ref + px_out) + (spread if kind == "idx" else EQ_SPREAD * plan.ref)
                risk = abs(plan.ref - plan.stop)
                trades.append((name, strat, day["date"].isoformat(), int(day["m"][j]), plan.side, reason,
                               round(gross * qty, 2), round((gross - cost) * qty, 2), round((gross - cost) / risk, 4)))
            except Exception as exc:                            # noqa: BLE001 - one bad day must not sink 5 years
                trades.append((name, strat, day["date"].isoformat(), 0, "ERR", repr(exc)[:60], 0.0, 0.0, 0.0))
        daily.append((day["date"].isoformat(), float(day["o"][0]), float(day["h"].max()), float(day["l"].min()), float(day["c"][-1])))
    return trades


def jobs(min_run: int | None = MIN_RUN, only: tuple = ()):
    out = [(n, "idx", CACHE / f, lot, sp, min_run, only) for n, (f, lot, sp) in INDEX.items()]
    from india_nt.instruments import load_equities
    for sym, (_eq, key) in load_equities(list(CORE)).items():
        out.append((sym, "eq", CACHE / (key.replace("|", "_").replace(" ", "_") + "_1m.csv"), 0, 0.0, min_run, only))
    return out


def every_stock(min_run: int | None, only: tuple):
    return [(f.stem, "eq", f, 0, 0.0, min_run, only) for f in sorted(CACHE.glob("NSE_EQ_*_1m.csv"))]


COLUMNS = ["inst", "strategy", "date", "exit_m", "side", "reason", "gross", "net", "r"]
BREAKOUTS = ("ORB 15-min", "ORB 30-min", "PDH/PDL breakout", "Gap follow")


def run(jobs_: list) -> pd.DataFrame:
    with Pool(6) as pool:
        rows = [t for part in pool.map(run_instrument, jobs_) for t in part]
    return pd.DataFrame(rows, columns=COLUMNS)


def compare() -> None:
    """How much filling in locked stocks flattered the results. 1 flat minute is the strictest reading, 3 the normal one."""
    result = {}
    for label, make in (("10 core stocks", lambda k: [j for j in jobs(k) if j[1] == "eq"]), ("every cached stock", lambda k: every_stock(k, BREAKOUTS))):
        for name, k in (("fills anyway", None), ("3 flat minutes", 3), ("1 flat minute", 1)):
            df = run(make(k))
            errs = int((df.side == "ERR").sum())
            for s in STRATEGIES:
                x = df[(df.strategy == s) & (df.side != "ERR")]
                if len(x):
                    result.setdefault(label, {}).setdefault(s, {})[name] = {**metrics(x), "late_exits": int(x.reason.str.contains("locked").sum()), "errors": errs}
        for s, v in result[label].items():
            print(f"{label:20s} {s:26s} " + " | ".join(f"{n}: n={m['n']} PF={m['pf']} R={m['exp_r']:+.4f} net={m['net']:+,} late={m['late_exits']} err={m['errors']}" for n, m in v.items()))
    json.dump(result, open(OUT / "strategy_comparison_circuits.json", "w"), indent=1)


# ------------------------------------------------------------------ reporting
def metrics(df: pd.DataFrame) -> dict:
    if df.empty:
        return {"n": 0}
    df = df.sort_values(["date", "exit_m"])
    p, g, r = df.net.values, df.gross.values, df.r.values
    w, l = p[p > 0], p[p <= 0]
    eq = np.cumsum(p)
    sd = r.std(ddof=1) if len(r) > 1 else 0
    return {"n": int(len(p)), "win": round(100 * (p > 0).mean(), 1), "pf": round(w.sum() / -l.sum(), 2) if l.sum() < 0 else None,
            "net": round(p.sum()), "gross": round(g.sum()), "exp_r": round(r.mean(), 3), "t": round(r.mean() / (sd / len(r) ** 0.5), 2) if sd else None,
            "avg": round(p.mean()), "dd": round((np.maximum.accumulate(eq) - eq).max())}


def main():
    if "--compare" in sys.argv:
        return compare()
    df = run(jobs(None if sys.argv[1:] == ["--circuits", "off"] else MIN_RUN))
    errs = df[df.side == "ERR"]
    df = df[df.side != "ERR"]
    df["year"] = df.date.str[:4]
    df.to_csv(OUT / "strategy_comparison_trades.csv", index=False)
    groups = {"NIFTY": df[df.inst == "NIFTY"], "BANKNIFTY": df[df.inst == "BANKNIFTY"],
              "10 CORE STOCKS (pooled)": df[~df.inst.isin(["NIFTY", "BANKNIFTY"])]}
    result = {"generated": datetime.now().isoformat(timespec="seconds"), "errors": len(errs), "groups": {}}
    for gname, g in groups.items():
        result["groups"][gname] = {}
        for s in STRATEGIES:
            x = g[g.strategy == s]
            result["groups"][gname][s] = {"all": metrics(x), **{y: metrics(x[x.year == y]) for y in sorted(df.year.unique())},
                                          "2022-24": metrics(x[x.year <= "2024"]), "2025-26": metrics(x[x.year >= "2025"]),
                                          "long": metrics(x[x.side == "BUY"]), "short": metrics(x[x.side == "SELL"])}
    json.dump(result, open(OUT / "strategy_comparison.json", "w"), indent=1)
    for gname, d in result["groups"].items():
        print(f"\n== {gname}")
        for s, v in d.items():
            a = v["all"]
            if not a["n"]:
                print(f"  {s:26s} no trades")
                continue
            print(f"  {s:26s} n={a['n']:5d} win={a['win']:4.1f}% PF={a['pf']} expR={a['exp_r']:+.3f} t={a['t']} net=Rs{a['net']:+,} (gross {a['gross']:+,}) dd={a['dd']:,}"
                  f" | 22-24 PF={v['2022-24'].get('pf')} net={v['2022-24'].get('net')} | 25-26 PF={v['2025-26'].get('pf')} net={v['2025-26'].get('net')}")


if __name__ == "__main__":
    main()
