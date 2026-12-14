"""Paper-trade log for index futures. Standard library only, same SQLite file as the rest of the app."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

DB_PATH = os.path.expanduser(os.getenv("TRADING_AGENT_DB", "~/.tradingagents/trading_agent.db"))


@contextmanager
def _db():
    c = sqlite3.connect(DB_PATH, timeout=20)
    try:
        yield c
        c.commit()
    finally:
        c.close()


def ensure() -> None:
    with _db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS fno_paper_trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT, instrument TEXT, underlying TEXT, side TEXT, units INTEGER, lots INTEGER,
            entry_ts TEXT, entry_price REAL, stop REAL, target REAL, exit_ts TEXT, exit_price REAL, reason TEXT,
            pnl REAL, fees REAL, status TEXT NOT NULL DEFAULT 'open', note TEXT)""")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def orphan_open_trades() -> int:
    """The sandbox account lives in memory: after a restart, rows still 'open' have no position behind them."""
    ensure()
    with _db() as c:
        return c.execute("UPDATE fno_paper_trades SET status='orphaned', note='node restarted while open' WHERE status='open'").rowcount


def open_trade(instrument, underlying, side, units, lots, price, stop, target) -> int:
    ensure()
    with _db() as c:
        return c.execute("INSERT INTO fno_paper_trades (instrument,underlying,side,units,lots,entry_ts,entry_price,stop,target) VALUES (?,?,?,?,?,?,?,?,?)",
                         (instrument, underlying, side, units, lots, now(), price, stop, target)).lastrowid


def close_trade(trade_id: int, price: float, reason: str, pnl: float, fees: float) -> None:
    with _db() as c:
        c.execute("UPDATE fno_paper_trades SET status='closed', exit_ts=?, exit_price=?, reason=?, pnl=?, fees=? WHERE id=?",
                  (now(), price, reason, round(pnl, 2), round(fees, 2), trade_id))


def realised_today_ist(day: str) -> float:
    """Sum of P&L (after fees) of trades closed on the given IST date (YYYY-MM-DD)."""
    ensure()
    with _db() as c:
        rows = c.execute("SELECT exit_ts, pnl, fees FROM fno_paper_trades WHERE status='closed'").fetchall()
    total = 0.0
    from zoneinfo import ZoneInfo
    for ts, pnl, fees in rows:
        if datetime.fromisoformat(ts).astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat() == day:
            total += (pnl or 0) - (fees or 0)
    return total
