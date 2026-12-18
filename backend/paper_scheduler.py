"""Reliable daily paper-trade scheduler.

Run by launchd every 15 minutes (see ops/com.tradingagent.paperrun.plist):

    ./venv/bin/python -m backend.paper_scheduler            # decide, then maybe run
    ./venv/bin/python -m backend.paper_scheduler --force    # run now, ignore the clock
    ./venv/bin/python -m backend.paper_scheduler --status   # print the last runs

Why a separate job and not the web server's heartbeat: a restart or crash of the
web process at 16:45 IST used to mean no trades that day, and nothing said so.

Rules:
  * The decision is idempotent. Every 15-minute tick asks "is today's run done?".
    If it is, nothing happens. If not, and it is a trading day after 16:45 IST,
    it runs.
  * A day is marked done only after a SUCCESSFUL run. A failed run is recorded as
    failed and retried on a later tick, up to MAX_ATTEMPTS per day.
  * Missed days are never back-filled. A trade opened today at today's price
    cannot honestly stand in for a trade that should have opened on Tuesday, so
    a missed day is reported and left empty.
  * Every outcome goes to Telegram: opened trades, skips, errors, and a warning
    if there is still no successful run by WATCHDOG_AT.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date, datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
RUN_AT = dtime(16, 45)
WATCHDOG_AT = dtime(17, 30)
MAX_ATTEMPTS = 4
RETRY_AFTER = timedelta(minutes=10)
# `hermes send` target. Empty string means the Hermes home channel.
REPORT_TARGET_SETTING = "paper_report_target"
DEFAULT_TARGET = "telegram"

SCHEMA = """
CREATE TABLE IF NOT EXISTS paper_runs (
    run_date TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_attempt_at TEXT,
    finished_at TEXT,
    result TEXT,
    error TEXT,
    watchdog_sent INTEGER NOT NULL DEFAULT 0
)
"""


def now_ist() -> datetime:
    return datetime.now(IST)


def _ensure_table() -> None:
    from backend.db import ensure_db, get_db

    ensure_db()
    with get_db() as conn:
        conn.execute(SCHEMA)


def get_run(day: date) -> dict | None:
    from backend.db import get_db

    _ensure_table()
    with get_db() as conn:
        row = conn.execute("SELECT * FROM paper_runs WHERE run_date = ?", (day.isoformat(),)).fetchone()
    return dict(row) if row else None


def _save(day: date, **fields) -> None:
    from backend.db import get_db

    _ensure_table()
    with get_db() as conn:
        conn.execute("INSERT OR IGNORE INTO paper_runs (run_date, status) VALUES (?, 'pending')", (day.isoformat(),))
        sets = ", ".join(f"{k} = ?" for k in fields)
        conn.execute(f"UPDATE paper_runs SET {sets} WHERE run_date = ?", (*fields.values(), day.isoformat()))


def decide(now: datetime, run: dict | None, trading_day: bool, force: bool = False) -> str:
    """Return one of: skip_not_trading_day, skip_too_early, skip_done, skip_retry_wait,
    skip_gave_up, run. Pure function, so it can be tested without a clock or a DB."""
    if force:
        return "run"
    if not trading_day:
        return "skip_not_trading_day"
    if now.time() < RUN_AT:
        return "skip_too_early"
    if run and run["status"] == "ok":
        return "skip_done"
    if run and run["attempts"] >= MAX_ATTEMPTS:
        return "skip_gave_up"
    if run and run.get("last_attempt_at"):
        last = datetime.fromisoformat(run["last_attempt_at"])
        if now - last < RETRY_AFTER:
            return "skip_retry_wait"
    return "run"


def _target() -> str:
    from backend.db import get_setting

    return get_setting(REPORT_TARGET_SETTING) or DEFAULT_TARGET


def notify(text: str) -> bool:
    """Send a Telegram message through `hermes send`. Never raises."""
    try:
        r = subprocess.run(
            ["hermes", "send", "-t", _target(), "-q", text],
            capture_output=True, text=True, timeout=60,
        )
        return r.returncode == 0
    except Exception:  # noqa: BLE001 - reporting must not break the run
        return False


def format_report(day: date, result: dict, attempts: int) -> str:
    opened = result.get("opened", [])
    skipped = result.get("skipped", [])
    lines = [f"Paper trades {day.isoformat()}: {len(opened)} opened, {len(skipped)} skipped, "
             f"{result.get('repriced', 0)} repriced (attempt {attempts})"]
    if result.get("blocked"):
        lines.append(f"BLOCKED: {result['blocked']}")
    acct = result.get("account") or {}
    if acct:
        lines.append(f"Account: cash Rs {acct.get('cash', 0):,.0f}, equity Rs {acct.get('equity', 0):,.0f}")
    for o in opened:
        lines.append(f"+ {o['ticker']} {o.get('direction','')} @ {o.get('entry_price','?')} (score {o.get('score')})")
    reasons: dict[str, int] = {}
    for s in skipped:
        reasons[s.get("reason", "?")] = reasons.get(s.get("reason", "?"), 0) + 1
    for reason, n in sorted(reasons.items(), key=lambda kv: -kv[1])[:4]:
        lines.append(f"- {n} skipped: {reason}")
    return "\n".join(lines)


def run_for_today(force: bool = False, now: datetime | None = None) -> dict:
    from tradingagents.utils.market_calendar import is_trading_day

    now = now or now_ist()
    day = now.date()
    run = get_run(day)
    action = decide(now, run, is_trading_day(day), force=force)
    out = {"date": day.isoformat(), "action": action}

    if action == "run":
        attempts = (run["attempts"] if run else 0) + 1
        _save(day, status="running", attempts=attempts, last_attempt_at=now.isoformat(timespec="seconds"))
        try:
            from backend.paper_runner import run_daily_paper_trades

            result = run_daily_paper_trades(universe="nifty100")
            if result.get("error"):
                raise RuntimeError(result["error"])
            _save(day, status="ok", finished_at=now_ist().isoformat(timespec="seconds"),
                  result=json.dumps(result, default=str), error=None)
            out["result"] = result
            notify(format_report(day, result, attempts))
        except Exception as exc:  # noqa: BLE001 - record, report, retry later
            _save(day, status="failed", error=repr(exc)[:500])
            out["error"] = repr(exc)
            left = MAX_ATTEMPTS - attempts
            notify(f"Paper run FAILED {day.isoformat()} (attempt {attempts}/{MAX_ATTEMPTS}): {exc!r}\n"
                   + (f"Will retry in {int(RETRY_AFTER.total_seconds() // 60)} min." if left > 0 else "Giving up for today."))
        return out

    # Watchdog: still nothing good after WATCHDOG_AT on a trading day.
    if is_trading_day(day) and now.time() >= WATCHDOG_AT and not (run and run["status"] == "ok"):
        if not (run and run.get("watchdog_sent")):
            _save(day, watchdog_sent=1)
            notify(f"WARNING: no successful paper run for {day.isoformat()} as of {now.strftime('%H:%M')} IST "
                   f"(status: {run['status'] if run else 'never started'}). Check ~/.tradingagents/logs/paper_scheduler.log")
            out["watchdog"] = True
    return out


def _once(key: str, token: str) -> bool:
    """True the first time `token` is seen for `key` (stored in settings)."""
    from backend.db import get_setting, set_setting

    if get_setting(key) == token:
        return False
    set_setting(key, token)
    return True


VERDICT_SNAPSHOT_AT = dtime(15, 45)
SWING_PAPER_AT = dtime(16, 0)          # after the close, when Yahoo has today's daily bar


def periodic(now: datetime) -> list[str]:
    """Daily verdict snapshot (15:45 IST), swing paper book (16:00 IST), Friday weekly review (17:15 IST) and
    first-trading-day-of-month safety check (17:00 IST)."""
    from backend import paper_review
    from tradingagents.utils.market_calendar import is_trading_day

    sent = []
    day = now.date()
    if not is_trading_day(day):
        return sent
    # The verdict used to be snapshotted only when someone opened the
    # dashboard, so days nobody opened it (3 to 13 Dec 2026) were missing from
    # Verdict calibration. This job runs every 15 minutes, so take it after the close.
    if now.time() >= VERDICT_SNAPSHOT_AT and _once("verdict_snapshot_last", day.isoformat()):
        from backend import verdict_calibration

        verdict_calibration.snapshot_today()
        verdict_calibration.backfill_outcomes()
        sent.append("verdict_snapshot")
    if day.weekday() == 4 and now.time() >= dtime(17, 15) and _once("paper_review_last", day.isoformat()):
        notify(paper_review.weekly_review(day))
        sent.append("weekly_review")
    first = all(not is_trading_day(day.replace(day=1) + timedelta(days=i)) for i in range((day - day.replace(day=1)).days))
    if first and now.time() >= dtime(17, 0) and _once("paper_safety_last", day.strftime("%Y-%m")):
        notify(paper_review.safety_check())
        sent.append("safety_check")
    if now.time() >= SWING_PAPER_AT and swing_paper_step(day):
        sent.append("swing_paper")
    # Score AI analyses nobody logged a P&L for (5 trading days on), once a day.
    if now.time() >= dtime(16, 0) and _once("analysis_outcomes_last", day.isoformat()):
        from backend.analysis_outcomes import auto_log_outcomes

        auto_log_outcomes()
        sent.append("analysis_outcomes")
    return sent


def swing_paper_step(day: date) -> bool:
    """Swing paper book (backend/swing_paper.py): replay today's daily bar after the close, once a day. Marked done only
    on success, so a failed fetch is tried again on the next 15-minute tick. Never raises: it must not stop the other jobs."""
    try:
        from backend import swing_paper
        from backend.db import get_setting, set_setting

        if get_setting("swing_paper_ran") == day.isoformat():
            return False
        res = swing_paper.run_today()
        if res.get("error"):
            return True
        set_setting("swing_paper_ran", day.isoformat())
        if res.get("opened") or res.get("closed"):
            notify("Swing paper book " + day.isoformat() + "\n" + "\n".join(
                [f"opened {x}" for x in res.get("opened", [])] + [f"closed {x}" for x in res.get("closed", [])]))
        return True
    except Exception:  # noqa: BLE001
        return False


def missed_days(today: date, lookback: int = 7) -> list[str]:
    """Trading days in the last `lookback` days with no successful run. Reported only."""
    from backend.db import get_db
    from tradingagents.utils.market_calendar import is_trading_day

    missed = []
    for i in range(1, lookback + 1):
        d = today - timedelta(days=i)
        if is_trading_day(d):
            r = get_run(d)
            if r and r["status"] == "ok":
                continue
            # Days before this scheduler existed have no run record, but trades
            # opened by the old runner or by hand still count as covered.
            with get_db() as conn:
                n = conn.execute("SELECT COUNT(*) FROM paper_trades WHERE entry_date = ?", (d.isoformat(),)).fetchone()[0]
            if not n:
                missed.append(d.isoformat())
    return missed


def flush_reactor_events() -> int:
    """Send unsent reactor events (stop/target hits) to Telegram. Returns how many were sent."""
    from backend import paper_exits

    events = paper_exits.unsent_events()
    if not events:
        return 0
    mode = paper_exits.rules()["mode"]
    text = "Paper trade alert (" + mode + " mode)\n" + "\n".join(paper_exits.format_event(e) for e in events)
    if mode == "alert" and any(e["kind"] in ("stop", "target", "time") for e in events):
        text += "\nNothing was closed. Set reactor_mode=auto to let the reactor close paper trades."
    if notify(text):
        paper_exits.mark_sent([e["id"] for e in events])
        return len(events)
    return 0


def fno_report() -> str:
    import sqlite3

    from backend import paper_exits

    con = sqlite3.connect(paper_exits.DB_PATH)
    try:
        rows = con.execute("SELECT instrument, side, units, entry_price, exit_price, reason, pnl, status, entry_ts "
                           "FROM fno_paper_trades ORDER BY id DESC LIMIT 20").fetchall()
        total = con.execute("SELECT COALESCE(SUM(pnl),0), COUNT(*) FROM fno_paper_trades WHERE status='closed'").fetchone()
    except sqlite3.OperationalError:
        return "No index-futures paper trades yet (the table is created when the node first runs)."
    finally:
        con.close()
    lines = [f"Index futures paper trades: {total[1]} closed, net P&L Rs {total[0]:+,.0f} (after approximate fees)"]
    for i, side, units, e, x, why, pnl, status, ts in rows:
        lines.append(f"  {ts[:16]}  {i:<18} {side:<5} {units:>4}u  in {e:.2f}  out {x if x is None else format(x, '.2f')}  {why or status}  "
                     f"{'' if pnl is None else format(pnl, '+,.0f')}")
    return "\n".join(lines)


def live_report() -> str:
    """Open paper trades marked to live prices (Kite if logged in today, else delayed Yahoo). Read-only."""
    from backend import live_quotes
    from backend.db import get_db

    with get_db() as conn:
        trades = [dict(r) for r in conn.execute(
            "SELECT ticker, entry_price, quantity, entry_date FROM paper_trades WHERE status='active' ORDER BY entry_date, ticker")]
    mtm = live_quotes.mark_to_market(trades)
    lines = [f"Open paper trades: {mtm['count']}, priced {mtm['priced']}, live broker quotes {mtm['live']}"]
    for r in mtm["rows"]:
        if r["price"] is None:
            lines.append(f"  {r['ticker']:<12} no price")
        else:
            lines.append(f"  {r['ticker']:<12} {r['entry_price']:>9.2f} -> {r['price']:>9.2f}  {r['pnl_pct']:+6.2f}%  Rs {r['pnl']:+9.2f}  [{r['source']}]")
    lines.append(f"Unrealised P&L: Rs {mtm['pnl']:+.2f} on Rs {mtm['invested']:.0f} invested")
    if mtm["live"] < mtm["priced"]:
        lines.append("Note: some prices are delayed Yahoo closes. Check the Upstox token or log in to Kite for live quotes.")
    return "\n".join(lines)


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--force", action="store_true")
    p.add_argument("--status", action="store_true")
    p.add_argument("--pause", action="store_true", help="kill switch: stop opening trades")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--review", action="store_true", help="print the weekly review now")
    p.add_argument("--safety-check", action="store_true", help="print the read-only safety check")
    p.add_argument("--live", action="store_true", help="mark open paper trades to live prices (read-only)")
    p.add_argument("--fno", action="store_true", help="show index-futures paper trades (read-only)")
    p.add_argument("--set-upstox-token", action="store_true", help="read an Upstox analytics token from stdin and store it")
    args = p.parse_args(argv)
    if args.pause or args.resume:
        from backend.paper_rules import set_paused

        set_paused(args.pause)
        print("paused" if args.pause else "resumed")
        notify("Paper trading PAUSED (kill switch on)." if args.pause else "Paper trading resumed.")
        return 0
    if args.review or args.safety_check:
        from backend import paper_review

        print(paper_review.weekly_review(now_ist().date()) if args.review else paper_review.safety_check())
        return 0
    if args.set_upstox_token:
        from backend.db import set_setting

        token = sys.stdin.readline().strip()
        if len(token) < 20 or " " in token:
            print("that does not look like a token; nothing saved")
            return 1
        set_setting("upstox_analytics_token", token)          # never printed or logged
        print(f"Upstox analytics token saved ({len(token)} characters). Test with: --live")
        return 0
    if args.fno:
        print(fno_report())
        return 0
    if args.live:
        print(live_report())
        return 0
    if args.status:
        from backend.db import get_db

        _ensure_table()
        with get_db() as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT run_date,status,attempts,finished_at,error FROM paper_runs ORDER BY run_date DESC LIMIT 10")]
        print(json.dumps({"runs": rows, "missed_last_7_days": missed_days(now_ist().date())}, indent=1))
        return 0
    try:
        flush_reactor_events()
    except Exception:  # noqa: BLE001 - alerts must never block the daily run
        pass
    try:                                              # before the open: today's intraday watch list (backend/intraday_watchlist.py)
        from backend import intraday_watchlist

        watchlist = intraday_watchlist.ensure_for_today(now_ist())
    except Exception as exc:  # noqa: BLE001 - extras must never fail the run
        watchlist = f"error: {exc!r}"[:200]
    out = run_for_today(force=args.force)
    out["watchlist"] = watchlist
    try:
        out["periodic"] = periodic(now_ist())
    except Exception as exc:  # noqa: BLE001 - extras must never fail the run
        out["periodic_error"] = repr(exc)
    print(json.dumps({k: (v if k != "result" else {"opened": len(v.get("opened", []))}) for k, v in out.items()}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
