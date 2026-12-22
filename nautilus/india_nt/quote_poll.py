"""Backup prices for when Upstox refuses the websocket feed: poll the REST full-quote API instead.

The feed has been refused with HTTP 403 before the open while the same token's REST calls work. Without ticks the
strategies see no data and take no trades, so while the websocket is down the data client polls
GET /v2/market-quote/quotes (up to 500 instruments a call) and turns each answer into the same
(bid, ask, bid_qty, ask_qty, ltt_ms) rows that decode_feed() gives for the websocket. The websocket keeps retrying and
the poll stops as soon as it connects.

Polling is slower than the feed (a quote every few seconds, not every tick), so the opening range and stops still work
but see fewer prices. Read-only: quotes only, nothing here can place an order. No Nautilus imports, so it is easy to test.
"""

from __future__ import annotations

import json
import math
import urllib.parse
import urllib.request
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

QUOTES_URL = "https://api.upstox.com/v2/market-quote/quotes"
UA = "Mozilla/5.0 (paper-trader; read-only quotes)"
BATCH = 500                      # Upstox's limit per request
IST = ZoneInfo("Asia/Kolkata")

# Upstox allows 500 requests a minute and 2,000 per 30 minutes per API. Staying at or under 50 a minute keeps the poll
# inside both, with room for the app's other quote calls.
MAX_REQUESTS_PER_MIN = 50
MIN_INTERVAL = 3.0               # seconds between rounds during market hours
OFF_HOURS_INTERVAL = 60.0        # before 09:00 and after 15:35 IST, and at weekends: prices barely move


def batches(keys, size: int = BATCH) -> list[list[str]]:
    keys = sorted(keys)
    return [keys[i:i + size] for i in range(0, len(keys), size)]


def in_session(now: datetime | None = None) -> bool:
    """09:00 to 15:35 IST on a weekday: pre-open through the close, with a few minutes either side."""
    now = (now or datetime.now(IST)).astimezone(IST)
    return now.weekday() < 5 and dtime(9, 0) <= now.time() <= dtime(15, 35)


def interval(n_keys: int, now: datetime | None = None) -> float:
    """Seconds between polling rounds, so the request rate stays under MAX_REQUESTS_PER_MIN."""
    if not in_session(now):
        return OFF_HOURS_INTERVAL
    calls = max(1, math.ceil(n_keys / BATCH))
    return max(MIN_INTERVAL, calls * 60.0 / MAX_REQUESTS_PER_MIN)


def book_row(ltp: float, bid: float, bq: int, ask: float, aq: int) -> tuple[float, float, int, int]:
    """(bid, ask, bid_qty, ask_qty) for the strategies, from the best level of each side (price 0 = that side is empty).

    Nobody selling (locked at the upper circuit) or nobody buying (lower circuit) keeps a price, so the strategies can still
    see where the stock is, but a quantity of 0: the simulated venue then refuses to fill against it. With no book at all
    (a price-only packet), or a crossed one, the last price stands in for both sides."""
    if bid > 0 and ask > 0 and bid <= ask:
        return bid, ask, max(int(bq), 1), max(int(aq), 1)
    if bid > 0 and ask <= 0:
        return bid, max(ltp, bid), max(int(bq), 1), 0
    if ask > 0 and bid <= 0:
        return (min(ltp, ask) if ltp > 0 else ask), ask, 0, max(int(aq), 1)
    return ltp, ltp, 1, 1


def _top(levels) -> tuple[float, int]:
    if levels:
        lvl = levels[0] or {}
        price, qty = float(lvl.get("price") or 0), int(lvl.get("quantity") or 0)
        if price > 0:
            return price, max(qty, 1)
    return 0.0, 0


def parse_quotes(payload: dict) -> dict[str, tuple[float, float, int, int, int]]:
    """Upstox full-quote answer -> {instrument_key: (bid, ask, bid_qty, ask_qty, ltt_ms)}.

    The answer's map is keyed by "NSE_EQ:SYMBOL", so the instrument key is read from each entry's instrument_token
    ("NSE_EQ|INE..."), which is the key the websocket uses. Entries with no price are skipped. An empty side of the book
    (a circuit) has quantity 0: see book_row().
    """
    out = {}
    for entry in (payload.get("data") or {}).values():
        if not isinstance(entry, dict):
            continue
        key = entry.get("instrument_token")
        ltp = float(entry.get("last_price") or 0)
        depth = entry.get("depth") or {}
        bid, bq = _top(depth.get("buy"))
        ask, aq = _top(depth.get("sell"))
        if not key or (ltp <= 0 and not (bid and ask)):
            continue
        bid, ask, bq, aq = book_row(ltp, bid, bq, ask, aq)
        try:
            ltt = int(entry.get("last_trade_time") or 0)
        except (TypeError, ValueError):
            ltt = 0
        out[key] = (bid, ask, bq, aq, ltt)
    return out


def parse_volumes(payload: dict) -> dict[str, float]:
    """Upstox full-quote answer -> {instrument_key: volume traded today}. Entries with no volume are left out."""
    out: dict[str, float] = {}
    for entry in (payload.get("data") or {}).values():
        if not isinstance(entry, dict):
            continue
        key = entry.get("instrument_token")
        try:
            vol = float(entry.get("volume") or 0)
        except (TypeError, ValueError):
            continue
        if key and vol > 0:
            out[key] = vol
    return out


def fetch(keys: list[str], token: str, timeout: float = 10) -> dict:
    """One full-quote request for up to 500 instrument keys. The token goes only in the Authorization header."""
    url = QUOTES_URL + "?" + urllib.parse.urlencode({"instrument_key": ",".join(keys)})
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": UA,
                                               "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)
