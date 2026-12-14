"""NSE equity instruments for Nautilus, built from Upstox's daily instrument file."""

from __future__ import annotations

import gzip
import json
import os
import time
import urllib.request
from pathlib import Path

from decimal import Decimal

from nautilus_trader.model.currencies import INR
from nautilus_trader.model.identifiers import InstrumentId, Symbol, Venue
from nautilus_trader.model.instruments import Equity
from nautilus_trader.model.objects import Price, Quantity

NSE = Venue("NSE")
URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
MIS_MARGIN = Decimal("0.20")      # intraday (MIS) margin about 5x leverage: an approximation, brokers vary by stock
EQ_FEE = Decimal("0.00027")       # approx per side: brokerage, STT 0.025% on the sell side averaged, exchange, stamp, GST
CACHE = Path(os.path.expanduser("~/.tradingagents/cache/NSE.json.gz"))


def _rows() -> list[dict]:
    if not CACHE.exists() or time.time() - CACHE.stat().st_mtime > 24 * 3600:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(URL, timeout=30) as r:
            CACHE.write_bytes(r.read())
    with gzip.open(CACHE) as f:
        return json.load(f)


def instrument_rows() -> list[dict]:
    return _rows()


def load_equities(symbols: list[str] | None = None) -> dict[str, tuple[Equity, str]]:
    """symbol -> (Equity, Upstox instrument key). Prices tick in the exchange's own tick size."""
    want = {s.upper() for s in symbols} if symbols else None
    out: dict[str, tuple[Equity, str]] = {}
    for row in _rows():
        if row.get("segment") != "NSE_EQ" or row.get("instrument_type") != "EQ":
            continue
        sym = row["trading_symbol"]
        if want is not None and sym not in want:
            continue
        tick = float(row.get("tick_size") or 5) / 100.0        # Upstox gives the tick in paise
        precision = 2
        iid = InstrumentId(Symbol(sym), NSE)
        eq = Equity(
            instrument_id=iid, raw_symbol=Symbol(sym), currency=INR, price_precision=precision,
            price_increment=Price(tick, precision), lot_size=Quantity.from_int(1),
            isin=row.get("isin"), ts_event=0, ts_init=0,
            margin_init=MIS_MARGIN, margin_maint=MIS_MARGIN, maker_fee=EQ_FEE, taker_fee=EQ_FEE,
        )
        out[sym] = (eq, row["instrument_key"])
    return out
