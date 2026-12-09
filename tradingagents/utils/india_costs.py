"""Indian cash-equity trading costs, modelled honestly.

Why this module exists: every P&L number in this app used to be **gross** —
`pnl_pct = (exit - entry) / entry`, with no charges at all. On a short-term
book a round trip costs roughly 0.2–0.3%, which is larger than several of the
signal weights that decide whether a trade is taken. A signal scoring +2.0
looked profitable and was actually a loss after costs.

Rates follow the delivery (CNC) segment for a discount broker, the same stack
Vibe-Trading models in `agent/backtest/engines/india_equity.py` (MIT, HKUDS):

    brokerage        ₹0 delivery (discount broker)            in_brokerage
    STT              0.1% on buy + 0.1% on sell (bilateral)    in_stt
    exchange txn     NSE 0.00297% bilateral                   in_exchange_txn
    SEBI turnover    ₹10/crore = 0.0001% bilateral            in_sebi_fee
    stamp duty       0.015% on BUY only                       in_stamp_duty
    GST              18% on (brokerage + exchange + SEBI)     in_gst
    DP charge        flat per scrip on SELL                   in_dp_charge

Every rate is a keyword argument, so a broker schedule change is a config
edit, not a code change. These are *models*: verify against a current broker
schedule before relying on absolute cost figures.
"""

from __future__ import annotations

from dataclasses import dataclass

# Round-trip total on a ₹1000 stock, for the docstring and the tests:
# buy  ≈ 0.1% STT + 0.00297% txn + 0.0001% SEBI + 18% GST on those + 0.015% stamp
# sell ≈ the same without stamp duty, plus the DP charge.
DEFAULT_RATES = {
    "brokerage": 0.0,
    "stt": 0.001,
    "exchange_txn": 0.0000297,
    "sebi_fee": 0.000001,
    "stamp_duty": 0.00015,
    "gst": 0.18,
    "dp_charge": 0.0,
    "slippage": 0.001,
}


@dataclass(frozen=True)
class CostRates:
    """The stack, as fractions of notional."""

    brokerage: float = DEFAULT_RATES["brokerage"]
    stt: float = DEFAULT_RATES["stt"]
    exchange_txn: float = DEFAULT_RATES["exchange_txn"]
    sebi_fee: float = DEFAULT_RATES["sebi_fee"]
    stamp_duty: float = DEFAULT_RATES["stamp_duty"]
    gst: float = DEFAULT_RATES["gst"]
    dp_charge: float = DEFAULT_RATES["dp_charge"]
    slippage: float = DEFAULT_RATES["slippage"]

    @classmethod
    def from_config(cls, config: dict | None) -> "CostRates":
        if not config:
            return cls()
        fields = cls.__dataclass_fields__
        return cls(**{k: float(v) for k, v in config.items() if k in fields})


DEFAULT_RATES_OBJ = CostRates()


def leg_charges(notional: float, is_buy: bool, rates: CostRates = DEFAULT_RATES_OBJ) -> dict:
    """Charges for one leg. ``is_buy`` decides stamp duty vs DP charge.

    Stamp duty is charged on the purchase only and the DP charge on the sale
    only, so a buy and a sell of the same notional cost different amounts —
    which is why the side is passed in rather than derived from a sign.
    """
    if notional <= 0:
        return {
            "brokerage": 0.0, "stt": 0.0, "exchange_txn": 0.0,
            "sebi_fee": 0.0, "gst": 0.0, "stamp_duty": 0.0,
            "dp_charge": 0.0, "total": 0.0,
        }

    brokerage = notional * rates.brokerage
    exchange_txn = notional * rates.exchange_txn
    sebi_fee = notional * rates.sebi_fee
    # GST applies to the service charges, not to STT or stamp duty.
    gst = (brokerage + exchange_txn + sebi_fee) * rates.gst
    stt = notional * rates.stt
    stamp_duty = notional * rates.stamp_duty if is_buy else 0.0
    dp_charge = 0.0 if is_buy else rates.dp_charge

    total = brokerage + exchange_txn + sebi_fee + gst + stt + stamp_duty + dp_charge
    return {
        "brokerage": brokerage,
        "stt": stt,
        "exchange_txn": exchange_txn,
        "sebi_fee": sebi_fee,
        "gst": gst,
        "stamp_duty": stamp_duty,
        "dp_charge": dp_charge,
        "total": total,
    }


def round_trip_cost(entry_price: float, exit_price: float, quantity: float = 1.0,
                    rates: CostRates = DEFAULT_RATES_OBJ) -> dict:
    """Buy at ``entry_price``, sell at ``exit_price``: gross and net P&L.

    Returns the gross and net amounts plus the percentage of capital the
    charges ate, so a screen can show both instead of silently reporting one.
    """
    buy_notional = entry_price * quantity
    sell_notional = exit_price * quantity
    buy = leg_charges(buy_notional, is_buy=True, rates=rates)
    sell = leg_charges(sell_notional, is_buy=False, rates=rates)

    gross = sell_notional - buy_notional
    charges = buy["total"] + sell["total"]
    net = gross - charges

    return {
        "gross_pnl": round(gross, 2),
        "charges": round(charges, 2),
        "net_pnl": round(net, 2),
        "gross_pct": round((gross / buy_notional) * 100, 4) if buy_notional else 0.0,
        "net_pct": round((net / buy_notional) * 100, 4) if buy_notional else 0.0,
        "charges_pct": round((charges / buy_notional) * 100, 4) if buy_notional else 0.0,
        "breakdown": {"buy": buy, "sell": sell},
    }


def net_pct_after_costs(entry_price: float, exit_price: float,
                        rates: CostRates = DEFAULT_RATES_OBJ) -> float:
    """Percentage return on one share, net of the full round trip.

    Used where only a percentage is stored (paper trades' pnl_5d_pct), so the
    stored figure and the displayed one agree.
    """
    if not entry_price:
        return 0.0
    return round(round_trip_cost(entry_price, exit_price, 1.0, rates)["net_pct"], 4)


def apply_slippage(price: float, direction: int, rates: CostRates = DEFAULT_RATES_OBJ) -> float:
    """Fill price worsened by slippage: a buy pays more, a sell receives less."""
    return price * (1 + direction * rates.slippage)
