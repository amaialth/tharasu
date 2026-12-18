"""The app's own index-futures ORB with different exit rules, first and second half. Same code and costs as india_nt.backtest."""
import json, warnings
from datetime import date
from pathlib import Path
warnings.filterwarnings("ignore")
from india_nt import backtest as B

VARIANTS = {"adaptive (live)": ("adaptive", {}), "fixed 1.5R": ("fixed", {}), "trailing": ("trailing", {}),
            "no time stop": ("adaptive", {"exit_time_stop_min": 0}), "no scratch": ("adaptive", {"exit_scratch_after_r": 0}),
            "no breakeven": ("adaptive", {"exit_breakeven_r": 0}), "stop or 15:15 only": ("fixed", {"fno_rr": 100})}
HALVES = (("h1", date(2026, 6, 1), date(2026, 9, 7)), ("h2", date(2026, 9, 8), date(2026, 12, 15)))
_fresh = B.fresh_db

if __name__ == "__main__":
    saved = []
    for und, key, spread in (("NIFTY", "NSE_INDEX|Nifty 50", 1.0), ("BANKNIFTY", "NSE_INDEX|Nifty Bank", 2.0)):
        for label, (mode, extra) in VARIANTS.items():
            B.fresh_db = lambda settings=None, extra=extra: _fresh({**(settings or {}), **extra})
            res = {h: B.run_fno(und, key, a, b, spread, exit_mode=mode) for h, a, b in HALVES}
            saved.append({"index": und, "variant": label, **res})
            print(f"{und:9s} {label:18s} | " + " | ".join(
                f"n={m.get('trades')} win={m.get('win_rate')} pf={m.get('profit_factor')} net={m.get('net')} dd={m.get('max_drawdown')}" for m in res.values()), flush=True)
    json.dump(saved, open(Path("~/.tradingagents/research/orb_exits_results.json").expanduser(), "w"), indent=1)
