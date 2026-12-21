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

def _load_round_trip_cost():
    """india_costs is standard library only. Load it by path: importing the
    tradingagents package would pull in pytz, which the Nautilus environment
    may not have."""
    import importlib.util
    import sys
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "tradingagents" / "utils" / "india_costs.py"
    try:
        spec = importlib.util.spec_from_file_location("_paper_exits_india_costs", path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod                  # dataclasses look their module up here
        spec.loader.exec_module(mod)
        return mod.round_trip_cost
    except Exception:                                  # noqa: BLE001 - keep the reactor alive; falls back to price move
        return None


_round_trip_cost = _load_round_trip_cost()

DB_PATH = os.path.expanduser(os.getenv("TRADING_AGENT_DB", "~/.tradingagents/trading_agent.db"))
DEFAULTS = {"reactor_mode": "alert", "reactor_stop_pct": "-5", "reactor_target_pct": "8", "reactor_max_days": "10",
            "fno_enabled": "1", "fno_lots": "1", "fno_rr": "1.5", "fno_daily_loss_cap": "10000",
            "intraday_follow_verdict": "0", "daily_verdict_latest": "",
            # ORB filters (nautilus/india_nt/signals.py): both off until chosen; a filter that is on but has no daily history refuses the trade
            "orb_filter_trend": "0", "orb_filter_narrow": "0", "orb_trend_days": "10", "orb_narrow_mult": "0.4",
            "intraday_watch_enabled": "1", "intraday_watch_max": "20",
            # extra equity strategies (nautilus/india_nt/extra_strategies.py): off until you switch them on in Paper > Intraday
            "gap_enabled": "0", "gap_mode": "follow", "gap_min": "0.5", "gap_max": "3.0", "gap_fade_min": "1.0", "gap_rr": "1.5",
            "trend_enabled": "0", "trend_fast": "9", "trend_slow": "21", "trend_atr_mult": "1.5", "trend_rr": "2.0",
            # strategy per index: the futures ORB and the PDH/PDL failed breakout can each be on for one index and off for the other
            "fno_orb_nifty": "1", "fno_orb_banknifty": "1", "pdhf_nifty": "0", "pdhf_banknifty": "0",
            "retest_nifty": "0", "retest_banknifty": "0",
            "vwap_enabled": "0", "vwap_touch_pct": "0.05", "vwap_min_above": "0.7", "vwap_atr_mult": "1.0", "vwap_rr": "1.5",
            # stock book exits (backend/stock_exits.py): fixed until you choose trailing or adaptive
            "stock_exit_mode": "fixed", "stock_exit_breakeven_r": "1", "stock_exit_trail_start_r": "1.5", "stock_exit_trail_r": "1",
            "stock_exit_tight_trail_r": "0.5", "stock_exit_extend_by_r": "1", "stock_exit_max_extensions": "2",
            "stock_exit_scratch_after_r": "0.6",
            # intraday hedges (nautilus/india_nt/hedge.py): both off until you switch them on; paper only, never sent to a broker
            "hedge_mkt_enabled": "0", "hedge_mkt_ratio": "1.0", "hedge_mkt_min_exposure": "300000", "hedge_mkt_max_lots": "2",
            "hedge_opt_enabled": "0", "hedge_opt_max_cost": "5000"}


EXITS_SCHEMA = """CREATE TABLE IF NOT EXISTS paper_exits (
            trade_id INTEGER PRIMARY KEY, ticker TEXT, exit_price REAL, exit_ts TEXT, reason TEXT,
            pnl_pct REAL, pnl_amount REAL, source TEXT)"""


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
        c.execute(EXITS_SCHEMA)


def setting(key: str) -> str:
    with _db() as c:
        try:
            row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        except sqlite3.OperationalError:
            row = None
    return (row["value"] if row and row["value"] not in (None, "") else DEFAULTS[key])


def setting_raw(key: str) -> str | None:
    """The stored value of a setting, or None when it's unset (no default lookup)."""
    with _db() as c:
        try:
            row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        except sqlite3.OperationalError:
            return None
    return row["value"] if row and row["value"] not in (None, "") else None


def rules() -> dict:
    return {"mode": setting("reactor_mode") if setting("reactor_mode") in ("alert", "auto") else "alert",
            "stop_pct": float(setting("reactor_stop_pct")), "target_pct": float(setting("reactor_target_pct")),
            "max_days": int(float(setting("reactor_max_days")))}


def pnl_pct(entry_price: float, price: float, quantity: float = 1.0) -> float:
    """Return of a LONG paper trade after the round-trip charges, in percent.

    The same figure the Paper Trading page shows. The stop used to compare the
    raw price move instead, so a trade the page showed at -5.03% was still
    -4.81% on price and the -5% stop did not fire.
    """
    if _round_trip_cost is not None:
        return float(_round_trip_cost(entry_price, price, quantity or 1)["net_pct"])
    return 100.0 * (price - entry_price) / entry_price


def evaluate(entry_price: float, price: float, entry_date: str, today: date, r: dict,
             quantity: float = 1.0) -> str | None:
    """Return 'stop', 'target', 'time' or None for a LONG paper trade (P&L after charges)."""
    if not entry_price or not price:
        return None
    pnl = pnl_pct(entry_price, price, quantity)
    if pnl <= r["stop_pct"]:
        return "stop"
    if pnl >= r["target_pct"]:
        return "target"
    try:
        held = (today - date.fromisoformat(entry_date[:10])).days
    except ValueError:
        return None
    return "time" if held >= r["max_days"] else None


def verdict_on(day: str) -> str | None:
    """Today's daily verdict (GREEN / YELLOW / RED) if one was taken on `day`, else None. Never raises."""
    import json
    try:
        latest = json.loads(setting("daily_verdict_latest") or "{}")
    except Exception:
        return None
    return latest.get("verdict") if latest.get("date") == day else None


def verdict_blocks_entries(day: str) -> bool:
    """True when intraday_follow_verdict is on and today's daily verdict is RED (stand down).

    The dashboard said STAND DOWN while the intraday node opened six trades. Off by
    default: the verdict was built for the swing stock book, so following it
    intraday is your call. day is the IST date, YYYY-MM-DD.
    """
    import json
    if setting("intraday_follow_verdict") != "1":
        return False
    try:
        latest = json.loads(setting("daily_verdict_latest") or "{}")
    except ValueError:
        return False
    return latest.get("date") == day and latest.get("verdict") == "RED"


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
        qty = t["quantity"] or 1
        if _round_trip_cost is not None:                # after charges, the figure the page shows
            costs = _round_trip_cost(t["entry_price"], price, qty)
            pnl_pct, pnl_amt = float(costs["net_pct"]), float(costs["net_pnl"])
        else:
            pnl_pct = 100.0 * (price - t["entry_price"]) / t["entry_price"]
            pnl_amt = (price - t["entry_price"]) * qty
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
