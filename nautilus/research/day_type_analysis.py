"""Do the strategies work better on particular kinds of days? Uses the trades from research/strategy_comparison.py.

Day kinds (all known BEFORE the entry, fixed in advance, nothing searched for):
  weekday              Monday..Friday
  expiry               Nifty weekly expiry (Thursday to Aug 2025, Tuesday after); Bank Nifty monthly expiry (last Thursday / Tuesday)
  volatility           yesterday's 14-day ATR above / below its own trailing 120-day median
  gap                  |open vs yesterday's close| over 0.5% / under
  month position       first 3 / last 3 trading days of the month / the rest
A slice only counts as "consistent" if it is positive after costs in BOTH 2022-24 and 2025-26, on BOTH indices, AND on the pooled stocks
(stocks use Nifty's day kinds). With ~100 slices a few will look good by chance, so this screen is the only thing treated as a lead.

Run from nautilus/:  .venv-naut/bin/python -m research.day_type_analysis
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import numpy as np
import pandas as pd

from research import strategy_comparison as sc

STRATS = ["ORB 15-min", "ORB 30-min", "PDH/PDL failed breakout", "Gap follow", "PDH/PDL breakout"]
CACHE = sc.CACHE


def daily(csv):
    rows = [(d["date"], d["o"][0], d["h"].max(), d["l"].min(), d["c"][-1]) for d in sc.load_days(csv)]
    d = pd.DataFrame(rows, columns=["date", "o", "h", "l", "c"]).set_index("date")
    pc = d.c.shift(1)
    tr = pd.concat([d.h - d.l, (d.h - pc).abs(), (d.l - pc).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14).mean().shift(1)                       # known before the day
    out = pd.DataFrame(index=d.index)
    out["weekday"] = [x.strftime("%a") for x in d.index]
    out["vol"] = np.where(atr > atr.rolling(120).median().shift(0), "high-vol", "low-vol")
    out.loc[atr.isna() | atr.rolling(120).median().isna(), "vol"] = None
    gap = (d.o / pc - 1).abs() * 100
    out["gap"] = np.where(gap > 0.5, "gap>0.5%", "gap<=0.5%")
    out.loc[pc.isna(), "gap"] = None
    pos = []
    months = pd.Series(d.index).groupby([x.strftime("%Y-%m") for x in d.index])
    first, last = {}, {}
    for m, g in months:
        ds = list(g)
        for x in ds[:3]: first[x] = 1
        for x in ds[-3:]: last[x] = 1
    out["month"] = ["month-start" if x in first else "month-end" if x in last else "mid-month" for x in d.index]
    return out


def expiry_flags(index_name, idx):
    out = {}
    days = list(idx)
    for x in days:
        wd_exp = 3 if x < date(2025, 9, 1) else 1
        if index_name == "NIFTY":
            out[x] = x.weekday() == wd_exp or (x.weekday() == wd_exp - 1 and False)
        else:
            last = max(y for y in days if y.year == x.year and y.month == x.month and y.weekday() == wd_exp) if any(
                y.year == x.year and y.month == x.month and y.weekday() == wd_exp for y in days) else None
            out[x] = last == x
    return pd.Series(out)


def metrics_row(x):
    m = sc.metrics(x)
    return m


def main():
    trades = pd.read_csv(sc.OUT / "strategy_comparison_trades.csv")
    trades = trades[trades.strategy.isin(STRATS)]
    trades["d"] = pd.to_datetime(trades.date).dt.date
    feats = {n: daily(CACHE / f) for n, (f, _l, _s) in sc.INDEX.items()}
    for n in feats:
        feats[n]["expiry"] = np.where(expiry_flags(n, feats[n].index).reindex(feats[n].index).values, "expiry-day", "other-day")
    kinds = ["weekday", "expiry", "vol", "gap", "month"]
    rows = []
    for inst, grp in (("NIFTY", trades[trades.inst == "NIFTY"]), ("BANKNIFTY", trades[trades.inst == "BANKNIFTY"]),
                      ("STOCKS", trades[~trades.inst.isin(["NIFTY", "BANKNIFTY"])])):
        f = feats["BANKNIFTY" if inst == "BANKNIFTY" else "NIFTY"]
        for s in STRATS:
            x = grp[grp.strategy == s].copy()
            for k in kinds:
                x[k] = x.d.map(f[k]) if k in f else None
                for val, g in x.dropna(subset=[k]).groupby(k):
                    early, late = g[g.date < "2025"], g[g.date >= "2025"]
                    m = sc.metrics(g)
                    if m["n"] >= 20:
                        rows.append({"inst": inst, "strategy": s, "kind": k, "slice": val, "n": m["n"], "pf": m["pf"], "net": m["net"], "exp_r": m["exp_r"], "t": m["t"],
                                     "net_22_24": round(early.net.sum()), "net_25_26": round(late.net.sum())})
    df = pd.DataFrame(rows)
    df.to_csv(sc.OUT / "day_type_slices.csv", index=False)
    key = ["strategy", "kind", "slice"]
    piv = df.pivot_table(index=key, columns="inst", values=["net", "net_22_24", "net_25_26", "n"], aggfunc="first")
    good = piv[((piv["net_22_24"] > 0) & (piv["net_25_26"] > 0)).all(axis=1)]
    print(f"{len(df)} slices with >=20 trades; chance alone would produce several that look good.")
    print("\nSlices positive after costs in BOTH halves on Nifty, BankNifty AND stocks:")
    print(good[["n", "net"]].to_string() if len(good) else "  none")
    both = piv[((piv["net_22_24"][["NIFTY", "BANKNIFTY"]] > 0) & (piv["net_25_26"][["NIFTY", "BANKNIFTY"]] > 0)).all(axis=1)]
    print("\nPositive in both halves on BOTH INDICES (stocks ignored):")
    print(both[["n", "net"]].to_string() if len(both) else "  none")
    print("\nBest 12 single slices by t-stat (indices only, n>=40) - for reading, not for trusting:")
    print(df[(df.inst != "STOCKS") & (df.n >= 40)].sort_values("t", ascending=False).head(12).to_string(index=False))
    print("\nWorst 8:")
    print(df[(df.inst != "STOCKS") & (df.n >= 40)].sort_values("t").head(8).to_string(index=False))


if __name__ == "__main__":
    main()
