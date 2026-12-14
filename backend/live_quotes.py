"""Live prices for the paper trader (READ-ONLY).

Order of preference:
  1. Upstox last-traded price, using a read-only ANALYTICS TOKEN (long-lived, no daily login).
     Token: setting `upstox_analytics_token` or env UPSTOX_ANALYTICS_TOKEN. Never logged or printed.
  2. Zerodha Kite last-traded price (`ltp`), if you have logged in to Kite today.
  3. Yahoo (the existing market_cache), clearly marked as delayed/last close.
Every price carries its source, so a report never presents a delayed price as live.

This module never calls an order API. It only reads quotes.
"""

from __future__ import annotations

import gzip
import json
import logging
import os
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("live_quotes")

LTP_TTL = 20          # seconds a Kite quote is reused
_cache: dict[str, tuple[float, "Quote"]] = {}


@dataclass(frozen=True)
class Quote:
    symbol: str
    price: float
    source: str       # "upstox-live", "kite-live" or "yahoo-delayed"
    as_of: float


def _bare(symbol: str) -> str:
    s = symbol.strip().upper()
    return s[:-3] if s.endswith(".NS") else s


INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
INSTRUMENTS_PATH = Path(os.path.expanduser("~/.tradingagents/cache/NSE.json.gz"))
LTP_URL = "https://api.upstox.com/v3/market-quote/ltp"
_instruments: dict[str, str] = {}


def _upstox_token() -> str:
    try:
        from backend.db import get_setting
        stored = get_setting("upstox_analytics_token")
    except Exception:                                  # noqa: BLE001
        stored = None
    return (stored or os.getenv("UPSTOX_ANALYTICS_TOKEN") or "").strip()


def _instrument_keys() -> dict[str, str]:
    """trading symbol -> Upstox instrument key for NSE equities. File is refreshed daily."""
    if _instruments:
        return _instruments
    if not INSTRUMENTS_PATH.exists() or time.time() - INSTRUMENTS_PATH.stat().st_mtime > 24 * 3600:
        INSTRUMENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(INSTRUMENTS_URL, timeout=30) as r:
            INSTRUMENTS_PATH.write_bytes(r.read())
    with gzip.open(INSTRUMENTS_PATH) as f:
        for row in json.load(f):
            if row.get("segment") == "NSE_EQ" and row.get("instrument_type") == "EQ":
                _instruments[row["trading_symbol"]] = row["instrument_key"]
    return _instruments


def _upstox_ltp(symbols: list[str]) -> dict[str, float]:
    """Last traded price from Upstox with the read-only analytics token. Empty dict if unavailable."""
    token = _upstox_token()
    if not token:
        return {}
    try:
        keys = _instrument_keys()
        by_key = {keys[_bare(s)]: s for s in symbols if _bare(s) in keys}
        if not by_key:
            return {}
        url = LTP_URL + "?" + urllib.parse.urlencode({"instrument_key": ",".join(by_key)})
        req = urllib.request.Request(url, headers={"Accept": "application/json", "Authorization": f"Bearer {token}",
                                                  "User-Agent": "Mozilla/5.0 (paper-trader; read-only quotes)"})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = (json.load(r) or {}).get("data") or {}
    except Exception as exc:                           # noqa: BLE001 - bad token, network, rate limit
        log.info("upstox quotes unavailable (%s)", type(exc).__name__)
        return {}
    out = {}
    for row in data.values():
        sym = by_key.get((row or {}).get("instrument_token"))
        try:
            price = float(row["last_price"])
        except (TypeError, KeyError, ValueError):
            continue
        if sym and price > 0:
            out[sym] = price
    return out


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
        if hit and now - hit[0] < LTP_TTL and hit[1].source.endswith("-live"):
            result[s] = hit[1]
        else:
            need.append(s)
    for fetch, label in ((_upstox_ltp, "upstox-live"), (_kite_ltp, "kite-live")):
        if not need:
            break
        for s, price in fetch(need).items():
            q = Quote(s, price, label, now)
            _cache[s] = (now, q)
            result[s] = q
        need = [s for s in need if s not in result]
    need = [s for s in symbols if s not in result]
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
        live += q.source.endswith("-live")
        rows.append({**t, "price": q.price, "source": q.source, "pnl": round(pnl, 2),
                     "pnl_pct": round(100 * pnl / cost, 2) if cost else None})
    return {"rows": rows, "pnl": round(total, 2), "invested": round(invested, 2),
            "priced": sum(1 for r in rows if r["price"] is not None), "live": live, "count": len(rows)}
