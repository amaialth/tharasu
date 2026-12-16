"""Trailing and adaptive exits for the swing stock book, on top of its stop and target.

The stock book's reactor (nautilus/india_nt/reactor.py) used to close only at a fixed stop (reactor_stop_pct,
-5%) or target (reactor_target_pct, +8%). This module reuses the intraday books' exit rules
(backend/exit_manager.py) so a winner's stop moves up and a loser can be closed early. It works in the
same unit the stock book already uses: P&L after charges, in percent. One R is the distance to the stop
(5% by default), so with the defaults:

  fixed     stop at -5%, target at +8%. Nothing moves. The default, so nothing changes until you choose.
  trailing  once the trade is +1R (+5%), the stop trails 1R (5 points) behind its best P&L.
  adaptive  at +1R the stop moves to just over break-even; from +1.5R it trails 1R behind the best;
            near the target, while the price is still rising, the target moves out 1R (up to twice)
            and the trail tightens to 0.5R. A trade that fell 0.6R (-3%) and recovers to -0.5% is
            closed there (scratch) instead of risking a second fall to the full stop.

There is no time stop in minutes here: a swing trade is held for days, and reactor_max_days still applies.

Each trade's moving stop, target and best and worst P&L are saved in `stock_exit_state`, so a restart of
the node, or the next day, carries on from where the trade was. Standard library only.
"""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import datetime, timezone

from backend import paper_exits as px
from backend.exit_manager import ExitRules, Position, update

PREFIX = "stock_exit_"
# Swing defaults: the intraday ones, without the time stop (minutes mean nothing over several days).
BASE = ExitRules(mode="fixed", time_stop_min=0.0)
DEFAULTS = {"stock_exit_mode": "fixed", "stock_exit_breakeven_r": "1", "stock_exit_trail_start_r": "1.5",
            "stock_exit_trail_r": "1", "stock_exit_tight_trail_r": "0.5", "stock_exit_extend_by_r": "1",
            "stock_exit_max_extensions": "2", "stock_exit_scratch_after_r": "0.6"}
# exit_manager reasons -> paper_events kinds
KINDS = {"stop": "stop", "trailing stop": "trailing_stop", "target": "target", "scratch": "scratch", "time stop": "time"}


def rules() -> ExitRules:
    r = ExitRules.from_settings(px.setting_raw, prefix=PREFIX, base=BASE)
    return replace(r, time_stop_min=0.0)


def ensure_table(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS stock_exit_state (
        trade_id INTEGER PRIMARY KEY, stop_pct REAL, target_pct REAL, best_r REAL, worst_r REAL,
        extensions INTEGER, updated TEXT)""")


def load(trade_id: int, stop_pct: float, target_pct: float) -> Position:
    """The trade's position in P&L-percent units: entry 0, first stop at stop_pct, plus any saved moves."""
    pos = Position(long=True, entry=0.0, stop=stop_pct, target=target_pct, opened_min=0.0)
    with px._db() as c:
        ensure_table(c)
        row = c.execute("SELECT * FROM stock_exit_state WHERE trade_id=?", (trade_id,)).fetchone()
    if row:
        pos.stop = max(stop_pct, row["stop_pct"])           # a saved stop only ever tightens
        pos.target = max(target_pct, row["target_pct"])
        pos.best_r, pos.worst_r, pos.extensions = row["best_r"], row["worst_r"], row["extensions"]
    return pos


def save(trade_id: int, pos: Position) -> None:
    with px._db() as c:
        ensure_table(c)
        c.execute("INSERT OR REPLACE INTO stock_exit_state VALUES (?,?,?,?,?,?,?)",
                  (trade_id, pos.stop, pos.target, pos.best_r, pos.worst_r, pos.extensions,
                   datetime.now(timezone.utc).isoformat(timespec="seconds")))


def _state(pos: Position) -> tuple:
    return (round(pos.stop, 4), round(pos.target, 4), round(pos.best_r, 4), round(pos.worst_r, 4), pos.extensions)


def step(trade_id: int, pnl_pct: float, pos: Position, exit_rules: ExitRules) -> str | None:
    """Apply the rules to one P&L reading. Saves the position when it changed; returns a paper_events kind or None."""
    before = _state(pos)
    reason = update(pos, pnl_pct, 0.0, exit_rules, can_extend=True)
    if _state(pos) != before:
        try:
            save(trade_id, pos)
        except sqlite3.Error:
            pass
    return KINDS.get(reason) if reason else None


def forget(trade_ids) -> None:
    """Drop saved state for trades that are no longer open."""
    ids = list(trade_ids)
    if not ids:
        return
    with px._db() as c:
        ensure_table(c)
        c.execute(f"DELETE FROM stock_exit_state WHERE trade_id IN ({','.join('?' * len(ids))})", ids)
