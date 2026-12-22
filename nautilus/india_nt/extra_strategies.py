"""Three more intraday equity strategies, PAPER ONLY, on the same machinery as the opening-range breakout (orb_base):
sizing, exits (backend/exit_manager), trade context, the daily loss cap and the shadow-order mirror are all shared.

  GapStrategy          overnight gap: "follow" (gap-and-go after the opening range breaks) or "fade" (gap loses its open).
  TrendCrossStrategy   5-minute EMA(9)/EMA(21) cross with an ATR stop.
  VwapPullbackStrategy trend day (mostly one side of VWAP) with VWAP sloping that way: enter on a touch of VWAP.

Rules and numbers live in signals.py and in the app settings (gap_*, trend_*, vwap_*); all three are OFF until switched on in Paper >
Intraday. They trade the same stocks and write to the same table as EquityIntradayORB, so a stock is held by one strategy at a time
(status.CLAIMS): the sandbox venue nets positions per instrument across strategies. Entries to 14:30, squared off at 15:15.
There is no volume-surge filter anywhere: the live quote stream has no volume. VWAP uses the separate VolumeUpdate stream
(volume.py), which only the Upstox feed provides.
"""

from __future__ import annotations

from datetime import datetime, time as dtime

from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import OrderSide

from india_nt import signals as sg, volume
from india_nt.eq_orb import EquityIntradayORB, EquityIntradayORBConfig
from india_nt.orb_base import ENTRY_END, OR_END, OR_START, px, store

MAX_RISK_PCT = 0.03          # a plan whose stop is further than 3% from the entry is refused as a data error


class GapStrategyConfig(EquityIntradayORBConfig, frozen=True):
    pass


class TrendCrossStrategyConfig(EquityIntradayORBConfig, frozen=True):
    pass


class VwapPullbackStrategyConfig(EquityIntradayORBConfig, frozen=True):
    pass


class SignalBase(EquityIntradayORB):
    """Shared tick loop for plan-based strategies. Subclasses give _observe (update trackers) and _plan (decide)."""

    PREFIX = ""                               # settings prefix: gap_, trend_, vwap_
    ENTRY_FROM = dtime(9, 30)
    LABEL = "Intraday strategy"

    # ---- settings
    def _own(self) -> dict:
        return {"on": px.setting(f"{self.PREFIX}enabled") == "1", "rr": float(px.setting(f"{self.PREFIX}rr"))}

    def _new_day(self, s: dict) -> None:
        """Hook: reset per-day trackers."""

    def _observe(self, s: dict, now: datetime, t: dtime, mid: float, bid: float, ask: float) -> None:
        """Hook: feed trackers on every tick."""

    def _plan(self, iid, s: dict, bid: float, ask: float, t: dtime, cfg: dict) -> "sg.Plan | None":
        raise NotImplementedError

    # ---- the tick loop (never raises: an exception in a live quote handler kills the node and its in-memory positions)
    def on_quote_tick(self, tick: QuoteTick) -> None:
        try:
            self._tick(tick)
        except Exception as exc:                                  # noqa: BLE001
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
        s["mid"] = mid
        s["ds"].update(day, mid)
        if self._stuck(iid, s, day):
            return
        if s["day"] != day:
            s.update(day=day, hi=None, lo=None, phase="wait", side=None, stop=None, target=None, db=None, why=None, plan=None,
                     gate_logged=set(), open_ok=t < dtime(9, 20))
            self._new_day(s)
        if OR_START <= t < OR_END:                                # the 09:15-09:30 range, for strategies that use it
            s["hi"] = ask if s["hi"] is None else max(s["hi"], ask)
            s["lo"] = bid if s["lo"] is None else min(s["lo"], bid)
        self._observe(s, now, t, mid, bid, ask)
        if s["phase"] == "in":
            self._manage(iid, s, bid, ask, t)
        elif s["phase"] == "closing":
            self._retry_close(iid)
        elif s["phase"] == "wait" and self.ENTRY_FROM <= t < ENTRY_END:
            self._consider(iid, s, bid, ask, t, day)

    def _consider(self, iid, s: dict, bid: float, ask: float, t: dtime, day: str) -> None:
        eq, own = self._settings(), self._own()
        if (not own["on"] or not eq["on"] or self._open_count() >= self._max_open()
                or store.realised_today_ist(day, self.TABLE, without=store.TEST_RULES) <= -eq["cap"] or self._claimed_elsewhere(iid)):
            return
        plan = self._plan(iid, s, bid, ask, t, own)
        if plan is None:
            return
        risk = abs(plan.ref - plan.stop)
        if risk <= 0 or risk / plan.ref > MAX_RISK_PCT:
            return
        if px.verdict_blocks_entries(day):
            s["phase"] = "done"
            self.log.warning(f"{iid}: {type(self).__name__} signal skipped, today's verdict is RED and intraday_follow_verdict is on")
            return
        self._submit(iid, s, OrderSide.BUY if plan.side == "BUY" else OrderSide.SELL, plan.ref, risk, plan)


class GapStrategy(SignalBase):
    PREFIX, LABEL = "gap_", "Gap"

    def _own(self) -> dict:
        d = super()._own()
        d.update(mode=px.setting("gap_mode"), min_gap=float(px.setting("gap_min")), max_gap=float(px.setting("gap_max")),
                 fade_min=float(px.setting("gap_fade_min")))
        return d

    def _plan(self, iid, s, bid, ask, t, cfg):
        ds = s["ds"]
        gap = sg.gap_pct(ds.o, ds.prev_close)
        if not s.get("open_ok") or gap is None or not s["hi"] or not s["lo"]:
            return None                                           # no prior close, or the node missed the open: no gap to trade
        return sg.gap_plan(cfg["mode"], gap, ds.o, ds.prev_close, s["hi"], s["lo"], bid, ask, cfg)


class TrendCrossStrategy(SignalBase):
    PREFIX, LABEL = "trend_", "EMA trend"
    ENTRY_FROM = dtime(9, 45)

    def _own(self) -> dict:
        d = super()._own()
        d.update(fast=int(float(px.setting("trend_fast"))), slow=int(float(px.setting("trend_slow"))), atr_mult=float(px.setting("trend_atr_mult")))
        return d

    def _new_day(self, s):
        o = self._own()
        s["ct"], s["sig"] = sg.CrossTrend(o["fast"], o["slow"], 14, 5), None

    def _observe(self, s, now, t, mid, bid, ask):
        if s.get("ct") is None:
            self._new_day(s)
        sig = s["ct"].update(now.timestamp(), mid)
        if sig is not None:
            s["sig"] = sig

    def _plan(self, iid, s, bid, ask, t, cfg):
        sig, s["sig"] = s.get("sig"), None
        return sg.cross_plan(sig, bid, ask, cfg) if sig else None


class VwapPullbackStrategy(SignalBase):
    PREFIX, LABEL = "vwap_", "VWAP pullback"
    ENTRY_FROM = dtime(10, 0)
    MIN_BARS = 6                      # 30 minutes of 5-minute bars before "which side of VWAP has it lived on" means anything
    SLOPE_SECONDS = 15 * 60

    def _own(self) -> dict:
        d = super()._own()
        d.update(touch_pct=float(px.setting("vwap_touch_pct")), min_above=float(px.setting("vwap_min_above")),
                 atr_mult=float(px.setting("vwap_atr_mult")))
        return d

    def on_start(self) -> None:
        super().on_start()
        self.subscribe_data(volume.DATA_TYPE, client_id=volume.client_id())

    def _new_day(self, s):
        s.update(vw=sg.Vwap(), vw_hist=[], vct=sg.CrossTrend(9, 21, 14, 5), above=0, bars=0)

    def on_data(self, data) -> None:
        try:
            if not isinstance(data, volume.VolumeUpdate):
                return
            s = self._st.get(data.instrument_id)
            if s is None or s.get("vw") is None or not s.get("mid"):
                return
            vw, now = s["vw"], self._now()
            if vw._last is None and now.time() > dtime(9, 20):
                vw.baseline(data.volume)                          # joined mid-session: do not price the volume already traded
            else:
                vw.update(s["mid"], data.volume)
            if vw.value:
                s["vw_hist"].append((now.timestamp(), vw.value))
                del s["vw_hist"][:-400]
        except Exception as exc:                                  # noqa: BLE001
            self.log.error(f"VwapPullbackStrategy volume error: {exc!r}")

    def _observe(self, s, now, t, mid, bid, ask):
        if s.get("vw") is None:
            self._new_day(s)
        ct, before = s["vct"], s["vct"].count
        ct.update(now.timestamp(), mid)                           # only its 5-minute bars and ATR are used here, not its signals
        if ct.count > before and s["vw"].value:
            s["bars"] += 1
            s["above"] += 1 if ct.prev_close > s["vw"].value else 0

    def _plan(self, iid, s, bid, ask, t, cfg):
        vw, hist, ct = s.get("vw"), s.get("vw_hist") or [], s.get("vct")
        if vw is None or vw.value is None or ct is None or not ct.atr or s["bars"] < self.MIN_BARS:
            return None
        now_ts = self._now().timestamp()
        old = next((v for ts, v in hist if ts >= now_ts - self.SLOPE_SECONDS), None)
        if old is None or now_ts - hist[0][0] < self.SLOPE_SECONDS:
            return None
        slope = (vw.value - old) / old * 100
        share = s["above"] / s["bars"]
        bias, pct = (1, share) if share >= 0.5 else (-1, 1 - share)
        return sg.vwap_plan(bias, vw.value, slope, pct, bid, ask, ct.atr, cfg)
