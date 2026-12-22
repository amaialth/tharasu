"""Groww Trade API live prices (read-only). Pure helpers, no SDK or Nautilus imports, so they are easy to test.

The SDK (growwapi) streams over NATS-on-websocket and hands back dicts. Its market-depth message is
{"tsInMillis", "buyBook": {"1": {"price", "qty"}, ...}, "sellBook": {...}} with level "1" the best price. The depth feed has no
last-traded price, so an instrument with an empty side of the book gets no tick (the Upstox decoder falls back to the last price).
The SDK writes its socket token and key seed to files next to its code: private_files() makes those owner-only.
"""

from __future__ import annotations

import os
from contextlib import contextmanager

AUTH_RETRY = 300                        # a rejected or unapproved key stays that way until you fix it on Groww's side
RATE_LIMIT_RETRY = 60
SEGMENT = {"NSE_EQ": "CASH", "NSE_FO": "FNO"}        # Upstox segment -> Groww segment (exchange is NSE for both)

Row = tuple[float, float, int, int, int]             # bid, ask, bid_qty, ask_qty, time (ms)


def instrument(upstox_segment: str, exchange_token) -> dict | None:
    """Groww subscription dict for an Upstox row. Both brokers use the exchange's own token. None for indices and unknown segments."""
    seg = SEGMENT.get(upstox_segment)
    if not seg or exchange_token in (None, ""):
        return None
    return {"exchange": "NSE", "segment": seg, "exchange_token": str(exchange_token)}


def _level(book) -> tuple[float, float] | None:
    """(price, qty) of the best level: the lowest numeric key. None if the side is empty or has no price."""
    if not isinstance(book, dict) or not book:
        return None
    try:
        best = book[min(book, key=lambda k: int(k))]
        price, qty = float(best["price"]), float(best["qty"])
    except (KeyError, TypeError, ValueError):
        return None
    return (price, qty) if price > 0 else None


def depth_row(depth) -> Row | None:
    """One instrument's depth dict -> (bid, ask, bid_qty, ask_qty, ms). None if both sides are empty or the book is crossed.
    An empty side (a circuit) takes the other side's price and quantity 0, so nothing fills against it."""
    if not isinstance(depth, dict):
        return None
    bid, ask = _level(depth.get("buyBook")), _level(depth.get("sellBook"))
    if (bid is None and ask is None) or (bid and ask and bid[0] > ask[0]):
        return None
    try:
        ts = int(float(depth.get("tsInMillis") or 0))
    except (TypeError, ValueError):
        ts = 0
    return (bid or ask)[0], (ask or bid)[0], max(int(bid[1]), 1) if bid else 0, max(int(ask[1]), 1) if ask else 0, ts


def rows_from_snapshot(snapshot, key_of: dict[tuple[str, str, str], str]) -> dict[str, Row]:
    """SDK get_market_depth() -> {upstox_key: row}. snapshot is {exchange: {segment: {token: depth}}}."""
    out: dict[str, Row] = {}
    if not isinstance(snapshot, dict):
        return out
    for exchange, segments in snapshot.items():
        for segment, tokens in (segments or {}).items():
            for token, depth in (tokens or {}).items():
                key = key_of.get((exchange, segment, str(token)))
                row = depth_row(depth) if key else None
                if row:
                    out[key] = row
    return out


def describe(exc: BaseException, secrets=()) -> dict:
    """{"status", "message", "retry_after"} for a failed login or feed connection. Every secret is scrubbed from the text."""
    name = type(exc).__name__
    try:
        status = int(getattr(exc, "code", None))
    except (TypeError, ValueError):
        status = None
    if name in ("GrowwAPIAuthenticationException", "GrowwAPIAuthorisationException") or status in (401, 403):
        info = {"status": status or 401, "retry_after": AUTH_RETRY,
                "message": f"Groww rejected the login ({status or 401}). The API key and secret must be approved on Groww's API keys "
                           f"page every day before they work: approve them there. Retrying every {AUTH_RETRY // 60} min."}
    elif name == "GrowwAPIRateLimitException" or status == 429:
        info = {"status": 429, "retry_after": RATE_LIMIT_RETRY, "message": f"Groww rate-limited the request (429); waiting {RATE_LIMIT_RETRY} s."}
    else:
        text = " ".join(str(exc).split())[:200]
        info = {"status": status, "retry_after": 0, "message": f"The Groww feed failed ({name}{': ' + text if text else ''})."}
    for secret in secrets:
        if secret:
            info["message"] = info["message"].replace(secret, "***")
    return info


@contextmanager
def private_files():
    """Files created inside the block are owner-only (0600). The old umask is restored afterwards."""
    old = os.umask(0o077)
    try:
        yield
    finally:
        os.umask(old)
