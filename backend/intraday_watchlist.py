"""Daily intraday watch list: the strongest recommender picks (long and short) added to the node's fixed core stocks for one day.

Why: the breakout strategies only trade what they watch, and the core list is ten stocks. Each trading morning before the open this
builds a short list from the recommendation engine (daily data up to yesterday's close), stores it as the `intraday_watchlist`
setting, and the node adds those stocks while it runs. A list is only ever valid for the day it was built for.
Read-only: it ranks stocks and writes one setting. Nothing here places an order.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

from backend.db import get_setting, set_setting
from backend.intraday_universe import CORE_EQUITIES

IST = ZoneInfo("Asia/Kolkata")
KEY, ENABLED_KEY, MAX_KEY = "intraday_watchlist", "intraday_watch_enabled", "intraday_watch_max"
BUILD_FROM, BUILD_UNTIL = dtime(8, 0), dtime(9, 10)       # a list built after the open is useless: the opening range has gone
LISTS = ("strong_buys", "buys", "sells", "strong_sells")
SYMBOL = re.compile(r"^[A-Z0-9&\-]{1,20}$")                # NSE symbols include & and - (M&M, BAJAJ-AUTO)


def enabled() -> bool:
    return get_setting(ENABLED_KEY) != "0"


def limit() -> int:
    try:
        return max(0, min(50, int(float(get_setting(MAX_KEY) or 20))))
    except ValueError:
        return 20


def pick(recs: dict, core, limit: int) -> list[dict]:
    """Strongest picks first by |score|, long or short, leaving out the core list, duplicates and anything that is not a plain NSE symbol."""
    skip = set(core)
    best: dict[str, dict] = {}
    for name in LISTS:
        for r in recs.get(name) or []:
            try:
                if not isinstance(r["ticker"], str):
                    continue
                sym = r["ticker"].upper().removesuffix(".NS")
                score = float(r["score"])
            except (KeyError, TypeError, ValueError):
                continue
            if not SYMBOL.match(sym) or sym in skip or (sym in best and abs(best[sym]["score"]) >= abs(score)):
                continue
            best[sym] = {"symbol": sym, "direction": r.get("direction", ""), "score": round(score, 2)}
    return sorted(best.values(), key=lambda p: -abs(p["score"]))[:max(0, limit)]


def save(day: str, picks: list[dict], source: str) -> dict:
    doc = {"date": day, "generated": datetime.now(IST).isoformat(timespec="seconds"), "source": source,
           "symbols": [p["symbol"] for p in picks], "picks": picks}
    set_setting(KEY, json.dumps(doc))
    return doc


def load(day: str) -> dict | None:
    """Today's list, or None. Yesterday's list is never returned."""
    try:
        doc = json.loads(get_setting(KEY) or "")
    except ValueError:
        return None
    return doc if isinstance(doc, dict) and doc.get("date") == day else None


def build(day: str, max_picks: int | None = None, universe: str = "nifty100") -> dict:
    """Run the recommendation engine and store the result for `day`. Slow (about a minute: it downloads daily data)."""
    from backend import recommender
    recs = recommender.recommend(universe=universe, apply_concentration_check=False)
    return save(day, pick(recs, CORE_EQUITIES, limit() if max_picks is None else max_picks), source=f"recommender:{universe}")


def ensure_for_today(now: datetime, build=build, is_trading_day=None) -> str:
    """Called on every scheduler tick. Builds today's list once, in the window before the open. Returns what it did."""
    if not enabled():
        return "skip_disabled"
    if is_trading_day is None:
        from tradingagents.utils.market_calendar import is_trading_day
    today = now.date()
    if not is_trading_day(today):
        return "skip_not_trading_day"
    if now.time() < BUILD_FROM:
        return "skip_too_early"
    if now.time() >= BUILD_UNTIL:
        return "skip_too_late"
    if load(today.isoformat()):
        return "skip_done"
    try:
        build(today.isoformat())
        return "built"
    except Exception as exc:                                   # noqa: BLE001 - the next tick retries; never break the scheduler
        return f"error: {exc!r}"[:200]
