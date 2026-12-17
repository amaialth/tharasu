"""Data for Mission control's Terminal view: one read of everything the dense trading-terminal screen shows.

Every number comes from the app's own records: the intraday trade tables, the shadow and live order logs, the node's
status snapshot and the alert log. Nothing here is modelled or invented. Read-only.

  stats      closed trades, win rate, net P&L, profit factor, max drawdown, Sharpe and Sortino on daily P&L
  equity     cumulative P&L after each closed trade
  montecarlo the closed trades' P&L resampled with replacement (a bootstrap): percentile bands of where the same
             number of trades could have ended, against the realised path
  orders     the latest order steps (shadow, sandbox, live) with how long the broker took to answer
  fills      the latest trades opened and closed, all books
  log        one timeline of entries, exits, order outcomes and alerts
  system     the node's feed and strategy state, execution modes and the live checks
"""

from __future__ import annotations

import json
import math
import random
import sqlite3
import time
from datetime import datetime
from pathlib import Path

TABLES = {"futures": "fno_paper_trades", "equity": "eq_intraday_trades", "options": "opt_paper_trades"}
STATUS = Path("~/.tradingagents/live_status.json").expanduser()


def _q(conn, sql: str, args=()) -> list[dict]:
    try:
        return [dict(r) for r in conn.execute(sql, args)]
    except sqlite3.OperationalError:
        return []                                   # a table the node hasn't created yet


def _trades(conn) -> list[dict]:
    out = []
    for book, table in TABLES.items():
        for t in _q(conn, f"SELECT * FROM {table} ORDER BY id"):
            t["book"] = book
            out.append(t)
    return out


def _parse(ts) -> float | None:
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def stats(closed: list[dict]) -> dict:
    """Headline numbers from closed trades (P&L after the app's fee estimate, as the books record it)."""
    pnls = [float(t.get("pnl") or 0) for t in closed]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    curve, peak, dd = [], 0.0, 0.0
    run = 0.0
    for p in pnls:
        run += p
        curve.append(run)
        peak = max(peak, run)
        dd = min(dd, run - peak)
    by_day: dict[str, float] = {}
    for t in closed:
        ts = _parse(t.get("exit_ts"))
        if ts is None:
            continue
        day = datetime.fromtimestamp(ts + 5.5 * 3600).date().isoformat()        # IST trading day
        by_day[day] = by_day.get(day, 0.0) + float(t.get("pnl") or 0)
    days = list(by_day.values())

    def ratio(downside: bool) -> float | None:
        if len(days) < 2:
            return None
        mean = sum(days) / len(days)
        pool = [d for d in days if d < 0] if downside else days
        if len(pool) < 2 and downside:
            return None
        var = sum((d - (0 if downside else mean)) ** 2 for d in pool) / (len(pool) - (0 if downside else 1))
        sd = math.sqrt(var)
        return round(mean / sd * math.sqrt(252), 2) if sd > 0 else None

    return {
        "closed": len(pnls), "wins": len(wins), "win_rate": round(len(wins) / len(pnls) * 100, 1) if pnls else None,
        "net_pnl": round(sum(pnls), 2), "avg_win": round(sum(wins) / len(wins), 2) if wins else None,
        "avg_loss": round(sum(losses) / len(losses), 2) if losses else None,
        "profit_factor": round(sum(wins) / -sum(losses), 2) if losses and wins else None,
        "max_drawdown": round(dd, 2), "sharpe": ratio(False), "sortino": ratio(True), "days": len(days),
        "equity": [round(x, 2) for x in curve],
    }


def montecarlo(pnls: list[float], paths: int = 400, points: int = 60, seed: int = 7) -> dict | None:
    """Bootstrap the closed trades: `paths` sequences of the same length drawn with replacement from their P&L."""
    n = len(pnls)
    if n < 5:
        return None
    rng = random.Random(seed + n)
    steps = sorted({max(1, round(i * n / points)) for i in range(1, points + 1)} | {n})
    finals, at_step = [], {s: [] for s in steps}
    for _ in range(paths):
        run = 0.0
        for i in range(1, n + 1):
            run += pnls[rng.randrange(n)]
            if i in at_step:
                at_step[i].append(run)
        finals.append(run)

    def pct(xs: list[float], p: float) -> float:
        xs = sorted(xs)
        return round(xs[min(len(xs) - 1, max(0, int(p / 100 * (len(xs) - 1))))], 2)

    realised, run = [], 0.0
    for i, p in enumerate(pnls, 1):
        run += p
        if i in at_step:
            realised.append(round(run, 2))
    return {"paths": paths, "trades": n, "steps": steps,
            **{f"p{p}": [pct(at_step[s], p) for s in steps] for p in (5, 25, 50, 75, 95)},
            "realised": realised, "p_positive": round(sum(1 for f in finals if f > 0) / paths, 3)}


def _orders(conn, limit: int = 40) -> list[dict]:
    rows = _q(conn, "SELECT * FROM shadow_orders ORDER BY id DESC LIMIT ?", (limit,))
    out = []
    for r in rows:
        t0 = _parse(r.get("ts"))
        answered = None
        for key in ("live_ts", "sandbox_ts"):
            t1 = _parse(r.get(key))
            if t0 is not None and t1 is not None:
                answered = round((t1 - t0) * 1000)
                break
        out.append({"id": r["id"], "ts": r.get("ts"), "book": r.get("book"), "kind": r.get("kind"), "broker": r.get("broker"),
                    "symbol": r.get("broker_symbol") or r.get("instrument"), "side": r.get("side"), "qty": r.get("quantity"),
                    "type": r.get("order_type"), "trigger": r.get("trigger_price"), "status": r.get("status"),
                    "reason": r.get("reason"), "sandbox": r.get("sandbox_status"), "live": r.get("live_status"),
                    "live_message": r.get("live_message"), "answer_ms": answered})
    return out


def _fills(trades: list[dict], limit: int = 30) -> list[dict]:
    events = []
    for t in trades:
        side = "SHORT" if str(t.get("side")).upper() in ("SHORT", "SELL") else "LONG"
        base = {"book": t["book"], "instrument": t.get("instrument"), "units": t.get("units"), "trade": f"{t['book']}:{t['id']}"}
        if t.get("entry_ts"):
            events.append({**base, "ts": t["entry_ts"], "action": "BUY" if side == "LONG" else "SELL", "price": t.get("entry_price"),
                           "pnl": None, "note": (t.get("setup") or t.get("strategy") or "entry")[:90]})
        if t.get("status") == "closed" and t.get("exit_ts"):
            events.append({**base, "ts": t["exit_ts"], "action": "SELL" if side == "LONG" else "BUY", "price": t.get("exit_price"),
                           "pnl": t.get("pnl"), "note": t.get("reason") or "exit"})
    events.sort(key=lambda e: _parse(e["ts"]) or 0, reverse=True)
    return events[:limit]


def _log(conn, fills: list[dict], orders: list[dict], limit: int = 40) -> list[dict]:
    items = []
    for f in fills:
        head = f"{f['action']} {f['units']} {f['instrument']} at {f['price']}"
        if f["pnl"] is None:
            items.append({"ts": f["ts"], "kind": "entry", "text": f"{head}: {f['note']}"})
        else:
            items.append({"ts": f["ts"], "kind": "exit", "text": f"{head}, {f['note']}, P&L {float(f['pnl']):+.0f}"})
    for o in orders:
        outcome = o["live"] or o["sandbox"] or o["status"]
        items.append({"ts": o["ts"], "kind": "order",
                      "text": f"{o['kind'].lower().replace('_', ' ')} {o['side']} {o['qty']} {o['symbol']} ({o['broker']}): {outcome}"
                              + (f", {o['live_message']}" if o.get("live_message") else "")})
    for e in _q(conn, "SELECT ts, ticker, kind, detail FROM paper_events ORDER BY id DESC LIMIT 20"):
        items.append({"ts": e["ts"], "kind": "alert", "text": f"{str(e['kind']).upper()} {e['ticker']}: {e['detail']}"[:200]})
    items.sort(key=lambda i: _parse(i["ts"]) or 0, reverse=True)
    return items[:limit]


def _snapshot() -> tuple[dict | None, float | None]:
    try:
        snap = json.loads(STATUS.read_text())
    except (OSError, ValueError):
        return None, None
    return snap, round(time.time() - snap.get("ts", 0), 1)


def build(conn) -> dict:
    trades = _trades(conn)
    closed = sorted((t for t in trades if t.get("status") == "closed"), key=lambda t: _parse(t.get("exit_ts")) or 0)
    orders = _orders(conn)
    fills = _fills(trades)
    snap, age = _snapshot()
    try:
        from backend.execution import router as xr

        execution = xr.status_today()
    except Exception:                                # noqa: BLE001 - the terminal still shows the rest
        execution = None
    return {
        "generated": time.time(),
        "stats": stats(closed),
        "by_book": {b: stats([t for t in closed if t["book"] == b]) | {"equity": None} for b in TABLES},
        "montecarlo": montecarlo([float(t.get("pnl") or 0) for t in closed]),
        "open": [{"book": t["book"], "instrument": t.get("instrument"), "side": t.get("side"), "units": t.get("units"),
                  "entry": t.get("entry_price"), "stop": t.get("stop"), "target": t.get("target"), "since": t.get("entry_ts")}
                 for t in trades if t.get("status") == "open"],
        "orders": orders,
        "fills": fills,
        "log": _log(conn, fills, orders),
        "node": {"running": age is not None and age < 15, "age": age,
                 "feed": (snap or {}).get("feed"), "strategies": (snap or {}).get("strategies") or [],
                 "uptime": (snap or {}).get("uptime"), "instruments_loaded": (snap or {}).get("instruments_loaded")},
        "execution": execution,
    }
