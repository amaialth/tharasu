"""Two reports about the paper account, sent by backend/paper_scheduler.py.

weekly_review   what was opened this week, and how every trade with a 5-day result did, on its own and against the Nifty 50
safety_check    what runs in the background, and whether the limits and the database are in order

Neither report changes a setting or a trade. Changing a limit is left to a person.
"""

from __future__ import annotations

import os
import subprocess
from collections import defaultdict
from datetime import date, timedelta
from statistics import mean

MIN_SAMPLE = 20           # with fewer results than this, the report says the numbers prove nothing
BROKER_WORDS = ("KITE", "ZERODHA", "UPSTOX", "ANGEL", "DHAN")


def _nifty_return(entry: date, days: int = 5) -> float | None:
    """Nifty 50 move in percent from the first close on or after `entry` to the close `days` sessions later."""
    from backend.market_cache import history

    bars = history("^NSEI", "6mo")
    if bars is None or bars.empty:
        return None
    closes = bars["Close"].dropna()
    window = closes[[stamp.date() >= entry for stamp in closes.index]].iloc[:days + 1]
    if len(window) <= days:
        return None
    return round(float(window.iloc[-1] / window.iloc[0] - 1) * 100, 2)


def _result_lines(finished: list[dict]) -> list[str]:
    """How the trades with a 5-day result did."""
    if not finished:
        return ["Results: no trade has reached 5 trading days yet."]
    results = [t["pnl_5d_pct"] for t in finished]
    won = 100 * sum(r > 0 for r in results) / len(results)
    lines = [f"Results after 5 trading days: {len(results)} trades, {won:.0f}% won, {mean(results):+.2f}% on average"]

    gaps = [t["pnl_5d_pct"] - nifty for t in finished
            if (nifty := _nifty_return(date.fromisoformat(t["entry_date"]))) is not None]
    if gaps:
        lines.append(f"Compared with holding the Nifty 50 for the same days: {mean(gaps):+.2f} points on average ({len(gaps)} trades)")

    by_signal = defaultdict(list)
    for t in finished:
        by_signal[t["signal"] or "?"].append(t["pnl_5d_pct"])
    lines += [f"  {signal}: {mean(r):+.2f}% on average ({len(r)} trades)" for signal, r in sorted(by_signal.items())]
    return lines


def weekly_review(today: date) -> str:
    from backend.db import get_db
    from backend.paper_rules import account_state, load_rules

    with get_db() as conn:
        opened = conn.execute("SELECT COUNT(*) FROM paper_trades WHERE entry_date >= ?",
                              ((today - timedelta(days=7)).isoformat(),)).fetchone()[0]
        finished = [dict(row) for row in conn.execute(
            "SELECT signal, entry_date, pnl_5d_pct FROM paper_trades WHERE pnl_5d_pct IS NOT NULL")]
    account = account_state(load_rules())
    if len(finished) < MIN_SAMPLE:
        advice = f"Too early to judge: {MIN_SAMPLE} finished trades are the least worth looking at."
    else:
        advice = (f"Worth checking: do STRONG BUY trades really do better than BUY? Act on a difference only when each has at least "
                  f"{MIN_SAMPLE} trades. Nothing has been changed for you.")
    return "\n".join([
        f"Weekly paper review, {today.isoformat()}",
        f"Account value Rs {account['equity']:,.0f}, profit or loss Rs {account['pnl']:,.0f}, {account['cash_pct']}% in cash "
        "(open trades are valued at their last recorded price)",
        f"Opened in the last 7 days: {opened}",
        *_result_lines(finished),
        advice,
    ])


def _background_jobs() -> str:
    try:
        listed = subprocess.run(["launchctl", "list"], capture_output=True, text=True).stdout
    except OSError:                       # launchctl is macOS only
        return "could not be listed (no launchctl here)"
    return ", ".join(line.split()[-1] for line in listed.splitlines() if "tradingagent" in line) or "none found"


def safety_check() -> str:
    from backend.db import get_db_path
    from backend.paper_rules import is_paused, load_rules
    from tradingagents.utils.market_calendar import holidays_known_for

    rules = load_rules()
    permissions = os.stat(get_db_path()).st_mode & 0o777
    broker_names = [name for name in os.environ if any(word in name.upper() for word in BROKER_WORDS)]
    year = date.today().year
    lines = [
        "Monthly safety check",
        f"Jobs: {_background_jobs()}",
        f"New paper trades: {'paused' if is_paused() else 'allowed'}",
        "Real orders: not possible, this app only does paper trading",
        f"Broker settings in the environment: {', '.join(broker_names) or 'none'}",
        "Database: only you can read it" if permissions == 0o600 else f"WARNING: other users may be able to read the database (mode {permissions:o}, should be 600)",
        f"Limits: at most {rules.max_position_pct:.0f}% in any one stock, {rules.max_per_sector} open trades per sector, "
        f"{rules.max_orders_per_day} new trades a day, {rules.min_cash_pct:.0f}% kept in cash, no stock under Rs {rules.min_price_inr:.0f}, "
        f"no new trades after a {rules.max_drawdown_pct:.0f}% fall from the highest account value",
    ]
    if not holidays_known_for(year):
        lines.append(f"WARNING: the NSE holiday list for {year} in market_calendar.py is incomplete, so some holidays count as trading days. "
                     "Add them from NSE's circular.")
    return "\n".join(lines)
