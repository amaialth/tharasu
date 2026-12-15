"""Fill in the outcome of AI analyses nobody logged a P&L for.

All 8 analyses on My Trades were "pending" and agent memory had 0 entries:
the learning loop only moves when someone types an entry and exit by hand. This
logs each BUY/SELL call's result 5 trading days after its trade date, from
closing prices, so My Trades and Learning insights have outcomes to work with.

It does NOT teach the agents: "Teach the agent" runs LLM reflection, which costs
money, so that stays a choice on My Trades. HOLD calls have no trade to score.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from backend.db import get_db, update_analysis_pnl

HORIZON_TRADING_DAYS = 5
LONG_SIGNALS = {"BUY", "STRONG BUY", "OVERWEIGHT"}
SHORT_SIGNALS = {"SELL", "STRONG SELL", "UNDERWEIGHT", "SHORT"}


def outcome(signal: str, entry: float, exit_price: float) -> tuple[float, float, str] | None:
    """(pnl_amount per share, pnl_pct, status) for the call, or None when it isn't a trade."""
    sig = (signal or "").upper()
    if sig in LONG_SIGNALS:
        direction = 1
    elif sig in SHORT_SIGNALS:
        direction = -1
    else:
        return None
    amount = direction * (exit_price - entry)
    pct = round(100 * amount / entry, 2)
    status = "win" if amount > 0 else "loss" if amount < 0 else "breakeven"
    return round(amount, 2), pct, status


def _closes_from(symbol: str, start: date, n_after: int) -> tuple[float, float] | None:
    """Close on the first trading day on/after `start`, and the close n_after trading days later."""
    import yfinance as yf

    hist = yf.Ticker(symbol).history(start=start.isoformat(), end=(start + timedelta(days=n_after * 3 + 10)).isoformat())
    if hist is None or hist.empty:
        return None
    bars = [idx for idx in hist.index if idx.date() >= start]
    if len(bars) <= n_after:
        return None
    return float(hist.loc[bars[0], "Close"]), float(hist.loc[bars[n_after], "Close"])


def auto_log_outcomes(closes=_closes_from, limit: int = 50) -> dict:
    """Score pending analyses whose horizon has passed. Returns counts."""
    with get_db() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT task_id, ticker, trade_date, signal FROM analysis_history
               WHERE (pnl_status IS NULL OR pnl_status = 'pending') AND entry_price IS NULL
                 AND trade_date <= date('now', '-7 days')
               ORDER BY trade_date LIMIT ?""", (limit,))]
    logged = skipped = 0
    for r in rows:
        if outcome(r.get("signal") or "", 1.0, 1.0) is None:
            skipped += 1
            continue
        try:
            start = datetime.strptime(str(r["trade_date"])[:10], "%Y-%m-%d").date()
            prices = closes(r["ticker"], start, HORIZON_TRADING_DAYS)
        except Exception:  # noqa: BLE001 - one bad row must not stop the rest
            prices = None
        if not prices:
            skipped += 1
            continue
        entry, exit_price = prices
        amount, pct, status = outcome(r["signal"], entry, exit_price)
        update_analysis_pnl(r["task_id"], round(entry, 2), round(exit_price, 2), amount, pct, status)
        logged += 1
    return {"logged": logged, "skipped": skipped}
