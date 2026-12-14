"""Exit rules and event log for open paper trades. Standard library only, so the Nautilus
reactor (a separate Python environment) and the app can both import it.

Modes (setting `reactor_mode`):
  alert (default)  the reactor records an event and the scheduler sends it to Telegram. Nothing is closed.
  auto             the reactor also closes the paper trade at the live price. Paper money only.

Rule numbers are settings, not code: reactor_stop_pct (-5), reactor_target_pct (8), reactor_max_days (10).
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone

DB_PATH = os.path.expanduser(os.getenv("TRADING_AGENT_DB", "~/.tradingagents/trading_agent.db"))
DEFAULTS = {"reactor_mode": "alert", "reactor_stop_pct": "-5", "reactor_target_pct": "8", "reactor_max_days": "10",
            "fno_enabled": "1", "fno_lots": "1", "fno_rr": "1.5", "fno_daily_loss_cap": "10000"}


@contextmanager
def _db():
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def ensure_tables() -> None:
    with _db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS paper_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, trade_id INTEGER, ticker TEXT,
            kind TEXT NOT NULL, price REAL, detail TEXT, sent INTEGER NOT NULL DEFAULT 0)""")
        c.execute("""CREATE TABLE IF NOT EXISTS paper_exits (
            trade_id INTEGER PRIMARY KEY, ticker TEXT, exit_price REAL, exit_ts TEXT, reason TEXT,
            pnl_pct REAL, pnl_amount REAL, source TEXT)""")


def setting(key: str) -> str:
    with _db() as c:
        try:
            row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        except sqlite3.OperationalError:
            row = None
    return (row["value"] if row and row["value"] not in (None, "") else DEFAULTS[key])


def rules() -> dict:
    return {"mode": setting("reactor_mode") if setting("reactor_mode") in ("alert", "auto") else "alert",
            "stop_pct": float(setting("reactor_stop_pct")), "target_pct": float(setting("reactor_target_pct")),
            "max_days": int(float(setting("reactor_max_days")))}


def evaluate(entry_price: float, price: float, entry_date: str, today: date, r: dict) -> str | None:
    """Return 'stop', 'target', 'time' or None for a LONG paper trade."""
    if not entry_price or not price:
        return None
    pnl = 100.0 * (price - entry_price) / entry_price
    if pnl <= r["stop_pct"]:
        return "stop"
    if pnl >= r["target_pct"]:
        return "target"
    try:
        held = (today - date.fromisoformat(entry_date[:10])).days
    except ValueError:
        return None
    return "time" if held >= r["max_days"] else None


def active_trades() -> list[dict]:
    with _db() as c:
        return [dict(r) for r in c.execute(
            "SELECT id, ticker, entry_price, quantity, entry_date FROM paper_trades WHERE status='active' AND direction='LONG'")]


def record_event(trade_id: int, ticker: str, kind: str, price: float, detail: str) -> bool:
    """One event per trade and kind. Returns False if it was already recorded."""
    ensure_tables()
    with _db() as c:
        if c.execute("SELECT 1 FROM paper_events WHERE trade_id=? AND kind=?", (trade_id, kind)).fetchone():
            return False
        c.execute("INSERT INTO paper_events (ts, trade_id, ticker, kind, price, detail) VALUES (?,?,?,?,?,?)",
                  (datetime.now(timezone.utc).isoformat(timespec="seconds"), trade_id, ticker, kind, price, detail))
    return True


def close_trade_at(trade_id: int, price: float, reason: str, source: str = "reactor") -> bool:
    """Close an ACTIVE paper trade at `price`. Idempotent: returns False if it was not active."""
    ensure_tables()
    with _db() as c:
        t = c.execute("SELECT ticker, entry_price, quantity FROM paper_trades WHERE id=? AND status='active'", (trade_id,)).fetchone()
        if not t:
            return False
        pnl_pct = 100.0 * (price - t["entry_price"]) / t["entry_price"]
        pnl_amt = (price - t["entry_price"]) * t["quantity"]
        c.execute("UPDATE paper_trades SET status='exited', notes=COALESCE(notes,'')||?, updated_at=datetime('now') WHERE id=?",
                  (f"\nExited at Rs.{price:.2f} ({reason}), P&L {pnl_pct:+.2f}%", trade_id))
        c.execute("INSERT OR REPLACE INTO paper_exits VALUES (?,?,?,?,?,?,?,?)",
                  (trade_id, t["ticker"], price, datetime.now(timezone.utc).isoformat(timespec="seconds"), reason,
                   round(pnl_pct, 2), round(pnl_amt, 2), source))
    return True


def unsent_events() -> list[dict]:
    ensure_tables()
    with _db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM paper_events WHERE sent=0 ORDER BY id")]


def mark_sent(ids: list[int]) -> None:
    if ids:
        with _db() as c:
            c.execute(f"UPDATE paper_events SET sent=1 WHERE id IN ({','.join('?' * len(ids))})", ids)


def format_event(e: dict) -> str:
    return f"{e['kind'].upper()}: {e['ticker']} {e['detail']}"
