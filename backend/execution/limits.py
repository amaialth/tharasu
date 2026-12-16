"""Limits every entry order must pass before it may go to a broker.

They apply to ENTRY orders only. A stop, a stop move, an exit or a stop cancel
is never blocked: refusing to close a position is the one thing worse than
opening a bad one.

Settings key `exec_limits` (JSON) overrides any of the defaults.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, time as dtime

from backend.execution.orders import OrderIntent


@dataclass(frozen=True)
class Limits:
    max_orders_per_day: int = 40              # entry orders sent today, all books
    max_open_positions: int = 4               # open trades across the intraday books
    max_daily_loss: float = 10_000.0          # rupees, realised today across the intraday books
    equity_max_order_value: float = 200_000.0  # rupees per equity entry
    futures_max_lots: int = 1
    options_max_premium: float = 15_000.0     # rupees per options entry (premium x quantity)
    allowed_underlyings: tuple[str, ...] = ()  # empty: any the strategies trade
    entry_window: tuple[str, str] = ("09:15", "15:00")  # IST
    # Live mode only (backend/execution/live.py): the most a live order may be, whatever the paper trade's size.
    # The paper trade keeps its own size; the live order is cut down to these. Start small.
    live_equity_max_qty: int = 1              # shares per live equity order
    live_futures_max_lots: int = 1
    live_options_max_lots: int = 1
    live_option_sl_buffer_pct: float = 5.0    # option stops are stop-limit: the limit sits this far past the trigger
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_json(cls, raw: str | None) -> "Limits":
        base = cls()
        if not raw:
            return base
        try:
            data = json.loads(raw)
        except ValueError:
            return base
        known = {k: v for k, v in data.items() if k in asdict(base) and k != "extra"}
        for k in ("allowed_underlyings", "entry_window"):
            if k in known:
                known[k] = tuple(known[k])
        try:
            return replace(base, **known)
        except TypeError:
            return base

    def as_json(self) -> str:
        d = asdict(self)
        d.pop("extra", None)
        return json.dumps(d, sort_keys=True)


def check(intent: OrderIntent, limits: Limits, now_ist: datetime, *, orders_today: int, open_positions: int,
          realised_today: float, price_hint: float | None = None, lot_size: int = 1) -> str | None:
    """Reason to refuse this order, or None. Only ENTRY orders can be refused."""
    if intent.kind != "ENTRY":
        return None
    start, end = (dtime.fromisoformat(t) for t in limits.entry_window)
    if now_ist.weekday() >= 5 or not (start <= now_ist.time() <= end):
        return f"outside the entry window {limits.entry_window[0]}-{limits.entry_window[1]} IST"
    if orders_today >= limits.max_orders_per_day:
        return f"daily order limit reached ({limits.max_orders_per_day})"
    if open_positions >= limits.max_open_positions:
        return f"max open positions reached ({limits.max_open_positions})"
    if realised_today <= -abs(limits.max_daily_loss):
        return f"daily loss limit hit (Rs {realised_today:,.0f} against Rs -{abs(limits.max_daily_loss):,.0f})"
    und = intent.instrument.split(".")[0]
    if limits.allowed_underlyings and not any(und.startswith(a) for a in limits.allowed_underlyings):
        return f"{und} is not on the allowed list"
    value = (price_hint or 0) * intent.quantity
    if intent.book == "equity" and value > limits.equity_max_order_value:
        return f"order value Rs {value:,.0f} is over Rs {limits.equity_max_order_value:,.0f}"
    if intent.book == "futures" and intent.quantity > limits.futures_max_lots * max(lot_size, 1):
        return f"{intent.quantity} units is over {limits.futures_max_lots} lot(s)"
    if intent.book == "options" and value > limits.options_max_premium:
        return f"premium Rs {value:,.0f} is over Rs {limits.options_max_premium:,.0f}"
    return None
