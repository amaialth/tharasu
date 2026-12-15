"""Intraday paper trading overview for the app (index futures, equity intraday, Nifty options) and saved backtests.

Read-mostly. The only write is a small whitelist of rule settings, each validated. Nothing here can place an order.
"""

import json
import sqlite3
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend import paper_exits as px
from backend.db import get_db, get_setting, set_setting

router = APIRouter(prefix="/api/intraday", tags=["intraday"])

TABLES = {"futures": "fno_paper_trades", "equity": "eq_intraday_trades", "options": "opt_paper_trades"}
# key -> (kind, lo, hi, choices)
RULES = {
    "reactor_mode": ("choice", None, None, ("alert", "auto")),
    "reactor_stop_pct": ("num", -50, -0.5, None), "reactor_target_pct": ("num", 0.5, 100, None),
    "fno_enabled": ("choice", None, None, ("0", "1")), "fno_lots": ("num", 1, 5, None), "fno_rr": ("num", 0.5, 5, None),
    "fno_daily_loss_cap": ("num", 1000, 200000, None),
    "eq_enabled": ("choice", None, None, ("0", "1")), "eq_rr": ("num", 0.5, 5, None), "eq_risk_rupees": ("num", 100, 20000, None),
    "eq_max_notional": ("num", 10000, 1000000, None), "eq_max_positions": ("num", 1, 10, None), "eq_daily_loss_cap": ("num", 500, 200000, None),
    "opt_enabled": ("choice", None, None, ("0", "1")), "opt_lots": ("num", 1, 5, None), "opt_stop_pct": ("num", 5, 90, None),
    "opt_target_pct": ("num", 5, 500, None), "opt_max_premium": ("num", 1000, 200000, None), "opt_daily_loss_cap": ("num", 500, 200000, None),
}
DEFAULTS = {**px.DEFAULTS, "eq_enabled": "1", "eq_rr": "1.5", "eq_risk_rupees": "1000", "eq_max_notional": "200000", "eq_max_positions": "3",
            "eq_daily_loss_cap": "5000", "opt_enabled": "1", "opt_lots": "1", "opt_stop_pct": "30", "opt_target_pct": "60",
            "opt_max_premium": "15000", "opt_daily_loss_cap": "8000"}
BACKTESTS = Path("~/.tradingagents/backtests").expanduser()
NODE_LOG = Path("~/.tradingagents/logs/reactor.log").expanduser()


def _rules() -> dict:
    return {k: (get_setting(k) or DEFAULTS[k]) for k in RULES}


def _rows(conn, table: str, limit: int) -> list[dict]:
    try:
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY id DESC LIMIT ?", (limit,))]
    except sqlite3.OperationalError:
        return []                                                       # table is created when the node first runs


@router.get("/summary")
def summary():
    out: dict = {"rules": _rules(), "books": {}}
    with get_db() as conn:
        for name, table in TABLES.items():
            rows = _rows(conn, table, 40)
            try:
                tot = conn.execute(f"SELECT COUNT(*), COALESCE(SUM(pnl),0), COALESCE(SUM(pnl>0),0) FROM {table} WHERE status='closed'").fetchone()
                openn = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE status='open'").fetchone()[0]
            except sqlite3.OperationalError:
                tot, openn = (0, 0, 0), 0
            out["books"][name] = {"trades": rows, "closed": tot[0], "net_pnl": round(tot[1], 2), "wins": tot[2], "open": openn}
        try:
            out["events"] = [dict(r) for r in conn.execute("SELECT * FROM paper_events ORDER BY id DESC LIMIT 25")]
        except sqlite3.OperationalError:
            out["events"] = []
    age = None
    try:
        age = round(time.time() - NODE_LOG.stat().st_mtime)
    except OSError:
        pass
    out["node"] = {"log_age_seconds": age, "note": "The node logs only when something happens, so a quiet log is normal outside market hours."}
    out["limits"] = ["Paper only: orders go to Nautilus's sandbox venue, never to a broker.",
                     "Margin (12% futures, 20% equity) and fees are approximations.",
                     "Futures, equity and options strategies are baselines; the backtests show no edge after costs."]
    return out


class RuleUpdate(BaseModel):
    key: str
    value: str


@router.put("/rules")
def update_rule(body: RuleUpdate):
    spec = RULES.get(body.key)
    if spec is None:
        raise HTTPException(status_code=400, detail="Unknown setting")
    kind, lo, hi, choices = spec
    v = body.value.strip()
    if kind == "choice":
        if v not in choices:
            raise HTTPException(status_code=400, detail=f"Must be one of {', '.join(choices)}")
    else:
        try:
            num = float(v)
        except ValueError:
            raise HTTPException(status_code=400, detail="Must be a number")
        if not (lo <= num <= hi):
            raise HTTPException(status_code=400, detail=f"Must be between {lo} and {hi}")
        v = str(int(num)) if num == int(num) else str(num)
    set_setting(body.key, v)
    return {"rules": _rules()}


@router.get("/backtests")
def backtests():
    items = []
    for f in sorted(BACKTESTS.glob("*.json")) if BACKTESTS.exists() else []:
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and isinstance(d.get("results"), dict) and isinstance(d.get("limits"), list) and d.get("title"):
            items.append(d)
    return {"backtests": items}


@router.get("/live")
def live():
    """Latest snapshot written by the Nautilus node (read-only). Stale or missing means the node is not running."""
    f = Path("~/.tradingagents/live_status.json").expanduser()
    try:
        snap = json.loads(f.read_text())
    except (OSError, ValueError):
        return {"running": False, "snapshot": None}
    age = time.time() - snap.get("ts", 0)
    return {"running": age < 15, "age": round(age, 1), "snapshot": snap}
