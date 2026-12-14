"""Intraday opening-range breakout on index futures (Nifty, Bank Nifty), PAPER ONLY.

This is a plain baseline to exercise the full path (live quotes -> order -> simulated fill -> P&L log), not a
claim of edge. Rules, all numbers are app settings:
  * Opening range = high/low of 09:15-09:30 IST. Entries only 09:30-14:30.
  * Buy when the ask breaks above the range high, sell when the bid breaks below the range low.
  * Stop at the opposite side of the range. Target at fno_rr x range (default 1.5).
  * One trade per index per day, fno_lots lots (default 1). Everything is squared off at 15:15 IST.
  * Daily loss cap (default Rs 10,000 after fees): no new entries once it is hit.
Orders go to Nautilus's sandbox venue: simulated fills against live quotes, never to a broker.
"""

from __future__ import annotations

import sys
from datetime import datetime, time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo

from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.events import PositionClosed, PositionOpened
from nautilus_trader.model.identifiers import InstrumentId, Venue
from nautilus_trader.model.objects import Quantity
from nautilus_trader.trading.config import StrategyConfig
from nautilus_trader.trading.strategy import Strategy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend import paper_exits as px            # noqa: E402  (stdlib only)
from india_nt import fno_store as store           # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
NFO = Venue("NFO")
OR_START, OR_END, ENTRY_END, SQUARE_OFF = dtime(9, 15), dtime(9, 30), dtime(14, 30), dtime(15, 15)


class IndexFutORBConfig(StrategyConfig, frozen=True):
    underlyings: tuple[str, ...] = ("NIFTY", "BANKNIFTY")
    force_market_hours: bool = True          # tests switch this off
    roll_days: int = 3                       # skip a contract this close to expiry


class IndexFutORB(Strategy):
    def __init__(self, config: IndexFutORBConfig):
        super().__init__(config)
        self._st: dict[InstrumentId, dict] = {}
        self.log_trades: list[tuple] = []

    # ---- setup ----
    def on_start(self) -> None:
        store.ensure()
        px.ensure_tables()
        n = store.orphan_open_trades()
        if n:
            self.log.warning(f"{n} trade(s) were open when the node last stopped; marked orphaned")
        now_ns = self.clock.timestamp_ns()
        for und in self.config.underlyings:
            cands = [i for i in self.cache.instruments(venue=NFO)
                     if getattr(i, "underlying", None) == und and i.expiration_ns > now_ns + self.config.roll_days * 86400 * 10**9]
            if not cands:
                self.log.error(f"no live contract for {und}")
                continue
            inst = min(cands, key=lambda i: i.expiration_ns)
            self._st[inst.id] = {"und": und, "lot": int(inst.lot_size), "hi": None, "lo": None, "day": None,
                                 "phase": "wait", "side": None, "stop": None, "target": None, "db": None, "why": None}
            self.subscribe_quote_ticks(inst.id)
            self.log.info(f"trading {inst.id} (lot {int(inst.lot_size)})")

    # ---- helpers ----
    def _now(self) -> datetime:
        return datetime.fromtimestamp(self.clock.timestamp_ns() / 1e9, tz=IST)

    def _cfg(self) -> dict:
        return {"on": px.setting("fno_enabled") == "1", "lots": max(1, int(float(px.setting("fno_lots")))),
                "rr": float(px.setting("fno_rr")), "cap": float(px.setting("fno_daily_loss_cap"))}

    # ---- data ----
    def on_quote_tick(self, tick: QuoteTick) -> None:
        s = self._st.get(tick.instrument_id)
        if s is None:
            return
        now = self._now()
        if self.config.force_market_hours and now.weekday() >= 5:
            return
        t, day = now.time(), now.date().isoformat()
        if s["day"] != day:                                   # new trading day: reset
            s.update(day=day, hi=None, lo=None, phase="wait", side=None, stop=None, target=None, db=None, why=None)
        bid, ask = float(tick.bid_price), float(tick.ask_price)
        if OR_START <= t < OR_END:
            s["hi"] = ask if s["hi"] is None else max(s["hi"], ask)
            s["lo"] = bid if s["lo"] is None else min(s["lo"], bid)
            return
        if s["phase"] == "in":
            self._manage(tick.instrument_id, s, bid, ask, t)
        elif s["phase"] == "wait" and OR_END <= t < ENTRY_END and s["hi"] and s["lo"]:
            self._maybe_enter(tick.instrument_id, s, bid, ask, day)

    def _maybe_enter(self, iid: InstrumentId, s: dict, bid: float, ask: float, day: str) -> None:
        cfg = self._cfg()
        rng = s["hi"] - s["lo"]
        if not cfg["on"] or rng <= 0 or rng / s["hi"] > 0.02 or store.realised_today_ist(day) <= -cfg["cap"]:
            return
        if ask > s["hi"]:
            side = OrderSide.BUY
        elif bid < s["lo"]:
            side = OrderSide.SELL
        else:
            return
        s.update(phase="pending", side=side)
        order = self.order_factory.market(instrument_id=iid, order_side=side, quantity=Quantity.from_int(s["lot"] * cfg["lots"]))
        self.submit_order(order)

    def _manage(self, iid: InstrumentId, s: dict, bid: float, ask: float, t: dtime) -> None:
        why = None
        if t >= SQUARE_OFF:
            why = "squareoff"
        elif s["side"] == OrderSide.BUY:
            why = "stop" if bid <= s["stop"] else "target" if bid >= s["target"] else None
        else:
            why = "stop" if ask >= s["stop"] else "target" if ask <= s["target"] else None
        if why:
            s.update(phase="closing", why=why)
            for pos in self.cache.positions_open(instrument_id=iid):
                self.close_position(pos)

    # ---- fills ----
    def on_position_opened(self, event: PositionOpened) -> None:
        s = self._st.get(event.instrument_id)
        if s is None:
            return
        cfg = self._cfg()
        entry = float(event.avg_px_open)
        rng = s["hi"] - s["lo"]
        long = event.entry == OrderSide.BUY
        s.update(phase="in", side=OrderSide.BUY if long else OrderSide.SELL,
                 stop=s["lo"] if long else s["hi"], target=entry + cfg["rr"] * rng if long else entry - cfg["rr"] * rng)
        units = int(event.quantity)
        s["db"] = store.open_trade(str(event.instrument_id), s["und"], "LONG" if long else "SHORT", units, units // s["lot"],
                                   entry, s["stop"], s["target"])
        px.record_event(-s["db"], str(event.instrument_id.symbol), "fno_open", entry,
                        f"{'LONG' if long else 'SHORT'} {units // s['lot']} lot ({units} units) at {entry:.2f}, stop {s['stop']:.2f}, target {s['target']:.2f} (paper)")

    def on_position_closed(self, event: PositionClosed) -> None:
        s = self._st.get(event.instrument_id)
        if s is None or s["db"] is None:
            return
        pnl = float(event.realized_pnl.as_decimal())
        fees = 0.0
        exit_px = float(event.avg_px_close) if event.avg_px_close is not None else 0.0
        store.close_trade(s["db"], exit_px, s["why"] or "closed", pnl, fees)
        px.record_event(-s["db"], str(event.instrument_id.symbol), "fno_close", exit_px,
                        f"closed at {exit_px:.2f} ({s['why']}), P&L Rs {pnl:+,.0f} (paper)")
        self.log_trades.append((s["und"], s["why"], pnl))
        s.update(phase="done", db=None)

    def on_order_rejected(self, event) -> None:
        for s in self._st.values():
            if s["phase"] == "pending":
                s["phase"] = "done"
                self.log.error(f"order rejected: {event.reason}")
