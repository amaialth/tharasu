"""Intraday LONG index options (buy a call on an upside opening-range break, a put on a downside break).

One copy runs per index: Nifty, and Bank Nifty (config underlying="BANKNIFTY"; monthly expiries only since NSE dropped
its weekly options in November 2024). Each has its own opening range and one trade a day; the daily loss cap, premium
cap and on/off switch are shared.
Signal: the same opening-range breakout on the index's nearest future as IndexFutORB (range 09:15-09:30 IST, entries to 14:30).
The shared daily-trend and narrow-range filters also apply; when enabled, missing history fails closed.
Instrument: the at-the-money option of the nearest expiry that is at least 2 days away (never expiry-day contracts).
Risk is defined: you can lose the premium paid, never more. Rules (app settings):
  opt_enabled (1), opt_lots (1), opt_stop_pct (30), opt_target_pct (60), opt_max_premium (15000 rupees per trade),
  opt_daily_loss_cap (8000). Skips if the option's bid/ask spread is wider than 8% of the premium.
Exits: premium -stop% or +target%, or 15:15 IST square-off. One trade per day. Orders go to the sandbox venue only.
There is NO historical backtest for this strategy: Upstox history does not cover expired option contracts here.
"""

from __future__ import annotations

import sys
from datetime import datetime, time as dtime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import OptionKind, OrderSide
from nautilus_trader.model.events import PositionClosed, PositionOpened
from nautilus_trader.model.identifiers import InstrumentId, Venue
from nautilus_trader.model.objects import Quantity
from nautilus_trader.trading.config import StrategyConfig
from nautilus_trader.trading.strategy import Strategy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from india_nt import signals as sg                # noqa: E402
from backend import paper_exits as px            # noqa: E402
from india_nt import fno_store as store           # noqa: E402
from india_nt.status import can_fill              # noqa: E402
from backend import exit_manager as em            # noqa: E402
from backend.execution import router as xr        # noqa: E402  (stdlib only; shadow orders, no network)
from backend.execution.orders import OrderIntent  # noqa: E402

px.DEFAULTS.update({"opt_enabled": "1", "opt_lots": "1", "opt_stop_pct": "30", "opt_target_pct": "60",
                    "opt_max_premium": "15000", "opt_daily_loss_cap": "8000"})
IST = ZoneInfo("Asia/Kolkata")
NFO = Venue("NFO")
OR_START, OR_END, ENTRY_END, SQUARE_OFF = dtime(9, 15), dtime(9, 30), dtime(14, 30), dtime(15, 15)
EXTEND_END = dtime(14, 45)
TABLE = "opt_paper_trades"


class IndexOptionsORBConfig(StrategyConfig, frozen=True):
    underlying: str = "NIFTY"
    min_days: float = 2.0
    quote_wait_s: int = 30
    preload_daily: bool = False


class IndexOptionsORB(Strategy):
    OR_END = OR_END          # end of the opening range; opt_or30.OptionsOR30 uses a later one

    def __init__(self, config: IndexOptionsORBConfig):
        super().__init__(config)
        self.sig: InstrumentId | None = None
        self.day = None
        self.hi = self.lo = None
        self.ds = sg.DailyStats()
        self.gate_logged: set[str] = set()
        self.phase = "wait"                 # wait -> await_quote -> pending -> in -> closing -> done
        self.opt: InstrumentId | None = None
        self.opt_side = None
        self.asked_at = None
        self.entry = None
        # Current levels on premium (backend/exit_manager moves them). Not self.stop: that
        # would shadow Strategy.stop(), which #8 fixed.
        self.stop_px = self.target_px = None
        self.exit_pos = None
        self.exit_rules = None
        self.units = 0
        self.opt_kind_up = True
        self.db = None
        self.why = None
        self._last_retry = 0
        self.log_trades: list[tuple] = []

    def on_start(self) -> None:
        from india_nt import status
        # One entry per index; the Live pipeline shows them together (status.py groups names by the part before ":").
        name = type(self).__name__
        key = name if self.config.underlying == "NIFTY" else f"{name}:{self.config.underlying}"
        status.STRATS[key] = self
        store.ensure()
        px.ensure_tables()
        n = store.orphan_open_trades(TABLE)
        if n:
            self.log.warning(f"{n} option trade(s) were open when the node last stopped; marked orphaned")
        now_ns = self.clock.timestamp_ns()
        futs = [i for i in self.cache.instruments(venue=NFO) if getattr(i, "underlying", None) == self.config.underlying
                and type(i).__name__ == "FuturesContract" and i.expiration_ns > now_ns + 3 * 86400 * 10**9]
        if not futs:
            self.log.error("no futures contract for the options signal")
            return
        self.sig = min(futs, key=lambda i: i.expiration_ns).id
        if self.config.preload_daily:
            from india_nt import daily_history as dh
            key = dh.INDEX_KEYS.get(self.config.underlying)
            if key:
                self.ds.load(dh.load_days(key))
        self.subscribe_quote_ticks(self.sig)
        self.log.info(f"options signal on {self.sig}")

    def _now(self) -> datetime:
        return datetime.fromtimestamp(self.clock.timestamp_ns() / 1e9, tz=IST)

    def _utc(self) -> str:
        return self._now().astimezone(timezone.utc).isoformat(timespec="seconds")

    def _cfg(self) -> dict:
        return {"on": px.setting("opt_enabled") == "1", "lots": max(1, int(float(px.setting("opt_lots")))),
                "stop": float(px.setting("opt_stop_pct")) / 100, "target": float(px.setting("opt_target_pct")) / 100,
                "max_prem": float(px.setting("opt_max_premium")), "cap": float(px.setting("opt_daily_loss_cap"))}

    def on_quote_tick(self, tick: QuoteTick) -> None:
        now = self._now()
        if now.weekday() >= 5:
            return
        t, day = now.time(), now.date().isoformat()
        if self._stuck(day):
            return
        if self.day != day:
            self.day, self.hi, self.lo, self.phase, self.opt, self.db, self.why, self.entry = day, None, None, "wait", None, None, None, None
            self.gate_logged.clear()
        bid, ask = float(tick.bid_price), float(tick.ask_price)
        if tick.instrument_id == self.sig:
            try:
                self.ds.update(day, (bid + ask) / 2)
            except Exception:                              # noqa: BLE001 - optional filter context must not break quote handling
                pass
            if OR_START <= t < self.OR_END:
                self.hi = ask if self.hi is None else max(self.hi, ask)
                self.lo = bid if self.lo is None else min(self.lo, bid)
            elif self.phase == "wait" and self.OR_END <= t < ENTRY_END and self.hi and self.lo:
                self._signal(bid, ask, day)
            elif self.phase == "await_quote" and (now - self.asked_at).total_seconds() > self.config.quote_wait_s:
                self.phase = "done"                          # no option quote arrived: give up for the day
                self.log.warning("no option quote after subscribing; skipped")
            return
        if tick.instrument_id != self.opt:
            return
        if self.phase == "await_quote":
            self._enter(bid, ask)
        elif self.phase == "in":
            if t >= SQUARE_OFF:
                self._exit("squareoff")
                return
            # backend/exit_manager on the premium: R is entry minus the first stop.
            pos = self.exit_pos
            why = em.update(pos, bid, em.minutes(now), self.exit_rules, can_extend=t < EXTEND_END)
            if (pos.stop, pos.target) != (self.stop_px, self.target_px):
                stop_moved = pos.stop != self.stop_px
                self.stop_px, self.target_px = pos.stop, pos.target
                if self.db:
                    store.update_levels(self.db, pos.stop, pos.target, TABLE)
                if stop_moved:
                    self._exec("STOP_MODIFY", "SELL", self.units, "SL-M", trigger=pos.stop, reason="stop moved")
            if why:
                self._exit(why)
        elif self.phase == "closing":
            self._retry_exit()

    def _premium_key(self, key: str) -> str:
        return key if self.config.underlying == "NIFTY" else f"{key}_{self.config.underlying.lower()}"

    def _capped(self, day: str, cap: float) -> bool:
        """This rule's daily loss cap. The paper test rule's trades don't count against it."""
        return store.realised_today_ist(day, TABLE, without=store.TEST_RULES) <= -cap

    def _exit_rules(self) -> em.ExitRules:
        return em.ExitRules.from_settings(px.setting_raw)

    def _orb_filters(self) -> dict:
        return {"trend": px.setting("orb_filter_trend") == "1", "narrow": px.setting("orb_filter_narrow") == "1",
                "trend_days": int(float(px.setting("orb_trend_days"))), "narrow_mult": float(px.setting("orb_narrow_mult"))}

    def _signal(self, bid: float, ask: float, day: str) -> None:
        cfg = self._cfg()
        rng = self.hi - self.lo
        if not cfg["on"] or rng <= 0 or rng / self.hi > 0.02 or self._capped(day, cfg["cap"]):
            return
        up = ask > self.hi
        if not up and not bid < self.lo:
            return
        if px.verdict_blocks_entries(day):
            self.phase = "done"
            self.log.warning("breakout skipped: today's verdict is RED and intraday_follow_verdict is on")
            return
        side = "BUY" if up else "SELL"
        try:
            allowed, why = sg.orb_gate(side, self.ds, rng, self._orb_filters())
        except Exception as exc:                            # noqa: BLE001 - a broken filter must refuse the trade
            allowed, why = False, f"filter error {exc!r}"
        if not allowed:
            if side not in self.gate_logged:
                self.gate_logged.add(side)
                self.log.info(f"{self.sig}: {side} breakout skipped by an ORB filter: {why}")
            return
        spot = (bid + ask) / 2
        now_ns = self.clock.timestamp_ns()
        kind = OptionKind.CALL if up else OptionKind.PUT
        self.opt_kind_up = up
        cands = [i for i in self.cache.instruments(venue=NFO) if type(i).__name__ == "OptionContract"
                 and i.underlying == self.config.underlying and i.option_kind == kind
                 and i.expiration_ns > now_ns + self.config.min_days * 86400 * 10**9]
        if not cands:
            self.phase = "done"
            self.log.error("no option contracts loaded")
            return
        exp = min(i.expiration_ns for i in cands)
        pick = min((i for i in cands if i.expiration_ns == exp), key=lambda i: abs(float(i.strike_price) - spot))
        self.opt, self.opt_side, self.phase, self.asked_at = pick.id, OrderSide.BUY, "await_quote", self._now()
        self.subscribe_quote_ticks(pick.id)
        self.log.info(f"{'UP' if up else 'DOWN'} break: looking at {pick.id} (strike {pick.strike_price})")

    def _enter(self, bid: float, ask: float) -> None:
        inst = self.cache.instrument(self.opt)
        units = int(inst.lot_size) * self._cfg()["lots"]
        mid = (bid + ask) / 2
        if not can_fill(self, self.opt, buy=True):
            self.phase = "done"
            self.log.warning(f"skip {self.opt}: no sellers")
            return
        if ask <= 0 or bid <= 0 or (ask - bid) / mid > 0.08 or ask * units > self._cfg()["max_prem"] or ask < 5:
            self.phase = "done"
            self.log.warning(f"skip {self.opt}: bid {bid} ask {ask} (spread or premium rule)")
            return
        self.phase = "pending"
        self.submit_order(self.order_factory.market(instrument_id=self.opt, order_side=OrderSide.BUY, quantity=Quantity.from_int(units)))

    def _exit(self, why: str) -> None:
        self.phase, self.why = "closing", why
        # only this strategy's position: another option rule may hold the same contract
        for pos in self.cache.positions_open(instrument_id=self.opt, strategy_id=self.id):
            self.close_position(pos)

    def _retry_exit(self) -> None:
        """The exit order was refused or only part filled (no buyers): try again while something is open, at most every 2 s."""
        now = self.clock.timestamp_ns()
        if now - self._last_retry < 2_000_000_000 or self.cache.orders_open(instrument_id=self.opt, strategy_id=self.id):
            return
        left = self.cache.positions_open(instrument_id=self.opt, strategy_id=self.id)
        if not left or not can_fill(self, self.opt, buy=False):
            return
        self._last_retry = now
        for pos in left:
            self.close_position(pos)

    def _stuck(self, day: str) -> bool:
        """True while an earlier day's option is still open because nobody was buying it: close it before starting a new day."""
        if self.day in (None, day) or self.phase not in ("in", "closing") or not self.opt \
                or not self.cache.positions_open(instrument_id=self.opt, strategy_id=self.id):
            return False
        if self.phase == "in":
            self.phase, self.why = "closing", "held overnight"
        self._retry_exit()
        return True

    def _exec(self, kind: str, side: str, qty: int, order_type: str = "MARKET", trigger: float | None = None,
              price_hint: float | None = None, reason: str = "") -> None:
        """Mirror this step to the options book's execution mode (backend/execution). Never raises."""
        try:
            lot = int(self.cache.instrument(self.opt).lot_size) if self.opt else 1
            xr.send(OrderIntent(book="options", instrument=str(self.opt), kind=kind, side=side, quantity=int(qty),
                                order_type=order_type, trigger_price=trigger, trade_ref=f"options:{self.db}", reason=reason),
                    self._now(), price_hint=price_hint, lot_size=lot)
        except Exception:                                 # noqa: BLE001
            pass

    def on_position_opened(self, event: PositionOpened) -> None:
        if event.instrument_id != self.opt:
            return
        self.entry = float(event.avg_px_open)
        self.phase = "in"
        cfg = self._cfg()
        units = int(event.quantity)
        stop, target = self.entry * (1 - cfg["stop"]), self.entry * (1 + cfg["target"])
        self.stop_px, self.target_px = stop, target
        self.exit_pos = em.Position(long=True, entry=self.entry, stop=stop, target=target, opened_min=em.minutes(self._now()))
        self.exit_rules = self._exit_rules()
        self.db = store.open_trade(str(event.instrument_id), self.config.underlying, "LONG", units, units // max(1, int(self.cache.instrument(self.opt).lot_size)),
                                   self.entry, stop, target, self._utc(), TABLE)
        try:                                  # context is for later comparison; it must never break a live fill
            up = self.opt_kind_up
            store.set_context(self.db, TABLE, **store.entry_context(
                f"Opening-range breakout on {self.config.underlying}, buy the nearest option ({type(self).__name__})",
                f"{self.config.underlying} broke {'above' if up else 'below'} its 09:15-{self.OR_END:%H:%M} range {self.lo:.2f}-{self.hi:.2f}; "
                f"bought the {'call' if up else 'put'} {event.instrument_id.symbol} at {self.entry:.2f}",
                self.exit_pos, self.exit_rules, self.hi, self.lo, px.verdict_on(self._now().date().isoformat())))
        except Exception:
            pass
        px.record_event(-self.db, str(event.instrument_id.symbol), "opt_open", self.entry,
                        f"BUY {units} units at premium {self.entry:.2f} (cost Rs {self.entry * units:,.0f}), stop {stop:.2f}, target {target:.2f} (paper)")
        self.units = units
        self._exec("ENTRY", "BUY", units, price_hint=self.entry, reason="opening-range breakout, bought the option")
        self._exec("STOP", "SELL", units, "SL-M", trigger=stop, reason="protective stop on premium")

    def on_position_closed(self, event: PositionClosed) -> None:
        if event.instrument_id != self.opt or self.db is None:
            return
        pnl = float(event.realized_pnl.as_decimal())
        exit_px = float(event.avg_px_close) if event.avg_px_close is not None else 0.0
        store.close_trade(self.db, exit_px, self.why or "closed", pnl, 0.0, self._utc(), TABLE,
                          extra=store.exit_summary(getattr(self, "exit_pos", None), exit_px))
        px.record_event(-self.db, str(event.instrument_id.symbol), "opt_close", exit_px,
                        f"sold at {exit_px:.2f} ({self.why}), P&L Rs {pnl:+,.0f} after fees (paper)")
        self.log_trades.append((str(event.instrument_id.symbol), self.why, pnl))
        if (self.why or "closed") not in ("stop", "trailing stop"):      # a stop-out fills the broker stop itself
            self._exec("CANCEL_STOP", "SELL", 0, reason=f"exit: {self.why}")
            self._exec("EXIT", "SELL", self.units, reason=self.why or "closed")
        self.phase, self.db = "done", None

    def on_order_rejected(self, event) -> None:
        if self.phase == "pending":
            self.phase = "done"
            self.log.error(f"order rejected: {event.reason}")
