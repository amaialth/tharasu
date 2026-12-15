"""Trailing stops for the intraday paper strategies. Standard library only, so the
Nautilus node and the app's tests can both import it.

Every stop used to stay where it was set at entry. On 15 Dec 2026 the Nifty put
was up 25% on premium with its stop still 30% under entry, so a reversal could
hand back the whole gain. These rules move the stop toward the price, never away.

Futures and equity (opening-range breakout), setting <book>_trail_r:
    R is the entry's risk: the distance from entry to the first stop.
    Once the best price since entry is trail_r * R in profit, the stop follows
    trail_r * R behind that best price. With trail_r = 1 the stop reaches
    break-even at +1R. 0 turns it off.

Options (bought calls and puts), setting opt_trail_pct:
    The stop follows the best premium since entry at trail_pct below it.
    With trail_pct equal to the stop percentage it starts where the fixed stop
    is and only rises. 0 turns it off.
"""

from __future__ import annotations


def orb_stop(long: bool, entry: float, first_stop: float, current_stop: float, best: float, trail_r: float) -> float:
    """New stop for an opening-range breakout position. Never looser than current_stop."""
    risk = abs(entry - first_stop)
    if trail_r <= 0 or risk <= 0:
        return current_stop
    if long:
        if best - entry < trail_r * risk:
            return current_stop
        return max(current_stop, best - trail_r * risk)
    if entry - best < trail_r * risk:
        return current_stop
    return min(current_stop, best + trail_r * risk)


def option_stop(entry: float, current_stop: float, best_premium: float, trail_pct: float) -> float:
    """New stop for a bought option, on premium. Never lower than current_stop."""
    if trail_pct <= 0 or best_premium <= entry:
        return current_stop
    return max(current_stop, best_premium * (1 - trail_pct / 100.0))


def better(long: bool, best: float | None, price: float) -> float:
    """Best price so far for the position: the highest for a long, the lowest for a short."""
    if best is None:
        return price
    return max(best, price) if long else min(best, price)
