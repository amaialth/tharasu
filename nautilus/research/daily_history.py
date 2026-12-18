"""Download daily candles from Upstox for every NSE stock (series EQ, BE, BZ), for nautilus/research/longterm.py.

Upstox data is for private use only: it is cached under ~/.tradingagents, outside the repository.
One request a second, the pace history.py uses to stay inside the rate limits. Safe to stop and run again.

Run from the repo root:  nautilus/.venv-naut/bin/python nautilus/research/daily_history.py
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from india_nt.data import UA, read_token  # noqa: E402
from india_nt.instruments import instrument_rows  # noqa: E402

OUT = Path("~/.tradingagents/cache/daily").expanduser()
BASE = "https://api.upstox.com/v3/historical-candle"
START, SPLIT, RECENT = "2014-12-01", "2016-12-31", "2017-01-01"     # Upstox gives at most ten years a request


def fetch(key: str, start: str, end: str, token: str) -> list:
    url = f"{BASE}/{urllib.parse.quote(key, safe='')}/days/1/{end}/{start}"
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": UA, "Authorization": f"Bearer {token}"})
    for attempt in range(4):
        time.sleep(1.0)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)["data"]["candles"]
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 3:
                time.sleep(60 * (attempt + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == 3:
                raise
    return []


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    want = {r["trading_symbol"]: r["instrument_key"] for r in instrument_rows()
            if r.get("segment") == "NSE_EQ" and r.get("instrument_type") in ("EQ", "BE", "BZ")
            and (str(r.get("isin", "")).startswith("INE") or r["trading_symbol"] == "NIFTYBEES")}
    want["NIFTY50"] = "NSE_INDEX|Nifty 50"
    token, failed, today = read_token(), [], date.today().isoformat()
    print(f"{len(want)} instruments", flush=True)
    for n, (sym, key) in enumerate(sorted(want.items()), 1):
        path = OUT / f"{sym}.json"
        if path.exists():
            continue
        try:
            rows = fetch(key, RECENT, today, token)
            # only a stock already trading at the start of the recent range can have anything older
            if rows and min(r[0][:10] for r in rows) <= "2017-01-10":
                rows += fetch(key, START, SPLIT, token)
        except Exception as exc:                          # noqa: BLE001 - one bad symbol must not stop the run
            failed.append(f"{sym} {type(exc).__name__} {getattr(exc, 'code', '')}")
            if len(failed) > 100:
                raise SystemExit(f"too many failures, last: {failed[-5:]}")
            continue
        path.write_text(json.dumps(sorted({r[0][:10]: [r[4], r[5]] for r in rows}.items())))
        if n % 250 == 0:
            print(f"{n}/{len(want)}", flush=True)
    print(f"done; {len(failed)} failed {failed[:10]}")


if __name__ == "__main__":
    main()
