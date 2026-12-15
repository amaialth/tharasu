"""Historical 1-minute candles from Upstox (read-only token from the app), cached on disk.

Upstox allows about one month of 1-minute data per request, so ranges are fetched month by month.
Candles are [timestamp, open, high, low, close, volume, oi] in IST, newest first.
"""

from __future__ import annotations

import csv
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from india_nt.data import UA, read_token

CACHE = Path("~/.tradingagents/cache/candles").expanduser()
BASE = "https://api.upstox.com/v3/historical-candle"
# Upstox allows 50 requests a second, 500 a minute and 2,000 per 30 minutes, and can suspend accounts that keep exceeding that.
# One request a second is at most 1,800 per 30 minutes, so even a very large backtest stays inside every window.
REQUEST_GAP = 1.0
LIMIT_WAIT = 60.0      # after a 429, wait this long (then 2x, 3x) for the limit window to reset


def _slug(key: str) -> str:
    return key.replace("|", "_").replace(" ", "_")


def _fetch(key: str, start: date, end: date, token: str) -> list[list]:
    url = f"{BASE}/{urllib.parse.quote(key, safe='')}/minutes/1/{end.isoformat()}/{start.isoformat()}"
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": UA, "Authorization": f"Bearer {token}"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)["data"]["candles"]
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 3:
                time.sleep(LIMIT_WAIT * (attempt + 1))
                continue
            raise RuntimeError(f"Upstox candles HTTP {exc.code} for {key} {start}..{end}") from None
    return []


def load(key: str, start: date, end: date) -> list[tuple[str, float, float, float, float, float]]:
    """Oldest-first (ts, o, h, l, c, v) for [start, end]. Cached per instrument; only missing months are fetched."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{_slug(key)}_1m.csv"
    have: dict[str, tuple] = {}
    if path.exists():
        with open(path) as f:
            for row in csv.reader(f):
                have[row[0]] = (row[0], *map(float, row[1:6]))
    cached_days = {k[:10] for k in have}
    token = read_token()
    cur = start
    fetched = False
    while cur <= end:
        stop = min(cur + timedelta(days=27), end)
        need = any((cur + timedelta(days=i)).isoformat() not in cached_days and (cur + timedelta(days=i)).weekday() < 5
                   for i in range((stop - cur).days + 1))
        if need:
            for c in _fetch(key, cur, stop, token):
                have[c[0]] = (c[0], float(c[1]), float(c[2]), float(c[3]), float(c[4]), float(c[5]))
            fetched = True
            time.sleep(REQUEST_GAP)
        cur = stop + timedelta(days=1)
    if fetched:
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            for k in sorted(have):
                w.writerow(have[k])
    return [have[k] for k in sorted(have) if start.isoformat() <= k[:10] <= end.isoformat()]
