"""Index options (Nifty and Bank Nifty calls and puts) as Nautilus OptionContract, from Upstox's instrument file.

Bank Nifty has monthly expiries only: NSE stopped its weekly options in November 2024 (one weekly index per exchange).

Quantity in UNITS (1 lot = lot_size units), multiplier 1, premium in rupees, so P&L = premium change x units.
Margin is set to 100% of premium (a long option costs its premium) and fees to an approximation.
"""

from __future__ import annotations

import time
from datetime import datetime
from decimal import Decimal

from nautilus_trader.model.currencies import INR
from nautilus_trader.model.enums import AssetClass, OptionKind
from nautilus_trader.model.identifiers import InstrumentId, Symbol
from nautilus_trader.model.instruments import OptionContract
from nautilus_trader.model.objects import Price, Quantity

from india_nt.instruments import instrument_rows
from india_nt.instruments_fno import NFO

OPT_MARGIN = Decimal("1.0")
OPT_FEE = Decimal("0.0005")      # approx per side on premium: STT 0.1% on the sell side averaged, exchange, brokerage


def load_index_options(spot: float | None, underlying: str = "NIFTY", expiries: int = 2, width: float = 1000.0,
                       min_days: float = 2.0, now_ms: float | None = None) -> dict[str, tuple[OptionContract, str, int]]:
    """symbol -> (contract, Upstox key, lot) for strikes within +-width of spot, nearest `expiries` expiries >= min_days away.

    With no spot (the index price couldn't be read), the middle listed strike of the nearest expiry stands in: the
    exchange lists strikes around the money, so that is close enough to choose which strikes to load."""
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    rows = [r for r in instrument_rows() if r.get("segment") == "NSE_FO" and r.get("instrument_type") in ("CE", "PE")
            and r.get("underlying_symbol") == underlying and r["expiry"] > now_ms + min_days * 86400_000]
    if spot is None and rows:
        first = min(r["expiry"] for r in rows)
        strikes = sorted(float(r["strike_price"]) for r in rows if r["expiry"] == first)
        spot = strikes[len(strikes) // 2]
    rows = [r for r in rows if spot is not None and abs(float(r["strike_price"]) - spot) <= width]
    exps = sorted({r["expiry"] for r in rows})[:expiries]
    out = {}
    for r in rows:
        if r["expiry"] not in exps:
            continue
        strike = float(r["strike_price"])
        sym = f"{underlying}{datetime.fromtimestamp(r['expiry'] / 1000):%d%b%y}{int(strike)}{r['instrument_type']}".upper()
        lot = int(r["lot_size"])
        oc = OptionContract(
            instrument_id=InstrumentId(Symbol(sym), NFO), raw_symbol=Symbol(sym), asset_class=AssetClass.INDEX, currency=INR,
            price_precision=2, price_increment=Price(float(r["tick_size"]) / 100.0, 2), multiplier=Quantity.from_int(1),
            lot_size=Quantity.from_int(lot), underlying=underlying,
            option_kind=OptionKind.CALL if r["instrument_type"] == "CE" else OptionKind.PUT, strike_price=Price(strike, 2),
            activation_ns=int((now_ms - 40 * 86400_000) * 1e6), expiration_ns=int(r["expiry"] * 1e6), ts_event=0, ts_init=0,
            margin_init=OPT_MARGIN, margin_maint=OPT_MARGIN, maker_fee=OPT_FEE, taker_fee=OPT_FEE)
        out[sym] = (oc, r["instrument_key"], lot)
    return out
