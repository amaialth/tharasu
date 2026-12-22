"""Small shared loader and cache for Yahoo price history.

`daily_history` fills in the newest session when Yahoo's daily bar is late. Use it
for daily prices instead of calling `.history()` directly: without it the app
quietly shows and scores the session before.

The cache has two jobs, both about not hammering a free feed:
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

import pandas as pd
import yfinance as yf

from tradingagents.utils.market_calendar import is_trading_day, now_ist, previous_trading_day

log = logging.getLogger("market_cache")

TTL_SECONDS = 600
DEAD_TTL_SECONDS = 6 * 3600
FINISHED_TTL_SECONDS = 12 * 3600      # 5-minute bars of a finished session no longer change

_lock = threading.Lock()
_cache: dict[tuple[str, str], tuple[float, object]] = {}
_dead: dict[str, float] = {}
_bars: dict[str, tuple[float, object]] = {}      # 5-minute bars, kept only to fill a late daily bar


def drop_unpriced(hist):
    """Yahoo can return a session with volume but no prices; NaN then breaks JSON responses and signals."""
    if hist is None or "Close" not in hist:
        return hist
    return hist.dropna(subset=["Close"])


def _newest_session():
    """The last session that should have prices by now. Ten minutes in, 5-minute bars exist."""
    now = now_ist()
    if is_trading_day(now.date()) and (now.hour, now.minute) >= (9, 25):
        return now.date()
    return previous_trading_day(now.date())


def _intraday(ticker):
    """Recent 5-minute bars in Indian time, or None. A miss is kept too, so it is not asked again on every call.

    Scans ask for a hundred stocks at a time and Yahoo limits requests, so a
    finished session is fetched once and kept until the next one has started.
    """
    now = time.time()
    newest = _newest_session()
    with _lock:
        hit = _bars.get(ticker.ticker)
    if hit:
        end = None if hit[1] is None else hit[1].index[-1]
        finished = end is not None and end.date() >= newest and (end.hour, end.minute) >= (15, 20)
        if now - hit[0] < (FINISHED_TTL_SECONDS if finished else TTL_SECONDS):
            return hit[1]
    try:
        bars = drop_unpriced(ticker.history(period="5d", interval="5m"))
        bars = None if bars is None or bars.empty else bars.tz_convert("Asia/Kolkata")
    except Exception as exc:                                        # noqa: BLE001
        log.warning("no 5-minute bars for %s: %r", ticker.ticker, exc)
        bars = None
    with _lock:
        _bars[ticker.ticker] = (now, bars)
    return bars


def fill_late_sessions(ticker, hist):
    """Drop unpriced sessions, then add the ones Yahoo has not priced yet from its 5-minute bars.

    Yahoo can publish a day's volume hours before its prices. The close is the last
    5-minute price, so it can differ slightly from NSE's official close until then.
    """
    priced = drop_unpriced(hist)
    if priced is None or priced.empty or not isinstance(priced.index, pd.DatetimeIndex):
        return priced
    if priced.index[-1].date() >= _newest_session():
        return priced
    try:
        return _add_sessions(priced, hist, _intraday(ticker))
    except Exception as exc:                                        # noqa: BLE001
        log.warning("could not fill the newest session: %r", exc)   # older prices beat none
        return priced


def _add_sessions(priced, hist, bars):
    last = priced.index[-1].date()
    if bars is None:
        return priced
    rows = {}
    for day, g in bars.groupby(bars.index.date):
        if day <= last:
            continue
        known = hist.loc[hist.index.date == day, "Volume"].max() if "Volume" in hist else 0
        rows[pd.Timestamp(day, tz=priced.index.tz)] = {
            "Open": g["Open"].iloc[0], "High": g["High"].max(), "Low": g["Low"].min(), "Close": g["Close"].iloc[-1],
            "Volume": known if known and known > 0 else g["Volume"].sum(), "Dividends": 0.0, "Stock Splits": 0.0}
    if not rows:
        return priced
    late = pd.DataFrame.from_dict(rows, orient="index")
    return pd.concat([priced, late[[c for c in late if c in priced]]])


def daily_history(ticker, **kwargs):
    """`ticker.history(**kwargs)` for a yf.Ticker, complete to the newest session."""
    hist = ticker.history(**kwargs)
    return fill_late_sessions(ticker, hist) if kwargs.get("interval", "1d") == "1d" else drop_unpriced(hist)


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
    hist = daily_history(yf.Ticker(symbol), period=period)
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
        _bars.clear()
