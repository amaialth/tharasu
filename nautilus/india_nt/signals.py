"""Signal logic for the extra intraday strategies. Pure Python: no Nautilus, no network, no clock, so every rule is unit-tested.

Rules were fixed before any backtest was run (the repo's convention); the numbers below are settings, not tuned results.

  ORB filters   daily-trend gate (price side must agree with close vs 10-day EMA) and narrow-range gate (opening range <= 0.4 x
                14-day ATR). A filter that is on but has no daily history FAILS CLOSED: no history, no trade.
  Gap           follow: gap 0.5%..3% and the 09:15-09:30 range breaks in the gap's direction.
                fade: gap >= 1% and price loses the day's open; target is the prior close if that is at least 1R away.
  Trend         5-minute EMA(9)/EMA(21) cross, stop 1.5 x 5-minute ATR(14), target 2R.
  VWAP          trend day (>= 70% of bars on one side of VWAP, VWAP sloping that way): enter on a touch of VWAP,
                stop 1 x 5-minute ATR beyond the entry.
There is no volume-surge filter: the live quote stream carries no volume.
"""

from __future__ import annotations

from dataclasses import dataclass

Bar = tuple[float, float, float, float, float]            # start_ts, open, high, low, close


@dataclass(frozen=True)
class Plan:
    side: str                       # "BUY" | "SELL"
    ref: float                      # the price the signal fired at (ask for a buy, bid for a sell)
    stop: float
    target: float | None            # absolute, or None = rr x the real risk from the fill
    rr: float
    setup: str                      # one line for the trade's saved context
    hi: float | None = None         # the range, saved as or_high / or_low
    lo: float | None = None


# ---------------------------------------------------------------- daily context
class DailyStats:
    """Today's open/high/low/last plus the completed days. Fed from the quote stream; preloaded from history when the node starts."""

    def __init__(self, keep: int = 40):
        self.keep = keep
        self.days: list[tuple[str, float, float, float, float]] = []
        self.day: str | None = None
        self.o = self.h = self.l = self.c = None

    def update(self, day: str, px: float) -> None:
        if day != self.day:
            if self.day is not None and self.o is not None and all(d[0] != self.day for d in self.days):     # a day loaded from history wins
                self.days = (self.days + [(self.day, self.o, self.h, self.l, self.c)])[-self.keep:]
            self.day, self.o, self.h, self.l, self.c = day, px, px, px, px
        else:
            self.h, self.l, self.c = max(self.h, px), min(self.l, px), px

    def load(self, bars) -> None:
        """Replace the completed days with `bars` (day, o, h, l, c), keeping only days before today."""
        self.days = sorted(b for b in bars if self.day is None or b[0] < self.day)[-self.keep:]

    @property
    def prev_close(self) -> float | None:
        return self.days[-1][4] if self.days else None

    def atr(self, n: int = 14, min_days: int = 5) -> float | None:
        if len(self.days) < min_days:
            return None
        trs = []
        for i, (_d, _o, h, l, _c) in enumerate(self.days):
            pc = self.days[i - 1][4] if i else None
            trs.append(max(h - l, abs(h - pc), abs(l - pc)) if pc is not None else h - l)
        trs = trs[-n:]
        return sum(trs) / len(trs)

    def trend(self, n: int = 10) -> int:
        """+1 / -1 when the last close is above / below the EMA of the last n closes, 0 when there are fewer than n days."""
        if len(self.days) < n:
            return 0
        closes = [d[4] for d in self.days]
        alpha, ema = 2 / (n + 1), closes[0]
        for c in closes[1:]:
            ema += alpha * (c - ema)
        return 1 if closes[-1] > ema else -1 if closes[-1] < ema else 0


def orb_gate(side: str, ds: DailyStats, or_width: float, cfg: dict) -> tuple[bool, str]:
    """(allowed, reason it was refused). Gates that are off do nothing; gates that are on and lack data refuse."""
    if cfg.get("trend"):
        t = ds.trend(int(cfg.get("trend_days", 10)))
        if t == 0:
            return False, "no daily history for the trend filter"
        if (side == "BUY") != (t > 0):
            return False, f"{side.lower()} is against the daily trend ({'up' if t > 0 else 'down'})"
    if cfg.get("narrow"):
        atr = ds.atr()
        if atr is None:
            return False, "no daily history for the narrow-range filter"
        limit = float(cfg.get("narrow_mult", 0.4)) * atr
        if or_width > limit:
            return False, f"opening range {or_width:.2f} is wider than {cfg.get('narrow_mult', 0.4)} x ATR ({limit:.2f}): not a narrow-range day"
    return True, ""


# ---------------------------------------------------------------- gap
def gap_pct(open_px: float | None, prev_close: float | None) -> float | None:
    if not open_px or not prev_close:
        return None
    return (open_px - prev_close) / prev_close * 100


def gap_plan(mode: str, gap: float, open_px: float, prev_close: float, hi: float, lo: float, bid: float, ask: float, cfg: dict) -> Plan | None:
    rr = float(cfg.get("rr", 1.5))
    size = abs(gap)
    if mode == "follow":
        if not float(cfg["min_gap"]) <= size <= float(cfg["max_gap"]):
            return None
        text = f"Gap {gap:+.2f}% (prior close {prev_close:.2f}, open {open_px:.2f})"
        if gap > 0 and ask > hi:
            return Plan("BUY", ask, lo, None, rr, f"{text}, then broke above the 09:15-09:30 high {hi:.2f}: gap-and-go; stop at the range low {lo:.2f}", hi, lo)
        if gap < 0 and bid < lo:
            return Plan("SELL", bid, hi, None, rr, f"{text}, then broke below the 09:15-09:30 low {lo:.2f}: gap-and-go; stop at the range high {hi:.2f}", hi, lo)
        return None
    if mode == "fade":
        if size < float(cfg["fade_min"]):
            return None
        text = f"Gap {gap:+.2f}% (prior close {prev_close:.2f}, open {open_px:.2f})"
        if gap > 0 and bid < open_px and bid - prev_close >= hi - bid > 0:
            return Plan("SELL", bid, hi, prev_close, rr, f"{text} lost its open {open_px:.2f}: fade toward the prior close; stop at the range high {hi:.2f}", hi, lo)
        if gap < 0 and ask > open_px and prev_close - ask >= ask - lo > 0:
            return Plan("BUY", ask, lo, prev_close, rr, f"{text} reclaimed its open {open_px:.2f}: fade toward the prior close; stop at the range low {lo:.2f}", hi, lo)
    return None


# ---------------------------------------------------------------- bars and EMA cross
class BarBuilder:
    def __init__(self, minutes: int):
        self.span = 60 * minutes
        self._bar: list | None = None

    def update(self, ts: float, price: float) -> Bar | None:
        """Add a price. Returns the bar that just completed (when this price starts a new one), else None."""
        start = ts - (ts % self.span)
        if self._bar is None or start != self._bar[0]:
            done = tuple(self._bar) if self._bar else None
            self._bar = [start, price, price, price, price]
            return done
        self._bar[2], self._bar[3], self._bar[4] = max(self._bar[2], price), min(self._bar[3], price), price
        return None


class CrossTrend:
    """EMA(fast)/EMA(slow) cross on `bar_minutes` bars. Signals when the sign of fast - slow flips, after `slow` bars of warm-up."""

    def __init__(self, fast: int = 9, slow: int = 21, atr_n: int = 14, bar_minutes: int = 5):
        self.fast_n, self.slow_n, self.atr_n = fast, slow, atr_n
        self.bars = BarBuilder(bar_minutes)
        self.reset()

    def reset(self) -> None:
        self.bars._bar = None
        self.fast = self.slow = self.atr = self.prev_close = None
        self.count, self.sign = 0, None

    def update(self, ts: float, price: float) -> dict | None:
        bar = self.bars.update(ts, price)
        if bar is None:
            return None
        _s, _o, h, l, c = bar
        self.count += 1
        if self.fast is None:
            self.fast = self.slow = c
        else:
            self.fast += 2 / (self.fast_n + 1) * (c - self.fast)
            self.slow += 2 / (self.slow_n + 1) * (c - self.slow)
        tr = h - l if self.prev_close is None else max(h - l, abs(h - self.prev_close), abs(l - self.prev_close))
        self.atr = tr if self.atr is None else self.atr + (tr - self.atr) / self.atr_n
        self.prev_close = c
        if self.count < self.slow_n:
            return None
        diff = self.fast - self.slow
        sign = 1 if diff > 0 else -1 if diff < 0 else self.sign
        flipped = self.sign is not None and sign is not None and sign != self.sign
        self.sign = sign
        if flipped and self.atr and self.atr > 0:
            return {"side": "BUY" if sign > 0 else "SELL", "close": c, "atr": self.atr, "fast": self.fast, "slow": self.slow}
        return None


def cross_plan(sig: dict, bid: float, ask: float, cfg: dict) -> Plan:
    buy = sig["side"] == "BUY"
    ref = ask if buy else bid
    risk = float(cfg.get("atr_mult", 1.5)) * sig["atr"]
    stop = ref - risk if buy else ref + risk
    word = "above" if buy else "below"
    return Plan(sig["side"], ref, stop, None, float(cfg.get("rr", 2.0)),
                f"EMA fast {sig['fast']:.2f} crossed {word} slow {sig['slow']:.2f} on 5-minute bars; stop {cfg.get('atr_mult', 1.5)} x ATR ({sig['atr']:.2f}) away")


# ---------------------------------------------------------------- VWAP
class Vwap:
    """Volume-weighted average price from cumulative day volume readings. Each increase in volume is priced at the latest price."""

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self.pv = self.vol = 0.0
        self._last: float | None = None

    def baseline(self, cum_volume: float) -> None:
        """Start counting from here without pricing the volume already traded (a node that starts mid-session)."""
        self._last = cum_volume

    def update(self, price: float, cum_volume: float) -> None:
        if self._last is None:
            self.pv, self.vol = price * cum_volume, float(cum_volume)
        else:
            delta = cum_volume - self._last
            if delta > 0:
                self.pv += price * delta
                self.vol += delta
        self._last = cum_volume                     # a drop in the running total is a reset, not trading: just re-anchor

    @property
    def value(self) -> float | None:
        return self.pv / self.vol if self.vol > 0 else None


def vwap_plan(side_bias: int, vwap: float, vwap_slope: float, pct_above: float, bid: float, ask: float, atr: float, cfg: dict) -> Plan | None:
    """side_bias +1 = looking for longs (price has lived above VWAP), -1 = shorts. pct_above = share of bars on the trend side."""
    if not (atr and atr > 0) or pct_above < float(cfg["min_above"]):
        return None
    touch = float(cfg["touch_pct"]) / 100
    eps = 1e-9
    risk = float(cfg.get("atr_mult", 1.0)) * atr
    rr = float(cfg.get("rr", 1.5))
    if side_bias > 0 and vwap_slope > 0 and bid >= vwap * (1 - touch) - eps and ask <= vwap * (1 + touch) + eps:
        return Plan("BUY", ask, ask - risk, None, rr, f"Up day: price mostly above a rising VWAP ({vwap:.2f}); bought the pullback to it, stop {cfg.get('atr_mult', 1.0)} x ATR below")
    if side_bias < 0 and vwap_slope < 0 and ask <= vwap * (1 + touch) + eps and bid >= vwap * (1 - touch) - eps:
        return Plan("SELL", bid, bid + risk, None, rr, f"Down day: price mostly below a falling VWAP ({vwap:.2f}); sold the bounce to it, stop {cfg.get('atr_mult', 1.0)} x ATR above")
    return None
