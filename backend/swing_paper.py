"""Swing paper book: a forward test, on paper, of the two swing rules that held up in both halves of the 10-year backtest.

  pullback   usual exits + 200-day filter (backend/swing_backtest.py: Config(rule="pullback").usual(), trend200=True)
  breakout   usual exits + 200-day filter

Each rule is its own book with the backtest's limits (5 open positions, 2 per sector, Rs 2,000 risk per trade, at most
Rs 1,00,000 in one stock). The test was set up on Dec 18, 2026 to run for about 3 months; judge it on net P&L after costs
against the backtest, over enough trades, not on a few.

How it runs: once a day after the close (backend/paper_scheduler.py, from 16:00 IST), it loads daily bars and replays every
new trading day exactly as the backtest does: exits on that day's bar, entries at that day's open from the previous close's
signals, then that evening's signals for the next open. Fills are the day's official open and close from Yahoo, so a live
order would see a slightly different price. A day the job missed is replayed on the next run from the same bars, never
invented. The first run only records the start and that evening's signals: the first trades open at the next open.

Paper only: nothing here can reach a broker. Settings: swing_paper_enabled (1).
"""

from __future__ import annotations

import json
import math
from dataclasses import replace
from datetime import datetime, timezone

from backend import swing_backtest as sb
from backend.circuits import locked_day

TABLE = "swing_paper_trades"
RULES = ("pullback", "breakout")
START_KEY, LAST_KEY, PENDING_KEY = "swing_paper_started", "swing_paper_last_bar", "swing_paper_pending"
TEST_DAYS = 91

SCHEMA = f"""CREATE TABLE IF NOT EXISTS {TABLE} (
    id INTEGER PRIMARY KEY AUTOINCREMENT, rule TEXT NOT NULL, symbol TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
    entry_date TEXT, entry REAL, qty INTEGER, stop REAL, first_stop REAL, strength REAL, held INTEGER NOT NULL DEFAULT 0,
    exit_date TEXT, exit REAL, reason TEXT, gross REAL, net REAL, sector TEXT)"""


def config(rule: str) -> sb.Config:
    return replace(sb.Config(rule=rule).usual(), trend200=True)


# ------------------------------------------------------------------ one trading day, exactly as swing_backtest.simulate

class Prepared:
    """Indicators for every stock, computed once per run from the bars (each value uses only earlier bars)."""

    def __init__(self, data: dict[str, list[sb.Bar]], rule: str):
        self.data = data
        self.idx = {s: {b[0]: i for i, b in enumerate(bars)} for s, bars in data.items()}
        self.atr = {s: sb.atr(bars) for s, bars in data.items()}
        self.closes = {s: [b[4] for b in bars] for s, bars in data.items()}
        self.sma5 = {s: sb.sma(c, 5) for s, c in self.closes.items()}
        self.s50 = {s: sb.sma(c, 50) for s, c in self.closes.items()}
        self.s200 = {s: sb.sma(c, 200) for s, c in self.closes.items()}
        self.sigs = {s: sb.signals(bars, rule, trend200=True) for s, bars in data.items()}


def step(day: str, cfg: sb.Config, p: Prepared, open_: list[sb.Trade], pending: list[tuple[float, str]],
         sectors: dict[str, str], enter: bool = True) -> tuple[list[sb.Trade], list[tuple[float, str]]]:
    """Advance one rule's book by one trading day. Mutates `open_`; returns (trades closed today, tonight's signals).
    The logic mirrors swing_backtest.simulate for the usual-exit, 200-day-filter configs (tests compare the two)."""
    closed: list[sb.Trade] = []
    slip = cfg.slippage
    for t in list(open_):
        i = p.idx[t.symbol].get(day)
        if i is None:
            continue
        _d, o, h, l, c, _v = p.data[t.symbol][i]
        t.held += 1
        px = reason = None
        if cfg.circuits and i and locked_day(h, l, p.data[t.symbol][i - 1][4]) == -1:
            continue                                     # nobody was buying: tomorrow's bar decides again
        if o <= t.stop:
            px, reason = o, "stop (gap)"
        elif l <= t.stop:
            px, reason = t.stop, "trailing stop" if t.stop > t.first_stop else "stop"
        elif cfg.rule == "pullback" and p.sma5[t.symbol][i] and c > p.sma5[t.symbol][i]:
            px, reason = c, "close above 5-day average"
        elif cfg.rule == "breakout" and i >= 10 and c < min(p.closes[t.symbol][i - 10:i]):
            px, reason = c, "close below 10-day low"
        elif p.s200[t.symbol][i] and p.s50[t.symbol][i] and p.s50[t.symbol][i] < p.s200[t.symbol][i]:
            px, reason = c, "50-day below 200-day"
        elif t.held >= cfg.max_hold:
            px, reason = c, "time"
        if px is not None:
            t.exit_date, t.exit, t.reason = day, round(px * (1 - slip), 2), reason
            t.gross, t.net = sb._cost(t.entry, t.exit, t.qty, cfg)
            open_.remove(t)
            closed.append(t)
    for strength, sym in sorted(pending, reverse=True):
        if not enter or len(open_) >= cfg.max_positions:
            break
        if any(t.symbol == sym for t in open_):
            continue
        sec = sectors.get(sym)
        if sec and sum(1 for t in open_ if sectors.get(t.symbol) == sec) >= cfg.max_per_sector:
            continue
        i = p.idx.get(sym, {}).get(day)
        if i is None or i == 0:
            continue
        if cfg.circuits and locked_day(p.data[sym][i][2], p.data[sym][i][3], p.data[sym][i - 1][4]) == 1:
            continue                                     # nobody was selling
        a = p.atr[sym][i - 1]
        o = p.data[sym][i][1]
        if not a or o <= 0:
            continue
        entry = round(o * (1 + slip), 2)
        stop = round(entry - cfg.stop_atr * a, 2)
        risk = entry - stop
        qty = int(min(cfg.risk_rupees / risk, cfg.max_notional / entry)) if risk > 0 else 0
        if qty <= 0:
            continue
        t = sb.Trade(sym, cfg.rule, day, entry, qty, stop, math.inf, stop, extra={"strength": round(strength, 2)})
        _d, _o, h, l, c, _v = p.data[sym][i]
        if l <= stop:
            t.exit_date, t.exit, t.reason, t.held = day, round(stop * (1 - slip), 2), "stop", 1
            t.gross, t.net = sb._cost(t.entry, t.exit, t.qty, cfg)
            closed.append(t)
            continue
        open_.append(t)
    tonight = [(p.sigs[s][day], s) for s in p.data if day in p.sigs[s]]
    return closed, tonight


# ------------------------------------------------------------------ the stored book

def _conn():
    from backend.db import get_db
    return get_db()


def ensure() -> None:
    with _conn() as c:
        c.execute(SCHEMA)


def _load_open(rule: str) -> list[sb.Trade]:
    with _conn() as c:
        rows = [dict(r) for r in c.execute(f"SELECT * FROM {TABLE} WHERE rule=? AND status='open' ORDER BY id", (rule,))]
    out = []
    for r in rows:
        t = sb.Trade(r["symbol"], rule, r["entry_date"], r["entry"], r["qty"], r["stop"], math.inf, r["first_stop"],
                     held=r["held"], extra={"strength": r["strength"], "id": r["id"]})
        out.append(t)
    return out


def _save(rule: str, open_: list[sb.Trade], closed: list[sb.Trade], sectors: dict[str, str]) -> None:
    with _conn() as c:
        for t in open_ + closed:
            tid = t.extra.get("id")
            status = "closed" if t.exit_date else "open"
            if tid is None:
                cur = c.execute(f"""INSERT INTO {TABLE} (rule, symbol, status, entry_date, entry, qty, stop, first_stop, strength,
                    held, exit_date, exit, reason, gross, net, sector) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                                (rule, t.symbol, status, t.entry_date, t.entry, t.qty, t.stop, t.first_stop, t.extra.get("strength"),
                                 t.held, t.exit_date, t.exit, t.reason, round(t.gross, 2) if t.exit_date else None,
                                 round(t.net, 2) if t.exit_date else None, sectors.get(t.symbol)))
                t.extra["id"] = cur.lastrowid
            else:
                c.execute(f"""UPDATE {TABLE} SET status=?, stop=?, held=?, exit_date=?, exit=?, reason=?, gross=?, net=? WHERE id=?""",
                          (status, t.stop, t.held, t.exit_date, t.exit, t.reason, round(t.gross, 2) if t.exit_date else None,
                           round(t.net, 2) if t.exit_date else None, tid))


def run(data: dict[str, list[sb.Bar]], sectors: dict[str, str] | None = None) -> dict:
    """Replay every trading day after the last one processed. Returns what opened and closed."""
    from backend.db import get_setting, set_setting

    ensure()
    sectors = sectors or {}
    days = sorted({b[0] for bars in data.values() for b in bars})
    if not days:
        return {"error": "no price data"}
    last = get_setting(LAST_KEY)
    pending_all = json.loads(get_setting(PENDING_KEY) or "{}")
    new_days = [d for d in days if last is None or d > last]
    out = {"days": len(new_days), "opened": [], "closed": [], "started": get_setting(START_KEY)}
    if not new_days:
        return out
    first_run = last is None
    if first_run:
        new_days = [days[-1]]                               # the first run: only tonight's signals, no back-fill
        set_setting(START_KEY, days[-1])
        out["started"] = days[-1]
    for rule in RULES:
        cfg = config(rule)
        p = Prepared(data, rule)
        open_ = _load_open(rule)
        pending = [tuple(x) for x in pending_all.get(rule, [])]
        closed_all: list[sb.Trade] = []
        for d in new_days:
            closed, pending = step(d, cfg, p, open_, pending, sectors, enter=not first_run)
            closed_all += closed
        before = {t.extra.get("id") for t in open_ if t.extra.get("id")}
        _save(rule, open_, closed_all, sectors)
        out["opened"] += [f"{rule} {t.symbol} {t.qty} @ {t.entry}" for t in open_ + closed_all
                          if t.entry_date in new_days and t.extra.get("id") not in before]
        out["closed"] += [f"{rule} {t.symbol} {t.reason}, net Rs {t.net:+,.0f}" for t in closed_all]
        pending_all[rule] = [list(x) for x in pending]
    set_setting(PENDING_KEY, json.dumps(pending_all))
    set_setting(LAST_KEY, days[-1])
    return out


def run_today() -> dict:
    """The scheduler's entry point: Nifty 100, two years of daily bars (enough for the 200-day average)."""
    from backend.db import get_setting
    from backend.scanner import NIFTY_100

    if (get_setting("swing_paper_enabled") or "1") != "1":
        return {"skipped": "switched off"}
    data = sb.load_yahoo(list(NIFTY_100), 2)
    if not data:
        return {"error": "no price data"}
    return run(data, sb.sector_lookup(list(data)))


def summary() -> dict:
    """For the Paper screen: each rule's record, open trades and the test's progress."""
    from backend.db import get_setting

    ensure()
    with _conn() as c:
        rows = [dict(r) for r in c.execute(f"SELECT * FROM {TABLE} ORDER BY id DESC LIMIT 200")]
    started = get_setting(START_KEY)
    books = {}
    for rule in RULES:
        mine = [r for r in rows if r["rule"] == rule]
        done = [r for r in mine if r["status"] == "closed"]
        wins = [r for r in done if (r["net"] or 0) > 0]
        books[rule] = {"open": sum(1 for r in mine if r["status"] == "open"), "closed": len(done),
                       "net": round(sum(r["net"] or 0 for r in done)), "wins": len(wins),
                       "win_rate": round(100 * len(wins) / len(done), 1) if done else None}
    days_in = None
    if started:
        days_in = (datetime.now(timezone.utc).date() - datetime.fromisoformat(started).date()).days
    return {"started": started, "days_in": days_in, "test_days": TEST_DAYS, "last_bar": get_setting(LAST_KEY),
            "enabled": (get_setting("swing_paper_enabled") or "1") == "1", "books": books, "trades": rows[:40],
            "backtest": {"pullback": "+Rs 53,164 over 10 years, profit factor 1.10", "breakout": "+Rs 43,354 over 10 years, profit factor 1.05"}}
