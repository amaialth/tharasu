"""Intraday paper trading overview for the app (index futures, equity intraday, Nifty options) and saved backtests.

Read-mostly. The only write is a small whitelist of rule settings, each validated. Nothing here can place an order.
"""

import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend import paper_exits as px
from backend.db import get_db, get_setting, set_setting

router = APIRouter(prefix="/api/intraday", tags=["intraday"])

TABLES = {"futures": "fno_paper_trades", "equity": "eq_intraday_trades", "options": "opt_paper_trades", "hedges": "hedge_paper_trades"}
# key -> (kind, lo, hi, choices)
RULES = {
    "reactor_mode": ("choice", None, None, ("alert", "auto")),
    "reactor_stop_pct": ("num", -50, -0.5, None), "reactor_target_pct": ("num", 0.5, 100, None),
    # Exits for the swing stock book (backend/stock_exits.py), distances in R = the stop distance.
    "stock_exit_mode": ("choice", None, None, ("fixed", "trailing", "adaptive")),
    "stock_exit_breakeven_r": ("num", 0, 5, None), "stock_exit_trail_start_r": ("num", 0, 5, None),
    "stock_exit_trail_r": ("num", 0, 5, None), "stock_exit_tight_trail_r": ("num", 0, 5, None),
    "stock_exit_extend_by_r": ("num", 0, 5, None), "stock_exit_max_extensions": ("num", 0, 5, None),
    "stock_exit_scratch_after_r": ("num", 0, 1, None),
    "fno_enabled": ("choice", None, None, ("0", "1")), "fno_lots": ("num", 1, 5, None), "fno_rr": ("num", 0.5, 5, None),
    "fno_daily_loss_cap": ("num", 1000, 200000, None),
    # Exits for all three intraday books (backend/exit_manager), distances in R.
    "exit_mode": ("choice", None, None, ("fixed", "trailing", "adaptive")),
    "exit_breakeven_r": ("num", 0, 5, None), "exit_trail_start_r": ("num", 0, 5, None), "exit_trail_r": ("num", 0, 5, None),
    "exit_tight_trail_r": ("num", 0, 5, None), "exit_extend_by_r": ("num", 0, 5, None), "exit_max_extensions": ("num", 0, 5, None),
    "exit_time_stop_min": ("num", 0, 360, None), "exit_scratch_after_r": ("num", 0, 1, None),
    "intraday_follow_verdict": ("choice", None, None, ("0", "1")),
    # Breakout filters for the futures and equity books, and three more equity strategies (nautilus/india_nt/signals.py). All off by default.
    "intraday_watch_enabled": ("choice", None, None, ("0", "1")), "intraday_watch_max": ("num", 0, 50, None),
    "orb_filter_trend": ("choice", None, None, ("0", "1")), "orb_filter_narrow": ("choice", None, None, ("0", "1")),
    "orb_trend_days": ("num", 5, 30, None), "orb_narrow_mult": ("num", 0.1, 2, None),
    "gap_enabled": ("choice", None, None, ("0", "1")), "gap_mode": ("choice", None, None, ("follow", "fade")),
    "gap_min": ("num", 0.1, 5, None), "gap_max": ("num", 1, 10, None), "gap_fade_min": ("num", 0.3, 5, None), "gap_rr": ("num", 0.5, 5, None),
    "trend_enabled": ("choice", None, None, ("0", "1")), "trend_fast": ("num", 3, 20, None), "trend_slow": ("num", 10, 60, None),
    "trend_atr_mult": ("num", 0.5, 5, None), "trend_rr": ("num", 0.5, 5, None),
    "fno_orb_nifty": ("choice", None, None, ("0", "1")), "fno_orb_banknifty": ("choice", None, None, ("0", "1")),
    "pdhf_nifty": ("choice", None, None, ("0", "1")), "pdhf_banknifty": ("choice", None, None, ("0", "1")),
    "retest_nifty": ("choice", None, None, ("0", "1")), "retest_banknifty": ("choice", None, None, ("0", "1")),
    "vwap_enabled": ("choice", None, None, ("0", "1")), "vwap_touch_pct": ("num", 0.01, 0.5, None), "vwap_min_above": ("num", 0.5, 1, None),
    "vwap_atr_mult": ("num", 0.3, 3, None), "vwap_rr": ("num", 0.5, 5, None),
    "eq_enabled": ("choice", None, None, ("0", "1")), "eq_rr": ("num", 0.5, 5, None), "eq_risk_rupees": ("num", 100, 20000, None),
    "eq_max_notional": ("num", 10000, 1000000, None), "eq_max_positions": ("num", 1, 10, None), "eq_daily_loss_cap": ("num", 500, 200000, None),
    "opt_enabled": ("choice", None, None, ("0", "1")), "opt_lots": ("num", 1, 5, None), "opt_stop_pct": ("num", 5, 90, None),
    "opt_target_pct": ("num", 5, 500, None), "opt_max_premium": ("num", 1000, 200000, None), "opt_daily_loss_cap": ("num", 500, 200000, None),
    "opt30_enabled": ("choice", None, None, ("0", "1")), "opt30_stop_pct": ("num", 5, 90, None),
    "opt30_max_premium": ("num", 1000, 200000, None),
    "noise_enabled": ("choice", None, None, ("0", "1")), "noise_max_premium": ("num", 1000, 200000, None),
    "opt30_max_premium_banknifty": ("num", 1000, 200000, None), "noise_max_premium_banknifty": ("num", 1000, 200000, None),
    "sip_enabled": ("choice", None, None, ("0", "1")), "sip_risk_rupees": ("num", 100, 20000, None), "sip_max_notional": ("num", 10000, 1000000, None),
    # Intraday hedges (nautilus/india_nt/hedge.py): off by default, paper only.
    "hedge_mkt_enabled": ("choice", None, None, ("0", "1")), "hedge_mkt_ratio": ("num", 0.1, 2, None),
    "hedge_mkt_min_exposure": ("num", 0, 10000000, None), "hedge_mkt_max_lots": ("num", 0, 10, None),
    "hedge_opt_enabled": ("choice", None, None, ("0", "1")), "hedge_opt_max_cost": ("num", 500, 100000, None),
}
DEFAULTS = {**px.DEFAULTS, "eq_enabled": "1", "eq_rr": "1.5", "eq_risk_rupees": "1000", "eq_max_notional": "200000", "eq_max_positions": "3",
            "eq_daily_loss_cap": "5000", "opt_enabled": "1", "opt_lots": "1", "opt_stop_pct": "30", "opt_target_pct": "60",
            "opt_max_premium": "15000", "opt_daily_loss_cap": "8000",
            "opt30_enabled": "0", "opt30_stop_pct": "30", "opt30_max_premium": "15000",
            "noise_enabled": "0", "noise_max_premium": "15000", "opt30_max_premium_banknifty": "30000", "noise_max_premium_banknifty": "30000", "sip_enabled": "0", "sip_risk_rupees": "1000", "sip_max_notional": "200000",
            "exit_mode": "adaptive", "exit_breakeven_r": "1", "exit_trail_start_r": "1.5", "exit_trail_r": "1",
            "exit_tight_trail_r": "0.5", "exit_extend_by_r": "1", "exit_max_extensions": "2", "exit_time_stop_min": "60",
            "exit_scratch_after_r": "0.6"}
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
                     "Futures, equity and options strategies are baselines; the backtests show no edge after costs.",
                     "Hedges are paper only: they are never sent to a broker, even when a book is in shadow or sandbox mode."]
    return out


def _ist_day(ts: str) -> str:
    """The Indian calendar day of a stored exit time (UTC when it carries no offset)."""
    t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(timezone(timedelta(hours=5, minutes=30))).date().isoformat()


@router.get("/pnl")
def closed_pnl():
    """Every closed paper trade with its net P&L and exit day, for the P&L heat map: the intraday books plus the swing stock book."""
    trades, skipped = [], 0
    queries = [(book, f"SELECT exit_ts, pnl, COALESCE(strategy,''), COALESCE(underlying, instrument) FROM {table} WHERE status='closed'")
               for book, table in TABLES.items()]
    queries.append(("stocks", "SELECT e.exit_ts, e.pnl_amount, COALESCE(t.source,''), e.ticker FROM paper_exits e LEFT JOIN paper_trades t ON t.id=e.trade_id"))
    with get_db() as conn:
        for book, sql in queries:
            try:
                rows = conn.execute(sql).fetchall()
            except sqlite3.OperationalError:
                continue                                                # table is created when that book first runs
            for ts, pnl, strategy, symbol in rows:
                try:
                    trades.append({"day": _ist_day(ts), "book": book, "strategy": strategy, "symbol": symbol, "pnl": round(float(pnl), 2)})
                except (TypeError, ValueError, AttributeError):
                    skipped += 1                                        # closed without a price or a time: say so instead of counting it as 0
    return {"trades": trades, "skipped": skipped}


HEDGERS = ("MarketHedge", "OptionProtect")


def _live_position(candidates: list[dict], book: str, strategy: str | None) -> dict | None:
    """The node's live position for one open trade. A trade's strategy text ends in "(ClassName)" and a position's
    strategy id is "ClassName-TAG"; hedges are matched by book. With one candidate and no way to tell, use it."""
    if book == "hedges":
        mine = [p for p in candidates if str(p.get("strategy", "")).startswith(HEDGERS)]
    else:
        mine = [p for p in candidates if not str(p.get("strategy", "")).startswith(HEDGERS)]
        cls = strategy.rsplit("(", 1)[-1].rstrip(")") if strategy and strategy.endswith(")") else None
        named = [p for p in mine if cls and str(p.get("strategy", "")).rsplit("-", 1)[0] == cls]
        if named:
            return named[0]
        if len(mine) > 1:
            return None                     # several rules hold this contract and the trade doesn't say whose: show no live price
    return mine[0] if mine else None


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


@router.get("/watchlist")
def watchlist():
    """The fixed core stocks plus today's picks (if the list has been built for today)."""
    from backend import intraday_watchlist as wl
    from backend.intraday_universe import CORE_EQUITIES
    from datetime import datetime
    day = datetime.now(wl.IST).date().isoformat()
    return {"date": day, "enabled": wl.enabled(), "max": wl.limit(), "core": list(CORE_EQUITIES), "today": wl.load(day)}


@router.post("/watchlist/refresh")
def refresh_watchlist():
    """Build today's list now (about a minute: it downloads daily data). The node picks it up within a minute."""
    from backend import intraday_watchlist as wl
    from datetime import datetime
    day = datetime.now(wl.IST).date().isoformat()
    try:
        return {"today": wl.build(day)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not build the watch list: {type(exc).__name__}")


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


@router.get("/terminal")
def terminal():
    """Everything Mission control's Terminal view shows, in one read (backend/terminal.py). Read-only."""
    from backend import terminal as term

    with get_db() as conn:
        return term.build(conn)


@router.get("/positions")
def positions():
    """Open paper positions from the intraday books and hedges, marked with the node's live prices.

    The mark price is derived from the node's own unrealised P&L (entry +/- pnl per unit), so it is the same price the
    sandbox account uses. Unrealised P&L excludes fees. Read-only.
    """
    f = Path("~/.tradingagents/live_status.json").expanduser()
    try:
        snap = json.loads(f.read_text())
    except (OSError, ValueError):
        snap = None
    age = None if not snap else round(time.time() - snap.get("ts", 0), 1)
    # Two rules can hold the same contract (the options rule and its 30-minute paper test, or a hedge beside the futures
    # book), so each trade reads the live position of the strategy that opened it, not just any position in that contract.
    live_by_inst: dict[str, list[dict]] = {}
    for p in (snap or {}).get("positions", []):
        live_by_inst.setdefault(p["id"], []).append(p)
    rows, realised, closed_today = [], {}, []
    with get_db() as conn:
        for book, table in TABLES.items():
            try:
                opened = [dict(r) for r in conn.execute(f"SELECT * FROM {table} WHERE status='open' ORDER BY id")]
                realised[book] = round(conn.execute(
                    f"SELECT COALESCE(SUM(pnl),0) FROM {table} WHERE status='closed' "
                    "AND date(exit_ts,'+330 minutes')=date('now','+330 minutes')").fetchone()[0], 2)
                # Today's closed trades, so Mission control can show how each one ended.
                for t in conn.execute(
                        f"SELECT * FROM {table} WHERE status='closed' "
                        "AND date(exit_ts,'+330 minutes')=date('now','+330 minutes') ORDER BY exit_ts DESC LIMIT 20"):
                    t = dict(t)
                    closed_today.append({
                        "id": f"{book}:{t['id']}", "book": book, "instrument": t["instrument"],
                        "side": "SHORT" if str(t["side"]).upper() in ("SHORT", "SELL") else "LONG", "units": t["units"],
                        "entry": t["entry_price"], "exit": t["exit_price"], "reason": t["reason"], "pnl": t["pnl"],
                        "stop": t.get("stop"), "first_stop": t.get("first_stop"), "target": t.get("target"),
                        "entry_ts": t.get("entry_ts"), "exit_ts": t.get("exit_ts"), "extensions": t.get("extensions")})
            except sqlite3.OperationalError:
                opened, realised[book] = [], 0
            for t in opened:
                lp = _live_position(live_by_inst.get(t["instrument"], []), book, t.get("strategy"))
                units = float(t["units"] or 0)
                short = str(t["side"]).upper() in ("SHORT", "SELL")
                entry = float(t["entry_price"])
                unreal = lp.get("unrealized") if lp else None
                mark = None
                if unreal is not None and units:
                    mark = round(entry - unreal / units if short else entry + unreal / units, 2)
                row = {"id": f"{book}:{t['id']}", "book": book, "instrument": t["instrument"], "side": "SHORT" if short else "LONG",
                       "units": units, "entry": entry, "mark": mark, "stop": t.get("stop"), "target": t.get("target"),
                       "first_stop": t.get("first_stop"), "exit_mode": t.get("exit_mode"), "strategy": t.get("strategy"),
                       "unrealized": unreal, "entry_ts": t.get("entry_ts"), "tracked": lp is not None}
                if mark and unreal is not None:
                    row["pnl_pct"] = round(unreal / (entry * units) * 100, 2) if entry * units else None
                    for k in ("stop", "target"):
                        if row[k]:
                            row[f"to_{k}_pct"] = round(abs(row[k] - mark) / mark * 100, 2)
                rows.append(row)
    total = round(sum(r["unrealized"] or 0 for r in rows), 2)
    return {"live": age is not None and age < 15, "age": age, "positions": rows, "unrealized_total": total,
            "realised_today": realised, "realised_total": round(sum(realised.values()), 2),
            "closed_today": sorted(closed_today, key=lambda r: r.get("exit_ts") or "", reverse=True)[:20]}
