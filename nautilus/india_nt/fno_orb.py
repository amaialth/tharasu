"""Intraday opening-range breakout on index futures (Nifty, Bank Nifty), PAPER ONLY. See orb_base for the rules.

App settings: fno_enabled (1), fno_lots (1), fno_rr (1.5), fno_daily_loss_cap (10000), exits per backend/exit_manager (exit_* settings).
"""

from __future__ import annotations

from nautilus_trader.model.identifiers import Venue
from nautilus_trader.trading.config import StrategyConfig

from india_nt.orb_base import ORBBase, px

NFO = Venue("NFO")


class IndexFutORBConfig(StrategyConfig, frozen=True):
    underlyings: tuple[str, ...] = ("NIFTY", "BANKNIFTY")
    force_market_hours: bool = True          # tests and backtests keep the weekday check; set False to ignore it
    roll_days: int = 3                       # skip a contract this close to expiry
    preload_daily: bool = False              # live node: load earlier days (from the spot index) for the ORB filters


class IndexFutORB(ORBBase):
    TABLE, EVENT = "fno_paper_trades", "fno"

    def _universe(self):
        out, now_ns = [], self.clock.timestamp_ns()
        for und in self.config.underlyings:
            cands = [i for i in self.cache.instruments(venue=NFO)
                     if type(i).__name__ == "FuturesContract" and getattr(i, "underlying", None) == und and i.expiration_ns > now_ns + self.config.roll_days * 86400 * 10**9]
            if not cands:
                self.log.error(f"no live contract for {und}")
                continue
            inst = min(cands, key=lambda i: i.expiration_ns)
            out.append((inst, {"und": und, "lot": int(inst.lot_size)}))
        return out

    def _preload(self, inst, s: dict) -> None:
        if getattr(self.config, "preload_daily", False):
            from india_nt import daily_history as dh
            key = dh.INDEX_KEYS.get(s.get("und", ""))
            if key:
                s["ds"].load(dh.load_days(key))

    def _settings(self) -> dict:
        return {"on": px.setting("fno_enabled") == "1", "rr": float(px.setting("fno_rr")), "cap": float(px.setting("fno_daily_loss_cap")),
                "lots": max(1, int(float(px.setting("fno_lots"))))}

    def _maybe_enter(self, iid, s, bid, ask, day) -> None:
        """Each index can have this strategy switched off on its own (fno_orb_nifty, fno_orb_banknifty; both on by default)."""
        if px.setting(f"fno_orb_{str(s.get('und', '')).lower()}") == "0":
            return
        super()._maybe_enter(iid, s, bid, ask, day)

    def _units(self, s, entry, rng) -> int:
        return s["lot"] * self._settings()["lots"]
