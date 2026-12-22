"""Momentum outside the day's usual range, bought as index options. PAPER ONLY (research/options_model.py, "noise").

  band    at each half hour from 10:00 to 14:30: sigma = the average move from the open at that minute over 14 days
          upper = max(open, previous close) x (1 + sigma); lower = min(open, previous close) x (1 - sigma)
  entry   above upper: buy the at-the-money call; below lower: the put
  exit    at a half-hour check once price is back inside the band or across the day's average price; else 15:15
  no premium stop or target (as tested): the most a trade can lose is the premium, capped by noise_max_premium (15000)

Research-only: the options_model replay uses estimated premiums, not historical option quotes. This experimental
strategy is not loaded by the live node. Settings: noise_enabled (0), noise_max_premium,
noise_max_premium_banknifty (30000).
"""

from __future__ import annotations

import threading
from datetime import date, time as dtime, timedelta

from nautilus_trader.model.data import QuoteTick

from backend import exit_manager as em
from backend import paper_exits as px
from india_nt import fno_store as store
from india_nt.opt_orb import TABLE, IndexOptionsORB, IndexOptionsORBConfig

px.DEFAULTS.update({"noise_enabled": "0", "noise_max_premium": "15000", "noise_max_premium_banknifty": "30000"})
CHECKS = tuple(dtime(h, m) for h in range(10, 15) for m in (0, 30) if (h, m) <= (14, 30))


def sigmas(candles) -> dict[str, float]:
    """{"HH:MM": average |close / day's open - 1| over the last 14 days} from 1-minute candles."""
    days: dict[str, list] = {}
    for c in candles:
        days.setdefault(c[0][:10], []).append(c)
    if len(days) < 14:
        return {}
    moves: dict[str, list] = {}
    for _day, rows in sorted(days.items())[-14:]:
        op = rows[0][1]
        for r in rows:
            moves.setdefault(r[0][11:16], []).append(abs(r[4] / op - 1))
    return {t: sum(v) / len(v) for t, v in moves.items()}


class OptionsNoiseConfig(IndexOptionsORBConfig, frozen=True):
    preload_daily: bool = False


class OptionsNoise(IndexOptionsORB):
    def on_start(self) -> None:
        super().on_start()
        self.sigma: dict[str, float] = {}
        self.prev_close = None
        self.open_px, self.total, self.count, self.minute, self.checked, self.want = None, 0.0, 0, None, None, 0
        if self.config.preload_daily and self.sig is not None:
            threading.Thread(target=self._load, daemon=True).start()

    def _load(self) -> None:
        try:
            from india_nt import history
            from india_nt.daily_history import INDEX_KEYS
            from india_nt.instruments_fno import load_index_futures
            today = date.today()
            span = (today - timedelta(days=35), today - timedelta(days=1))
            self.sigma = sigmas(history.load(INDEX_KEYS[self.config.underlying], *span))
            key = load_index_futures((self.config.underlying,), months=1)[self.sig.symbol.value][1]
            self.prev_close = history.load(key, today - timedelta(days=10), span[1])[-1][4]
            self.log.info(f"OptionsNoise ready: {len(self.sigma)} minutes of band history, previous close {self.prev_close}")
        except Exception as exc:                              # noqa: BLE001 - without history the rule just does not trade
            self.log.error(f"OptionsNoise history failed: {exc!r}")

    def _cfg(self) -> dict:
        return {"on": px.setting("noise_enabled") == "1", "lots": 1, "stop": 0.99, "target": 9.0,
                "max_prem": float(px.setting(self._premium_key("noise_max_premium"))), "cap": 0.0}

    def _exit_rules(self) -> em.ExitRules:
        return em.ExitRules(mode="fixed")

    def _exec(self, *args, **kwargs) -> None:
        return None                                           # paper test: nothing goes to the execution router

    def on_quote_tick(self, tick: QuoteTick) -> None:
        try:
            self._tick(tick)
        except Exception as exc:                              # noqa: BLE001 - never raise in a live quote handler
            self.log.error(f"OptionsNoise tick error: {exc!r}")

    def _tick(self, tick: QuoteTick) -> None:
        now = self._now()
        if now.weekday() >= 5:
            return
        t, day = now.time(), now.date().isoformat()
        if self._stuck(day):
            return
        if self.day != day:
            self.day, self.phase, self.opt, self.db, self.why, self.entry = day, "wait", None, None, None, None
            self.open_px, self.total, self.count, self.minute, self.checked, self.want = None, 0.0, 0, None, None, 0
        bid, ask = float(tick.bid_price), float(tick.ask_price)
        if tick.instrument_id == self.sig:
            self._signal_tick((bid + ask) / 2, t, day)
        elif tick.instrument_id == self.opt:
            if self.phase == "await_quote":
                self._enter(bid, ask)
                if self.phase == "done":                      # refused on spread or premium: try again at a later check
                    self.phase, self.opt = "wait", None
            elif self.phase == "in" and t >= dtime(15, 15):
                self._exit("squareoff")
            elif self.phase == "closing":
                self._retry_exit()

    def _signal_tick(self, price: float, t: dtime, day: str) -> None:
        if t < dtime(9, 15):
            return
        if self.open_px is None:
            if t >= dtime(9, 16):                             # missed the open: no band today
                return
            self.open_px = price
        minute = (t.hour, t.minute)
        if minute != self.minute:                             # one sample a minute for the day's average price
            self.minute, self.total, self.count = minute, self.total + price, self.count + 1
        if self.phase == "await_quote" and (self._now() - self.asked_at).total_seconds() > self.config.quote_wait_s:
            self.phase, self.opt = "wait", None
        at = dtime(t.hour, t.minute)
        if at not in CHECKS or self.checked == at or not self.prev_close:
            return
        self.checked = at
        sigma = self.sigma.get(f"{at:%H:%M}")
        if sigma is None:
            return
        upper = max(self.open_px, self.prev_close) * (1 + sigma)
        lower = min(self.open_px, self.prev_close) * (1 - sigma)
        mean = self.total / self.count
        if self.phase == "in":
            edge = max(upper, mean) if self.want > 0 else min(lower, mean)
            if (price - edge) * self.want < 0:
                self._exit("back inside the band")
            return
        want = 1 if price > upper else -1 if price < lower else 0
        if self.phase != "wait" or not want or not self._cfg()["on"] or px.verdict_blocks_entries(day):
            return
        self.want, self.lo, self.hi = want, lower, upper
        self._buy(price, want)

    def _buy(self, spot: float, want: int) -> None:
        """Pick the at-the-money call or put and wait for its quote (as IndexOptionsORB does)."""
        from nautilus_trader.model.enums import OptionKind
        from india_nt.opt_orb import NFO
        now_ns = self.clock.timestamp_ns()
        kind = OptionKind.CALL if want > 0 else OptionKind.PUT
        self.opt_kind_up = want > 0
        cands = [i for i in self.cache.instruments(venue=NFO) if type(i).__name__ == "OptionContract"
                 and i.underlying == self.config.underlying and i.option_kind == kind
                 and i.expiration_ns > now_ns + self.config.min_days * 86400 * 10**9]
        if not cands:
            self.log.error("OptionsNoise: no option contracts loaded")
            return
        exp = min(i.expiration_ns for i in cands)
        pick = min((i for i in cands if i.expiration_ns == exp), key=lambda i: abs(float(i.strike_price) - spot))
        self.opt, self.phase, self.asked_at = pick.id, "await_quote", self._now()
        self.subscribe_quote_ticks(pick.id)

    def on_position_opened(self, event) -> None:
        super().on_position_opened(event)
        if self.db and event.instrument_id == self.opt:
            side = "above" if self.want > 0 else "below"
            store.set_context(self.db, TABLE, setup=(f"{self.config.underlying} {side} its usual range for this time of day "
                                                     f"({self.lo:.0f}-{self.hi:.0f}); bought {event.instrument_id.symbol} at {self.entry:.2f}"))

    def on_position_closed(self, event) -> None:
        super().on_position_closed(event)
        if event.instrument_id == self.opt and self.db is None:
            self.phase, self.opt = "wait", None               # the rule can trade again at a later check
