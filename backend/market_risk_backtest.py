"""Backtest of the daily verdict's risk rule (backend/market_risk.py).  Run:  python -m backend.market_risk_backtest

Tuned on sessions to 2017, checked on 2018 onward. AUC: 0.5 is a coin toss, 1.0 is perfect."""

import numpy as np
import pandas as pd

from backend import market_risk as mr


def auc(signal: pd.Series, hit: pd.Series) -> float:
    k, a = signal.rank(), hit.sum()
    return (k[hit].sum() - a * (a + 1) / 2) / (a * (len(hit) - a))


def main() -> None:
    nifty, vix = mr.load_market("max")
    t = mr.daily_table(nifty, vix)
    no_vix = mr.daily_table(nifty, vix.iloc[:0])["expected"].reindex(t.index)
    v, r = vix.reindex(nifty.index).ffill(), nifty["Close"].pct_change() * 100
    others = {"the rule": t["expected"], "without VIX": no_vix, "VIX level": v.shift(1), "VIX / its 250-day median": (v / v.rolling(250).median()).shift(1),
              "20-day volatility": r.rolling(20).std().shift(1)}
    start = v.dropna().index[0]
    for name, part in (("to 2017", t[[start < d and d.year <= 2017 for d in t.index]]), ("2018 on", t[[d.year > 2017 for d in t.index]])):
        print(f"\n===== {name}: {len(part)} sessions, expected {part.expected.median():.2f}% vs actual {part.actual.median():.2f}% (medians)")
        for label, s in others.items():
            s = s.reindex(part.index).dropna()
            p = part.loc[s.index]
            print(f"  {label:26s} AUC for a move over 1.5%: {auc(s, p.ret.abs() > 1.5):.3f}   for a fall over 1.5%: {auc(s, p.ret < -1.5):.3f}   link to direction: {s.corr(p.ret, method='spearman'):+.3f}")
        g = part.groupby("verdict")
        print(pd.DataFrame({"days %": g.size() / len(part) * 100, "avg range %": g.actual.mean(), "moves >1.5% (%)": g.ret.apply(lambda x: (x.abs() > 1.5).mean() * 100),
                            "falls >1.5% (%)": g.ret.apply(lambda x: (x < -1.5).mean() * 100), "avg return %": g.ret.mean()}).round(2).to_string())
        size = part.expected.map(mr.position_size)
        for label, s in (("always full size", 1.0), ("sized by the rule", size), ("old rule: nothing on red days", (part.verdict != "RED").astype(float))):
            x = part.ret * s
            eq = (1 + x / 100).cumprod()
            print(f"  Nifty held, {label:30s} return {x.mean() * 250:5.1f}%/yr, volatility {x.std() * 250 ** 0.5:4.1f}%, return/risk {x.mean() / x.std() * 250 ** 0.5:.2f}, "
                  f"worst fall {(eq / eq.cummax() - 1).min() * 100:.1f}%, worst day {x.min():.1f}%")


if __name__ == "__main__":
    np.seterr(all="ignore")
    main()
