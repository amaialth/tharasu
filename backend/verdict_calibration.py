"""Was the daily verdict right? It claims how much Nifty will move, so that is what gets scored.

Every past session is re-scored from prices with the live rule (backend/market_risk.py), which only uses the sessions before it. So the
record is complete from the first day, and doesn't depend on whether someone opened the dashboard.

verdict_history keeps what the app showed each day. Rows before 22 December 2026 come from the old flag-counting verdict.
"""

from __future__ import annotations

import json
from datetime import timedelta

from backend import market_risk
from backend.db import get_db
from tradingagents.utils.market_calendar import is_trading_day, today_ist

BIG_MOVE = 1.5


def snapshot_today(verdict: dict | None = None) -> dict:
    """Save what the verdict said today, once per trading day (Indian date)."""
    today_d = today_ist()
    today = today_d.isoformat()
    if not is_trading_day(today_d):
        return {"status": "skipped", "reason": "not an NSE trading day", "date": today}
    with get_db() as conn:
        if conn.execute("SELECT 1 FROM verdict_history WHERE snapshot_date = ?", (today,)).fetchone():
            return {"status": "skipped", "reason": "already snapshotted today", "date": today}
    if verdict is None:
        from backend.daily_verdict import compute_daily_verdict
        verdict = compute_daily_verdict(with_notes=False)
    if verdict["verdict"] == "UNKNOWN":
        return {"status": "skipped", "reason": "no market data", "date": today}
    with get_db() as conn:
        conn.execute("""INSERT OR IGNORE INTO verdict_history
                        (snapshot_date, verdict, label, action, caution_flags, position_size_pct, nifty_close, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))""",
                     (today, verdict["verdict"], verdict["label"], verdict["action"], json.dumps(verdict["reasons"]),
                      verdict["recommended_position_size_pct"], verdict["nifty_close"]))
    return {"status": "ok", "date": today, "verdict": verdict["verdict"]}


def compute_calibration(window_days: int = 365) -> dict:
    """Expected against actual daily range, per colour, for finished sessions in the window."""
    today = today_ist()
    table = market_risk.daily_table(*market_risk.load_market())
    t = table[[today - timedelta(days=window_days) <= d < today for d in table.index]]
    by = {}
    for name, g in t.groupby("verdict"):
        by[name] = {"n": len(g), "expected_range_pct": round(g.expected.mean(), 2), "actual_range_pct": round(g.actual.mean(), 2),
                    "big_move_pct": round((g.ret.abs() > BIG_MOVE).mean() * 100, 1), "big_drop_pct": round((g.ret < -BIG_MOVE).mean() * 100, 1),
                    "avg_return_pct": round(g.ret.mean(), 2)}
    return {"lookback_days": window_days, "sessions": len(t), "by_verdict": by, "history": market_risk.HISTORY,
            "actual_vs_expected": round(float((t.actual / t.expected).median()), 2) if len(t) else None,
            "recent": [{"date": d.isoformat(), "verdict": r.verdict, "expected_range_pct": round(r.expected, 2), "actual_range_pct": round(r.actual, 2),
                        "return_pct": round(r.ret, 2)} for d, r in t.iloc[::-1].head(20).iterrows()]}
