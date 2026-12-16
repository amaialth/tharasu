"""Intraday equity opening-range breakout (MIS style, long AND short), PAPER ONLY. See orb_base for the rules.

Sizing: risk `eq_risk_rupees` per trade (default 1,000) divided by the stop distance, capped at `eq_max_notional`
(default 2,00,000) per position and `eq_max_positions` (3) open at once. Daily loss cap `eq_daily_loss_cap` (5,000).
App settings: eq_enabled (1), eq_rr (1.5), eq_risk_rupees, eq_max_notional, eq_max_positions, eq_daily_loss_cap.
"""

from __future__ import annotations

import threading

from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.trading.config import StrategyConfig

from india_nt import watchlist as wl
from india_nt.orb_base import ORBBase, px
from backend.intraday_universe import CORE_EQUITIES as DEFAULT_UNIVERSE      # one definition, shared with the daily watch list

px.DEFAULTS.update({"eq_enabled": "1", "eq_rr": "1.5", "eq_risk_rupees": "1000", "eq_max_notional": "200000",
                    "eq_max_positions": "3", "eq_daily_loss_cap": "5000"})


class EquityIntradayORBConfig(StrategyConfig, frozen=True):
    symbols: tuple[str, ...] = DEFAULT_UNIVERSE
    force_market_hours: bool = True
    preload_daily: bool = False              # live node: load earlier days from Upstox history for the filters and the gap rule


class EquityIntradayORB(ORBBase):
    TABLE, EVENT = "eq_intraday_trades", "eq"
    MAX_RANGE_PCT = 0.02

    def _universe(self):
        out = []
        for sym in self.config.symbols:
            inst = self.cache.instrument(InstrumentId.from_str(f"{sym}.NSE"))
            if inst is None:
                self.log.error(f"{sym}: instrument not loaded")
                continue
            out.append((inst, {"und": sym, "lot": 1}))
        return out

    def _preload(self, inst, s: dict) -> None:
        if getattr(self.config, "preload_daily", False):
            from india_nt import daily_history as dh
            key = dh.equity_key(s["und"])
            if key:
                s["ds"].load(dh.load_days(key))

    # ---- the daily watch list: extra stocks added while the node runs (backend/intraday_watchlist.py builds it each morning)
    def on_start(self) -> None:
        super().on_start()
        self._extra_days: dict[str, list] = {}               # symbol -> daily bars, filled by a background thread
        self._refresh_universe(None)
        self.clock.set_timer("watchlist", __import__("pandas").Timedelta(seconds=60), callback=self._refresh_universe)

    def _extras(self) -> dict:
        return {s["und"]: iid for iid, s in self._st.items() if s.get("extra")}

    def _refresh_universe(self, _event) -> None:
        """Every minute: add today's watch-list stocks, drop yesterday's. Never raises (a timer callback in a live node)."""
        try:
            day = self._now().date().isoformat()
            want = []
            if px.setting("intraday_watch_enabled") == "1":
                core = set(self.config.symbols)
                want = [x for x in wl.symbols(px.setting_raw("intraday_watchlist"), day) if x not in core]
            add, drop = wl.plan(want, list(self._extras()))
            fresh = []
            for sym in add:
                iid = InstrumentId.from_str(f"{sym}.NSE")
                if self.cache.instrument(iid) is None or iid in self._st:
                    continue
                self._st[iid] = self._new_state({"und": sym, "lot": 1, "extra": True})
                self.subscribe_quote_ticks(iid)
                fresh.append(sym)
            for sym in drop:
                iid = self._extras()[sym]
                if self._st[iid]["phase"] not in ("pending", "in", "closing"):     # never drop a stock with a trade open
                    self.unsubscribe_quote_ticks(iid)
                    del self._st[iid]
            if fresh:
                self.log.info(f"{type(self).__name__}: watching {len(fresh)} more stocks from today's list: {', '.join(fresh)}")
                self._load_days_in_background(fresh)
            self._apply_loaded_days()
        except Exception as exc:                              # noqa: BLE001
            self.log.error(f"{type(self).__name__} watch-list refresh failed: {exc!r}")

    def _load_days_in_background(self, syms: list[str]) -> None:
        """Earlier days come from the network; do that off the node's event loop and pick the result up on a later tick."""
        if not getattr(self.config, "preload_daily", False):
            return

        def work():
            from india_nt import daily_history as dh
            for sym in syms:
                key = dh.equity_key(sym)
                self._extra_days[sym] = dh.load_days(key) if key else []
        threading.Thread(target=work, daemon=True).start()

    def _apply_loaded_days(self) -> None:
        for sym in list(self._extra_days):
            iid = self._extras().get(sym)
            bars = self._extra_days.pop(sym)
            if iid is not None and bars:
                self._st[iid]["ds"].load(bars)

    def _settings(self) -> dict:
        return {"on": px.setting("eq_enabled") == "1", "rr": float(px.setting("eq_rr")), "cap": float(px.setting("eq_daily_loss_cap")),
                "risk": float(px.setting("eq_risk_rupees")), "notional": float(px.setting("eq_max_notional")),
                "max_open": int(float(px.setting("eq_max_positions")))}

    def _max_open(self) -> int:
        return self._settings()["max_open"]

    def _units(self, s, entry, rng) -> int:
        cfg = self._settings()
        by_risk = int(cfg["risk"] // rng) if rng > 0 else 0          # a stop at the opposite side of the range loses ~rng per share
        by_notional = int(cfg["notional"] // entry)
        return max(0, min(by_risk, by_notional))
