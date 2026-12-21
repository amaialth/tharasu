"""How rough is the next Nifty session likely to be? The one rule behind the daily verdict, its scoring and its backtest.

    expected range (% of price) = 0.95 x sqrt(India VIX / 16 x average daily range of the last 5 sessions)

Everything comes from sessions BEFORE the day in question, so a day can be scored later with exactly what was known that morning.
It says how far the market may move, NOT which way: no signal tried here (VIX, volatility, trend) predicted direction.

Chosen on data to 2017 and checked on 2018-2026 (python -m backend.market_risk_backtest). What was tried and left out, because it added
nothing: VIX or volatility against its own average (weaker than the plain level), Fed meetings and monthly expiry (no wider range than
usual). RBI days were about 14% wider, on only 12 days, so they are shown as a note. Budget days were about 1.5x wider.
"""

from __future__ import annotations

import time
from datetime import date

import numpy as np
import pandas as pd

SCALE = 0.95
FULL_SIZE_UPTO = 1.2      # expected range in %; above this the size shrinks so the rupee swing stays about the same
RED_FROM = 1.8            # about the roughest 10% of days in 2009-2017, and 3% since 2018
BUDGET_FACTOR = 1.5

# 2018-2026, the check period: how often Nifty moved over 1.5% on days of each colour
HISTORY = {"GREEN": {"days_pct": 80, "avg_range": 0.96, "big_move_pct": 6, "big_drop_pct": 3},
           "YELLOW": {"days_pct": 17, "avg_range": 1.44, "big_move_pct": 22, "big_drop_pct": 9},
           "RED": {"days_pct": 3, "avg_range": 3.18, "big_move_pct": 55, "big_drop_pct": 21}}

_CACHE: dict = {}


def _fill_late_days(daily: pd.DataFrame, bars: pd.DataFrame) -> pd.DataFrame:
    """Yahoo can publish yesterday's daily bar hours late; its 5-minute bars are there the same day. Add whole sessions the daily data lacks."""
    if not len(daily) or not len(bars):
        return daily
    extra = {}
    for day, g in bars.groupby([i.date() for i in bars.index]):
        if day > daily.index[-1] and len(g) >= 60:                  # a full session has about 75
            extra[day] = {"High": g["High"].max(), "Low": g["Low"].min(), "Close": g["Close"].iloc[-1]}
    return pd.concat([daily, pd.DataFrame.from_dict(extra, orient="index")]) if extra else daily


def load_market(period: str = "6y") -> tuple[pd.DataFrame, pd.Series]:
    """(Nifty daily bars, India VIX closes), indexed by date. Kept for 15 minutes. VIX may come back empty."""
    import yfinance as yf
    hit = _CACHE.get(period)
    if hit and time.time() - hit[0] < 900:
        return hit[1]
    out = []
    for symbol in ("^NSEI", "^INDIAVIX"):
        try:
            h = yf.Ticker(symbol).history(period=period) if period != "max" else yf.Ticker(symbol).history(start="2007-06-01")
            h.index = [i.date() for i in h.index]
            h = h[~h.index.duplicated(keep="last")].dropna(subset=["Close"])
            if period != "max":
                h = _fill_late_days(h, yf.Ticker(symbol).history(period="5d", interval="5m"))
            out.append(h)
        except Exception as exc:                                    # noqa: BLE001
            print(f"[Market risk] {symbol}: {exc!r}", flush=True)
            out.append(pd.DataFrame(columns=["High", "Low", "Close"]))
    nifty = out[0][out[0]["High"] > out[0]["Low"]].dropna(subset=["Close"])      # Yahoo fills some holidays with flat bars
    result = nifty, out[1]["Close"].dropna()
    if len(nifty):
        _CACHE[period] = (time.time(), result)
    return result


def _expected(vix, avg_range):
    """Falls back to the recent range alone when VIX is missing (almost as good: see the backtest)."""
    return SCALE * np.sqrt((vix / 16).fillna(avg_range) * avg_range)


def daily_table(nifty: pd.DataFrame, vix: pd.Series) -> pd.DataFrame:
    """One row per past session: expected range (from the sessions before it), actual range, return and colour."""
    rng = (nifty["High"] - nifty["Low"]) / nifty["Close"].shift(1) * 100
    v = vix.reindex(nifty.index).ffill(limit=5)
    t = pd.DataFrame({"expected": _expected(v.shift(1), rng.rolling(5).mean().shift(1)), "actual": rng,
                      "ret": nifty["Close"].pct_change() * 100}).dropna()
    t.loc[[d.month == 2 and d.day == 1 for d in t.index], "expected"] *= BUDGET_FACTOR
    t["verdict"] = [colour(e) for e in t["expected"]]
    return t


def colour(expected: float) -> str:
    return "RED" if expected >= RED_FROM else "YELLOW" if expected > FULL_SIZE_UPTO else "GREEN"


def position_size(expected: float) -> float:
    """1.0 on ordinary days, less when a bigger move is likely (to the nearest 5%). Never 0: sitting out rough days did no better than sizing down, and up to 2017 clearly worse."""
    return round(min(1.0, FULL_SIZE_UPTO / expected) * 20) / 20


def assess(day: date, nifty: pd.DataFrame, vix: pd.Series) -> dict | None:
    """The gauge for `day`, from sessions before it. None when there is too little or too old data."""
    n = nifty[[d < day for d in nifty.index]]
    if len(n) < 6 or (day - n.index[-1]).days > 7:
        return None
    rng = ((n["High"] - n["Low"]) / n["Close"].shift(1) * 100).iloc[-5:]
    v = vix[[n.index[-5] <= d < day for d in vix.index]]
    level = float(v.iloc[-1]) if len(v) else None
    avg = float(rng.mean())
    e = float(_expected(pd.Series([level], dtype=float), pd.Series([avg])).iloc[0])
    budget = day.month == 2 and day.day == 1
    if budget:
        e *= BUDGET_FACTOR
    return {"expected_range_pct": round(e, 2), "verdict": colour(e), "position_size": position_size(e), "vix": round(level, 2) if level else None,
            "avg_range_5d_pct": round(avg, 2), "budget_day": budget, "data_until": n.index[-1].isoformat(), "nifty_close": float(n["Close"].iloc[-1])}
