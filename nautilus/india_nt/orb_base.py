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
        from india_nt import status
        status.STRATS[type(self).__name__] = self
        for inst, meta in self._universe():
            self._st[inst.id] = {**meta, "hi": None, "lo": None, "day": None, "phase": "wait", "side": None,
                                 "stop": None, "target": None, "db": None, "why": None}
            self.subscribe_quote_ticks(inst.id)
            self.log.info(f"trading {inst.id} ({meta})")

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
        if s["day"] != day:
            s.update(day=day, hi=None, lo=None, phase="wait", side=None, stop=None, target=None, db=None, why=None)
        bid, ask = float(tick.bid_price), float(tick.ask_price)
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
        return sum(1 for v in self._st.values() if v["phase"] in ("pending", "in", "closing"))

    def _maybe_enter(self, iid: InstrumentId, s: dict, bid: float, ask: float, day: str) -> None:
        cfg = self._settings()
        rng = s["hi"] - s["lo"]
        if (not cfg["on"] or rng <= 0 or rng / s["hi"] > self.MAX_RANGE_PCT or self._open_count() >= self._max_open()
                or store.realised_today_ist(day, self.TABLE) <= -cfg["cap"]):
            return
        if (ask > s["hi"] or bid < s["lo"]) and px.verdict_blocks_entries(day):
            s["phase"] = "done"
            self.log.warning(f"{iid}: breakout skipped, today's verdict is STAND DOWN and intraday_follow_verdict is on")
            return
        if ask > s["hi"]:
            side, ref = OrderSide.BUY, ask
        elif bid < s["lo"] and self.ALLOW_SHORT:
            side, ref = OrderSide.SELL, bid
        else:
            return
        units = self._units(s, ref, rng)
        if units <= 0:
            s["phase"] = "done"
            return
        s.update(phase="pending", side=side)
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
        if not left:
            return
        self._last_retry[iid] = now
        self.log.warning(f"{iid}: close order left {left[0].quantity} open, sending the rest")
        for pos in left:
            self.close_position(pos)

    # ---- fills ----
    def on_position_opened(self, event: PositionOpened) -> None:
        s = self._st.get(event.instrument_id)
        if s is None:
            return
        cfg = self._settings()
        entry = float(event.avg_px_open)
        rng = s["hi"] - s["lo"]
        long = event.entry == OrderSide.BUY
        s.update(phase="in", side=OrderSide.BUY if long else OrderSide.SELL,
                 stop=s["lo"] if long else s["hi"], target=entry + cfg["rr"] * rng if long else entry - cfg["rr"] * rng)
        s.update(pos=em.Position(long=long, entry=entry, stop=s["stop"], target=s["target"], opened_min=em.minutes(self._now())),
                 rules=em.ExitRules.from_settings(px.setting_raw))
        units = int(event.quantity)
        lot = s.get("lot", 1)
        s["db"] = store.open_trade(str(event.instrument_id), s.get("und", event.instrument_id.symbol.value), "LONG" if long else "SHORT",
                                   units, units // lot, entry, s["stop"], s["target"], self._utc(), self.TABLE)
        try:                                  # context is for later comparison; it must never break a live fill
            side_word, edge = ("above", s["hi"]) if long else ("below", s["lo"])
            store.set_context(s["db"], self.TABLE, **store.entry_context(
                f"Opening-range breakout ({type(self).__name__})",
                f"Broke {side_word} the 09:15-09:30 range {s['lo']:.2f}-{s['hi']:.2f} ({rng / s['hi'] * 100:.2f}% wide) at {edge:.2f}; "
                f"stop at the other side, target {cfg['rr']:g}R x range",
                s["pos"], s["rules"], s["hi"], s["lo"], px.verdict_on(self._now().date().isoformat())))
        except Exception:
            pass
        px.record_event(-s["db"], str(event.instrument_id.symbol), f"{self.EVENT}_open", entry,
                        f"{'LONG' if long else 'SHORT'} {units} units at {entry:.2f}, stop {s['stop']:.2f}, target {s['target']:.2f} (paper)")
        s["units"] = units
        self._exec(s, event.instrument_id, "ENTRY", "BUY" if long else "SELL", units, price_hint=entry, reason="opening-range breakout")
        self._exec(s, event.instrument_id, "STOP", "SELL" if long else "BUY", units, "SL-M", trigger=s["stop"], reason="protective stop")

    def on_position_closed(self, event: PositionClosed) -> None:
        s = self._st.get(event.instrument_id)
        if s is None or s["db"] is None:
            return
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
        for s in self._st.values():
            if s["phase"] == "pending":
                s["phase"] = "done"
                self.log.error(f"order rejected: {event.reason}")
