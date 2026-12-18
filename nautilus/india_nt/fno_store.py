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


TABLES = ("fno_paper_trades", "eq_intraday_trades", "opt_paper_trades", "hedge_paper_trades")

# What a trade records beyond the basics, so trades can be compared later. Added to older databases by _ensure.
#   strategy / setup   which book and rule picked the trade, and the numbers that triggered it
#   or_high / or_low   the opening range at entry
#   verdict            the daily verdict that day (GREEN / YELLOW / RED), if one was taken
#   exit_mode / exit_rules / first_stop / risk   how the exit was set up: R is `risk`, per unit
#   best_r / worst_r / extensions / r_multiple   how the trade went, in R (gross of charges)
#   charges            gross P&L minus `pnl`. Informational: pnl is already net, and `fees` stays 0.
CONTEXT_COLUMNS = {
    "strategy": "TEXT", "setup": "TEXT", "or_high": "REAL", "or_low": "REAL", "verdict": "TEXT",
    "exit_mode": "TEXT", "exit_rules": "TEXT", "first_stop": "REAL", "risk": "REAL",
    "best_r": "REAL", "worst_r": "REAL", "extensions": "INTEGER", "r_multiple": "REAL", "charges": "REAL",
}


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
        have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
        for col, kind in CONTEXT_COLUMNS.items():
            if col not in have:
                try:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
                except sqlite3.OperationalError:          # another process added it first
                    pass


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


def set_context(trade_id: int, table: str = "fno_paper_trades", **cols) -> bool:
    """Save context columns (CONTEXT_COLUMNS) on a trade. Never raises: this runs inside a live quote handler,
    and a failed note must not cost the node its open positions. Returns False if it could not write."""
    try:
        assert table in TABLES
        cols = {k: v for k, v in cols.items() if k in CONTEXT_COLUMNS and v is not None}
        if not cols:
            return True
        with _db() as c:
            c.execute(f"UPDATE {table} SET " + ", ".join(f"{k}=?" for k in cols) + " WHERE id=?", (*cols.values(), trade_id))
        return True
    except Exception:
        return False


def entry_context(strategy: str, setup: str, pos, rules, hi: float | None, lo: float | None, verdict: str | None) -> dict:
    """Context to save when a trade opens. `pos` is an exit_manager.Position, `rules` its ExitRules."""
    import json
    from dataclasses import asdict
    return {"strategy": strategy, "setup": setup, "or_high": hi, "or_low": lo, "verdict": verdict,
            "exit_mode": rules.mode, "exit_rules": json.dumps(asdict(rules), sort_keys=True),
            "first_stop": round(pos.first_stop, 4), "risk": round(pos.risk, 4)}


def exit_summary(pos, exit_price: float) -> dict:
    """How the trade went, in R, for close_trade(extra=...). Empty if there is no position to read."""
    if pos is None:
        return {}
    return {"best_r": round(pos.best_r, 2), "worst_r": round(pos.worst_r, 2), "extensions": pos.extensions,
            "r_multiple": round(pos.r(exit_price), 2) if exit_price else None}


def close_trade(trade_id: int, price: float, reason: str, pnl: float, fees: float, ts: str | None = None, table: str = "fno_paper_trades",
                extra: dict | None = None) -> None:
    assert table in TABLES
    with _db() as c:
        c.execute(f"UPDATE {table} SET status='closed', exit_ts=?, exit_price=?, reason=?, pnl=?, fees=? WHERE id=?",
                  (now(ts), price, reason, round(pnl, 2), round(fees, 2), trade_id))
    # Charges: what the modelled commissions took, from gross (price move x units) to the stored net pnl.
    try:
        with _db() as c:
            row = c.execute(f"SELECT side, units, entry_price FROM {table} WHERE id=?", (trade_id,)).fetchone()
        charges = None
        if row and price:
            side, units, entry = row
            gross = (price - entry) * units * (1 if side == "LONG" else -1)
            charges = round(gross - pnl, 2)
        set_context(trade_id, table, charges=charges, **(extra or {}))
    except Exception:
        pass


# rules under paper test: their trades never count against another rule's daily loss cap
TEST_RULES = ("OptionsOR30", "OptionsNoise", "StocksInPlay")


def realised_today_ist(day: str, table: str = "fno_paper_trades", without: str | tuple[str, ...] | None = None) -> float:
    """Sum of P&L (after fees) of trades closed on the given IST date (YYYY-MM-DD)."""
    ensure()
    assert table in TABLES
    with _db() as c:
        names = (without,) if isinstance(without, str) else tuple(without or ())
        skip = "".join(" AND (strategy IS NULL OR instr(strategy, ?) = 0)" for _ in names)
        rows = c.execute(f"SELECT exit_ts, pnl, fees FROM {table} WHERE status='closed'{skip}", names).fetchall()
    total = 0.0
    from zoneinfo import ZoneInfo
    for ts, pnl, fees in rows:
        if datetime.fromisoformat(ts).astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat() == day:
            total += (pnl or 0) - (fees or 0)
    return total
