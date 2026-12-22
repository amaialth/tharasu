"""Opening-range-breakout base for intraday PAPER strategies (index futures, equities).

Shared rules (numbers come from app settings, see subclasses):
  * Opening range = high/low of 09:15-09:30 IST. Entries only 09:30-14:30 IST.
  * Buy when the ask breaks above the range high, sell when the bid breaks below the range low.
  * Stop at the opposite side of the range. Target at rr x range. One trade per instrument per day.
  * Everything is squared off at 15:15 IST. A daily loss cap (after fees) stops new entries.
Orders go to Nautilus's sandbox venue: simulated fills against live quotes, never to a broker.
This is a plain baseline to exercise the whole path, not a claim of edge.
"""

from __future__ import annotations

import sys
from datetime import datetime, time as dtime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.events import PositionClosed, PositionOpened
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.model.objects import Quantity
from nautilus_trader.trading.strategy import Strategy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend import paper_exits as px
from backend import exit_manager as em              # noqa: E402  (stdlib only)
from india_nt import fno_store as store           # noqa: E402
from india_nt import signals as sg, status        # noqa: E402
from india_nt.status import can_fill              # noqa: E402
from backend.execution import router as xr        # noqa: E402  (stdlib only; shadow orders, no network)
from backend.execution.orders import OrderIntent  # noqa: E402

BOOK_OF_TABLE = {"fno_paper_trades": "futures", "eq_intraday_trades": "equity", "opt_paper_trades": "options"}

IST = ZoneInfo("Asia/Kolkata")
OR_START, OR_END, ENTRY_END, SQUARE_OFF = dtime(9, 15), dtime(9, 30), dtime(14, 30), dtime(15, 15)
EXTEND_END = dtime(14, 45)          # no target extensions after this: too little session left to run


class ORBBase(Strategy):
    TABLE = "fno_paper_trades"
    EVENT = "fno"
    ALLOW_SHORT = True
    MAX_RANGE_PCT = 0.02
    LABEL = "Intraday strategy"

    def __init__(self, config):
        super().__init__(config)
        self._st: dict[InstrumentId, dict] = {}
        self.log_trades: list[tuple] = []
        self._last_retry: dict[InstrumentId, int] = {}

    # ---- to be provided by subclasses ----
    def _universe(self) -> list[tuple]:
        """[(instrument, meta dict)] to trade."""
        raise NotImplementedError

    def _settings(self) -> dict:
        """{'on': bool, 'rr': float, 'cap': float, ...}"""
        raise NotImplementedError

    def _units(self, s: dict, entry: float, rng: float) -> int:
        """Order size in units (0 = skip)."""
        raise NotImplementedError

    def _max_open(self) -> int:
        return 10**6

    # ---- setup ----
    def on_start(self) -> None:
        store.ensure()
        px.ensure_tables()
        n = store.orphan_open_trades(self.TABLE)
        if n:
            self.log.warning(f"{n} trade(s) were open when the node last stopped; marked orphaned")
        status.STRATS[type(self).__name__] = self
        for k, v in list(status.CLAIMS.items()):
            if v[1] == type(self).__name__:
                del status.CLAIMS[k]                  # a claim left by an earlier run in this process (backtests) is stale
        for inst, meta in self._universe():
            self._st[inst.id] = self._new_state(meta)
            self._preload(inst, self._st[inst.id])
            self.subscribe_quote_ticks(inst.id)
            self.log.info(f"trading {inst.id} ({meta})")

    @staticmethod
    def _new_state(meta: dict) -> dict:
        return {**meta, "hi": None, "lo": None, "day": None, "phase": "wait", "side": None,
                "stop": None, "target": None, "db": None, "why": None, "ds": sg.DailyStats(), "plan": None}

    def _preload(self, inst, s: dict) -> None:
        """Hook: fill s["ds"] with earlier days (live only). The default does nothing; it must never raise."""

    def _claimed_elsewhere(self, iid: InstrumentId) -> bool:
        claim = status.CLAIMS.get(str(iid))
        return claim is not None and claim[1] != type(self).__name__

    def _release(self, iid: InstrumentId) -> None:
        claim = status.CLAIMS.get(str(iid))
        if claim is not None and claim[1] == type(self).__name__:
            del status.CLAIMS[str(iid)]

    def _filters(self) -> dict:
        """ORB filter settings (off by default). The same flags apply to every ORB book."""
        on = lambda k: px.setting(k) == "1"          # noqa: E731
        return {"trend": on("orb_filter_trend"), "narrow": on("orb_filter_narrow"),
                "trend_days": int(float(px.setting("orb_trend_days"))), "narrow_mult": float(px.setting("orb_narrow_mult"))}

    def _exit_rules(self) -> em.ExitRules:
        return em.ExitRules.from_settings(px.setting_raw)

    def _now(self) -> datetime:
        return datetime.fromtimestamp(self.clock.timestamp_ns() / 1e9, tz=IST)

    def _utc(self) -> str:
        return self._now().astimezone(timezone.utc).isoformat(timespec="seconds")

    # ---- data ----
    def on_quote_tick(self, tick: QuoteTick) -> None:
        s = self._st.get(tick.instrument_id)
        if s is None:
            return
        now = self._now()
        if self.config.force_market_hours and now.weekday() >= 5:
            return
        t, day = now.time(), now.date().isoformat()
        bid, ask = float(tick.bid_price), float(tick.ask_price)
        try:
            s["ds"].update(day, (bid + ask) / 2)
        except Exception:                                   # noqa: BLE001 - daily context is optional; never raise in a quote handler
            pass
        if self._stuck(tick.instrument_id, s, day):
            return
        if s["day"] != day:
            s.update(day=day, hi=None, lo=None, phase="wait", side=None, stop=None, target=None, db=None, why=None, plan=None, gate_logged=set())
        if OR_START <= t < OR_END:
            s["hi"] = ask if s["hi"] is None else max(s["hi"], ask)
            s["lo"] = bid if s["lo"] is None else min(s["lo"], bid)
            return
        if s["phase"] == "in":
            self._manage(tick.instrument_id, s, bid, ask, t)
        elif s["phase"] == "closing":
            self._retry_close(tick.instrument_id)
        elif s["phase"] == "wait" and OR_END <= t < ENTRY_END and s["hi"] and s["lo"]:
            self._maybe_enter(tick.instrument_id, s, bid, ask, day)

    def _open_count(self) -> int:
        """Open or pending trades in this book, across every strategy that writes to the same table."""
        return sum(1 for table, _name in status.CLAIMS.values() if table == self.TABLE)

    def _maybe_enter(self, iid: InstrumentId, s: dict, bid: float, ask: float, day: str) -> None:
        cfg = self._settings()
        rng = s["hi"] - s["lo"]
        if (not cfg["on"] or rng <= 0 or rng / s["hi"] > self.MAX_RANGE_PCT or self._open_count() >= self._max_open()
                or store.realised_today_ist(day, self.TABLE, without=store.TEST_RULES) <= -cfg["cap"]):
            return
        if (ask > s["hi"] or bid < s["lo"]) and px.verdict_blocks_entries(day):
            s["phase"] = "done"
            self.log.warning(f"{iid}: breakout skipped, today's verdict is RED and intraday_follow_verdict is on")
            return
        if ask > s["hi"]:
            side, ref = OrderSide.BUY, ask
        elif bid < s["lo"] and self.ALLOW_SHORT:
            side, ref = OrderSide.SELL, bid
        else:
            return
        word = "BUY" if side == OrderSide.BUY else "SELL"
        try:
            allowed, why = sg.orb_gate(word, s["ds"], rng, self._filters())
        except Exception as exc:                            # noqa: BLE001 - a broken filter must refuse the trade, not crash the node
            allowed, why = False, f"filter error {exc!r}"
        if not allowed:
            if word not in s["gate_logged"]:                # say it once a day per side, not on every tick
                s["gate_logged"].add(word)
                self.log.info(f"{iid}: {word} breakout skipped by an ORB filter: {why}")
            return
        self._submit(iid, s, side, ref, rng)

    def _submit(self, iid: InstrumentId, s: dict, side: OrderSide, ref: float, rng: float, plan: "sg.Plan | None" = None) -> None:
        """Size, claim the instrument and send the entry. `rng` is the per-unit risk used for sizing."""
        if self._claimed_elsewhere(iid):
            return
        units = self._units(s, ref, rng)
        if units <= 0:
            s["phase"] = "done"
            return
        if not can_fill(self, iid, side == OrderSide.BUY):
            if s.get("locked_day") != s["day"]:             # say it once a day; the entry stays possible if the other side returns
                s["locked_day"] = s["day"]
                self.log.warning(f"{iid}: entry skipped, no {'sellers' if side == OrderSide.BUY else 'buyers'} (locked at a circuit?)")
            return
        s.update(phase="pending", side=side, plan=plan)
        status.CLAIMS[str(iid)] = (self.TABLE, type(self).__name__)
        self.submit_order(self.order_factory.market(instrument_id=iid, order_side=side, quantity=Quantity.from_int(units)))

    def _exec(self, s: dict, iid: InstrumentId, kind: str, side: str, qty: int, order_type: str = "MARKET",
              trigger: float | None = None, price_hint: float | None = None, reason: str = "") -> None:
        """Mirror this step to the book's execution mode (backend/execution): nothing in paper, a recorded
        "would place" Kite/Upstox order in shadow. Never raises, never touches the sandbox order."""
        try:
            book = BOOK_OF_TABLE.get(self.TABLE, "futures")
            xr.send(OrderIntent(book=book, instrument=str(iid), kind=kind, side=side, quantity=int(qty), order_type=order_type,
                                trigger_price=trigger, trade_ref=f"{book}:{s.get('db') or s.get('last_db')}", reason=reason),
                    self._now(), price_hint=price_hint, lot_size=int(s.get("lot", 1) or 1))
        except Exception:                                 # noqa: BLE001
            pass

    def _manage(self, iid: InstrumentId, s: dict, bid: float, ask: float, t: dtime) -> None:
        """Exits: square-off at 15:15, otherwise backend/exit_manager (moves stop and target, picks the reason)."""
        if t >= SQUARE_OFF:
            why = "squareoff"
        else:
            pos = s["pos"]
            why = em.update(pos, bid if pos.long else ask, em.minutes(self._now()), s["rules"], can_extend=t < EXTEND_END)
            if (pos.stop, pos.target) != (s["stop"], s["target"]):
                stop_moved = pos.stop != s["stop"]
                s.update(stop=pos.stop, target=pos.target)
                if s.get("db"):
                    store.update_levels(s["db"], pos.stop, pos.target, self.TABLE)
                if stop_moved:
                    self._exec(s, iid, "STOP_MODIFY", "SELL" if pos.long else "BUY", s.get("units", 0), "SL-M",
                               trigger=pos.stop, reason="stop moved")
        if why:
            s.update(phase="closing", why=why)
            for pos in self.cache.positions_open(instrument_id=iid):
                self.close_position(pos)

    def _retry_close(self, iid: InstrumentId) -> None:
        """A close order can fill only the size quoted at the top of the book (seen: 1 share of 526), which leaves the position
        open with no working order. While a position is still open and nothing is working, send the rest, at most every 2 s."""
        now = self.clock.timestamp_ns()
        if now - self._last_retry.get(iid, 0) < 2_000_000_000:
            return
        if self.cache.orders_open(instrument_id=iid):
            return
        left = self.cache.positions_open(instrument_id=iid)
        if not left or not can_fill(self, iid, left[0].is_short):       # still locked: wait for someone to trade with
            return
        self._last_retry[iid] = now
        self.log.warning(f"{iid}: close order left {left[0].quantity} open, sending the rest")
        for pos in left:
            self.close_position(pos)

    def _stuck(self, iid: InstrumentId, s: dict, day: str) -> bool:
        """True while yesterday's trade is still open because the stock was locked at a circuit when it should have closed.
        The new day's reset would forget it, so keep trying to close it instead, and take no new trade in it today."""
        if s["day"] in (None, day) or s["phase"] not in ("in", "closing") or not self.cache.positions_open(instrument_id=iid):
            return False
        if s["phase"] == "in":
            s.update(phase="closing", why="held overnight")
        self._retry_close(iid)
        return True

    # ---- fills ----
    def on_position_opened(self, event: PositionOpened) -> None:
        s = self._st.get(event.instrument_id)
        if s is None:
            return
        cfg = self._settings()
        entry = float(event.avg_px_open)
        plan = s.get("plan")
        long = event.entry == OrderSide.BUY
        if plan is not None:                                  # a strategy that brought its own stop and target
            rng = abs(entry - plan.stop)
            target = plan.target
            if target is None or (target > entry) != long:      # no target, or the fill moved it to the wrong side
                target = entry + plan.rr * rng if long else entry - plan.rr * rng
            s.update(phase="in", side=OrderSide.BUY if long else OrderSide.SELL, stop=plan.stop, target=target)
        else:
            rng = s["hi"] - s["lo"]
            s.update(phase="in", side=OrderSide.BUY if long else OrderSide.SELL,
                     stop=s["lo"] if long else s["hi"], target=entry + cfg["rr"] * rng if long else entry - cfg["rr"] * rng)
        s.update(pos=em.Position(long=long, entry=entry, stop=s["stop"], target=s["target"], opened_min=em.minutes(self._now())),
                 rules=self._exit_rules())
        units = int(event.quantity)
        lot = s.get("lot", 1)
        s["db"] = store.open_trade(str(event.instrument_id), s.get("und", event.instrument_id.symbol.value), "LONG" if long else "SHORT",
                                   units, units // lot, entry, s["stop"], s["target"], self._utc(), self.TABLE)
        try:                                  # context is for later comparison; it must never break a live fill
            if plan is not None:
                name, setup, hi, lo = f"{self.LABEL} ({type(self).__name__})", plan.setup, plan.hi, plan.lo
            else:
                side_word, edge = ("above", s["hi"]) if long else ("below", s["lo"])
                name = f"Opening-range breakout ({type(self).__name__})"
                setup = (f"Broke {side_word} the 09:15-09:30 range {s['lo']:.2f}-{s['hi']:.2f} ({rng / s['hi'] * 100:.2f}% wide) at {edge:.2f}; "
                         f"stop at the other side, target {cfg['rr']:g}R x range")
                hi, lo = s["hi"], s["lo"]
            store.set_context(s["db"], self.TABLE, **store.entry_context(
                name, setup, s["pos"], s["rules"], hi, lo, px.verdict_on(self._now().date().isoformat())))
        except Exception:
            pass
        px.record_event(-s["db"], str(event.instrument_id.symbol), f"{self.EVENT}_open", entry,
                        f"{'LONG' if long else 'SHORT'} {units} units at {entry:.2f}, stop {s['stop']:.2f}, target {s['target']:.2f} (paper)")
        s["units"] = units
        self._exec(s, event.instrument_id, "ENTRY", "BUY" if long else "SELL", units, price_hint=entry, reason=(plan.setup[:80] if plan is not None else "opening-range breakout"))
        self._exec(s, event.instrument_id, "STOP", "SELL" if long else "BUY", units, "SL-M", trigger=s["stop"], reason="protective stop")

    def on_position_closed(self, event: PositionClosed) -> None:
        s = self._st.get(event.instrument_id)
        if s is None or s["db"] is None:
            return
        self._release(event.instrument_id)
        pnl = float(event.realized_pnl.as_decimal())           # already net of the modelled commissions
        exit_px = float(event.avg_px_close) if event.avg_px_close is not None else 0.0
        store.close_trade(s["db"], exit_px, s["why"] or "closed", pnl, 0.0, self._utc(), self.TABLE,
                          extra=store.exit_summary(s.get("pos"), exit_px))
        px.record_event(-s["db"], str(event.instrument_id.symbol), f"{self.EVENT}_close", exit_px,
                        f"closed at {exit_px:.2f} ({s['why']}), P&L Rs {pnl:+,.0f} after fees (paper)")
        self.log_trades.append((str(event.instrument_id.symbol), s["why"], pnl))
        # At a broker, a stop-out fills the stop order itself; any other exit cancels it and closes at market.
        long = s.get("side") == OrderSide.BUY
        why = s.get("why") or "closed"
        if why not in ("stop", "trailing stop"):
            self._exec(s, event.instrument_id, "CANCEL_STOP", "SELL" if long else "BUY", 0, reason=f"exit: {why}")
            self._exec(s, event.instrument_id, "EXIT", "SELL" if long else "BUY", s.get("units", 0), reason=why)
        s.update(phase="done", db=None, last_db=s.get("db"))

    def on_order_rejected(self, event) -> None:
        for iid, s in self._st.items():
            if s["phase"] == "pending":
                s["phase"] = "done"
                self._release(iid)
                self.log.error(f"order rejected: {event.reason}")
