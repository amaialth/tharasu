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


TABLES = ("fno_paper_trades", "eq_intraday_trades", "opt_paper_trades")


def ensure() -> None:
    for t in TABLES:
        _ensure(t)


def _ensure(table: str) -> None:
    assert table in TABLES
    with _db() as c:
        c.execute(f"""CREATE TABLE IF NOT EXISTS {table} (
            id INTEGER PRIMARY KEY AUTOINCREMENT, instrument TEXT, underlying TEXT, side TEXT, units INTEGER, lots INTEGER,
            entry_ts TEXT, entry_price REAL, stop REAL, target REAL, exit_ts TEXT, exit_price REAL, reason TEXT,
            pnl REAL, fees REAL, status TEXT NOT NULL DEFAULT 'open', note TEXT)""")


def now(ts: str | None = None) -> str:
    """ISO time. Pass the strategy clock's time so backtests record simulated, not wall-clock, time."""
    return ts or datetime.now(timezone.utc).isoformat(timespec="seconds")


def orphan_open_trades(table: str = "fno_paper_trades") -> int:
    """The sandbox account lives in memory: after a restart, rows still 'open' have no position behind them."""
    ensure()
    assert table in TABLES
    with _db() as c:
        return c.execute(f"UPDATE {table} SET status='orphaned', note='node restarted while open' WHERE status='open'").rowcount


def open_trade(instrument, underlying, side, units, lots, price, stop, target, ts: str | None = None, table: str = "fno_paper_trades") -> int:
    ensure()
    assert table in TABLES
    with _db() as c:
        return c.execute(f"INSERT INTO {table} (instrument,underlying,side,units,lots,entry_ts,entry_price,stop,target) VALUES (?,?,?,?,?,?,?,?,?)",
                         (instrument, underlying, side, units, lots, now(ts), price, stop, target)).lastrowid


def update_levels(trade_id: int, stop: float, target: float, table: str = "fno_paper_trades") -> None:
    """Record a moved stop or target so the app's open-positions table shows where they are now."""
    assert table in TABLES
    with _db() as c:
        c.execute(f"UPDATE {table} SET stop=?, target=? WHERE id=? AND status='open'", (round(stop, 2), round(target, 2), trade_id))


def close_trade(trade_id: int, price: float, reason: str, pnl: float, fees: float, ts: str | None = None, table: str = "fno_paper_trades") -> None:
    assert table in TABLES
    with _db() as c:
        c.execute(f"UPDATE {table} SET status='closed', exit_ts=?, exit_price=?, reason=?, pnl=?, fees=? WHERE id=?",
                  (now(ts), price, reason, round(pnl, 2), round(fees, 2), trade_id))


def realised_today_ist(day: str, table: str = "fno_paper_trades") -> float:
    """Sum of P&L (after fees) of trades closed on the given IST date (YYYY-MM-DD)."""
    ensure()
    assert table in TABLES
    with _db() as c:
        rows = c.execute(f"SELECT exit_ts, pnl, fees FROM {table} WHERE status='closed'").fetchall()
    total = 0.0
    from zoneinfo import ZoneInfo
    for ts, pnl, fees in rows:
        if datetime.fromisoformat(ts).astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat() == day:
            total += (pnl or 0) - (fees or 0)
    return total
