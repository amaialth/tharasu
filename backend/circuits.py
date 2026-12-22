"""Find bars where a stock was locked at its circuit limit, from prices alone. Standard library only.

NSE stops a stock at a daily limit (2%, 5%, 10% or 20% from the previous close, or a moving limit for stocks with futures).
At the upper limit there are buyers and no sellers; at the lower one, sellers and no buyers. A backtest that fills anyway buys
shares nobody was selling, or gets out when nobody was buying.

The price history has no order book and no limits in it, so this looks for what a lock leaves behind: the price does not move
at all, at the day's high (or low), well away from the previous close. On 186 NSE stocks over 5 years, runs like that sit mostly
at 5% and 10%, where the limits are. It is an estimate: a quiet stock can look locked for a few minutes, and a lock with
trades at one tick below the limit is missed.
"""

from __future__ import annotations

from typing import Sequence

MIN_MOVE = 1.9            # percent from the previous close: the smallest limit is 2%
MIN_RUN = 3               # flat minutes in a row before a minute chart counts as locked


def locked_minutes(highs: Sequence[float], lows: Sequence[float], prev_close: float | None, min_run: int = MIN_RUN) -> list[int]:
    """One session's minute bars -> 1 (locked up: can't buy), -1 (locked down: can't sell) or 0 for each.

    A run is marked from its first minute. That uses later minutes, which is right here: the question is whether an order could
    have been filled, not what a trader could have known."""
    n = len(highs)
    out = [0] * n
    if not prev_close or prev_close <= 0:
        return out
    day_high, day_low = float("-inf"), float("inf")
    i = 0
    while i < n:
        day_high, day_low = max(day_high, highs[i]), min(day_low, lows[i])
        p = highs[i]
        move = (p / prev_close - 1) * 100
        side = 0
        if lows[i] == p:
            side = 1 if p == day_high and move >= MIN_MOVE else -1 if p == day_low and move <= -MIN_MOVE else 0
        if not side:
            i += 1
            continue
        j = i
        while j < n and highs[j] == p and lows[j] == p:
            j += 1
        if j - i >= min_run:
            out[i:j] = [side] * (j - i)
        i = j
    return out


def locked_day(high: float, low: float, prev_close: float | None) -> int:
    """A daily bar: 1 or -1 if it traded at one price all day, away from the previous close. 0 otherwise.
    A stock that was locked for only part of the day can't be seen in daily bars."""
    if not prev_close or prev_close <= 0 or high != low:
        return 0
    move = (high / prev_close - 1) * 100
    return 1 if move >= MIN_MOVE else -1 if move <= -MIN_MOVE else 0
