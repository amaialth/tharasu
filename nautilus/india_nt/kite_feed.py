"""Kite Connect market-data websocket, without the kiteconnect/autobahn library (autobahn is pinned to a version with
open CVEs, which is why the app keeps kiteconnect out of its default install). Pure functions only: no Nautilus and no
network imports at module level except urllib, so packet decoding is easy to test.

Layout, from https://kite.trade/docs/connect/v3/websocket/ (all fields big-endian):
  message  = packet_count(H) then, per packet, length(H) + payload. A 1-byte message is a heartbeat.
  ltp      8 bytes   token, last price
  index    28/32     token, ltp, high, low, open, close, change[, exchange time]
  quote    44        token, ltp, last qty, avg price, volume, buy qty, sell qty, open, high, low, close
  full     184       quote + last trade time, OI, OI high, OI low, exchange time, then 5 bids and 5 offers
                     (quantity I, price I, orders H, 2 bytes padding)
Prices are paise (divide by 100); currency segments carry four decimals (divide by 10_000_000).
The docs leave out the byte order and the token formula (token = exchange_token << 8 | segment id); both follow the
official client and are cross-checked against Kite's instruments dump when it can be fetched.
"""

from __future__ import annotations

import csv
import gzip
import io
import os
import struct
import time
import urllib.request
from pathlib import Path

from india_nt import feed_errors

WS = "wss://ws.kite.trade"
API = "https://api.kite.trade"
TOKEN_RETRY = 300                     # a rejected token stays rejected until the next Kite login
SEGMENT_ID = {"NSE_EQ": 1, "NSE_FO": 2}              # Upstox segment -> Kite segment id in the token's low byte
EXCHANGE = {"NSE_EQ": "NSE", "NSE_FO": "NFO"}        # Upstox segment -> Kite exchange
CURRENCY_SEGMENTS = {3, 6}                           # CDS, BCD
CACHE_DIR = Path(os.path.expanduser("~/.tradingagents/cache"))

Row = tuple[float, float, int, int, int]             # bid, ask, bid_qty, ask_qty, last trade time (ms)
LAST_DEPTH: dict[int, tuple[list, list]] = {}        # token -> (5 bids, 5 offers) as [price, qty], from full packets


def ws_url(api_key: str, access_token: str) -> str:
    return f"{WS}?api_key={api_key}&access_token={access_token}"


def token_for(upstox_segment: str, exchange_token) -> int | None:
    """Kite instrument token for an Upstox row, by formula. None where the two brokers' numbers do not line up (indices)."""
    seg = SEGMENT_ID.get(upstox_segment)
    try:
        return (int(exchange_token) << 8) | seg if seg else None
    except (TypeError, ValueError):
        return None


def parse_dump(blob: bytes) -> dict[tuple[str, str], int]:
    """Kite's gzipped instruments CSV -> {(exchange, exchange_token): instrument_token}."""
    try:
        text = gzip.decompress(blob).decode("utf-8")
    except (OSError, EOFError):
        text = blob.decode("utf-8")
    out = {}
    for r in csv.DictReader(io.StringIO(text)):
        try:
            out[(r["exchange"], str(r["exchange_token"]))] = int(r["instrument_token"])
        except (KeyError, ValueError):
            continue
    return out


def fetch_dump(api_key: str, access_token: str, exchange: str, max_age: float = 24 * 3600) -> dict[tuple[str, str], int]:
    """One exchange's instruments, cached a day. Raises on a network or auth failure: callers fall back to the formula."""
    path = CACHE_DIR / f"kite_{exchange}.csv.gz"
    if not path.exists() or time.time() - path.stat().st_mtime > max_age:
        req = urllib.request.Request(f"{API}/instruments/{exchange}", headers={
            "X-Kite-Version": "3", "Authorization": f"token {api_key}:{access_token}"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return parse_dump(path.read_bytes())


def _price(raw: int, token: int) -> float:
    return raw / (10_000_000 if (token & 0xFF) in CURRENCY_SEGMENTS else 100)


def _row(pkt: bytes) -> tuple[int, Row] | None:
    n = len(pkt)
    if n == 8:
        kind = "ltp"
    elif n in (28, 32):
        kind = "index"
    elif n >= 44:
        kind = "full" if n >= 184 else "quote"
    else:
        return None
    token, ltp_raw = struct.unpack_from(">II", pkt, 0)
    ltp = _price(ltp_raw, token)
    if ltp <= 0:
        return None
    bid = ask = ltp
    bq = aq = 1
    ltt_ms = 0
    if kind == "full":
        ltt_ms = struct.unpack_from(">I", pkt, 44)[0] * 1000
        b_qty, b_px, _o, _p = struct.unpack_from(">IIHH", pkt, 64)          # best bid
        a_qty, a_px, _o, _p = struct.unpack_from(">IIHH", pkt, 64 + 5 * 12)  # best offer
        bp, ap = _price(b_px, token), _price(a_px, token)
        if bp > 0 and ap > 0 and bp <= ap:
            bid, ask, bq, aq = bp, ap, max(int(b_qty), 1), max(int(a_qty), 1)
        levels = [struct.unpack_from(">IIHH", pkt, 64 + i * 12) for i in range(10)]
        LAST_DEPTH[token] = ([[_price(p, token), int(q)] for q, p, _o, _x in levels[:5] if p > 0],
                             [[_price(p, token), int(q)] for q, p, _o, _x in levels[5:] if p > 0])
    return token, (bid, ask, bq, aq, ltt_ms)


def decode(raw: bytes) -> dict[int, Row]:
    """One websocket message -> {instrument_token: (bid, ask, bid_qty, ask_qty, ltt_ms)}. Never raises: a bad packet is skipped."""
    out: dict[int, Row] = {}
    if not isinstance(raw, (bytes, bytearray)) or len(raw) < 2:
        return out                                       # empty or the 1-byte heartbeat
    try:
        (count,) = struct.unpack_from(">H", raw, 0)
        pos = 2
        for _ in range(count):
            if pos + 2 > len(raw):
                break
            (size,) = struct.unpack_from(">H", raw, pos)
            pos += 2
            pkt = bytes(raw[pos:pos + size])
            pos += size
            if len(pkt) != size:
                break
            try:
                parsed = _row(pkt)
            except struct.error:
                parsed = None
            if parsed:
                out[parsed[0]] = parsed[1]
    except struct.error:
        pass
    return out


def describe(exc: BaseException, secret: str = "") -> dict:
    """{"status", "message", "retry_after"} for a failed Kite connection. The token is scrubbed from every message."""
    status, body = feed_errors._status_and_body(exc)
    detail = f" Kite said: {body}" if body else ""
    if status in (401, 403):
        msg = (f"Kite refused the feed connection ({status}). Either the access token is stale (Kite tokens last until about 6 AM the "
               f"next day: log in to Kite again in Settings), or this Kite Connect app has no market-data access: the free Personal "
               f"plan has no live data, so if you logged in today and this repeats, upgrade the app to the paid Connect plan. "
               f"Retrying every {TOKEN_RETRY // 60} min.{detail}")
        info = {"status": status, "retry_after": TOKEN_RETRY, "message": msg}
    elif status == 429:
        info = {"status": 429, "retry_after": 60, "message": f"Kite rate-limited the feed connection (429); waiting 60 s.{detail}"}
    elif status is not None:
        info = {"status": status, "retry_after": 0, "message": f"Kite answered the feed connection with HTTP {status}.{detail}"}
    else:
        text = " ".join(str(exc).split())[:200]
        info = {"status": None, "retry_after": 0, "message": f"The Kite feed dropped ({type(exc).__name__}{': ' + text if text else ''})."}
    if secret:
        info["message"] = info["message"].replace(secret, "***")
    return info


# --- REST quote backup ------------------------------------------------------------------------------------------------
# When the stream is down, the node polls GET /quote (https://kite.trade/docs/connect/v3/market-quotes/): up to 500
# instruments a call, named exchange:tradingsymbol, and Kite allows 1 quote call a second. Market data works from any
# IP; only orders need the registered static IP.

QUOTE_BATCH = 500
QUOTE_MIN_INTERVAL = 3.0              # seconds between rounds in market hours
QUOTE_OFF_HOURS = 60.0


def symbols_from_dump(blob: bytes) -> dict[int, str]:
    """Kite's instruments CSV -> {instrument_token: "EXCHANGE:TRADINGSYMBOL"}, the names /quote takes."""
    try:
        text = gzip.decompress(blob).decode("utf-8")
    except (OSError, EOFError):
        text = blob.decode("utf-8")
    out = {}
    for r in csv.DictReader(io.StringIO(text)):
        try:
            out[int(r["instrument_token"])] = f"{r['exchange']}:{r['tradingsymbol']}"
        except (KeyError, ValueError):
            continue
    return out


def cached_symbols(exchange: str) -> dict[int, str]:
    """Symbols from the instruments file fetch_dump() cached, or {} when there is none yet."""
    path = CACHE_DIR / f"kite_{exchange}.csv.gz"
    return symbols_from_dump(path.read_bytes()) if path.exists() else {}


def quote_interval(n: int, in_session: bool) -> float:
    if not in_session:
        return QUOTE_OFF_HOURS
    calls = max(1, -(-n // QUOTE_BATCH))
    return max(QUOTE_MIN_INTERVAL, calls * 1.5)          # stays under 1 call a second with room for the app's own calls


def fetch_quotes(api_key: str, access_token: str, names: list[str], opener=None) -> dict:
    """One GET /quote for up to 500 exchange:tradingsymbol names. The token goes only in the Authorization header."""
    import json
    import urllib.parse

    url = f"{API}/quote?" + urllib.parse.urlencode([("i", n) for n in names])
    req = urllib.request.Request(url, headers={"X-Kite-Version": "3", "Authorization": f"token {api_key}:{access_token}"})
    with (opener or urllib.request.urlopen)(req, timeout=10) as r:
        return json.load(r)


def _ltt_ms(text) -> int:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    try:
        return int(datetime.strptime(str(text), "%Y-%m-%d %H:%M:%S").replace(tzinfo=ZoneInfo("Asia/Kolkata")).timestamp() * 1000)
    except (TypeError, ValueError):
        return 0


def parse_quotes(payload: dict, key_of: dict[str, str]) -> dict[str, Row]:
    """GET /quote answer -> {node key: (bid, ask, bid_qty, ask_qty, ltt_ms)}, like decode() gives for the stream.
    `key_of` maps "NSE:ITC" to the node's key. An empty side of the book falls back to the last price."""
    out: dict[str, Row] = {}
    for name, q in ((payload or {}).get("data") or {}).items():
        key = key_of.get(name)
        if not key or not isinstance(q, dict):
            continue
        ltp = float(q.get("last_price") or 0)
        depth = q.get("depth") or {}

        def top(side):
            lv = (depth.get(side) or [{}])[0] or {}
            return float(lv.get("price") or 0), int(lv.get("quantity") or 0)

        (bid, bq), (ask, aq) = top("buy"), top("sell")
        if ltp <= 0 and not (bid and ask):
            continue
        if not (bid > 0 and ask > 0 and bid <= ask):
            bid = ask = ltp
            bq = aq = 1
        out[key] = (bid, ask, max(bq, 1), max(aq, 1), _ltt_ms(q.get("last_trade_time")))
    return out
