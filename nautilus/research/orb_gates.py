"""Regime gates and entry confirmation on the app's own index-futures ORB. All rules fixed before the run; every row is printed.

Gates (yesterday's daily data only):  vol    skip when the 14-day ATR is under its own 20-day median
                                      trend  long only if the close was above its 20-day EMA, short only if below
                                      wide   skip when the opening range is over 0.55 x the 14-day ATR
Entry:  close   a 5-minute candle must close outside the range (entry on the next tick still outside it)
        2close  two such candles in a row
        11:00   no entry after 11:00
Gates are measured on the live exits with the time stop off ("nts"), as are the entry rules.
jan-may is the period nothing had looked at before; jun-sep and sep-dec are the halves used so far.
"""
import json, warnings
from datetime import date, time as T
from pathlib import Path
warnings.filterwarnings("ignore")
import pandas as pd
from india_nt import backtest as B, orb_base

PERIODS = (("jan-may", date(2026, 1, 1), date(2026, 5, 31)), ("jun-sep", date(2026, 6, 1), date(2026, 9, 7)),
           ("sep-dec", date(2026, 9, 8), date(2026, 12, 15)))
NTS = {"exit_time_stop_min": 0}
VARIANTS = {"live": ({}, ()), "nts": (NTS, ()), "nts+vol": (NTS, ("vol",)), "nts+trend": (NTS, ("trend",)), "nts+wide": (NTS, ("wide",)),
            "nts+close": (NTS, ("close",)), "nts+2close": (NTS, ("2close",)), "nts+11:00": (NTS, ("11",)),
            "nts+close+11": (NTS, ("close", "11")), "nts+2close+11": (NTS, ("2close", "11"))}
OPT, DAILY, STATE = set(), {}, {}
_orig, _fresh = orb_base.ORBBase._maybe_enter, B.fresh_db


def daily(symbol):
    # saved beforehand with the app's venv (this one has no yfinance)
    d = pd.read_csv(Path(f"~/.tradingagents/research/daily_{symbol[1:].lower()}.csv").expanduser(), index_col="date", parse_dates=["date"])
    pc = d.Close.shift(1)
    atr = pd.concat([d.High - d.Low, (d.High - pc).abs(), (d.Low - pc).abs()], axis=1).max(axis=1).rolling(14).mean()
    t = pd.DataFrame({"atr": atr, "med": atr.rolling(20).median(), "close": d.Close, "ema": d.Close.ewm(span=20, adjust=False).mean()}).shift(1)
    return {i.date().isoformat(): r for i, r in t.iterrows()}


def gated(self, iid, s, bid, ask, day):
    now = self._now()
    info = DAILY["now"].get(day)
    if "11" in OPT and now.time() >= T(11, 0):
        return
    if info is not None:
        if "vol" in OPT and info.atr < info.med:
            return
        if "wide" in OPT and s["hi"] - s["lo"] > 0.55 * info.atr:
            return
        if "trend" in OPT and ((ask > s["hi"] and info.close <= info.ema) or (bid < s["lo"] and info.close >= info.ema)):
            return
    if OPT & {"close", "2close"}:
        key, bucket, mid = (str(iid), day), (now.hour * 60 + now.minute) // 5, (bid + ask) / 2
        st = STATE.setdefault(key, {"bucket": bucket, "last": mid, "up": 0, "down": 0})
        if bucket != st["bucket"]:                               # the previous 5-minute candle has closed
            st["up"] = st["up"] + 1 if st["last"] > s["hi"] else 0
            st["down"] = st["down"] + 1 if st["last"] < s["lo"] else 0
            st["bucket"] = bucket
        st["last"] = mid
        need = 2 if "2close" in OPT else 1
        if not ((ask > s["hi"] and st["up"] >= need) or (bid < s["lo"] and st["down"] >= need)):
            return
    return _orig(self, iid, s, bid, ask, day)


orb_base.ORBBase._maybe_enter = gated

if __name__ == "__main__":
    saved = []
    for und, key, spread, sym in (("NIFTY", "NSE_INDEX|Nifty 50", 1.0, "^NSEI"), ("BANKNIFTY", "NSE_INDEX|Nifty Bank", 2.0, "^NSEBANK")):
        DAILY["now"] = daily(sym)
        for label, (extra, opts) in VARIANTS.items():
            B.fresh_db = lambda settings=None, extra=extra: _fresh({**(settings or {}), **extra})
            res = {}
            for name, a, b in PERIODS:
                OPT.clear(); OPT.update(opts); STATE.clear()
                try:
                    res[name] = B.run_fno(und, key, a, b, spread)
                except Exception as exc:
                    res[name] = {"error": repr(exc)[:150]}
            saved.append({"index": und, "variant": label, **res})
            print(f"{und:9s} {label:14s} | " + " | ".join(
                f"{n} n={m.get('trades')} pf={m.get('profit_factor')} net={m.get('net')}" + (f" {m['error']}" if 'error' in m else "") for n, m in res.items()), flush=True)
            json.dump(saved, open(Path("~/.tradingagents/research/orb_gates_results.json").expanduser(), "w"), indent=1)
