"""Intraday RSI on the stock book. Run:  python -m research.rsi_intraday   (from nautilus/)

Rules, fixed before any result was seen. RSI(14) and ATR(14) on 5-minute closes, carried across days like a chart.
  reversal  buy when RSI closes back above 30, short when it closes back below 70
  momentum  buy when RSI closes above 60, short when it closes below 40
Both: entries 09:30-14:30, stop 1.5 x ATR, target 1.5R, one trade per stock per day, at most 3 open.
Sizing, costs and the exit manager are the live code, through india_nt.backtest.run_extra.
"""
import json, sys, warnings
from datetime import date
from pathlib import Path

warnings.filterwarnings("ignore")
from india_nt import backtest as B, history

history.load = __import__("functools").lru_cache(maxsize=None)(history.load)
RULES = {"reversal": (30, 70), "momentum": (60, 40)}
HALVES = (("h1", date(2026, 6, 1), date(2026, 9, 7)), ("h2", date(2026, 9, 8), date(2026, 12, 15)))


def add_strategy():
    """Define the strategy on the freshly reloaded extra_strategies module, where run_extra looks for it."""
    ex = sys.modules.get("india_nt.extra_strategies")
    if ex is None or hasattr(ex, "RsiStrategy"):
        return

    class RsiStrategyConfig(ex.EquityIntradayORBConfig, frozen=True):
        pass

    class RsiStrategy(ex.SignalBase):
        PREFIX, LABEL = "rsi_", "RSI"

        def _observe(self, s, now, t, mid, bid, ask):
            if not hasattr(self, "_bars"):
                self._bars = {}
            b = self._bars.setdefault(s["und"] if "und" in s else id(s), {"n": 0, "key": None})
            s["sig"] = None
            key = int(now.timestamp() // 300)
            if b["key"] != key:
                if b["key"] is not None:
                    s["sig"] = self._close_bar(b)
                b.update(key=key, h=mid, l=mid)
            b.update(h=max(b["h"], mid), l=min(b["l"], mid), c=mid)

        def _close_bar(self, b):
            c, prev = b["c"], b.get("prev")
            b["prev"] = c
            if prev is None:
                return None
            up, down = max(c - prev, 0.0), max(prev - c, 0.0)
            tr = max(b["h"] - b["l"], abs(b["h"] - prev), abs(b["l"] - prev))
            b["n"] += 1
            k = min(b["n"], 14)                              # plain average for the first 14 bars, then Wilder
            for name, v in (("up", up), ("down", down), ("atr", tr)):
                b[name] = b.get(name, 0.0) + (v - b.get(name, 0.0)) / k
            if b["n"] < 14 or b["up"] + b["down"] == 0:
                return None
            rsi, last = 100 * b["up"] / (b["up"] + b["down"]), b.get("rsi")
            b["rsi"] = rsi
            if last is None:
                return None
            lo, hi = RULES["reversal"]
            if px_mode() == "reversal":
                side = "BUY" if last < lo <= rsi else "SELL" if last > hi >= rsi else None
            else:
                up_at, down_at = RULES["momentum"]
                side = "BUY" if last <= up_at < rsi else "SELL" if last >= down_at > rsi else None
            return (side, b["atr"], rsi) if side else None

        def _plan(self, iid, s, bid, ask, t, cfg):
            sig = s.get("sig")
            if not sig:
                return None
            side, atr, rsi = sig
            ref = ask if side == "BUY" else bid
            stop = ref - 1.5 * atr if side == "BUY" else ref + 1.5 * atr
            return ex.sg.Plan(side, ref, stop, None, cfg["rr"], f"RSI {rsi:.0f}")

    def px_mode():
        return ex.px.setting_raw("rsi_mode")

    ex.RsiStrategy, ex.RsiStrategyConfig = RsiStrategy, RsiStrategyConfig


_fresh = B.fresh_db
def fresh_db(settings=None):
    add_strategy()
    return _fresh(settings)
B.fresh_db = fresh_db

if __name__ == "__main__":
    from india_nt.eq_orb import DEFAULT_UNIVERSE
    import india_nt.extra_strategies  # noqa: F401  (so the hook finds it on the first run)
    saved = []
    for mode in RULES:
        row = {"variant": mode}
        for h, a, b in HALVES:
            m = B.run_extra("RsiStrategy", DEFAULT_UNIVERSE, a, b, {"rsi_enabled": 1, "rsi_rr": 1.5, "rsi_mode": mode})
            row[h] = m
            print(B.fmt(f"{mode} {h}", m), flush=True)
        saved.append(row)
        Path("~/.tradingagents/research/rsi_intraday_results.json").expanduser().write_text(json.dumps(saved, indent=1))
