"""Exit rules for the intraday paper strategies: one set for winners, another for losers.

Standard library only, so the Nautilus node, the backtests and the app's tests all
use the same code. Every distance is in R, the trade's initial risk: the gap
between the entry and the first stop. That makes one rule set work for index
futures, stocks and option premiums alike.

Three modes (setting exit_mode):

  fixed     The first stop and target never move. What the books did before
            December 2026.
  trailing  The stop follows exit_trail_r behind the best price once the trade
            is that far in profit. The rule from PR #6.
  adaptive  (default) Different handling for winners and losers:

    While winning
      +exit_breakeven_r      stop moves to entry, so a winner can't turn into a loss.
      +exit_trail_start_r    stop trails exit_trail_r behind the best price.
      near the target        while the price is still pushing, the target moves out by
                             exit_extend_by_r (up to exit_max_extensions times) and the
                             trail tightens to exit_tight_trail_r, so a strong move
                             isn't cut at a fixed number but its gains are locked closer.

    While losing
      scratch                a trade that went exit_scratch_after_r against you and then
                             recovers to just under entry is closed there, for a small
                             loss instead of a second trip down to the full stop.
      time stop              a trade still under water after exit_time_stop_min minutes,
                             which never got +0.5R, is closed: the breakout didn't work.

Set any number to 0 to switch that rule off.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

MODES = ("fixed", "trailing", "adaptive")


@dataclass(frozen=True)
class ExitRules:
    mode: str = "adaptive"
    breakeven_r: float = 1.0
    trail_start_r: float = 1.5
    trail_r: float = 1.0
    tight_trail_r: float = 0.5
    extend_within_r: float = 0.25
    extend_by_r: float = 1.0
    max_extensions: int = 2
    time_stop_min: float = 60.0
    scratch_after_r: float = 0.6
    scratch_at_r: float = -0.1
    breakeven_buffer_r: float = 0.05   # a little over entry, to cover costs

    @classmethod
    def from_settings(cls, get, prefix: str = "exit_", base: "ExitRules | None" = None) -> "ExitRules":
        """Build from app settings. `get(key)` returns the stored string, or None for the default.

        The intraday books read exit_mode, exit_trail_r, ...; the stock book reads the same names with
        prefix "stock_exit_" (backend/stock_exits.py) on top of its own `base`.
        """
        base = base or cls()
        names = {attr: prefix + attr.removesuffix("_r").removesuffix("_min") + suffix
                 for attr, suffix in (("mode", ""), ("breakeven_r", "_r"), ("trail_start_r", "_r"), ("trail_r", "_r"),
                                      ("tight_trail_r", "_r"), ("extend_by_r", "_r"), ("max_extensions", ""),
                                      ("time_stop_min", "_min"), ("scratch_after_r", "_r"))}
        values = {}
        for attr, key in names.items():
            raw = get(key)
            if raw in (None, ""):
                continue
            try:
                current = getattr(base, attr)
                values[attr] = raw if isinstance(current, str) else type(current)(float(raw))
            except (TypeError, ValueError):
                continue
        rules = replace(base, **values)
        return rules if rules.mode in MODES else replace(rules, mode=base.mode)


@dataclass
class Position:
    long: bool
    entry: float
    stop: float
    target: float
    opened_min: float                      # minutes since midnight IST (or any clock), at entry
    first_stop: float = field(init=False)
    best_r: float = 0.0
    worst_r: float = 0.0
    extensions: int = 0

    def __post_init__(self) -> None:
        self.first_stop = self.stop

    @property
    def risk(self) -> float:
        return abs(self.entry - self.first_stop)

    def r(self, price: float) -> float:
        """Profit at `price`, in R."""
        if self.risk <= 0:
            return 0.0
        return (price - self.entry) / self.risk if self.long else (self.entry - price) / self.risk

    def at_r(self, r: float) -> float:
        """The price that is `r` R from entry, on the profit side."""
        return self.entry + r * self.risk if self.long else self.entry - r * self.risk

    def _raise_stop(self, price: float) -> None:
        """Move the stop to `price` only if that tightens it."""
        self.stop = max(self.stop, price) if self.long else min(self.stop, price)

    @property
    def stop_moved(self) -> bool:
        return abs(self.stop - self.first_stop) > 1e-9


def update(pos: Position, price: float, now_min: float, rules: ExitRules, can_extend: bool = True) -> str | None:
    """Apply the rules to one price (the bid for a long, the ask for a short).

    Moves pos.stop / pos.target in place and returns the exit reason, or None to hold:
    "stop", "trailing stop", "target", "scratch" or "time stop".
    `can_extend` is False near the end of the session, when there's no time left to run.
    """
    if pos.risk <= 0:
        return None
    r_now = pos.r(price)
    pos.best_r = max(pos.best_r, r_now)
    pos.worst_r = min(pos.worst_r, r_now)

    if rules.mode == "trailing":
        if rules.trail_r > 0 and pos.best_r >= rules.trail_r:
            pos._raise_stop(pos.at_r(pos.best_r - rules.trail_r))
    elif rules.mode == "adaptive":
        # Winning: protect, then trail, and let a strong move run past the target.
        if rules.breakeven_r > 0 and pos.best_r >= rules.breakeven_r:
            pos._raise_stop(pos.at_r(rules.breakeven_buffer_r))
        target_r = pos.r(pos.target)
        if (can_extend and rules.extend_by_r > 0 and pos.extensions < rules.max_extensions
                and pos.best_r >= target_r - rules.extend_within_r and r_now >= target_r - rules.extend_within_r):
            pos.target = pos.at_r(target_r + rules.extend_by_r)
            pos.extensions += 1
        distance = rules.tight_trail_r if pos.extensions else rules.trail_r
        if distance > 0 and rules.trail_start_r > 0 and pos.best_r >= rules.trail_start_r:
            pos._raise_stop(pos.at_r(pos.best_r - distance))

        # Losing: don't let a weak trade make a second trip to the full stop.
        if rules.scratch_after_r > 0 and pos.worst_r <= -rules.scratch_after_r and r_now >= rules.scratch_at_r \
                and pos.best_r < rules.breakeven_r:
            return "scratch"
        if rules.time_stop_min > 0 and now_min - pos.opened_min >= rules.time_stop_min and r_now < 0 \
                and pos.best_r < 0.5:
            return "time stop"

    hit_stop = price <= pos.stop if pos.long else price >= pos.stop
    if hit_stop:
        return "trailing stop" if pos.stop_moved else "stop"
    hit_target = price >= pos.target if pos.long else price <= pos.target
    if hit_target:
        return "target"
    return None


def minutes(dt) -> float:
    """Minutes since midnight for a datetime, the clock `update` expects."""
    return dt.hour * 60 + dt.minute + dt.second / 60.0
