"""Small shared cache for Yahoo price history.

Two jobs, both about not hammering a free feed:
  * a short TTL cache, so the 5-minute scans reuse daily bars that cannot have
    changed (daily bars only change once a day);
  * a negative cache, so a symbol that returns no data (delisted, renamed) is not
    retried on every scan. It is retried after DEAD_TTL in case the outage was
    temporary, and the miss is logged once per window instead of every call.
"""

from __future__ import annotations

import logging
import threading
import time

import yfinance as yf

log = logging.getLogger("market_cache")

TTL_SECONDS = 600
DEAD_TTL_SECONDS = 6 * 3600

_lock = threading.Lock()
_cache: dict[tuple[str, str], tuple[float, object]] = {}
_dead: dict[str, float] = {}


def drop_unpriced(hist):
    """Yahoo can return a session with volume but no prices; NaN then breaks JSON responses and signals."""
    if hist is None or "Close" not in hist:
        return hist
    return hist.dropna(subset=["Close"])


def history(symbol: str, period: str = "3mo", now: float | None = None):
    """Cached `yf.Ticker(symbol).history(period=period)`. Returns None for a known-dead symbol."""
    now = time.time() if now is None else now
    key = (symbol, period)
    with _lock:
        if _dead.get(symbol, 0) > now:
            return None
        hit = _cache.get(key)
        if hit and now - hit[0] < TTL_SECONDS:
            return hit[1]
    hist = yf.Ticker(symbol).history(period=period)
    hist = drop_unpriced(hist)
    with _lock:
        if hist is None or hist.empty:
            _dead[symbol] = now + DEAD_TTL_SECONDS
            log.warning("no price data for %s; skipping it for %dh", symbol, DEAD_TTL_SECONDS // 3600)
            return None
        _cache[key] = (now, hist)
    return hist


def reset() -> None:
    with _lock:
        _cache.clear()
        _dead.clear()
