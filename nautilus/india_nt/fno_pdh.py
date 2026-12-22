"""Failed breakout of yesterday's high or low on index futures, PAPER ONLY. Switched on per index (pdhf_nifty, pdhf_banknifty).

Rule (fixed before it was tested; see docs/strategy-comparison-2026-12-21.md):
  * Yesterday's high (PDH) and low (PDL) come from the daily history. Between 09:30 and 13:30 IST the first 1-minute close beyond
    PDH or PDL starts an excursion. Only the first excursion of the day is watched.
  * If a 1-minute close comes back inside yesterday's range within the window (Bank Nifty 30 minutes, Nifty 15), trade the reversal: SELL after a failed break
    above PDH, BUY after a failed break below PDL. Entry on that quote.
  * Stop = the excursion's extreme, but never further than the cap (Bank Nifty 0.3, Nifty 0.4) x the 14-day ATR from the entry, and the distance must be more
    than 0.05 x ATR. Target 3R on Bank Nifty, 2R on Nifty. Square-off 15:15.
    The stop and target stay fixed whatever exit_mode says, because that is what was backtested.
  * Yesterday's range comes from the contract's own candles, not the spot index: the two are often 50-300 points apart.
  * One trade per instrument per day. No daily history, or a missing or half-seen yesterday, means no trade.

Backtest on 1-minute candles (spot as a proxy, the app's own fee rates), Bank Nifty: 2022-24 profit factor 1.40 over 250 trades,
2025-26 1.03 over 153. Nifty: 1.38, then 0.75. That is thin evidence, so this runs as a forward paper test only.

App settings: pdhf_nifty and pdhf_banknifty (each 0 until switched on in Paper > Intraday), fno_lots, fno_daily_loss_cap.
"""

from __future__ import annotations

from datetime import date, timedelta

from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import OrderSide

from backend import exit_manager as em
from india_nt import daily_history as dh
from india_nt import fno_store as store
from india_nt import signals as sg
from india_nt.fno_orb import IndexFutORB, IndexFutORBConfig
from india_nt.orb_base import SQUARE_OFF, px

M = lambda h, m: h * 60 + m                          # noqa: E731
START, NO_NEW_EXCURSION = M(9, 30), M(13, 30)
MIN_ATR = 0.05
# (minutes to come back inside, stop cap x ATR, reward:risk). Chosen on 2022-24 and checked on 2025-26: research/index_setup_choice.py
PARAMS = {"BANKNIFTY": (30, 0.3, 3.0), "NIFTY": (15, 0.4, 2.0)}


def _holidays() -> set:
    try:
        from tradingagents.utils.market_calendar import NSE_HOLIDAYS
        return {h if isinstance(h, date) else date.fromisoformat(str(h)) for h in NSE_HOLIDAYS}
    except Exception:                                        # noqa: BLE001 - without the list, the day after a holiday is skipped
        return set()


HOLIDAYS = _holidays()


class IndexFutPdhFailConfig(IndexFutORBConfig, frozen=True):
    underlyings: tuple[str, ...] = ("NIFTY", "BANKNIFTY")


def decide(pdh: float, pdl: float, atr: float, exc: dict | None, minute: int, close: float, m_hi: float, m_lo: float,
           bid: float, ask: float, params: tuple[int, float, float] = PARAMS["NIFTY"]) -> tuple[dict | None, sg.Plan | None, str | None]:
    """One finished 1-minute candle in, (excursion state, plan, reason to give up) out. Pure, so it is unit-tested directly.

    exc is None before an excursion, else {"up": bool, "start": minute, "ext": extreme so far}."""
    window, cap, rr = params
    if exc is None:
        if START <= minute < NO_NEW_EXCURSION and (close > pdh or close < pdl):
            up = close > pdh
            return {"up": up, "start": minute, "ext": m_hi if up else m_lo}, None, None
        return None, None, None
    exc = dict(exc, ext=max(exc["ext"], m_hi) if exc["up"] else min(exc["ext"], m_lo))
    if minute - exc["start"] > window:
        return exc, None, f"no close back inside yesterday's range within {window} minutes"
    if (exc["up"] and close < pdh) or (not exc["up"] and close > pdl):
        ref = bid if exc["up"] else ask
        risk = min(abs(exc["ext"] - ref), cap * atr)
        if risk <= MIN_ATR * atr:
            return exc, None, f"stop distance {risk:.2f} is under {MIN_ATR} x ATR ({MIN_ATR * atr:.2f})"
        side, stop = ("SELL", ref + risk) if exc["up"] else ("BUY", ref - risk)
        word = "above PDH" if exc["up"] else "below PDL"
        setup = (f"Closed {word} ({pdh:.2f} / {pdl:.2f}) then back inside within {minute - exc['start']} min: fade it; "
                 f"stop {risk:.2f} away (extreme {exc['ext']:.2f}, capped at {cap} x ATR {atr:.2f}), target {rr:g}R")
        return exc, sg.Plan(side, ref, stop, None, rr, setup, pdh, pdl), None
    return exc, None, None


class IndexFutPdhFail(IndexFutORB):
    LABEL = "PDH/PDL failed breakout"
    SWITCH = "pdhf"                                         # settings prefix: pdhf_nifty, pdhf_banknifty
    SEEN_FROM = START                                       # first tick later than this: the pattern may have started unseen

    def _exit_rules(self) -> em.ExitRules:
        return em.ExitRules(mode="fixed")

    def _preload(self, inst, s: dict) -> None:
        if getattr(self.config, "preload_daily", False):
            key = dh.future_key(inst.id.symbol.value, s.get("und", ""))
            if key:
                s["ds"].load(dh.load_days(key))
                s["loaded"] = {d[0] for d in s["ds"].days}
            last = s["ds"].days[-1] if s["ds"].days else None
            self.log.info(f"{inst.id}: last full day loaded {last[0]}: high {last[2]:.2f}, low {last[3]:.2f}" if last else f"{inst.id}: no daily history")

    def _settings(self) -> dict:
        base = super()._settings()
        base["on"] = True                                    # the switch is per index, checked for each instrument in _blocked
        return base

    def on_quote_tick(self, tick: QuoteTick) -> None:
        try:                                                # an exception here would stop the whole node and lose open positions
            self._tick(tick)
        except Exception as exc:                            # noqa: BLE001
            self.log.error(f"{type(self).__name__} tick error: {exc!r}")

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
        s["ds"].update(day, mid)
        if self._stuck(iid, s, day):
            return
        if s["day"] != day:
            if s["day"] is not None and (s.get("pf") or {}).get("from", 9999) > M(9, 16):
                s["half_seen"] = s["day"]                    # joined that day late: its high and low from the stream are incomplete
            s.update(day=day, hi=None, lo=None, phase="wait", side=None, stop=None, target=None, db=None, why=None, plan=None,
                     gate_logged=set(), pf=None)
        if s["phase"] == "in":
            self._manage(iid, s, bid, ask, t)
            return
        if s["phase"] == "closing":
            self._retry_close(iid)
            return
        if s["phase"] != "wait" or t >= SQUARE_OFF:
            return
        minute = now.hour * 60 + now.minute
        pf = s.get("pf")
        if pf is None:
            pf = s["pf"] = {"min": minute, "hi": mid, "lo": mid, "last": mid, "exc": None, "from": minute}
        if minute != pf["min"]:                              # the previous minute has just finished
            self._candle(iid, s, pf, bid, ask)
            pf.update({"min": minute, "hi": mid, "lo": mid})
        pf["hi"], pf["lo"], pf["last"] = max(pf["hi"], mid), min(pf["lo"], mid), mid

    def _yesterday(self, s: dict, day: str):
        """(high, low, atr) from the completed days before today, or None. The preload can include today's partial bar, so skip it."""
        ds = s["ds"]
        done = [d for d in ds.days if d[0] < day]
        atr = ds.atr()
        if not done or atr is None or atr <= 0 or (done[-1][0] == s.get("half_seen") and done[-1][0] not in s.get("loaded", ())):
            return None
        d = date.fromisoformat(done[-1][0]) + timedelta(days=1)
        while d < date.fromisoformat(day):                   # a trading day is missing (dead feed): this is not yesterday's range
            if d.weekday() < 5 and d not in HOLIDAYS:
                return None
            d += timedelta(days=1)
        return done[-1][2], done[-1][3], atr

    def _signal(self, s: dict, pf: dict, bid: float, ask: float) -> "tuple[sg.Plan | None, str | None]":
        """(plan, reason the day is over) for the 1-minute candle that just finished."""
        y = self._yesterday(s, s["day"])
        if y is None:
            return None, "no complete daily history for yesterday's range"
        pf["exc"], plan, why = decide(y[0], y[1], y[2], pf["exc"], pf["min"], pf["last"], pf["hi"], pf["lo"], bid, ask, PARAMS[s["und"]])
        return plan, why

    def _candle(self, iid, s: dict, pf: dict, bid: float, ask: float) -> None:
        """Always follow the pattern, and only then ask whether we may trade it. Pausing the watch while another book holds the
        contract would make a later break look like the day's first."""
        if pf["from"] > self.SEEN_FROM:
            s["phase"] = "done"
            self.log.info(f"{iid}: {self.LABEL}: the node missed the start of the pattern; no trade today")
            return
        plan, why = self._signal(s, pf, bid, ask)
        if plan is not None:
            why = self._blocked(iid, s)
            if why is None:
                self._submit(iid, s, OrderSide.BUY if plan.side == "BUY" else OrderSide.SELL, plan.ref, abs(plan.ref - plan.stop), plan)
                return
            why = f"{plan.side} signal skipped: {why}"
        if why:
            s["phase"] = "done"
            self.log.info(f"{iid}: {self.LABEL}: {why}")

    def _blocked(self, iid, s: dict) -> str | None:
        day = s["day"]
        if px.setting(f"{self.SWITCH}_{str(s.get('und', '')).lower()}") != "1":
            return "switched off for this index"
        if self._claimed_elsewhere(iid):
            return "another strategy holds this contract"
        if self._open_count() >= self._max_open():
            return "too many open trades"
        if store.realised_today_ist(day, self.TABLE, without=store.TEST_RULES) <= -self._settings()["cap"]:
            return "daily loss cap reached"
        if px.verdict_blocks_entries(day):
            return "today's verdict is RED and intraday_follow_verdict is on"
        return None
