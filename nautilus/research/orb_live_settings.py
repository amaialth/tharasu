"""ORB with the app's saved settings (trend and narrow-range filters, position and loss limits), against the same with the
two filters off. Run:  python -m research.orb_live_settings   (from nautilus/)

The filters need earlier days, so each half is replayed from 45 days before it starts; only trades inside the half count.
"""
import json, warnings
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

warnings.filterwarnings("ignore")
from india_nt import backtest as B, history

history.load = lru_cache(maxsize=None)(history.load)
HALVES = (("h1", date(2026, 6, 1), date(2026, 9, 7)), ("h2", date(2026, 9, 8), date(2026, 12, 16)))
LIVE = {"eq_max_positions": 5, "eq_max_notional": 100000, "eq_daily_loss_cap": 5000, "fno_daily_loss_cap": 10000}
STATE = {"filters": 1, "from": ""}

_fresh, _metrics = B.fresh_db, B.metrics
B.fresh_db = lambda s=None: _fresh({**(s or {}), **LIVE, "orb_filter_trend": STATE["filters"], "orb_filter_narrow": STATE["filters"]})
B.metrics = lambda rows: _metrics([r for r in rows if r[0][:10] >= STATE["from"]])

if __name__ == "__main__":
    from india_nt.eq_orb import DEFAULT_UNIVERSE
    books = {"NIFTY": lambda a, b: B.run_fno("NIFTY", "NSE_INDEX|Nifty 50", a, b, 1.0),
             "BANKNIFTY": lambda a, b: B.run_fno("BANKNIFTY", "NSE_INDEX|Nifty Bank", a, b, 2.0),
             "STOCKS": lambda a, b: B.run_equity(DEFAULT_UNIVERSE, a, b)}
    saved = []
    for book, run in books.items():
        for filters in (1, 0):
            row = {"book": book, "filters": filters}
            for h, a, b in HALVES:
                STATE.update(filters=filters, **{"from": a.isoformat()})
                m = run(a - timedelta(days=45), b)
                m.pop("reasons", None), m.pop("long_short", None), m.pop("days", None)
                row[h] = m
                print(f"{book:9s} filters={filters} {h} n={m.get('trades')} win={m.get('win_rate')} pf={m.get('profit_factor')} "
                      f"net={m.get('net')} dd={m.get('max_drawdown')}", flush=True)
            saved.append(row)
            Path("~/.tradingagents/research/orb_live_settings_results.json").expanduser().write_text(json.dumps(saved, indent=1))
