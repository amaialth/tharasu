"""Live prices for the paper trader (READ-ONLY).

Order of preference:
  1. Zerodha Kite last-traded price (`ltp`), if you have logged in to Kite today.
  2. Yahoo (the existing market_cache), clearly marked as delayed/last close.
Every price carries its source, so a report never presents a delayed price as live.

This module never calls an order API. It only reads quotes.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

log = logging.getLogger("live_quotes")

LTP_TTL = 20          # seconds a Kite quote is reused
_cache: dict[str, tuple[float, "Quote"]] = {}


@dataclass(frozen=True)
class Quote:
    symbol: str
    price: float
    source: str       # "kite-live" or "yahoo-delayed"
    as_of: float


def _bare(symbol: str) -> str:
    s = symbol.strip().upper()
    return s[:-3] if s.endswith(".NS") else s


def _kite_ltp(symbols: list[str]) -> dict[str, float]:
    """Last traded price from Kite. Empty dict if Kite is not usable today."""
    from backend.brokers import kite
    try:
        client = kite.get_authenticated_client()
        raw = client.ltp([f"NSE:{_bare(s)}" for s in symbols]) or {}
    except Exception as exc:                      # not logged in, rate limit, no data plan...
        log.info("kite quotes unavailable (%s)", type(exc).__name__)
        return {}
    out = {}
    for s in symbols:
        row = raw.get(f"NSE:{_bare(s)}")
        try:
            price = float(row["last_price"])
        except (TypeError, KeyError, ValueError):
            continue
        if price > 0:
            out[s] = price
    return out


def _yahoo_last(symbol: str) -> float | None:
    from backend.market_cache import history
    yahoo_symbol = symbol if symbol.upper().endswith(".NS") else f"{_bare(symbol)}.NS"
    bars = history(yahoo_symbol, "5d")
    if bars is None or bars.empty:
        return None
    return float(bars["Close"].dropna().iloc[-1])


def quotes(symbols: list[str], now: float | None = None) -> dict[str, Quote]:
    """Best available price per symbol. Symbols with no price anywhere are left out."""
    now = time.time() if now is None else now
    result: dict[str, Quote] = {}
    need = []
    for s in symbols:
        hit = _cache.get(s)
        if hit and now - hit[0] < LTP_TTL and hit[1].source == "kite-live":
            result[s] = hit[1]
        else:
            need.append(s)
    if need:
        for s, price in _kite_ltp(need).items():
            q = Quote(s, price, "kite-live", now)
            _cache[s] = (now, q)
            result[s] = q
    for s in need:
        if s in result:
            continue
        price = _yahoo_last(s)
        if price:
            result[s] = Quote(s, price, "yahoo-delayed", now)
    return result


def reset() -> None:
    _cache.clear()


def mark_to_market(trades: list[dict], now: float | None = None) -> dict:
    """trades: dicts with ticker, entry_price, quantity. Returns per-trade and total unrealised P&L (long only)."""
    qs = quotes([t["ticker"] for t in trades], now)
    rows, total, invested, live = [], 0.0, 0.0, 0
    for t in trades:
        q = qs.get(t["ticker"])
        cost = float(t["entry_price"]) * int(t["quantity"])
        invested += cost
        if not q:
            rows.append({**t, "price": None, "source": None, "pnl": None, "pnl_pct": None})
            continue
        pnl = (q.price - float(t["entry_price"])) * int(t["quantity"])
        total += pnl
        live += q.source == "kite-live"
        rows.append({**t, "price": q.price, "source": q.source, "pnl": round(pnl, 2),
                     "pnl_pct": round(100 * pnl / cost, 2) if cost else None})
    return {"rows": rows, "pnl": round(total, 2), "invested": round(invested, 2),
            "priced": sum(1 for r in rows if r["price"] is not None), "live": live, "count": len(rows)}
