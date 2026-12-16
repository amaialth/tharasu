"""Cumulative day volume from the Upstox feed, delivered to strategies as Nautilus custom data (VolumeUpdate).

QuoteTick has no volume field, so a true VWAP could not be computed from quotes alone. Decoders call note() when a message
carries the day's traded volume; the data client then emits a VolumeUpdate for each instrument whose volume changed. Works the same
in a backtest (the harness adds VolumeUpdate data under CLIENT) and live (the data client routes it). Feeds without volume
(Groww's depth stream) emit nothing, and a strategy that needs it simply does not trade.
"""

from __future__ import annotations

from nautilus_trader.core.data import Data
from nautilus_trader.model.data import CustomData, DataType  # noqa: F401  (CustomData is re-exported for the data clients)
from nautilus_trader.model.identifiers import ClientId

from india_nt import status


class VolumeUpdate(Data):
    """Cumulative volume traded today for one instrument."""

    def __init__(self, instrument_id, volume: float, ts: int):
        self.instrument_id = instrument_id
        self.volume = float(volume)
        self._ts = ts

    @property
    def ts_event(self) -> int:
        return self._ts

    @property
    def ts_init(self) -> int:
        return self._ts


DATA_TYPE = DataType(VolumeUpdate)
latest: dict[str, float] = {}          # Upstox instrument key -> latest cumulative volume seen by a decoder


def note(key: str, cumulative) -> None:
    """Remember a decoded day-volume reading. Never raises: a missing or odd value is ignored."""
    try:
        v = float(cumulative)
    except (TypeError, ValueError):
        return
    if v > 0:
        latest[key] = v


def client_id() -> ClientId:
    """The data client that serves VolumeUpdate: the live feed client, or the backtest harness's stand-in."""
    return ClientId(status.FEED.get("client") or "VOL")
