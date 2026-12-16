"""State for the agent watcher: news already screened, and the day's queue of stocks for the agents."""

from __future__ import annotations

from datetime import datetime, timezone

from backend.db import get_db


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_tables() -> None:
    with get_db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS watcher_seen (key TEXT PRIMARY KEY, seen_at TEXT);
            CREATE TABLE IF NOT EXISTS watcher_queue (
                day TEXT, symbol TEXT, source TEXT, reason TEXT, rank REAL,
                state TEXT DEFAULT 'queued', task_id TEXT, signal TEXT, outcome TEXT,
                queued_at TEXT, started_at TEXT, finished_at TEXT,
                PRIMARY KEY (day, symbol));
        """)


def seen(key: str) -> bool:
    with get_db() as conn:
        return conn.execute("SELECT 1 FROM watcher_seen WHERE key = ?", (key,)).fetchone() is not None


def mark_seen(key: str) -> None:
    with get_db() as conn:
        conn.execute("INSERT OR IGNORE INTO watcher_seen (key, seen_at) VALUES (?, ?)", (key, _now()))


def enqueue(day: str, symbol: str, source: str, reason: str, rank: float) -> bool:
    """True for a new entry. A repeat only raises the rank of one still waiting."""
    with get_db() as conn:
        new = conn.execute(
            "INSERT OR IGNORE INTO watcher_queue (day, symbol, source, reason, rank, queued_at) VALUES (?, ?, ?, ?, ?, ?)",
            (day, symbol, source, reason, rank, _now())).rowcount == 1
        if not new:
            conn.execute("UPDATE watcher_queue SET rank = MAX(rank, ?) WHERE day = ? AND symbol = ? AND state = 'queued'",
                         (rank, day, symbol))
    return new


def _rows(sql: str, args: tuple = ()) -> list[dict]:
    with get_db() as conn:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]


def entries(day: str) -> list[dict]:
    return _rows("SELECT * FROM watcher_queue WHERE day = ? ORDER BY rank DESC, rowid", (day,))


def next_queued(day: str) -> dict | None:
    rows = _rows("SELECT * FROM watcher_queue WHERE day = ? AND state = 'queued' ORDER BY rank DESC, rowid LIMIT 1", (day,))
    return rows[0] if rows else None


def running() -> dict | None:
    rows = _rows("SELECT * FROM watcher_queue WHERE state = 'running' ORDER BY started_at LIMIT 1")
    return rows[0] if rows else None


def update(day: str, symbol: str, **fields) -> None:
    """Column names come from this code, never from input."""
    with get_db() as conn:
        conn.execute(f"UPDATE watcher_queue SET {', '.join(f'{k} = ?' for k in fields)} WHERE day = ? AND symbol = ?",
                     (*fields.values(), day, symbol))


def count_started(day: str) -> int:
    return _rows("SELECT COUNT(*) AS n FROM watcher_queue WHERE day = ? AND started_at IS NOT NULL", (day,))[0]["n"]


def count_failed(day: str) -> int:
    return _rows("SELECT COUNT(*) AS n FROM watcher_queue WHERE day = ? AND state = 'failed'", (day,))[0]["n"]
