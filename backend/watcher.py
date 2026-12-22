"""The agent watcher: find stocks worth a look, run the agents on them, paper-trade a BUY. No real orders.

    ./venv/bin/python -m backend.watcher        # one tick; launchd runs it every 5 minutes

A tick never waits for an analysis: it starts one through the backend API and collects it on a later tick.
"""

from __future__ import annotations

import json
import re
import traceback
import urllib.error
import urllib.request
from datetime import datetime, time as dtime, timedelta, timezone

from backend import watcher_store as store
from backend.news_sources import fetch_all_news
from backend.recommender import recommend
from backend.scanner import NIFTY_100
from backend.watcher_screen import ScreenerDown, screen as screen_item
from backend.db import get_db, get_setting, paper_trade_quantity, set_setting
from backend.paper_scheduler import _once, notify
from tradingagents.utils.market_calendar import is_market_open, is_trading_day, now_ist

API = "http://127.0.0.1:8000/api/analysis/run"
DEFAULT_CAP = 10
LAST_START = dtime(15, 0)
TIMEOUT = timedelta(minutes=20)
MAX_FAILURES = 3
FIRST_TICK, LAST_TICK = dtime(8, 0), dtime(15, 45)
OPEN_AT = dtime(9, 15)
BRIEF_FROM = dtime(8, 45)
SCREEN_PER_TICK = 30
SIGNALS_EVERY = timedelta(minutes=30)   # a full Nifty 100 scan downloads a year of prices per stock
NEWS_MAX_AGE = timedelta(hours=24)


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


def _analysis_status(task_id: str) -> str | None:
    """"running", "done", "error", "lost" (the backend restarted and forgot it), or None if it did not answer."""
    try:
        with urllib.request.urlopen(f"{API.rsplit('/', 1)[0]}/{task_id}", timeout=30) as r:
            body = json.load(r)
    except (OSError, ValueError):
        return None
    if body.get("error"):
        return "lost"
    status = body.get("status")
    return "error" if status == "error" else "running" if status in ("pending", "running") else "done"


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
        why = str(exc)
        if isinstance(exc, urllib.error.HTTPError) and exc.code in (401, 403):
            why = "the app has a login set, and the watcher only works without one"
        if _once("watcher_backend_told", day):
            say(f"Watcher: could not start an analysis ({why}). {entry['symbol']} stays queued.")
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
    refusal = refusal or paper_rules.check_sector(symbol, rules)
    if refusal:
        return "skipped", refusal
    result = open_paper_trade(ticker=symbol, source="agent_watcher", strategy="Agent watcher", signal="BUY",
                              notes=f"agent watcher {now.date().isoformat()}")
    if not result.get("ok"):
        return "skipped", result.get("error", "open failed")
    red_flags.tag_paper_trade(result["trade_id"], symbol)
    return "bought", f"paper trade at Rs {result['entry_price']}"


def collect_finished(now: datetime, say=notify, status=_analysis_status) -> None:
    """A run is finished when its analysis is saved. One that fails or takes too long is not retried."""
    entry = store.running()
    if not entry:
        return
    with get_db() as conn:
        row = conn.execute("SELECT signal FROM analysis_history WHERE task_id = ?", (entry["task_id"],)).fetchone()
    signal = ""
    if row:
        words = re.findall(r"\b(BUY|OVERWEIGHT|HOLD|UNDERWEIGHT|SELL)\b", (row["signal"] or "").upper())
        signal = words[0] if len(set(words)) == 1 else ""
        if entry["day"] != now.date().isoformat():
            state, outcome = "skipped", "analysed on an earlier day"
        else:
            state, outcome = trade(entry["symbol"], now) if signal == "BUY" else ("skipped", f"rating {signal or 'missing'}")
    else:
        seen_as = status(entry["task_id"])
        late = now - datetime.fromisoformat(entry["started_at"]) > TIMEOUT
        if seen_as == "error":
            state, outcome = "failed", "the analysis stopped with an error"
        elif seen_as == "lost" or (seen_as is None and late):
            state, outcome = "lost", "the app restarted or could not be reached"
        elif late:
            state, outcome = "failed", "no result after 20 minutes"
        else:
            return
    store.update(entry["day"], entry["symbol"], state=state, signal=signal, outcome=outcome, finished_at=now.isoformat())
    say(f"Watcher: {entry['symbol']} ({entry['reason']}). Agents: {signal or 'no rating'}. {state}: {outcome}")


def _strong_signals(now: datetime, recs) -> dict[str, float]:
    """The recommender's strong buys, rescanned at most every SIGNALS_EVERY."""
    try:
        cached = json.loads(get_setting("watcher_signals") or "")
        if timedelta(0) <= now - datetime.fromisoformat(cached["at"]) < SIGNALS_EVERY:
            return cached["scores"]
    except (ValueError, KeyError, TypeError):
        pass
    scores = {r["ticker"]: float(r.get("score") or 0) for r in recs(universe="nifty100").get("strong_buys", [])}
    set_setting("watcher_signals", json.dumps({"at": now.isoformat(), "scores": scores}))
    return scores


def _fresh(published_at: str, now: datetime) -> bool:
    """Feed dates are UTC. One that cannot be read counts as fresh: the seen list stops repeats."""
    try:
        when = datetime.strptime(published_at, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return True
    return now - when <= NEWS_MAX_AGE


def collect(now: datetime, news=fetch_all_news, recs=recommend, screen=screen_item, say=notify) -> int:
    """Queue strong signals and the news the local model thinks matters. Returns the number of new entries."""
    from backend.paper_runner import _already_open

    day, universe = now.date().isoformat(), set(NIFTY_100)
    signals = _strong_signals(now, recs)

    stories: dict[str, str] = {}
    items = sorted(news(), key=lambda a: a.get("published_at") or "", reverse=True)
    unseen = [(a.get("url") or a.get("title"), a) for a in items if _fresh(a.get("published_at"), now)]
    unseen = [(key, a) for key, a in unseen if key and not store.seen(key)]
    for key, a in unseen[:SCREEN_PER_TICK]:
        try:
            hit = screen(a.get("title", ""), a.get("summary", ""), universe)
        except ScreenerDown:
            if _once("watcher_screener_told", day):
                say("Watcher: the local model is not answering, so news is not being screened. Signals still queue.")
            break
        store.mark_seen(key)
        if hit:
            stories.setdefault(hit["symbol"], hit["reason"])

    new = 0
    for symbol in {*signals, *stories}:
        if _already_open(symbol):
            continue
        score = signals.get(symbol)
        if score is None:
            source, reason, rank = "news", stories[symbol], 1.0
        elif symbol in stories:
            source, reason, rank = "news+signal", stories[symbol], 10.0 + score
        else:
            source, reason, rank = "signal", f"STRONG BUY signal, score {score:g}", 2.0 + score
        new += store.enqueue(day, symbol, source, reason, rank)
    return new


def morning_brief(now: datetime, say=notify) -> bool:
    """One message before the open: what is queued and today's market events."""
    from backend.calendar_data import get_market_events_in_range

    day = now.date().isoformat()
    if not BRIEF_FROM <= now.time() < OPEN_AT or not _once("watcher_brief_last", day):
        return False
    lines = [f"Watcher, {day}"]
    lines += [f"Event: {e.get('description') or e.get('type')}" for e in get_market_events_in_range(now.date(), now.date())]
    lines += [f"{e['symbol']}: {e['reason']}" for e in store.entries(day)[:10]] or ["Nothing queued yet."]
    say("\n".join(lines))
    return True


def tick(now: datetime) -> None:
    if get_setting("watcher_enabled") != "1" or not is_trading_day(now.date()) or not FIRST_TICK <= now.time() <= LAST_TICK:
        return
    collect_finished(now)
    collect(now)
    morning_brief(now)
    if now.time() >= OPEN_AT:
        start_next(now)


def main() -> int:
    """Never exits with an error: launchd runs the next tick anyway, and the log keeps the reason."""
    try:
        from backend.db import ensure_db
        from backend.settings_manager import load_api_keys_into_env

        ensure_db()
        load_api_keys_into_env()
        store.ensure_tables()
        tick(now_ist())
    except Exception:  # noqa: BLE001 - one bad tick must not look like a dead job
        traceback.print_exc()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
