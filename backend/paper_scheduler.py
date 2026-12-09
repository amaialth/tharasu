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


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--force", action="store_true")
    p.add_argument("--status", action="store_true")
    args = p.parse_args(argv)
    if args.status:
        from backend.db import get_db

        _ensure_table()
        with get_db() as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT run_date,status,attempts,finished_at,error FROM paper_runs ORDER BY run_date DESC LIMIT 10")]
        print(json.dumps({"runs": rows, "missed_last_7_days": missed_days(now_ist().date())}, indent=1))
        return 0
    out = run_for_today(force=args.force)
    print(json.dumps({k: (v if k != "result" else {"opened": len(v.get("opened", []))}) for k, v in out.items()}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
