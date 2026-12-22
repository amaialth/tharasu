"""Daily paper-trade runner — turn the day's recommendations into paper trades.

Run once after the NSE close (see `run_daily_paper_trades`):

    ./venv/bin/python -m backend.paper_runner                # nifty100, normal filters
    ./venv/bin/python -m backend.paper_runner --universe nifty50 --max-trades 5
    ./venv/bin/python -m backend.paper_runner --dry-run      # show what it would open

Why this exists: `open_paper_trade()` was only ever called from the HTTP
endpoint, i.e. a human clicking "Track" on a pick. Nothing logged picks on
its own, so the Signal Performance loop had no data to learn from. This runner
closes that loop: recommendations in, paper trades out, then 5-day P&L gets
backfilled and each signal's win rate becomes measurable.

Design decisions worth knowing:
  * Only STRONG BUY / BUY are opened. Paper trades are long-only here, so a
    SELL would be a short this app does not simulate.
  * One open trade per ticker: a pick that is already open is skipped, not
    duplicated. Re-running the same day is therefore safe.
  * A trade is only opened if at least MIN_ALIGNED signals fired in its own
    direction — a pick whose score came mostly from neutral drift is not worth
    measuring.
  * Exit is handled by the existing machinery: `refresh_paper_trade_prices()`
    backfills price_1d/3d/5d/10d and pnl_5d_pct, which is what
    `compute_signal_performance()` reads.
"""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

# Open this many trades at most per run. The recommender can return dozens of
# BUYs on a strong day; logging all of them would drown the win-rate sample in
# correlated bets on the same market move.
DEFAULT_MAX_TRADES = 8

# A pick needs this many signals aligned with its own direction.
MIN_ALIGNED = 2

OPENING_DIRECTIONS = ("STRONG BUY", "BUY")


def _already_open(ticker: str) -> bool:
    from backend.db import get_db

    with get_db() as conn:
        row = conn.execute(
            "SELECT 1 FROM paper_trades WHERE ticker = ? AND status = 'active' LIMIT 1",
            (ticker.upper(),),
        ).fetchone()
    return row is not None


def _aligned_count(rec: dict) -> int:
    """How many of the pick's signals point the same way as the pick."""
    want = "BULLISH"
    return sum(1 for s in rec.get("signals", []) if s.get("direction") == want)


def _picks(recommendation: dict) -> list[dict]:
    """STRONG BUYs then BUYs, best score first, within the trade cap."""
    picks = []
    for bucket in ("strong_buys", "buys"):
        for rec in recommendation.get(bucket, []):
            if rec.get("direction") in OPENING_DIRECTIONS:
                picks.append(rec)
    picks.sort(key=lambda r: -float(r.get("score") or 0))
    return picks


def run_daily_paper_trades(
    universe: str = "nifty100",
    max_trades: int = DEFAULT_MAX_TRADES,
    min_aligned: int = MIN_ALIGNED,
    dry_run: bool = False,
) -> dict:
    """Scan the universe, open paper trades for the day's best picks.

    Returns a JSON-serialisable summary: what was opened, what was skipped and
    why, and how many active trades were repriced. Never raises on a single
    ticker's failure — a bad price fetch skips that trade and is reported.
    """
    from backend import paper_rules, red_flags
    from backend.db import get_db, paper_trade_quantity
    from backend.market_cache import history
    from backend.recommender import recommend
    from backend.simulation import open_paper_trade, refresh_paper_trade_prices
    from tradingagents.utils.ticker import normalize_ticker

    started = datetime.now().isoformat(timespec="seconds")
    rules = paper_rules.load_rules()
    gate = paper_rules.check_account(rules)
    state = gate.get("state") or paper_rules.account_state(rules)
    today_ist = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    with get_db() as conn:
        opened_today = conn.execute("SELECT COUNT(*) FROM paper_trades WHERE entry_date = ?", (today_ist,)).fetchone()[0]

    recommendation = recommend(universe=universe)
    candidates = _picks(recommendation) if gate["ok"] else []

    opened: list[dict] = []
    skipped: list[dict] = []

    for rec in candidates:
        ticker = rec.get("ticker")
        if not ticker:
            continue
        if len(opened) >= max_trades:
            skipped.append({"ticker": ticker, "reason": "trade cap reached"})
            continue

        aligned = _aligned_count(rec)
        # Safety limits first: they are the brakes, so they come before any signal logic.
        bars = history(normalize_ticker(ticker), "5d")
        price = float(bars["Close"].dropna().iloc[-1]) if bars is not None and not bars.empty else 0.0
        notional = paper_trade_quantity(price) * price if price else 0.0
        refusal = (f"no price for {ticker}" if not price
                   else paper_rules.check_trade(price, notional, state, opened_today, rules))
        if refusal:
            skipped.append({"ticker": ticker, "reason": f"rule: {refusal}"})
            continue
        if aligned < min_aligned:
            skipped.append({"ticker": ticker, "reason": f"only {aligned} aligned signal(s)"})
            continue
        if _already_open(ticker):
            skipped.append({"ticker": ticker, "reason": "already has an open paper trade"})
            continue
        full = paper_rules.check_sector(ticker, rules, also_open=[t["ticker"] for t in opened])
        if full:
            skipped.append({"ticker": ticker, "reason": f"rule: {full}"})
            continue

        if dry_run:
            opened.append({
                "ticker": ticker, "direction": rec.get("direction"),
                "score": rec.get("score"), "aligned": aligned, "dry_run": True,
            })
            continue

        result = open_paper_trade(
            ticker=ticker,
            source="recommendation",
            strategy="Unified Recommendation Engine (daily runner)",
            signal=rec.get("direction"),
            score=rec.get("score"),
            confidence=rec.get("confidence"),
            success_probability=rec.get("success_probability"),
            triggered_signals=rec.get("signals"),
            notes=f"auto-opened by daily paper runner on {datetime.now(ZoneInfo('Asia/Kolkata')).date().isoformat()}",
        )
        if result.get("ok"):
            opened_today += 1
            state = {**state, "cash": state["cash"] - float(result.get("invested") or 0)}
            opened.append({
                "ticker": ticker,
                "trade_id": result.get("trade_id"),
                "direction": result.get("direction"),
                "entry_price": result.get("entry_price"),
                "score": rec.get("score"),
                "aligned": aligned,
            })
        else:
            skipped.append({"ticker": ticker, "reason": result.get("error", "open failed")})

    # Reprice every active trade so the 5-day P&L (and therefore the win-rate
    # sample) keeps moving without a second job.
    repriced = 0
    if not dry_run:
        try:
            repriced = (refresh_paper_trade_prices() or {}).get("updated", 0)
        except Exception as exc:  # noqa: BLE001 - report, never crash the run
            skipped.append({"ticker": "-", "reason": f"repricing failed: {exc!r}"})

    # Balance-sheet flags are stored with each trade for later comparison. They are
    # read last, so their downloads cannot cost a pick its price or its place.
    for trade in opened:
        if trade.get("trade_id"):
            red_flags.tag_paper_trade(trade["trade_id"], trade["ticker"])

    return {
        "started": started,
        "universe": universe,
        "scanned_with_signals": recommendation.get("total_with_signals"),
        "candidates": len(candidates),
        "opened": opened,
        "skipped": skipped,
        "repriced": repriced,
        "dry_run": dry_run,
        "blocked": None if gate["ok"] else gate["reason"],
        "account": state,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Open today's paper trades from the recommender.")
    parser.add_argument("--universe", default="nifty100", choices=["nifty50", "nifty100", "bse250"])
    parser.add_argument("--max-trades", type=int, default=DEFAULT_MAX_TRADES)
    parser.add_argument("--min-aligned", type=int, default=MIN_ALIGNED)
    parser.add_argument("--dry-run", action="store_true", help="show the picks without opening trades")
    args = parser.parse_args(argv)

    summary = run_daily_paper_trades(
        universe=args.universe,
        max_trades=args.max_trades,
        min_aligned=args.min_aligned,
        dry_run=args.dry_run,
    )
    print(json.dumps(summary, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
