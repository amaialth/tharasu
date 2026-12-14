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
FEED: dict = {"connected": False, "ticks": 0, "last_tick": None, "instruments": 0, "since": None, "reconnects": 0}
STRATS: dict = {}          # name -> strategy object
STARTED = time.time()


class MonitorConfig(ActorConfig, frozen=True):
    interval_seconds: int = 3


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

    def _strategies(self) -> list[dict]:
        out = []
        for name, st in STRATS.items():
            row = {"name": name, "kind": type(st).__name__, "instruments": []}
            for iid, s in getattr(st, "_st", {}).items():
                row["instruments"].append({"id": str(iid), "phase": s.get("phase"), "hi": _num(s.get("hi")), "lo": _num(s.get("lo")),
                                           "stop": _num(s.get("stop")), "target": _num(s.get("target")), "side": str(s.get("side") or "")})
            if hasattr(st, "phase") and not hasattr(st, "_st"):          # options strategy keeps one state
                row["instruments"].append({"id": str(st.opt or st.sig), "phase": st.phase, "hi": _num(st.hi), "lo": _num(st.lo),
                                           "stop": None, "target": None, "side": "CALL/PUT"})
            out.append(row)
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
            positions = [{"id": str(p.instrument_id), "side": str(p.side).split(".")[-1], "qty": _num(p.quantity), "entry": _num(p.avg_px_open),
                          "unrealized": _num(self.portfolio.unrealized_pnl(p.instrument_id).as_decimal())} for p in self.cache.positions_open()]
            orders = [{"id": str(o.instrument_id), "side": str(o.side).split(".")[-1], "type": str(o.order_type).split(".")[-1], "qty": _num(o.quantity),
                       "status": str(o.status).split(".")[-1]} for o in self.cache.orders_open()]
            snap = {"ts": now, "pid": os.getpid(), "uptime": round(now - STARTED), "feed": {**FEED, "rate": self._rate,
                    "age": None if not FEED["last_tick"] else round(now - FEED["last_tick"], 1)},
                    "instruments_loaded": len(self.cache.instruments()), "strategies": self._strategies(), "accounts": self._accounts(),
                    "positions": positions, "orders": orders,
                    "counts": {"orders_total": self.cache.orders_total_count(), "positions_total": self.cache.positions_total_count()}}
            PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(snap))
            tmp.replace(PATH)
        except Exception as exc:                                   # noqa: BLE001 - monitoring must never disturb trading
            self.log.warning(f"status write failed: {type(exc).__name__}: {exc}")
