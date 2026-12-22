"""Intraday hedges, PAPER ONLY. Both are off until switched on in Paper > Intraday.

MarketHedge (hedge_mkt_*): offsets the equity intraday book's net lean with Nifty futures.
  * Net lean = value of open long stock positions minus open short ones, at the latest quote. Rules under paper test
    (fno_store.TEST_RULES, e.g. StocksInPlay) are left out, as they are from the daily loss caps.
  * When the lean is at least `hedge_mkt_min_exposure` rupees, it holds Nifty futures the other way, sized to
    `hedge_mkt_ratio` x the lean and rounded to whole lots (at most `hedge_mkt_max_lots`). A lean smaller than half a
    lot rounds to no hedge: one Nifty lot is worth far more than a typical stock-book position.
  * Checked at most once a minute between 09:30 and 15:15 IST; closed at 15:15 with the rest of the intraday books.

OptionProtect (hedge_opt_*): caps a gap through the stop on each index futures trade (IndexFutORB).
  * When a futures trade opens, it buys the nearest-expiry option just beyond that trade's stop: a put at or below the
    stop of a long, a call at or above the stop of a short, the same number of units as the futures position.
  * Skips when the premium for those units would cost more than `hedge_opt_max_cost` rupees, or the spread is wide.
  * Sells the option when the futures trade closes, and at 15:15.

Both write to `hedge_paper_trades`, and their orders go only to Nautilus's sandbox venue. Unlike the trading books
they are never mirrored to shadow, sandbox or live broker orders (backend/execution): a hedge is a paper test here.
A hedge costs fees and premium and trims winners as well as losers; it does not add an edge.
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
from backend import paper_exits as px            # noqa: E402
from india_nt import fno_store as store           # noqa: E402
from india_nt.status import can_fill              # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
NFO, NSE = Venue("NFO"), Venue("NSE")
TABLE = "hedge_paper_trades"
START, SQUARE_OFF = dtime(9, 30), dtime(15, 15)
FUTURES_BOOK = "IndexFutORB"          # strategy ids of the futures book start with this (e.g. IndexFutORB-ORB)


# ---------------- pure rules (unit-tested without Nautilus) ----------------
def hedge_lots(net_exposure: float, fut_price: float, lot: int, ratio: float, min_exposure: float, max_lots: int) -> int:
    """Signed futures lots that offset `net_exposure` rupees (positive = the stock book leans long, so sell futures)."""
    if fut_price <= 0 or lot <= 0 or abs(net_exposure) < min_exposure or ratio <= 0:
        return 0
    lots = int(abs(net_exposure) * ratio / (fut_price * lot) + 0.5)          # round half up, to whole lots
    lots = min(lots, max(0, int(max_lots)))
    return -lots if net_exposure > 0 else lots


def protect_strike(long: bool, stop: float, strikes: list[float]) -> float | None:
    """The strike just beyond a futures trade's stop: highest put strike <= stop for a long, lowest call strike >= stop for a short."""
    if long:
        below = [k for k in strikes if k <= stop]
        return max(below) if below else None
    above = [k for k in strikes if k >= stop]
    return min(above) if above else None


class _Base(Strategy):
    def _now(self) -> datetime:
        return datetime.fromtimestamp(self.clock.timestamp_ns() / 1e9, tz=IST)

    def _utc(self) -> str:
        return self._now().astimezone(timezone.utc).isoformat(timespec="seconds")

    def _mid(self, iid: InstrumentId, fallback: float) -> float:
        q = self.cache.quote_tick(iid)
        return (float(q.bid_price) + float(q.ask_price)) / 2 if q else fallback

    def _nearest_future(self, und: str, roll_days: int) -> InstrumentId | None:
        now_ns = self.clock.timestamp_ns()
        futs = [i for i in self.cache.instruments(venue=NFO) if type(i).__name__ == "FuturesContract"
                and getattr(i, "underlying", None) == und and i.expiration_ns > now_ns + roll_days * 86400 * 10**9]
        return min(futs, key=lambda i: i.expiration_ns).id if futs else None


# ---------------- market hedge ----------------
class MarketHedgeConfig(StrategyConfig, frozen=True):
    underlying: str = "NIFTY"
    roll_days: int = 3
    check_seconds: int = 60


class MarketHedge(_Base):
    def __init__(self, config: MarketHedgeConfig):
        super().__init__(config)
        self.fut: InstrumentId | None = None
        self._last_check = 0
        self.db = None
        self.why = None
        self._st: dict = {}                     # for the Live pipeline (status.py reads phase/side per instrument)
        self.log_trades: list[tuple] = []

    def on_start(self) -> None:
        from india_nt import status
        store.ensure()
        px.ensure_tables()
        n = store.orphan_open_trades(TABLE)
        if n:
            self.log.warning(f"{n} hedge(s) were open when the node last stopped; marked orphaned")
        self.fut = self._nearest_future(self.config.underlying, self.config.roll_days)
        if self.fut is None:
            self.log.error(f"market hedge: no {self.config.underlying} futures contract loaded")
            return
        self._st[self.fut] = {"phase": "off", "side": None}
        status.STRATS["MarketHedge"] = self
        self.subscribe_quote_ticks(self.fut)

    def _cfg(self) -> dict:
        return {"on": px.setting("hedge_mkt_enabled") == "1", "ratio": float(px.setting("hedge_mkt_ratio")),
                "min": float(px.setting("hedge_mkt_min_exposure")), "max_lots": int(float(px.setting("hedge_mkt_max_lots")))}

    def net_exposure(self) -> float:
        """Rupee value of open stock positions in the intraday books (not rules under paper test): longs positive, shorts negative."""
        total = 0.0
        for pos in self.cache.positions_open(venue=NSE):
            if pos.strategy_id.value.startswith(store.TEST_RULES):     # rules under paper test are kept out, as from the loss caps
                continue
            qty = float(pos.signed_qty)
            total += qty * self._mid(pos.instrument_id, float(pos.avg_px_open))
        return total

    def _held(self) -> int:
        return int(sum(float(p.signed_qty) for p in self.cache.positions_open(instrument_id=self.fut, strategy_id=self.id)))

    def on_quote_tick(self, tick: QuoteTick) -> None:
        if tick.instrument_id != self.fut:
            return
        now = self._now()
        if now.weekday() >= 5:
            return
        if self.cache.orders_open(instrument_id=self.fut, strategy_id=self.id):
            return                                               # wait for the last order to fill
        t = now.time()
        held = self._held()
        if t >= SQUARE_OFF or (held and px.setting("hedge_mkt_enabled") != "1"):
            if held:
                self._order(-held, "squareoff" if t >= SQUARE_OFF else "switched off")
            return
        if t < START or tick.ts_event - self._last_check < self.config.check_seconds * 10**9:
            return
        self._last_check = tick.ts_event
        cfg = self._cfg()
        if not cfg["on"]:
            return
        lot = int(self.cache.instrument(self.fut).lot_size)
        price = (float(tick.bid_price) + float(tick.ask_price)) / 2
        net = self.net_exposure()
        want = hedge_lots(net, price, lot, cfg["ratio"], cfg["min"], cfg["max_lots"]) * lot
        if want == held:
            return
        if held and (want == 0 or (want > 0) != (held > 0)):
            self._order(-held, "lean gone" if want == 0 else "lean flipped")      # close first; a flip reopens on a later check
            return
        self._order(want - held, f"stock book net {'long' if net > 0 else 'short'} Rs {abs(net):,.0f}")

    def _order(self, units: int, why: str) -> None:
        if units == 0:
            return
        if not can_fill(self, self.fut, units > 0):
            return                                               # nobody to trade with: the next check tries again
        self.why = why
        side = OrderSide.BUY if units > 0 else OrderSide.SELL
        self.submit_order(self.order_factory.market(instrument_id=self.fut, order_side=side, quantity=Quantity.from_int(abs(units))))

    def on_position_opened(self, event: PositionOpened) -> None:
        if event.instrument_id != self.fut or event.strategy_id != self.id:
            return
        units = int(event.quantity)
        long = event.entry == OrderSide.BUY
        entry = float(event.avg_px_open)
        lot = int(self.cache.instrument(self.fut).lot_size)
        self.db = store.open_trade(str(self.fut), self.config.underlying, "LONG" if long else "SHORT", units, units // lot,
                                   entry, None, None, self._utc(), TABLE)
        store.set_context(self.db, TABLE, strategy="Market hedge (Nifty futures)", setup=self.why)
        self._st[self.fut] = {"phase": "in", "side": "LONG" if long else "SHORT"}
        px.record_event(-self.db, str(self.fut.symbol), "hedge_open", entry,
                        f"{'BUY' if long else 'SELL'} {units} units to offset the stock book ({self.why}) (paper)")

    def on_position_closed(self, event: PositionClosed) -> None:
        if event.instrument_id != self.fut or event.strategy_id != self.id or self.db is None:
            return
        pnl = float(event.realized_pnl.as_decimal())
        exit_px = float(event.avg_px_close) if event.avg_px_close is not None else 0.0
        store.close_trade(self.db, exit_px, self.why or "closed", pnl, 0.0, self._utc(), TABLE)
        px.record_event(-self.db, str(self.fut.symbol), "hedge_close", exit_px,
                        f"hedge closed at {exit_px:.2f} ({self.why}), P&L Rs {pnl:+,.0f} after fees (paper)")
        self.log_trades.append((str(self.fut.symbol), self.why, pnl))
        self._st[self.fut] = {"phase": "off", "side": None}
        self.db = None


# ---------------- options protection for the futures book ----------------
class OptionProtectConfig(StrategyConfig, frozen=True):
    underlyings: tuple[str, ...] = ("NIFTY", "BANKNIFTY")
    roll_days: int = 3
    min_days: float = 2.0
    quote_wait_s: int = 30
    max_spread: float = 0.15


class OptionProtect(_Base):
    def __init__(self, config: OptionProtectConfig):
        super().__init__(config)
        self.futs: dict[InstrumentId, str] = {}
        self.cover: dict[str, dict] = {}        # "position id@open time" of a futures trade -> {opt, phase, units, long, asked_at, db}
        self._st: dict = {}
        self.log_trades: list[tuple] = []

    def on_start(self) -> None:
        from india_nt import status
        store.ensure()
        px.ensure_tables()
        for und in self.config.underlyings:
            iid = self._nearest_future(und, self.config.roll_days)
            if iid is None:
                self.log.error(f"options protection: no {und} futures contract loaded")
                continue
            self.futs[iid] = und
            self.subscribe_quote_ticks(iid)
        status.STRATS["OptionProtect"] = self

    def _futures_stop(self, iid: InstrumentId) -> float | None:
        from india_nt import status
        for name, st in status.STRATS.items():
            if name.startswith(FUTURES_BOOK):
                s = getattr(st, "_st", {}).get(iid)
                if s and s.get("pos") is not None:
                    return float(s["pos"].stop)
                if s and s.get("stop") is not None:
                    return float(s["stop"])
        return None

    def on_quote_tick(self, tick: QuoteTick) -> None:
        iid = tick.instrument_id
        if iid in self.futs:
            self._sync()
            return
        for c in self.cover.values():
            if c["opt"] == iid and c["phase"] == "await_quote":
                self._buy(c, float(tick.bid_price), float(tick.ask_price))

    def _sync(self) -> None:
        now = self._now()
        if now.weekday() >= 5:
            return
        # keyed by position id AND open time: under netting the same id comes back for the next trade in that contract
        open_futs = {f"{p.id}@{p.ts_opened}": p for p in self.cache.positions_open(venue=NFO)
                     if p.instrument_id in self.futs and p.strategy_id.value.startswith(FUTURES_BOOK)}
        # protect new futures trades
        if now.time() < SQUARE_OFF and px.setting("hedge_opt_enabled") == "1":
            for pid, pos in open_futs.items():
                if pid not in self.cover:
                    self._choose(pid, pos)
        # unwind protection whose futures trade has closed, and everything at 15:15
        for pid, c in self.cover.items():
            if c["phase"] == "await_quote" and (pid not in open_futs or (now - c["asked_at"]).total_seconds() > self.config.quote_wait_s):
                c["phase"] = "skipped"
                self.log.warning(f"options protection: no quote for {c['opt']}; skipped")
            elif c["phase"] == "in" and (pid not in open_futs or now.time() >= SQUARE_OFF):
                c["phase"], c["why"] = "closing", "futures trade closed" if pid not in open_futs else "squareoff"
                self._close(c)
            elif c["phase"] == "closing":                        # refused earlier because nobody was buying: try again
                self._close(c)
        self._st = {c["opt"]: {"phase": c["phase"], "side": "PUT" if c["long"] else "CALL"} for c in self.cover.values()
                    if c["phase"] in ("await_quote", "pending", "in", "closing")}

    def _close(self, c: dict) -> None:
        if can_fill(self, c["opt"], buy=False) and not self.cache.orders_open(instrument_id=c["opt"], strategy_id=self.id):
            for p in self.cache.positions_open(instrument_id=c["opt"], strategy_id=self.id):
                self.close_position(p)

    def _choose(self, pid: str, pos) -> None:
        und = self.futs[pos.instrument_id]
        long = float(pos.signed_qty) > 0
        stop = self._futures_stop(pos.instrument_id)
        c = {"opt": None, "phase": "skipped", "units": int(abs(float(pos.signed_qty))), "long": long, "asked_at": self._now(), "db": None, "why": None}
        self.cover[pid] = c
        if stop is None:
            self.log.warning(f"options protection: no stop known for {pos.instrument_id}; skipped")
            return
        kind = OptionKind.PUT if long else OptionKind.CALL
        now_ns = self.clock.timestamp_ns()
        cands = [i for i in self.cache.instruments(venue=NFO) if type(i).__name__ == "OptionContract" and i.underlying == und
                 and i.option_kind == kind and i.expiration_ns > now_ns + self.config.min_days * 86400 * 10**9]
        if not cands:
            self.log.warning(f"options protection: no {und} options loaded; skipped")
            return
        exp = min(i.expiration_ns for i in cands)
        chain = {float(i.strike_price): i for i in cands if i.expiration_ns == exp}
        strike = protect_strike(long, stop, list(chain))
        if strike is None:
            self.log.warning(f"options protection: no strike beyond the stop {stop:.2f}; skipped")
            return
        c.update(opt=chain[strike].id, phase="await_quote", stop=stop)
        self.subscribe_quote_ticks(c["opt"])
        self.log.info(f"options protection: {'put' if long else 'call'} {c['opt']} for {pos.instrument_id} (stop {stop:.2f})")

    def _buy(self, c: dict, bid: float, ask: float) -> None:
        mid = (bid + ask) / 2
        cost = ask * c["units"]
        if bid <= 0 or ask <= 0 or not can_fill(self, c["opt"], buy=True) or (ask - bid) / mid > self.config.max_spread or cost > float(px.setting("hedge_opt_max_cost")):
            c["phase"] = "skipped"
            self.log.warning(f"options protection: skip {c['opt']}: bid {bid} ask {ask}, cost Rs {cost:,.0f} (spread or cost rule)")
            return
        c["phase"] = "pending"
        self.submit_order(self.order_factory.market(instrument_id=c["opt"], order_side=OrderSide.BUY, quantity=Quantity.from_int(c["units"])))

    def _cover_for(self, iid: InstrumentId) -> dict | None:
        for c in self.cover.values():
            if c["opt"] == iid and c["phase"] in ("pending", "in", "closing"):
                return c
        return None

    def on_position_opened(self, event: PositionOpened) -> None:
        c = self._cover_for(event.instrument_id) if event.strategy_id == self.id else None
        if c is None:
            return
        c["phase"] = "in"
        entry = float(event.avg_px_open)
        units = int(event.quantity)
        inst = self.cache.instrument(event.instrument_id)
        c["db"] = store.open_trade(str(event.instrument_id), inst.underlying, "LONG", units, units // max(1, int(inst.lot_size)),
                                   entry, None, None, self._utc(), TABLE)
        store.set_context(c["db"], TABLE, strategy="Options protection (futures book)",
                          setup=f"{'put' if c['long'] else 'call'} at strike {float(inst.strike_price):g} beyond the futures stop {c['stop']:.2f}")
        px.record_event(-c["db"], str(event.instrument_id.symbol), "protect_open", entry,
                        f"BUY {units} units at premium {entry:.2f} (cost Rs {entry * units:,.0f}) to cap the futures trade (paper)")

    def on_position_closed(self, event: PositionClosed) -> None:
        c = self._cover_for(event.instrument_id) if event.strategy_id == self.id else None
        if c is None or c["db"] is None:
            return
        pnl = float(event.realized_pnl.as_decimal())
        exit_px = float(event.avg_px_close) if event.avg_px_close is not None else 0.0
        store.close_trade(c["db"], exit_px, c["why"] or "closed", pnl, 0.0, self._utc(), TABLE)
        px.record_event(-c["db"], str(event.instrument_id.symbol), "protect_close", exit_px,
                        f"sold at {exit_px:.2f} ({c['why']}), P&L Rs {pnl:+,.0f} after fees (paper)")
        self.log_trades.append((str(event.instrument_id.symbol), c["why"], pnl))
        c["phase"] = "done"

    def on_order_rejected(self, event) -> None:
        for c in self.cover.values():
            if c["phase"] == "pending":
                c["phase"] = "skipped"
                self.log.error(f"options protection: order rejected: {event.reason}")
