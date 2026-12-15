"""Reactor: watches the app's open paper trades on live quotes and reacts (stop / target).

Same Strategy class runs in a live TradingNode and in a BacktestEngine. It places NO orders. It records
events (and, only if reactor_mode=auto, closes the PAPER trade). Telegram delivery is done by the app's
scheduler from the paper_events table, so there is one notification path.
"""

from __future__ import annotations

import sys
from datetime import datetime, time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo

from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.trading.config import StrategyConfig
from nautilus_trader.trading.strategy import Strategy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))      # repo root, for backend.paper_exits (stdlib only)
from backend import paper_exits as px                              # noqa: E402

IST = ZoneInfo("Asia/Kolkata")


def market_open(now: datetime) -> bool:
    now = now.astimezone(IST)
    return now.weekday() < 5 and dtime(9, 15) <= now.time() <= dtime(15, 30)


class ReactorConfig(StrategyConfig, frozen=True):
    refresh_seconds: int = 60
    force_market_hours: bool = True        # tests and replays switch this off


class Reactor(Strategy):
    def __init__(self, config: ReactorConfig):
        super().__init__(config)
        self._trades: dict[str, list[dict]] = {}
        self._subscribed: set[InstrumentId] = set()
        self.decisions: list[tuple[int, str, str, float]] = []      # (trade_id, ticker, kind, price) for tests

    def on_start(self) -> None:
        px.ensure_tables()
        self._refresh(None)
        self.clock.set_timer("refresh", __import__("pandas").Timedelta(seconds=self.config.refresh_seconds),
                             callback=self._refresh)

    def _refresh(self, _event) -> None:
        trades = px.active_trades()
        self._trades = {}
        for t in trades:
            self._trades.setdefault(t["ticker"].replace(".NS", ""), []).append(t)
        for sym in self._trades:
            iid = InstrumentId.from_str(f"{sym}.NSE")
            if iid not in self._subscribed and self.cache.instrument(iid) is not None:
                self.subscribe_quote_ticks(iid)
                self._subscribed.add(iid)
        self.log.info(f"watching {len(self._subscribed)} stocks for {len(trades)} open paper trades")

    def on_quote_tick(self, tick: QuoteTick) -> None:
        now = datetime.fromtimestamp(self.clock.timestamp_ns() / 1e9, tz=IST)
        if self.config.force_market_hours and not market_open(now):
            return
        sym = tick.instrument_id.symbol.value
        rules = px.rules()
        bid = float(tick.bid_price)                                  # a long position exits at the bid
        for t in self._trades.get(sym, []):
            kind = px.evaluate(t["entry_price"], bid, t["entry_date"], now.date(), {**rules, "max_days": 10**6},
                               quantity=t["quantity"])
            if kind is None:
                continue
            pnl = px.pnl_pct(t["entry_price"], bid, t["quantity"])           # after charges, as the app shows it
            detail = (f"bid Rs {bid:.2f} vs entry Rs {t['entry_price']:.2f} ({pnl:+.2f}% after charges), {t['quantity']} sh, "
                      f"rule {rules['stop_pct'] if kind == 'stop' else rules['target_pct']:+g}%, mode {rules['mode']}")
            if px.record_event(t["id"], sym, kind, bid, detail):
                self.decisions.append((t["id"], sym, kind, bid))
                self.log.warning(f"{kind.upper()} {sym}: {detail}")
                if rules["mode"] == "auto":
                    px.close_trade_at(t["id"], bid, kind)
