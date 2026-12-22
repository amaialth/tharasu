"""Stock volume breakout ("stocks in play"), PAPER ONLY. The setting research/sip_tune.py chose on 2022-23:

  universe  the 100 NSE stocks with the highest median daily traded value last year
  in play   the first five minutes' volume is at least 3 x its own 14-day average; the 3 highest that day
  entry     first five-minute candle up: buy when price reaches its high; down: sell at its low. Until 15:15
  exit      stop half the 14-day daily ATR from entry, else out at 15:15. No target, no trailing
  size      Rs 1,000 risk, at most Rs 2,00,000 a position

Why paper: positive after costs in 2022-23, 2024-25 and 2026 at 0.03% slippage, negative in 2024-25 at 0.06%, and the check
on other stocks is unfinished. These trades measure the real fills. Never sent to a broker. Off by default. Settings: sip_enabled (0),
sip_risk_rupees, sip_max_notional. Needs volume, which only the Upstox feed provides.
"""

from __future__ import annotations

import json
import threading
from datetime import date, time as dtime, timedelta
from pathlib import Path
from statistics import median

from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.identifiers import InstrumentId

from backend import exit_manager as em
from india_nt import signals as sg, status, volume
from india_nt.eq_orb import EquityIntradayORB, EquityIntradayORBConfig
from india_nt.orb_base import px, store

px.DEFAULTS.update({"sip_enabled": "0", "sip_risk_rupees": "1000", "sip_max_notional": "200000"})
NAME = "StocksInPlay"
RVOL, TOP, ATR_STOP = 3.0, 3, 0.5
OPEN, FIRST_END, PICK_AT, LAST_ENTRY = dtime(9, 15), dtime(9, 20), dtime(9, 20, 10), dtime(15, 15)
DAILY = Path("~/.tradingagents/cache/daily").expanduser()


def top_traded(n: int = 100, year: int | None = None) -> tuple[str, ...]:
    """Last year's n most traded stocks, from research/daily_history.py's cache; the Nifty 100 if there is no cache."""
    year = year or date.today().year - 1
    med = {}
    for p in DAILY.glob("*.json"):
        if p.stem in ("NIFTY50", "NIFTYBEES"):
            continue
        try:
            w = [v[0] * v[1] for d, v in json.loads(p.read_text()) if d[:4] == str(year)]
        except (OSError, ValueError):
            continue
        if len(w) >= 200:
            med[p.stem] = median(w)
    if len(med) >= n:
        return tuple(sorted(med, key=med.get, reverse=True)[:n])
    from backend.scanner import NIFTY_100
    return tuple(s.replace(".NS", "") for s in NIFTY_100)


def baseline(candles) -> tuple[float, float] | None:
    """(average first-five-minute volume, ATR) over the last 14 days of 1-minute candles, or None if there are fewer."""
    days: dict[str, list] = {}
    for c in candles:
        days.setdefault(c[0][:10], []).append(c)
    trs, vols, prev = [], [], None
    for _day, rows in sorted(days.items()):
        hi, lo = max(r[2] for r in rows), min(r[3] for r in rows)
        trs.append(hi - lo if prev is None else max(hi - lo, abs(hi - prev), abs(lo - prev)))
        vols.append(sum(r[5] for r in rows if r[0][11:16] < "09:20"))
        prev = rows[-1][4]
    if len(vols) < 15 or not sum(vols[-14:]):
        return None
    return sum(vols[-14:]) / 14, sum(trs[-14:]) / 14


class StocksInPlayConfig(EquityIntradayORBConfig, frozen=True):
    pass


class StocksInPlay(EquityIntradayORB):
    LABEL = "Volume breakout"

    def on_start(self) -> None:
        store.ensure()
        px.ensure_tables()
        status.STRATS[type(self).__name__] = self
        for k, v in list(status.CLAIMS.items()):
            if v[1] == type(self).__name__:
                del status.CLAIMS[k]
        live = self.config.preload_daily
        symbols = top_traded() if live else self.config.symbols
        self.base: dict[str, tuple[float, float]] = {}       # symbol -> (average first volume, ATR)
        self.picked_day = None
        for sym in symbols:
            iid = InstrumentId.from_str(f"{sym}.NSE")
            if self.cache.instrument(iid) is None:
                continue
            self._st[iid] = self._new_state({"und": sym, "lot": 1})
            self.subscribe_quote_ticks(iid)
            self.subscribe_data(volume.DATA_TYPE, client_id=volume.client_id(), instrument_id=iid)
        self.log.info(f"StocksInPlay: watching {len(self._st)} stocks")
        if live:
            threading.Thread(target=self._load, args=([s["und"] for s in self._st.values()],), daemon=True).start()

    def _load(self, symbols) -> None:
        from india_nt import daily_history as dh, history
        today, failed = date.today(), 0
        for sym in symbols:
            try:
                got = baseline(history.load(dh.equity_key(sym), today - timedelta(days=35), today - timedelta(days=1)))
                if got:
                    self.base[sym] = got
            except Exception:                                 # noqa: BLE001 - one stock's history must not stop the rest
                failed += 1
        self.log.info(f"StocksInPlay: history ready for {len(self.base)} stocks, {failed} failed")

    def on_data(self, data) -> None:
        s = self._st.get(getattr(data, "instrument_id", None))
        if s is not None:
            s["volume"] = data.volume
            if self._now().time() < FIRST_END:               # volume can land after the last quote of the first candle
                s["first_volume"] = data.volume

    # ---- the tick loop: never raises, an exception in a live quote handler kills the node
    def on_quote_tick(self, tick: QuoteTick) -> None:
        try:
            self._tick(tick)
        except Exception as exc:                              # noqa: BLE001
            self.log.error(f"StocksInPlay tick error: {exc!r}")

    def _tick(self, tick: QuoteTick) -> None:
        iid = tick.instrument_id
        s = self._st.get(iid)
        if s is None:
            return
        now = self._now()
        if self.config.force_market_hours and now.weekday() >= 5:
            return
        t, day = now.time(), now.date().isoformat()
        bid, ask = float(tick.bid_price), float(tick.ask_price)
        mid = (bid + ask) / 2
        if self._stuck(iid, s, day):
            return
        if s["day"] != day:
            s.update(day=day, hi=None, lo=None, phase="wait", side=None, stop=None, target=None, db=None, why=None, plan=None,
                     open=None, close=None, first_volume=None, volume=None, want=None)
        if OPEN <= t < FIRST_END:
            if t < dtime(9, 16) and s["open"] is None:          # a node that missed the open has no first candle
                s["open"] = mid
            s["hi"] = mid if s["hi"] is None else max(s["hi"], mid)
            s["lo"] = mid if s["lo"] is None else min(s["lo"], mid)
            s["close"], s["first_volume"] = mid, s.get("volume") or s.get("first_volume")
            return
        if s["phase"] == "in":
            self._manage(iid, s, bid, ask, t)
            return
        if s["phase"] == "closing":
            self._retry_close(iid)
            return
        if t < PICK_AT or t >= LAST_ENTRY:
            return
        if self.picked_day != day:
            self.picked_day = day
            self._pick(day)
        want = s.get("want")
        if s["phase"] != "wait" or want is None or self._claimed_elsewhere(iid):
            return
        side, level, rvol, atr = want
        if (side == 1 and ask >= level) or (side == -1 and bid <= level):
            self._enter(iid, s, side, ask if side == 1 else bid, rvol, atr, day)

    def _pick(self, day: str) -> None:
        ranked = []
        for iid, s in self._st.items():
            base = self.base.get(s["und"])
            if s["day"] != day or not base or not s.get("first_volume") or s.get("open") is None or s["close"] == s["open"]:
                continue
            rvol = s["first_volume"] / base[0]
            if rvol >= RVOL:
                ranked.append((rvol, s["und"], iid, base[1]))
        for rvol, _sym, iid, atr in sorted(ranked, reverse=True)[:TOP]:
            s = self._st[iid]
            side = 1 if s["close"] > s["open"] else -1
            s["want"] = (side, s["hi"] if side == 1 else s["lo"], rvol, atr)
        picked = ", ".join(f"{sym} {rv:.1f}x" for rv, sym, *_ in sorted(ranked, reverse=True)[:TOP]) or "none"
        self.log.info(f"StocksInPlay {day}: {len(ranked)} stocks at {RVOL:g}x volume or more; picked {picked}")

    def _enter(self, iid, s, side: int, ref: float, rvol: float, atr: float, day: str) -> None:
        if px.setting("sip_enabled") != "1":
            return
        if px.verdict_blocks_entries(day):
            s["phase"] = "done"
            return
        dist = ATR_STOP * atr
        word = "BUY" if side == 1 else "SELL"
        plan = sg.Plan(word, ref, ref - side * dist, ref * (1 + side * 0.5), 0.0,       # a target no day reaches: held to 15:15
                       f"{rvol:.1f}x usual volume in the first five minutes; {word.lower()} beyond that candle at {ref:.2f}, "
                       f"stop {dist:.2f} away (half the daily ATR), out at 15:15", s["hi"], s["lo"])
        self._submit(iid, s, OrderSide.BUY if side == 1 else OrderSide.SELL, ref, dist, plan)

    def _units(self, s, entry, rng) -> int:
        by_risk = int(float(px.setting("sip_risk_rupees")) // rng) if rng > 0 else 0
        return max(0, min(by_risk, int(float(px.setting("sip_max_notional")) // entry)))

    def _submit(self, iid, s, side, ref, rng, plan=None) -> None:
        super()._submit(iid, s, side, ref, rng, plan)
        if str(iid) in status.CLAIMS and status.CLAIMS[str(iid)][1] == type(self).__name__:
            # held for this stock, but not counted against the opening-range breakout's three open positions
            status.CLAIMS[str(iid)] = ("sip", type(self).__name__)

    def _exit_rules(self) -> em.ExitRules:
        return em.ExitRules(mode="fixed")

    def _exec(self, *args, **kwargs) -> None:
        return None                                           # paper test: nothing goes to the execution router
