"""Index futures (Nifty, Bank Nifty) as Nautilus FuturesContract, from Upstox's instrument file.

Quantity is in UNITS (1 lot of Nifty = lot_size units), multiplier 1, price in index points, so
P&L = points x units. Margin and fees are APPROXIMATIONS for paper trading, not Upstox's real numbers.
"""

from __future__ import annotations

import time
from datetime import datetime
from decimal import Decimal

from nautilus_trader.model.currencies import INR
from nautilus_trader.model.enums import AssetClass
from nautilus_trader.model.identifiers import InstrumentId, Symbol, Venue
from nautilus_trader.model.instruments import FuturesContract
from nautilus_trader.model.objects import Price, Quantity

from india_nt.instruments import instrument_rows

NFO = Venue("NFO")
MARGIN_PCT = Decimal("0.12")      # approx initial+exposure margin on notional; the real SPAN margin varies daily
FEE_PCT = Decimal("0.000125")     # approx per side: STT 0.02% on the sell side averaged, exchange charges, brokerage


def load_index_futures(underlyings=("NIFTY", "BANKNIFTY"), months: int = 2, now_ms: float | None = None) -> dict[str, tuple[FuturesContract, str, int]]:
    """symbol -> (contract, Upstox instrument key, lot size) for the nearest `months` unexpired expiries."""
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    rows = [r for r in instrument_rows() if r.get("segment") == "NSE_FO" and r.get("instrument_type") == "FUT"
            and r.get("underlying_symbol") in underlyings and r["expiry"] > now_ms]
    out = {}
    for und in underlyings:
        mine = sorted((r for r in rows if r["underlying_symbol"] == und), key=lambda r: r["expiry"])[:months]
        for r in mine:
            sym = f"{und}{datetime.fromtimestamp(r['expiry'] / 1000):%d%b%y}".upper()      # e.g. NIFTY29DEC26
            lot = int(r["lot_size"])
            fc = FuturesContract(
                instrument_id=InstrumentId(Symbol(sym), NFO), raw_symbol=Symbol(sym), asset_class=AssetClass.INDEX,
                currency=INR, price_precision=2, price_increment=Price(float(r["tick_size"]) / 100.0, 2),
                multiplier=Quantity.from_int(1), lot_size=Quantity.from_int(lot), underlying=und,
                activation_ns=int((now_ms - 40 * 86400_000) * 1e6), expiration_ns=int(r["expiry"] * 1e6),
                ts_event=0, ts_init=0, margin_init=MARGIN_PCT, margin_maint=MARGIN_PCT,
                maker_fee=FEE_PCT, taker_fee=FEE_PCT)
            out[sym] = (fc, r["instrument_key"], lot)
    return out
