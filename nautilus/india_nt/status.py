"""Live status snapshot for the app's Live pipeline tab. Read-only: it observes the node and writes a small JSON file.

Strategies and the data client register themselves in the module-level dicts below (same process), and the Monitor actor
writes ~/.tradingagents/live_status.json every few seconds. Nothing here can place an order.
"""

from __future__ import annotations

import json
import os
import time
from datetime import timedelta
from pathlib import Path

from nautilus_trader.common.actor import Actor
from nautilus_trader.config import ActorConfig
from nautilus_trader.model.currencies import INR
from nautilus_trader.model.identifiers import Venue

PATH = Path("~/.tradingagents/live_status.json").expanduser()
FEED: dict = {"connected": False, "ticks": 0, "last_tick": None, "instruments": 0, "since": None, "reconnects": 0,
        "last_error": None, "last_error_status": None, "last_error_at": None, "source": "websocket", "poll_interval": None, "provider": "upstox"}
STRATS: dict = {}          # name -> strategy object
DEPTH: dict = {}           # instrument id -> {"bids": [[price, qty], ...], "asks": [...], "ts"}: the feed's top 5 levels
# Instrument -> (trade table, strategy name) while a strategy holds a position or an order in it. The sandbox venue nets positions per
# instrument across strategies, so two strategies in one stock would close each other's trades: only one may hold it at a time.
CLAIMS: dict = {}
STARTED = time.time()


def can_fill(strategy, iid, buy: bool) -> bool:
    """False when the latest quote has nobody to trade with: no sellers for a buy (locked at the upper circuit), no buyers
    for a sell (lower circuit). The feeds mark an empty side with quantity 0 (quote_poll.book_row)."""
    q = strategy.cache.quote_tick(iid)
    return q is None or float(q.ask_size if buy else q.bid_size) > 0


class MonitorConfig(ActorConfig, frozen=True):
    interval_seconds: int = 3


# Nautilus's enums print as their integer value (str(PositionSide.SHORT) is "3"),
# which leaked onto the Live pipeline tab as "3 30 BANKNIFTY...". Names by value,
# from nautilus_trader.model.enums, used when the enum has no .name.
_POSITION_SIDE = {0: "NONE", 1: "FLAT", 2: "LONG", 3: "SHORT"}
_ORDER_SIDE = {0: "NONE", 1: "BUY", 2: "SELL"}
_ORDER_TYPE = {1: "MARKET", 2: "LIMIT", 3: "STOP_MARKET", 4: "STOP_LIMIT", 5: "MARKET_TO_LIMIT",
               6: "MARKET_IF_TOUCHED", 7: "LIMIT_IF_TOUCHED", 8: "TRAILING_STOP_MARKET", 9: "TRAILING_STOP_LIMIT"}
_ORDER_STATUS = {1: "INITIALIZED", 2: "DENIED", 3: "EMULATED", 4: "RELEASED", 5: "SUBMITTED", 6: "ACCEPTED",
                 7: "REJECTED", 8: "CANCELED", 9: "EXPIRED", 10: "TRIGGERED", 11: "PENDING_UPDATE",
                 12: "PENDING_CANCEL", 13: "PARTIALLY_FILLED", 14: "FILLED"}


def _label(value, names: dict) -> str:
    """Readable name of a Nautilus enum value: its .name, else the table above, else str()."""
    name = getattr(value, "name", None)
    if isinstance(name, str) and name:
        return name
    try:
        return names[int(value)]
    except (KeyError, TypeError, ValueError):
        return str(value).split(".")[-1]


def _num(x):
    try:
        return round(float(x), 2)
    except (TypeError, ValueError):
        return None


class Monitor(Actor):
    def __init__(self, config: MonitorConfig):
        super().__init__(config)
        self._prev = (time.time(), 0)
        self._rate = 0.0

    def on_start(self) -> None:
        self.clock.set_timer("status", timedelta(seconds=self.config.interval_seconds), callback=lambda _e: self._write())
        self._write()

    def _last(self, iid) -> float | None:
        """Mid of the latest quote the node holds for an instrument, for the Terminal view's price charts."""
        try:
            from nautilus_trader.model.identifiers import InstrumentId
            q = self.cache.quote_tick(iid if not isinstance(iid, str) else InstrumentId.from_str(iid))
            return _num((float(q.bid_price) + float(q.ask_price)) / 2) if q else None
        except Exception:                                      # noqa: BLE001
            return None

    def _strategies(self) -> list[dict]:
        out = []
        rows: dict[str, dict] = {}
        for name, st in STRATS.items():
            group = name.split(":")[0]              # e.g. the Nifty and Bank Nifty options copies share one row
            if group in rows:
                row = rows[group]
            else:
                row = rows[group] = {"name": group, "kind": type(st).__name__, "instruments": []}
                out.append(row)
            for iid, s in getattr(st, "_st", {}).items():
                row["instruments"].append({"id": str(iid), "phase": s.get("phase"), "hi": _num(s.get("hi")), "lo": _num(s.get("lo")),
                                           "stop": _num(s.get("stop")), "target": _num(s.get("target")), "side": str(s.get("side") or ""),
                                           "last": self._last(iid)})
            if hasattr(st, "phase") and not hasattr(st, "_st"):          # options strategy keeps one state
                row["instruments"].append({"id": str(st.opt or st.sig), "phase": st.phase, "hi": _num(st.hi), "lo": _num(st.lo),
                                           "stop": _num(st.stop_px) if st.phase in ("in", "closing") else None,
                                           "target": _num(st.target_px) if st.phase in ("in", "closing") else None, "side": "CALL/PUT",
                                           "last": self._last(st.sig) if st.sig else None,
                                           "signal": str(st.sig) if st.sig else None})
        return out

    def _accounts(self) -> list[dict]:
        out = []
        for v in ("NFO", "NSE"):
            try:
                acct = self.portfolio.account(Venue(v))
                total = acct.balance_total(INR)
                free = acct.balance_free(INR)
                out.append({"venue": v, "balance": _num(total.as_decimal()) if total else None, "free": _num(free.as_decimal()) if free else None,
                            "unrealized": sum(_num(self.portfolio.unrealized_pnl(p.instrument_id).as_decimal()) or 0
                                              for p in self.cache.positions_open(venue=Venue(v)))})
            except Exception:                                      # noqa: BLE001 - account may not exist yet
                out.append({"venue": v, "balance": None, "free": None, "unrealized": 0})
        return out

    def _write(self) -> None:
        now = time.time()
        t0, n0 = self._prev
        if now - t0 >= 1:
            self._rate = round((FEED["ticks"] - n0) / (now - t0), 2)
            self._prev = (now, FEED["ticks"])
        try:
            positions = [{"id": str(p.instrument_id), "side": _label(p.side, _POSITION_SIDE), "qty": _num(p.quantity), "entry": _num(p.avg_px_open),
                          "unrealized": _num(self.portfolio.unrealized_pnl(p.instrument_id).as_decimal()),
                          "strategy": str(p.strategy_id)} for p in self.cache.positions_open()]
            orders = [{"id": str(o.instrument_id), "side": _label(o.side, _ORDER_SIDE), "type": _label(o.order_type, _ORDER_TYPE), "qty": _num(o.quantity),
                       "status": _label(o.status, _ORDER_STATUS)} for o in self.cache.orders_open()]
            snap = {"ts": now, "pid": os.getpid(), "uptime": round(now - STARTED), "feed": {**FEED, "rate": self._rate,
                    "age": None if not FEED["last_tick"] else round(now - FEED["last_tick"], 1)},
                    "instruments_loaded": len(self.cache.instruments()), "strategies": self._strategies(), "accounts": self._accounts(),
                    "positions": positions, "orders": orders,
                    "depth": dict(list(DEPTH.items())[-60:]),
                    "counts": {"orders_total": self.cache.orders_total_count(), "positions_total": self.cache.positions_total_count()}}
            PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(snap))
            tmp.replace(PATH)
        except Exception as exc:                                   # noqa: BLE001 - monitoring must never disturb trading
            self.log.warning(f"status write failed: {type(exc).__name__}: {exc}")
