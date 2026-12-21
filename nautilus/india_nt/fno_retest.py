"""30-minute opening-range RETEST on index futures, PAPER ONLY. Switched on per index (retest_nifty, retest_banknifty).

Rule (same as "ORB 30-min retest, range <=0.5%, retest in 60 min" in research/strategy_comparison_orb_ranges.py), on 1-minute closes:
  * Range = high/low of 09:15-09:45 IST. No trade if it is wider than 0.5% of its high.
  * A close beyond the range, then a close back inside it, then a close beyond the SAME side again: enter that way.
  * The second break must come within 60 minutes of the first. A close through the other side ends the day.
  * Stop at the opposite side of the range, target 1.5R, no entry from 14:30, square-off 15:15. One trade per index per day.
  * Fixed stop and target whatever exit_mode says, because that is what was backtested.
  * A node that starts after 09:16, or misses over 5 minutes of the range, does not trade: its range would be wrong.

Backtest 2022-2026 (spot proxy, app fee rates): Nifty profit factor 1.07 over 537 trades (+Rs 78k), but -Rs 16k in 2025-26; the same rule
lost Rs 185k on Bank Nifty. It was also the best of ten variants tried. That is weak evidence, so this is a forward paper test only.

App settings: retest_nifty, retest_banknifty (0 until switched on in Paper > Intraday), fno_lots, fno_daily_loss_cap.
"""

from __future__ import annotations

from india_nt import signals as sg
from india_nt.fno_pdh import IndexFutPdhFail, IndexFutPdhFailConfig, M

RANGE_START, RANGE_END, LAST_ENTRY = M(9, 15), M(9, 45), M(14, 30)
MAX_WIDTH, WINDOW_MIN, RR, MIN_BARS = 0.005, 60, 1.5, 25


class IndexFutRetestConfig(IndexFutPdhFailConfig, frozen=True):
    pass


def step(st: dict, minute: int, close: float, m_hi: float, m_lo: float) -> tuple[str | None, str | None]:
    """Feed one finished 1-minute candle. Updates `st` (start with {}) and returns (side to enter, reason the day is over)."""
    if minute < RANGE_START:
        return None, None
    if minute < RANGE_END:
        st["hi"], st["lo"] = max(st.get("hi", m_hi), m_hi), min(st.get("lo", m_lo), m_lo)
        st["bars"] = st.get("bars", 0) + 1
        return None, None
    if st.get("bars", 0) < MIN_BARS:
        return None, f"only {st.get('bars', 0)} of 30 minutes of the opening range were seen"
    hi, lo = st["hi"], st["lo"]
    if hi <= lo or (hi - lo) / hi > MAX_WIDTH:
        return None, f"opening range {lo:.2f}-{hi:.2f} is {(hi - lo) / hi * 100:.2f}% wide (limit {MAX_WIDTH * 100:g}%)"
    if minute >= LAST_ENTRY:
        return None, "no retest before 14:30"
    up, down = close > hi, close < lo
    if "side" not in st:
        if up or down:
            st.update(side=1 if up else -1, first=minute, back=False)
        return None, None
    if not st["back"]:
        st["back"] = not up and not down
        return None, None
    if minute - st["first"] > WINDOW_MIN:
        return None, "no retest within 60 minutes of the first break"
    if (up and st["side"] > 0) or (down and st["side"] < 0):
        return ("BUY" if up else "SELL"), None
    if up or down:
        return None, "price closed through the other side of the range"
    return None, None


class IndexFutRetest(IndexFutPdhFail):
    LABEL = "30-min range retest"
    SWITCH = "retest"
    SEEN_FROM = M(9, 16)

    def _signal(self, s: dict, pf: dict, bid: float, ask: float):
        st = pf.setdefault("retest", {})
        side, why = step(st, pf["min"], pf["last"], pf["hi"], pf["lo"])
        if side is None:
            return None, why
        hi, lo = st["hi"], st["lo"]
        ref, stop = (ask, lo) if side == "BUY" else (bid, hi)
        if (ref - stop) * (1 if side == "BUY" else -1) <= 0:
            return None, "price had already jumped past the stop"
        setup = (f"Broke {'above' if side == 'BUY' else 'below'} the 09:15-09:45 range {lo:.2f}-{hi:.2f} ({(hi - lo) / hi * 100:.2f}% wide), came back inside, "
                 f"then broke the same side again {pf['min'] - st['first']} min after the first break; stop at the other side, target {RR:g}R")
        return sg.Plan(side, ref, stop, None, RR, setup, hi, lo), None
