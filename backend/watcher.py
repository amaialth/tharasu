"""The agent watcher: find stocks worth a look, run the agents on them, paper-trade a BUY. No real orders.

    ./venv/bin/python -m backend.watcher        # one tick; launchd runs it every 5 minutes

A tick never waits for an analysis: it starts one through the backend API and collects it on a later tick.
"""

from __future__ import annotations

import json
import urllib.request
from datetime import datetime, time as dtime, timedelta

from backend import watcher_store as store
from backend.db import get_db, get_setting, paper_trade_quantity
from backend.paper_scheduler import _once, notify
from tradingagents.utils.market_calendar import is_market_open

API = "http://127.0.0.1:8000/api/analysis/run"
DEFAULT_CAP = 10
LAST_START = dtime(15, 0)
TIMEOUT = timedelta(minutes=20)
MAX_FAILURES = 3


def daily_cap() -> int:
    try:
        return int(get_setting("watcher_daily_cap") or DEFAULT_CAP)
    except ValueError:
        return DEFAULT_CAP


def _start_analysis(symbol: str, trade_date: str) -> str:
    """No Origin header and no cookie: open mode accepts local non-browser calls (backend/auth.py)."""
    req = urllib.request.Request(API, json.dumps({"ticker": symbol, "trade_date": trade_date}).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["task_id"]


def start_next(now: datetime, post=_start_analysis, say=notify) -> str | None:
    """Start the best queued stock, if the day's limits allow. Returns its symbol."""
    day = now.date().isoformat()
    if now.time() >= LAST_START or store.running() or store.count_started(day) >= daily_cap():
        return None
    entry = store.next_queued(day)
    if not entry:
        return None
    if store.count_failed(day) >= MAX_FAILURES:
        if _once("watcher_failures_told", day):
            say(f"Watcher: {MAX_FAILURES} analyses failed today, so no more will be started. Check the model key and quota.")
        return None
    try:
        task_id = post(entry["symbol"], day)
    except (OSError, ValueError, KeyError) as exc:
        if _once("watcher_backend_told", day):
            say(f"Watcher: could not start an analysis ({exc}). {entry['symbol']} stays queued.")
        return None
    store.update(day, entry["symbol"], state="running", task_id=task_id, started_at=now.isoformat())
    return entry["symbol"]


def trade(symbol: str, now: datetime) -> tuple[str, str]:
    """Open a paper trade for an agent BUY, under the same limits as the daily runner."""
    from backend import paper_rules, paper_runner, red_flags
    from backend.market_cache import history
    from backend.simulation import open_paper_trade
    from tradingagents.utils.ticker import normalize_ticker

    if get_setting("watcher_trade") != "1":
        return "skipped", "trading is off"
    if not is_market_open(now):
        return "skipped", "market closed"
    rules = paper_rules.load_rules()
    gate = paper_rules.check_account(rules)
    if not gate["ok"]:
        return "skipped", gate["reason"]
    if paper_runner._already_open(symbol):
        return "skipped", "already has an open paper trade"
    bars = history(normalize_ticker(symbol), "5d")
    if bars is None or bars.empty:
        return "skipped", "no price"
    price = float(bars["Close"].dropna().iloc[-1])
    with get_db() as conn:
        opened_today = conn.execute("SELECT COUNT(*) FROM paper_trades WHERE entry_date = ?",
                                    (now.date().isoformat(),)).fetchone()[0]
    refusal = paper_rules.check_trade(price, paper_trade_quantity(price) * price, gate["state"], opened_today, rules)
    if refusal:
        return "skipped", refusal
    result = open_paper_trade(ticker=symbol, source="agent_watcher", strategy="Agent watcher", signal="BUY",
                              notes=f"agent watcher {now.date().isoformat()}")
    if not result.get("ok"):
        return "skipped", result.get("error", "open failed")
    red_flags.tag_paper_trade(result["trade_id"], symbol)
    return "bought", f"paper trade at Rs {result['entry_price']}"


def collect_finished(now: datetime, say=notify) -> None:
    """A run is finished when its analysis is saved. One that takes too long is failed and not retried."""
    entry = store.running()
    if not entry:
        return
    with get_db() as conn:
        row = conn.execute("SELECT signal FROM analysis_history WHERE task_id = ?", (entry["task_id"],)).fetchone()
    if row:
        signal = (row["signal"] or "").strip().upper()
        state, outcome = trade(entry["symbol"], now) if signal == "BUY" else ("skipped", f"rating {signal or 'missing'}")
    elif now - datetime.fromisoformat(entry["started_at"]) > TIMEOUT:
        signal, state, outcome = "", "failed", "no result after 20 minutes"
    else:
        return
    store.update(entry["day"], entry["symbol"], state=state, signal=signal, outcome=outcome, finished_at=now.isoformat())
    say(f"Watcher: {entry['symbol']} ({entry['reason']}). Agents: {signal or 'no rating'}. {state}: {outcome}")
