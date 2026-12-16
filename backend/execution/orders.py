"""What a strategy wants the broker to do, independent of which broker."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

KINDS = ("ENTRY", "STOP", "STOP_MODIFY", "EXIT", "CANCEL_STOP")
ORDER_TYPES = ("MARKET", "LIMIT", "SL", "SL-M")


@dataclass
class OrderIntent:
    book: str                      # futures | equity | options
    instrument: str                # Nautilus id, e.g. RELIANCE.NSE, NIFTY29DEC26.NFO, NIFTY22DEC2626000PE.NFO
    kind: str                      # one of KINDS
    side: str                      # BUY | SELL
    quantity: int
    order_type: str = "MARKET"     # one of ORDER_TYPES
    price: float | None = None
    trigger_price: float | None = None
    trade_ref: str = ""            # the paper trade it belongs to, e.g. "equity:12"
    reason: str = ""               # why: "entry", "trailing stop moved", "target", ...
    product: str = "MIS"           # intraday
    extra: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown order kind {self.kind}")
        if self.order_type not in ORDER_TYPES:
            raise ValueError(f"unknown order type {self.order_type}")
        if self.side not in ("BUY", "SELL"):
            raise ValueError(f"side must be BUY or SELL, not {self.side}")
        if self.kind != "CANCEL_STOP" and self.quantity <= 0:
            raise ValueError("quantity must be positive")

    def as_dict(self) -> dict:
        return asdict(self)
