"""Intraday equity opening-range breakout (MIS style, long AND short), PAPER ONLY. See orb_base for the rules.

Sizing: risk `eq_risk_rupees` per trade (default 1,000) divided by the stop distance, capped at `eq_max_notional`
(default 2,00,000) per position and `eq_max_positions` (3) open at once. Daily loss cap `eq_daily_loss_cap` (5,000).
App settings: eq_enabled (1), eq_rr (1.5), eq_risk_rupees, eq_max_notional, eq_max_positions, eq_daily_loss_cap.
"""

from __future__ import annotations

from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.trading.config import StrategyConfig

from india_nt.orb_base import ORBBase, px

DEFAULT_UNIVERSE = ("RELIANCE", "HDFCBANK", "ICICIBANK", "INFY", "TCS", "SBIN", "BHARTIARTL", "ITC", "LT", "AXISBANK")
px.DEFAULTS.update({"eq_trail_r": "1", "eq_enabled": "1", "eq_rr": "1.5", "eq_risk_rupees": "1000", "eq_max_notional": "200000",
                    "eq_max_positions": "3", "eq_daily_loss_cap": "5000"})


class EquityIntradayORBConfig(StrategyConfig, frozen=True):
    symbols: tuple[str, ...] = DEFAULT_UNIVERSE
    force_market_hours: bool = True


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

    def _settings(self) -> dict:
        return {"on": px.setting("eq_enabled") == "1", "rr": float(px.setting("eq_rr")), "cap": float(px.setting("eq_daily_loss_cap")),
                "risk": float(px.setting("eq_risk_rupees")), "notional": float(px.setting("eq_max_notional")),
                "max_open": int(float(px.setting("eq_max_positions"))), "trail_r": float(px.setting("eq_trail_r"))}

    def _max_open(self) -> int:
        return self._settings()["max_open"]

    def _units(self, s, entry, rng) -> int:
        cfg = self._settings()
        by_risk = int(cfg["risk"] // rng) if rng > 0 else 0          # a stop at the opposite side of the range loses ~rng per share
        by_notional = int(cfg["notional"] // entry)
        return max(0, min(by_risk, by_notional))
