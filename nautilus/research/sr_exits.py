"""Does using support/resistance for the ORB's target, stop or entry filter beat the current exits?

Run:  python -m research.sr_exits fno | equity        (from nautilus/)

Levels use only days BEFORE the trade's day. Two definitions:
  pivots  prior day's high, low and floor pivots (P, R1, R2, S1, S2)
  swing   the app's own support/resistance finder on the prior 60 sessions
Rules, fixed before any result was seen (R = entry to the other side of the range):
  target  a level ahead, between 0.5R and the usual target, replaces the target (and it is not extended)
  filter  skip the trade if a level is ahead within 1R
  stop    a level behind, at least 0.5R away and inside the range stop, replaces the stop (usual target kept)
Everything else (entries, exit manager, costs) is the live code, through india_nt.backtest.
"""
import ast, json, sys, warnings
from dataclasses import replace
from datetime import date
from functools import lru_cache
from pathlib import Path

warnings.filterwarnings("ignore")
import numpy as np
from india_nt import backtest as B, history

# the app's finder, without importing its web stack
_src = (B.ROOT / "backend/routers/strategies.py").read_text()
_ns = {"np": np}
exec("\n".join(ast.get_source_segment(_src, n) for n in ast.parse(_src).body
               if isinstance(n, ast.FunctionDef) and n.name == "_find_support_resistance"), _ns)

LEVEL_START, BUF = date(2026, 3, 2), 0.0005
HALVES = (("h1", date(2026, 6, 1), date(2026, 9, 7)), ("h2", date(2026, 9, 8), date(2026, 12, 15)))
_load = history.load
history.load = lru_cache(maxsize=None)(_load)           # each variant replays the same candles
LEVELS: dict = {}          # symbol -> {day: [levels]}
MODE = {"set": None, "rules": ()}
HITS = {"target": 0, "filter": 0, "stop": 0}


def daily(key, end):
    out = {}
    for ts, o, h, l, c, _v in history.load(key, LEVEL_START, end):
        d = out.setdefault(ts[:10], [h, l, c])
        d[0], d[1], d[2] = max(d[0], h), min(d[1], l), c
    return out


def levels(key, end, kind):
    bars = daily(key, end)
    days, out = sorted(bars), {}
    for i, day in enumerate(days):
        if i < 20:
            continue
        if kind == "pivots":
            h, l, c = bars[days[i - 1]]
            p = (h + l + c) / 3
            out[day] = [h, l, p, 2 * p - l, 2 * p - h, p + (h - l), p - (h - l)]
        else:
            prior = [bars[d] for d in days[max(0, i - 60):i]]
            sr = _ns["_find_support_resistance"]([b[0] for b in prior], [b[1] for b in prior], [b[2] for b in prior], 20)
            out[day] = [x["level"] for x in sr["supports"] + sr["resistances"]]
    return out


def patch():
    """Wrap the (freshly reloaded) ORB base class once."""
    ob = sys.modules["india_nt.orb_base"]
    cls = ob.ORBBase
    if "_sr" in cls.__dict__:
        return
    submit, opened = cls._submit, cls.on_position_opened

    def _submit(self, iid, s, side, ref, rng, plan=None):
        s["sr_capped"] = False
        sym = s.get("und") or iid.symbol.value
        lv = LEVELS.get(sym, {}).get(self._now().date().isoformat())
        if not lv:
            return submit(self, iid, s, side, ref, rng, plan)
        long = side == ob.OrderSide.BUY
        sign = 1 if long else -1
        stop = s["lo"] if long else s["hi"]
        risk = abs(ref - stop)
        ahead = sorted((x for x in lv if sign * (x - ref) > 0), key=lambda x: abs(x - ref))
        if "filter" in MODE["rules"] and ahead and abs(ahead[0] - ref) < risk:
            s["phase"] = "done"
            HITS["filter"] += 1
            return
        cfg = self._settings()
        target, new_stop = ref + sign * cfg["rr"] * rng, stop
        changed = False
        if "target" in MODE["rules"]:
            for x in ahead:
                level = x * (1 - sign * BUF)
                if 0.5 * risk <= sign * (level - ref) < sign * (target - ref):
                    target, changed, s["sr_capped"] = level, True, True
                    HITS["target"] += 1
                    break
        if "stop" in MODE["rules"]:
            behind = sorted((x for x in lv if sign * (ref - x) > 0), key=lambda x: abs(x - ref))
            for x in behind:
                level = x * (1 - sign * BUF)
                if 0.5 * risk <= sign * (ref - level) < risk:
                    new_stop, changed = level, True
                    HITS["stop"] += 1
                    break
        if changed:
            plan = ob.sg.Plan("BUY" if long else "SELL", ref, new_stop, target, cfg["rr"], "support/resistance test", s["hi"], s["lo"])
        return submit(self, iid, s, side, ref, abs(ref - new_stop) if new_stop != stop else rng, plan)

    def on_position_opened(self, event):
        opened(self, event)
        s = self._st.get(event.instrument_id)
        if s and s.get("sr_capped") and s.get("rules"):
            s["rules"] = replace(s["rules"], max_extensions=0)

    cls._submit, cls.on_position_opened, cls._sr = _submit, on_position_opened, True


_fresh = B.fresh_db
def fresh_db(settings=None):
    patch()                              # called after the engine modules are reloaded
    return _fresh(settings)
B.fresh_db = fresh_db

VARIANTS = [("current", None, ())] + [(f"{kind} {'+'.join(r)}", kind, r) for kind in ("pivots", "swing")
                                      for r in (("target",), ("filter",), ("stop",), ("target", "filter", "stop"))]


def main(book):
    if book == "fno":
        groups = [("NIFTY", {"NIFTY": "NSE_INDEX|Nifty 50"}, 1.0), ("BANKNIFTY", {"BANKNIFTY": "NSE_INDEX|Nifty Bank"}, 2.0)]
    else:
        from india_nt.eq_orb import DEFAULT_UNIVERSE
        from india_nt.instruments import load_equities
        groups = [("EQUITY", {s: v[1] for s, v in load_equities(list(DEFAULT_UNIVERSE)).items()}, None)]
    saved = []
    for name, keys, spread in groups:
        cache = {}
        for label, kind, rules in VARIANTS:
            MODE.update(set=kind, rules=rules)
            LEVELS.clear()
            if kind:
                if kind not in cache:
                    cache[kind] = {sym: levels(key, HALVES[-1][2], kind) for sym, key in keys.items()}
                LEVELS.update(cache[kind])
            row = {"group": name, "variant": label}
            for h, a, b in HALVES:
                HITS.update(target=0, filter=0, stop=0)
                row[h] = B.run_fno(name, keys[name], a, b, spread) if spread else B.run_equity(tuple(keys), a, b)
                row[h]["changed"] = dict(HITS)
            saved.append(row)
            print(f"{name:9s} {label:28s} | " + " | ".join(
                f"n={row[h].get('trades')} win={row[h].get('win_rate')} pf={row[h].get('profit_factor')} net={row[h].get('net')} "
                f"dd={row[h].get('max_drawdown')} {row[h]['changed']}" for h, _a, _b in HALVES), flush=True)
            out = Path(f"~/.tradingagents/research/sr_exits_{book}.json").expanduser()
            out.write_text(json.dumps(saved, indent=1))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "fno")
