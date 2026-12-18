"""Backtest the live NIFTY and BANKNIFTY option ORB with MODELLED option prices.

Expired option quotes are unavailable in the configured data, so premiums are Black-Scholes estimates from each index's
spot path and trailing 20-session realized volatility. They are not historical traded prices or implied volatility.
The daily-trend and narrow-range gates match the live settings. Results compare both gates on and off across 2022-23,
2024-25, and 2026. Current lot sizes are used for every year.

Costs include estimated STT, exchange fees, stamp duty, brokerage, GST, and 0.25% spread per side. Expiry is modelled
as Thursday through August 2025 and Tuesday thereafter, moved back to the prior trading day on holidays. A minute that
touches both stop and target is resolved against the trade.

Run from nautilus/:  .venv-naut/bin/python -m research.options_model
"""
from __future__ import annotations

import math
import sys
import statistics
from bisect import bisect_left
from datetime import date, datetime, time as T, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend import exit_manager as em
from india_nt import history
from india_nt import signals as sg
from research import index_holdout as ih, orb_enhance as oe

LOTS = {"NIFTY": 65, "BANKNIFTY": 30}
STRIKE_STEPS = {"NIFTY": 50, "BANKNIFTY": 100}
INDEX_KEYS = {"NIFTY": "NSE_INDEX|Nifty 50", "BANKNIFTY": "NSE_INDEX|Nifty Bank"}
SPREAD, STOP, TARGET, MAX_PREMIUM = 0.0025, 0.30, 0.60, 15000
FILTERS = {"trend": True, "narrow": True, "trend_days": 10, "narrow_mult": 0.4}
history.CACHE = ih.history.CACHE


def candles(name):
    d = pd.read_csv(history.CACHE / f"{history._slug(name)}_1m.csv", header=None, names=["ts", "o", "h", "l", "c", "v"], usecols=range(6))
    d["ts"] = pd.to_datetime(d.ts, utc=True).dt.tz_convert("Asia/Kolkata")
    return d.set_index("ts").sort_index()


def expiries(trading_days: list[date]) -> list[date]:
    out, d = [], trading_days[0]
    while d <= trading_days[-1] + timedelta(days=21):
        if d.weekday() == (3 if d < date(2025, 9, 1) else 1):
            e = d
            while e <= trading_days[-1] and e not in set(trading_days):
                e -= timedelta(days=1)
            out.append(e)
        d += timedelta(days=1)
    return out


def price(spot, strike, years, vol, call, rate=0.065):
    n = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))          # noqa: E731
    sq = vol * math.sqrt(max(years, 1e-6))
    d1 = (math.log(spot / strike) + (rate + vol * vol / 2) * years) / sq
    c = spot * n(d1) - strike * math.exp(-rate * years) * n(d1 - sq)
    return c if call else c - spot + strike * math.exp(-rate * years)


def net(entry, exit_, lot=65, gross_only=False):
    gross = (exit_ - entry) * lot
    if gross_only:
        return gross
    exch = (entry + exit_) * lot * 0.00035
    cost = exit_ * lot * 0.0015 + exch + entry * lot * 0.00003 + 40 + 0.18 * (40 + exch) + SPREAD * (entry + exit_) * lot
    return gross - cost


class Option:
    def __init__(self, ts, spot, side, vol, exps, strike_step=50):
        d = ts.date()
        self.expiry = exps[bisect_left(exps, d + timedelta(days=2))]
        self.end = datetime.combine(self.expiry, T(15, 30), tzinfo=ts.tzinfo)
        self.strike, self.call, self.vol = round(spot / strike_step) * strike_step, side == 1, vol

    def at(self, ts, spot):
        return price(spot, self.strike, (self.end - ts).total_seconds() / 86400 / 365, self.vol, self.call)


def daily_context(days):
    completed, out = [], {}
    for d, day, *_ in days:
        stats = sg.DailyStats()
        stats.load(completed)
        out[d] = stats
        completed.append((d.isoformat(), float(day.o.iloc[0]), float(day.h.max()), float(day.l.min()), float(day.c.iloc[-1])))
    return out


def realized_vols(days, window=20):
    """Annualized close-to-close volatility using only the preceding sessions."""
    closes, out = [], {}
    for d, day, *_ in days:
        returns = [math.log(closes[i] / closes[i - 1]) for i in range(max(1, len(closes) - window), len(closes))]
        out[d] = statistics.stdev(returns) * math.sqrt(252) if len(returns) >= window else None
        closes.append(float(day.c.iloc[-1]))
    return out


def breakout(day, or_end, vol, exps, mode, daily_stats=None, use_filters=False, lot=65, strike_step=50):
    """(entry premium, exit premium) or None."""
    opening = day[day.index.time < or_end]
    if opening.empty:
        return None
    hi, lo = opening.h.max(), opening.l.min()
    if hi <= lo or (hi - lo) / hi > 0.02:
        return None
    rest = day[(day.index.time >= or_end) & (day.index.time < T(14, 30))]
    broke = rest[(rest.h > hi) | (rest.l < lo)]
    if broke.empty:
        return None
    ts, bar = broke.index[0], broke.iloc[0]
    side = 1 if bar.h > hi else -1
    if use_filters:
        allowed, _why = sg.orb_gate("BUY" if side > 0 else "SELL", daily_stats or sg.DailyStats(), hi - lo, FILTERS)
        if not allowed:
            return None
    level = max(hi, bar.o) if side == 1 else min(lo, bar.o)
    opt = Option(ts, level, side, vol, exps, strike_step)
    entry = opt.at(ts, level)
    if entry * lot > MAX_PREMIUM or entry < 5:
        return None
    stop, target = entry * (1 - STOP), entry * (1 + TARGET)
    rules = em.ExitRules.from_settings(lambda _k: None)
    pos = em.Position(long=True, entry=entry, stop=stop, target=target, opened_min=em.minutes(ts))
    last = entry
    for t, b in day[day.index > ts].iterrows():
        if t.time() >= T(15, 15):
            return entry, opt.at(t, b.o)
        worst, best = (b.l, b.h) if side == 1 else (b.h, b.l)
        low, high, last = opt.at(t, worst), opt.at(t, best), opt.at(t, b.c)
        if mode == "adaptive":
            for p in (low, high, last):                           # the unfavourable extreme first
                if em.update(pos, p, em.minutes(t), rules, can_extend=t.time() < T(14, 45)):
                    return entry, p
        else:
            if low <= stop:
                return entry, min(stop, opt.at(t, b.o))
            if mode == "fixed" and high >= target:
                return entry, target
    return entry, last


def main():
    periods = {"2022-23": (2022, 2023), "2024-25": (2024, 2025), "2026": (2026, 2026)}
    for symbol, key in INDEX_KEYS.items():
        days = oe.days_of(candles(key))
        dates = [d for d, *_ in days]
        vols, contexts, exps = realized_vols(days), daily_context(days), expiries(dates)
        print(f"\n{symbol}: {len(days)} sessions, {dates[0]} to {dates[-1]}", flush=True)
        for enabled in (False, True):
            for label, (first, last) in periods.items():
                trades = []
                for d, day, *_ in days:
                    if not first <= d.year <= last or not vols[d]:
                        continue
                    result = breakout(day, T(9, 30), vols[d], exps, "adaptive",
                                      daily_stats=contexts[d], use_filters=enabled,
                                      lot=LOTS[symbol], strike_step=STRIKE_STEPS[symbol])
                    if result:
                        trades.append((d, *result))
                returns = [net(entry, exit_, LOTS[symbol]) for _d, entry, exit_ in trades]
                gains = sum(value for value in returns if value > 0)
                losses = -sum(value for value in returns if value < 0)
                gross = sum(net(entry, exit_, LOTS[symbol], gross_only=True)
                            for _d, entry, exit_ in trades)
                print(
                    f"  filters={'on' if enabled else 'off':3s} {label}: "
                    f"n={len(trades):4d} win={sum(value > 0 for value in returns) / len(returns) if returns else 0:.1%} "
                    f"pf={gains / losses if losses else 0:.2f} net={sum(returns):+,.0f} gross={gross:+,.0f}",
                    flush=True,
                )


if __name__ == "__main__":
    main()
