"""Daily bars for the ORB filters and the gap strategy, built from Upstox 1-minute candles (cached on disk by history.py).
Live only: backtests leave preload_daily off and let the strategy learn its days from the replayed stream instead."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

INDEX_KEYS = {"NIFTY": "NSE_INDEX|Nifty 50", "BANKNIFTY": "NSE_INDEX|Nifty Bank"}      # futures are proxied by the spot index


def aggregate(candles, before: str) -> list[tuple[str, float, float, float, float]]:
    """Oldest-first (ts, o, h, l, c, ...) 1-minute candles -> [(day, o, h, l, c)], leaving out `before` and later days."""
    days: dict[str, list] = {}
    for c in candles:
        day = c[0][:10]
        if day >= before:
            continue
        o, h, l, cl = float(c[1]), float(c[2]), float(c[3]), float(c[4])
        d = days.get(day)
        if d is None:
            days[day] = [o, h, l, cl]
        else:
            d[1], d[2], d[3] = max(d[1], h), min(d[2], l), cl
    return [(day, *v) for day, v in sorted(days.items())]


def session_day(now: datetime | None = None) -> date:
    """The first day that is not finished yet, in Indian time (this computer may be in another time zone): today until 15:30 IST, then tomorrow."""
    now = (now or datetime.now(ZoneInfo("Asia/Kolkata"))).astimezone(ZoneInfo("Asia/Kolkata"))
    return now.date() + timedelta(days=now.time() >= time(15, 30))


def future_key(symbol: str, underlying: str) -> str | None:
    """Upstox key of one futures contract. Its own candles are needed for price levels: it trades well away from the spot index."""
    try:
        from india_nt.instruments_fno import load_index_futures
        return load_index_futures((underlying,), months=3)[symbol][1]
    except Exception:                                   # noqa: BLE001
        return None


def load_days(key: str, today: date | None = None, span: int = 45) -> list:
    """Up to ~30 completed trading days ending yesterday. Returns [] on any failure: the filters then fail closed."""
    try:
        from india_nt import history
        today = today or session_day()
        return aggregate(history.load(key, today - timedelta(days=span), today - timedelta(days=1)), today.isoformat())
    except Exception:                                   # noqa: BLE001 - a missing history must never stop the node starting
        return []


def equity_key(symbol: str) -> str | None:
    try:
        from india_nt.instruments import load_equities
        return load_equities([symbol])[symbol][1]
    except Exception:                                   # noqa: BLE001
        return None
