"""Paper Trading Simulation + Historical Recommendation Backtest.

All simulations are FREE (pure price math from yfinance, no AI API calls).
"""

import yfinance as yf
import uuid
from datetime import datetime, timedelta, timezone, date
from concurrent.futures import ThreadPoolExecutor, as_completed
from tradingagents.utils.ticker import InvalidTickerError, normalize_ticker
from backend.market_cache import drop_unpriced
from tradingagents.utils.market_calendar import POST_MARKET_CLOSE, is_trading_day, now_ist, today_ist
from tradingagents.utils.india_costs import round_trip_cost
from backend.paper_exits import EXITS_SCHEMA
from backend.scanner import UNIVERSES
from backend.db import (
    add_paper_trade,
    list_paper_trades,
    update_paper_trade_prices,
    update_paper_trade_status,
    save_recommender_backtest_row,
    get_db,
    paper_trade_quantity,
)


# ============================================================
# PAPER TRADING — track virtual positions from recommendations
# ============================================================

# 10 trading days is about 14 calendar days, more over a holiday week.
EXPIRE_WITHOUT_10D_DAYS = 21     # expire anyway if no 10-day close arrives by then
BACKFILL_EXPIRED_DAYS = 45       # keep filling in 10-day closes for expired trades this long

SOURCE_STRATEGY_MAP = {
    "recommendation": "Recommendation Engine (combined signals)",
    "scanner": "Market Scanner",
    "ai_analysis": "AI Multi-Agent Pipeline",
    "manual": "Manual Entry",
    "test": "Test",
}


def open_paper_trade(
    ticker: str,
    source: str = "manual",
    strategy: str | None = None,
    signal: str = None,
    score: float = None,
    confidence: str | None = None,
    success_probability: int = None,
    triggered_signals: list | None = None,
    notes: str = None,
) -> dict:
    """Open a new paper trade at current market price."""
    symbol = normalize_ticker(ticker)
    try:
        t = yf.Ticker(symbol)
        hist = drop_unpriced(t.history(period="2d"))
        if hist.empty:
            return {"ok": False, "error": f"No price data for {symbol}"}
        current_price = float(hist.iloc[-1]["Close"])
    except Exception as e:
        print(f"[Simulation] Price fetch failed for {symbol}: {e!r}", flush=True)
        return {"ok": False, "error": f"Could not get a live price for {symbol} right now."}

    # Determine direction from signal
    direction = "SHORT" if signal and signal.upper() in ("SELL", "STRONG SELL", "UNDERWEIGHT", "SHORT") else "LONG"

    # Auto-populate strategy name from source if not given
    if not strategy:
        strategy = SOURCE_STRATEGY_MAP.get(source, source)

    entry_price = round(current_price, 2)
    quantity = paper_trade_quantity(entry_price)
    invested = round(quantity * entry_price, 2)

    trade_id = add_paper_trade({
        "ticker": ticker.upper(),
        "source": source,
        "strategy": strategy,
        "direction": direction,
        "signal": signal,
        "score": score,
        "confidence": confidence,
        "success_probability": success_probability,
        "triggered_signals": triggered_signals,
        "entry_price": entry_price,
        "notes": notes,
        "quantity": quantity,
        "invested": invested,
    })

    return {
        "ok": True,
        "trade_id": trade_id,
        "ticker": ticker.upper(),
        "direction": direction,
        "entry_price": entry_price,
        "quantity": quantity,
        "invested": invested,
        "strategy": strategy,
    }


def close_paper_trade(trade_id: int) -> dict:
    """Close a paper trade at current market price and compute final P&L."""
    trades = list_paper_trades()
    trade = next((t for t in trades if t["id"] == trade_id), None)
    if not trade:
        return {"ok": False, "error": "Trade not found"}
    if trade["status"] != "active":
        return {"ok": False, "error": "This trade is already closed."}   # closing again would overwrite the recorded exit

    symbol = normalize_ticker(trade["ticker"])
    try:
        t = yf.Ticker(symbol)
        hist = drop_unpriced(t.history(period="2d"))
        if hist.empty:
            return {"ok": False, "error": f"No price data for {symbol}"}
        current_price = round(float(hist.iloc[-1]["Close"]), 2)
    except Exception as e:
        print(f"[Simulation] Price fetch failed for {symbol}: {e!r}", flush=True)
        return {"ok": False, "error": f"Could not get a live price for {symbol} right now."}

    entry = trade["entry_price"]
    direction = trade.get("direction", "LONG")
    quantity = trade.get("quantity") or 1
    if direction == "LONG" and entry:
        # After charges, the same figure the open-positions table shows.
        costs = round_trip_cost(entry, current_price, quantity)
        pnl_pct, pnl_amount = round(costs["net_pct"], 2), round(costs["net_pnl"], 2)
    else:
        pnl_pct = round((entry - current_price) / entry * 100, 2) if entry else 0
        pnl_amount = round((entry - current_price) * quantity, 2) if entry else 0

    # paper_exits holds the realised P&L; paper_rules.account_state counts it in equity.
    with get_db() as conn:
        conn.execute(EXITS_SCHEMA)
        conn.execute(
            "INSERT OR REPLACE INTO paper_exits VALUES (?,?,?,?,?,?,?,?)",
            (trade_id, trade["ticker"], current_price, datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "manual", pnl_pct, pnl_amount, "app"),
        )
        conn.execute(
            """UPDATE paper_trades SET
                status = 'manually_closed',
                notes = COALESCE(notes, '') || '\nClosed at Rs.' || ? || ' on ' || date('now') || '. P&L: ' || ? || '%',
                updated_at = datetime('now')
               WHERE id = ?""",
            (current_price, pnl_pct, trade_id),
        )

    # Also refresh any pending horizon prices
    refresh_paper_trade_prices(trade_id)

    return {
        "ok": True,
        "trade_id": trade_id,
        "ticker": trade["ticker"],
        "entry_price": entry,
        "close_price": current_price,
        "pnl_pct": pnl_pct,
        "direction": direction,
    }


def _price_n_days_later(symbol: str, entry_date_str: str, n_trading_days: int) -> float | None:
    """Get the close price N trading days after entry.

    The N-th bar after entry is taken from the actual price history, not from
    the holiday calendar: the calendar cannot know about an unscheduled closure
    or a stale holiday list, and a single missed holiday shifts every horizon
    onto the wrong bar. That happened here — 14 of 35 checked entry dates got
    a price from the wrong day, which quietly corrupts pnl_5d_pct and every
    win rate derived from it.
    """
    try:
        entry = datetime.strptime(entry_date_str, "%Y-%m-%d").date()
        # Wide enough to cover n trading days whatever holidays intervene.
        start = entry.strftime("%Y-%m-%d")
        end = (entry + timedelta(days=n_trading_days * 3 + 10)).strftime("%Y-%m-%d")
        hist = yf.Ticker(symbol).history(start=start, end=end)
        if hist.empty:
            return None

        # Bars strictly after the entry day, so bar n is the n-th trading day.
        # Today's bar is still moving until the close: a refresh at 11:00 used to
        # save that price as the final horizon close, and it was never corrected.
        now = now_ist()
        last_final = now.date() if now.time() >= POST_MARKET_CLOSE else now.date() - timedelta(days=1)
        after = [idx for idx in hist.index if entry < idx.date() <= last_final]
        if len(after) < n_trading_days:
            return None
        return round(float(hist.loc[after[n_trading_days - 1], "Close"]), 2)
    except Exception:
        return None


def _latest_closes(symbols: list[str], intraday: bool = True) -> dict[str, dict]:
    """Last traded price per symbol, fetched in one batch.

    One request for every open position rather than one per trade: a paper
    book of eight names otherwise hammers Yahoo eight times to draw one table.

    Intraday by default, because a "live" price that only moves once a day is
    not live: the 1-minute bars move during the session. If Yahoo refuses the
    intraday call, the daily close is used rather than showing nothing.
    """
    out: dict[str, dict] = {}
    if not symbols:
        return out

    attempts = [("1d", "1m"), ("5d", "1d")] if intraday else [("5d", "1d")]
    data = None
    interval_used = None
    for period, interval in attempts:
        try:
            data = yf.download(
                tickers=" ".join(symbols),
                period=period,
                interval=interval,
                group_by="ticker",
                progress=False,
                threads=True,
                auto_adjust=False,
            )
            if data is not None and not data.empty:
                interval_used = interval
                break
        except Exception:
            data = None
    if data is None or data.empty:
        return out

    for symbol in symbols:
        try:
            frame = data[symbol] if len(symbols) > 1 else data
            closes = frame["Close"].dropna()
            if closes.empty:
                continue
            last = closes.index[-1]
            out[symbol] = {
                "current_price": round(float(closes.iloc[-1]), 2),
                "current_price_date": str(last.date()),
                "current_price_time": last.isoformat(),
                "price_interval": interval_used,
            }
        except Exception:
            continue
    return out


def open_positions_with_live_pnl() -> list[dict]:
    """Active paper trades with a current price and an unrealised P&L.

    The table used to show only the fixed +1d/+3d/+5d/+10d checkpoints, which
    are NULL until each horizon elapses — so an open position showed its entry
    price and nothing else, and looked like it had no price at all.
    """
    trades = list_paper_trades(status="active")
    if not trades:
        return []

    symbols: dict[str, str] = {}
    for trade in trades:
        try:
            symbols[trade["ticker"]] = normalize_ticker(trade["ticker"])
        except InvalidTickerError:
            continue

    live = _latest_closes(sorted(set(symbols.values())))

    enriched = []
    for trade in trades:
        row = dict(trade)
        quote = live.get(symbols.get(trade["ticker"], ""), {})
        current = quote.get("current_price")
        entry = trade.get("entry_price")
        row["current_price"] = current
        row["current_price_date"] = quote.get("current_price_date")
        row["current_price_time"] = quote.get("current_price_time")
        row["price_interval"] = quote.get("price_interval")
        if current and entry:
            # Long-only: a paper trade is bought, so the move is exit minus entry.
            # Net of the round trip, because that is what closing would actually
            # leave — a flat position is a small loss, not break-even.
            # Sized by the trade's own share count, so the rupee figure is the
            # position's and the flat per-order charges are spread correctly.
            costs = round_trip_cost(entry, current, trade.get("quantity") or 1)
            row["current_value"] = round(current * (trade.get("quantity") or 1), 2)
            row["unrealized_pnl"] = costs["net_pnl"]
            row["unrealized_pnl_pct"] = costs["net_pct"]
            row["charges"] = costs["charges"]
        else:
            row["unrealized_pnl"] = None
            row["unrealized_pnl_pct"] = None
        enriched.append(row)
    return enriched


def refresh_paper_trade_prices(trade_id: int = None) -> dict:
    """Refresh prices for all active paper trades (or one specific)."""
    # Trades no longer active still need their horizon closes for a while. The
    # old rule expired trades before their 10-day close existed, and a trade
    # closed early (by hand or by a stop) must still report its 5-day outcome:
    # without it, signal win rates only count the trades that never hit a stop.
    cutoff = (today_ist() - timedelta(days=BACKFILL_EXPIRED_DAYS)).isoformat()
    trades = [t for t in list_paper_trades()
              if t["status"] == "active"
              or (not t.get("price_10d") and (t.get("entry_date") or "") >= cutoff)]
    if trade_id is not None:
        trades = [t for t in trades if t["id"] == trade_id]

    updated_count = 0
    for trade in trades:
        try:
            symbol = normalize_ticker(trade["ticker"])
        except InvalidTickerError:
            continue  # one malformed saved ticker must not stop the other refreshes
        entry_date = trade["entry_date"]

        # Calculate days elapsed
        try:
            entry = datetime.strptime(entry_date, "%Y-%m-%d").date()
            today = today_ist()
            days_since = (today - entry).days
        except Exception:
            continue

        prices = {}
        # Only fetch prices for horizons that have elapsed
        for horizon_label, days in [("1d", 1), ("3d", 3), ("5d", 5), ("10d", 10)]:
            if days_since >= days:
                existing = trade.get(f"price_{horizon_label}")
                if not existing:
                    price = _price_n_days_later(symbol, entry_date, days)
                    if price:
                        prices[f"price_{horizon_label}"] = price

        if prices:
            update_paper_trade_prices(trade["id"], prices)
            updated_count += 1

        # Expire once the 10-trading-day close is recorded. Expiring on calendar
        # day 11 (the old rule) came before that close existed, and expired
        # trades were never refreshed again, so pnl_10d_pct stayed empty for
        # every trade. The calendar cap is only a safety net for a ticker that
        # stopped returning prices.
        has_10d = bool(trade.get("price_10d") or prices.get("price_10d"))
        if trade["status"] == "active" and (has_10d or days_since > EXPIRE_WITHOUT_10D_DAYS):
            update_paper_trade_status(trade["id"], "expired")

    # Also refresh shadow trades so they stay in sync with paper trades.
    # Best-effort, never raises.
    shadow_result = None
    try:
        from backend.shadow_trades import refresh_shadow_prices
        shadow_result = refresh_shadow_prices()
    except Exception as e:
        print(f"[Simulation] shadow refresh failed: {e}", flush=True)

    return {
        "ok": True,
        "updated": updated_count,
        "total_active": len(trades),
        "shadow": shadow_result,
    }


def paper_trading_stats() -> dict:
    """Aggregate stats across all paper trades."""
    trades = list_paper_trades()

    def compute_stats(horizon: str):
        key = f"pnl_{horizon}_pct"
        valid = [t for t in trades if t.get(key) is not None]
        if not valid:
            return {"count": 0, "win_rate": 0, "avg_return": 0, "best": 0, "worst": 0,
                    "total_pnl_rs": 0}
        wins = sum(1 for t in valid if t[key] > 0)
        total_return = sum(t[key] for t in valid)
        return {
            "count": len(valid),
            "total_pnl_rs": round(sum(t.get(f"pnl_{horizon}_rs") or 0 for t in valid), 2),
            "win_rate": round(wins / len(valid) * 100, 1),
            "avg_return": round(total_return / len(valid), 2),
            "best": round(max(t[key] for t in valid), 2),
            "worst": round(min(t[key] for t in valid), 2),
        }

    return {
        "total_trades": len(trades),
        "active": sum(1 for t in trades if t["status"] == "active"),
        "expired": sum(1 for t in trades if t["status"] == "expired"),
        "invested_active": round(sum(t.get("invested") or 0 for t in trades if t["status"] == "active"), 2),
        "horizon_1d": compute_stats("1d"),
        "horizon_3d": compute_stats("3d"),
        "horizon_5d": compute_stats("5d"),
        "horizon_10d": compute_stats("10d"),
    }


# ============================================================
# HISTORICAL BACKTEST — run recommender on past dates
# ============================================================

def _analyze_stock_at_date(ticker: str, target_date: date) -> dict | None:
    """Replay the recommender logic for a stock AS OF a specific past date.

    Uses historical prices up to (but not including) target_date to compute signals,
    then checks actual prices AFTER target_date to see if the signal worked.
    """
    import numpy as np
    from backend.cyclical import month_seasonality
    from backend.recommender import trend_direction
    try:
        symbol = f"{ticker}.NS"
        t = yf.Ticker(symbol)
        # A year BEFORE target (the 200-day average needs 200 bars) + 20 days AFTER for outcomes
        start = (target_date - timedelta(days=365)).strftime("%Y-%m-%d")
        end = (target_date + timedelta(days=20)).strftime("%Y-%m-%d")
        hist = t.history(start=start, end=end)
        if hist.empty or len(hist) < 50:
            return None

        # Find the target date index
        target_str = target_date.strftime("%Y-%m-%d")
        idx_options = hist.index[hist.index.strftime("%Y-%m-%d") == target_str]
        if len(idx_options) == 0:
            return None
        target_idx_pos = hist.index.get_loc(idx_options[0])

        # Data AT target (for signals)
        past_hist = hist.iloc[:target_idx_pos + 1]
        if len(past_hist) < 30:
            return None

        closes = past_hist["Close"].values
        highs = past_hist["High"].values
        lows = past_hist["Low"].values
        volumes = past_hist["Volume"].values

        current_close = float(closes[-1])
        prev_close = float(closes[-2])
        current_open = float(past_hist.iloc[-1]["Open"])
        current_high = float(highs[-1])
        current_low = float(lows[-1])
        current_volume = float(volumes[-1])
        avg_volume = float(np.mean(volumes[-20:-1])) if len(volumes) > 20 else current_volume

        # === SIGNAL COMPUTATION (mirrors recommender.py weights) ===
        score = 0.0
        # Gap
        gap_pct = (current_open - prev_close) / prev_close * 100 if prev_close else 0
        if abs(gap_pct) >= 2.0:
            if gap_pct > 0:
                score += 1.5 if current_close >= prev_close else -0.5
            else:
                score += 1.5 if current_close >= prev_close else -0.5

        # Volume + Breakout
        vol_ratio = current_volume / avg_volume if avg_volume > 0 else 1
        if len(highs) > 20:
            n_day_high = float(np.max(highs[-21:-1]))
            n_day_low = float(np.min(lows[-21:-1]))
            if current_high > n_day_high:
                score += 3.0 if vol_ratio >= 1.5 else 1.0
            elif current_low < n_day_low:
                score += -2.5
        if vol_ratio >= 2.0:
            price_change = (current_close - prev_close) / prev_close * 100 if prev_close else 0
            score += 2.0 if price_change > 0.5 else (-2.0 if price_change < -0.5 else 0)

        # Support/Resistance
        if len(highs) > 60:
            recent_high = float(np.max(highs[-60:]))
            recent_low = float(np.min(lows[-60:]))
            if (current_close - recent_low) / current_close * 100 < 2.0:
                score += 2.0
            elif (recent_high - current_close) / current_close * 100 < 2.0:
                score += -1.5

        # RSI
        if len(closes) >= 15:
            deltas = np.diff(closes[-15:])
            up = deltas[deltas >= 0].sum() / 14
            down = -deltas[deltas < 0].sum() / 14
            if down > 0:
                rsi = 100 - 100 / (1 + up / down)
                if rsi < 30:
                    score += 1.5
                elif rsi > 70:
                    score += -1.0

        # Seasonality, from the years before target_date
        season = month_seasonality(symbol, target_date)
        if season:
            score += {"BULLISH": 1.5, "BEARISH": -1.5}.get(season["signal"], 0)

        # Trend
        score += {"UP": 1.0, "DOWN": -1.0}.get(trend_direction(closes), 0)

        # Determine signal + direction
        if score >= 4.0:
            signal = "STRONG BUY"
            direction = 1
        elif score >= 2.0:
            signal = "BUY"
            direction = 1
        elif score <= -4.0:
            signal = "STRONG SELL"
            direction = -1
        elif score <= -2.0:
            signal = "SELL"
            direction = -1
        else:
            return None  # Neutral — skip

        # === OUTCOME MEASUREMENT ===
        future_hist = hist.iloc[target_idx_pos + 1:]
        if future_hist.empty:
            return None

        returns = {}
        for days in [1, 3, 5, 10]:
            if len(future_hist) >= days:
                future_close = float(future_hist.iloc[days - 1]["Close"])
                ret = direction * (future_close - current_close) / current_close * 100
                returns[f"return_{days}d"] = round(ret, 2)

        return {
            "ticker": ticker,
            "signal": signal,
            "score": round(score, 2),
            "entry_price": round(current_close, 2),
            **returns,
            "outcome_1d": ("win" if returns.get("return_1d", 0) > 0 else "loss") if "return_1d" in returns else None,
            "outcome_5d": ("win" if returns.get("return_5d", 0) > 0 else "loss") if "return_5d" in returns else None,
            "confidence": "HIGH" if abs(score) >= 4 else ("MEDIUM" if abs(score) >= 2.5 else "LOW"),
            "success_probability": min(85, int(50 + abs(score) * 4)),
        }
    except Exception:
        return None


def run_recommender_backtest(
    universe: str = "nifty50",
    start_date: str = None,
    end_date: str = None,
    interval_days: int = 5,
) -> dict:
    """Run the recommendation engine on historical dates and measure actual outcomes.

    FREE — no AI API cost, pure price math.
    """
    stocks = UNIVERSES.get(universe, [])
    run_id = str(uuid.uuid4())[:8]

    # Default to last 60 days if not specified
    if not end_date:
        end = date.today() - timedelta(days=15)  # Leave room for 10-day outcome
    else:
        end = datetime.strptime(end_date, "%Y-%m-%d").date()
    if not start_date:
        start = end - timedelta(days=60)
    else:
        start = datetime.strptime(start_date, "%Y-%m-%d").date()

    # Generate trading dates
    dates = []
    current = start
    while current <= end:
        if is_trading_day(current):
            dates.append(current)
            # Skip ahead by interval
            for _ in range(interval_days):
                current += timedelta(days=1)
        else:
            current += timedelta(days=1)

    all_results = []

    for d in dates:
        # Analyze all stocks for this date in parallel
        with ThreadPoolExecutor(max_workers=10) as executor:
            futures = [executor.submit(_analyze_stock_at_date, ticker, d) for ticker in stocks]
            for f in as_completed(futures):
                result = f.result()
                if result:
                    result["run_id"] = run_id
                    result["trade_date"] = d.strftime("%Y-%m-%d")
                    save_recommender_backtest_row(result)
                    all_results.append(result)

    # Compute summary stats
    if all_results:
        wins_5d = sum(1 for r in all_results if r.get("outcome_5d") == "win")
        losses_5d = sum(1 for r in all_results if r.get("outcome_5d") == "loss")
        with_5d = [r for r in all_results if r.get("return_5d") is not None]
        avg_return_5d = sum(r["return_5d"] for r in with_5d) / len(with_5d) if with_5d else 0

        # By signal type
        by_signal = {}
        for sig in ["STRONG BUY", "BUY", "SELL", "STRONG SELL"]:
            sig_results = [r for r in all_results if r.get("signal") == sig and r.get("return_5d") is not None]
            if sig_results:
                sig_wins = sum(1 for r in sig_results if r["return_5d"] > 0)
                by_signal[sig] = {
                    "count": len(sig_results),
                    "win_rate": round(sig_wins / len(sig_results) * 100, 1),
                    "avg_return": round(sum(r["return_5d"] for r in sig_results) / len(sig_results), 2),
                }
    else:
        wins_5d = losses_5d = 0
        avg_return_5d = 0
        by_signal = {}

    return {
        "run_id": run_id,
        "universe": universe,
        "start_date": start.strftime("%Y-%m-%d"),
        "end_date": end.strftime("%Y-%m-%d"),
        "dates_tested": len(dates),
        "total_signals": len(all_results),
        "wins_5d": wins_5d,
        "losses_5d": losses_5d,
        "win_rate_5d": round(wins_5d / (wins_5d + losses_5d) * 100, 1) if (wins_5d + losses_5d) > 0 else 0,
        "avg_return_5d": round(avg_return_5d, 2),
        "by_signal": by_signal,
    }
