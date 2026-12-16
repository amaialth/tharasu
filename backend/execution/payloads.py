"""The exact requests Kite Connect and the Upstox API would receive for an order intent.

Kite:   kite.place_order(variety="regular", **params) / modify_order / cancel_order
Upstox: POST /v2/order/place (JSON body) / PUT /v2/order/modify / DELETE /v2/order/cancel

Nothing here sends anything. A stop modify or cancel needs the broker's order id
of the working stop, which only exists once orders are real; in shadow mode it's
the id of the shadow stop order.
"""

from __future__ import annotations

from backend.execution.orders import OrderIntent
from backend.execution.symbols import BrokerSymbol

KITE_PRODUCT = {"MIS": "MIS", "NRML": "NRML", "CNC": "CNC"}
UPSTOX_PRODUCT = {"MIS": "I", "NRML": "D", "CNC": "D"}


def _round_tick(x: float | None) -> float:
    return 0 if x is None else round(round(x / 0.05) * 0.05, 2)        # NSE tick is 0.05 for these instruments


def kite(intent: OrderIntent, sym: BrokerSymbol, stop_order_id: str | None = None) -> dict:
    if intent.kind == "CANCEL_STOP":
        return {"call": "cancel_order", "variety": "regular", "order_id": stop_order_id}
    if intent.kind == "STOP_MODIFY":
        return {"call": "modify_order", "variety": "regular", "order_id": stop_order_id,
                "trigger_price": _round_tick(intent.trigger_price), "order_type": "SL-M"}
    params = {
        "call": "place_order", "variety": "regular", "exchange": sym.kite_exchange, "tradingsymbol": sym.kite_symbol,
        "transaction_type": intent.side, "quantity": intent.quantity, "product": KITE_PRODUCT[intent.product],
        "order_type": intent.order_type, "validity": "DAY", "tag": f"ita{intent.kind[:4].lower()}"[:20],
    }
    if intent.order_type in ("LIMIT", "SL"):
        params["price"] = _round_tick(intent.price)
    if intent.order_type in ("SL", "SL-M"):
        params["trigger_price"] = _round_tick(intent.trigger_price)
    return params


def upstox(intent: OrderIntent, sym: BrokerSymbol, stop_order_id: str | None = None) -> dict:
    if intent.kind == "CANCEL_STOP":
        return {"call": "DELETE /v2/order/cancel", "order_id": stop_order_id}
    if intent.kind == "STOP_MODIFY":
        return {"call": "PUT /v2/order/modify", "order_id": stop_order_id, "order_type": "SL-M", "validity": "DAY",
                "quantity": intent.quantity, "price": 0, "trigger_price": _round_tick(intent.trigger_price), "disclosed_quantity": 0}
    return {
        "call": "POST /v2/order/place", "instrument_token": sym.upstox_key, "transaction_type": intent.side,
        "quantity": intent.quantity, "product": UPSTOX_PRODUCT[intent.product], "order_type": intent.order_type,
        "validity": "DAY", "price": _round_tick(intent.price) if intent.order_type in ("LIMIT", "SL") else 0,
        "trigger_price": _round_tick(intent.trigger_price) if intent.order_type in ("SL", "SL-M") else 0,
        "disclosed_quantity": 0, "is_amo": False, "tag": f"ita-{intent.kind.lower()}",
    }


def build(broker: str, intent: OrderIntent, sym: BrokerSymbol, stop_order_id: str | None = None) -> dict:
    return kite(intent, sym, stop_order_id) if broker == "kite" else upstox(intent, sym, stop_order_id)


def missing(broker: str, sym: BrokerSymbol) -> str | None:
    """What a real order would lack for this broker, or None."""
    if broker == "kite" and not sym.kite_symbol:
        return sym.note or "no Kite symbol"
    if broker == "upstox" and not sym.upstox_key:
        return "no Upstox instrument key (registered when the node loads instruments)"
    return None
