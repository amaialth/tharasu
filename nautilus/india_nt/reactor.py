"""Reactor: watches the app's open paper trades on live quotes and reacts (stop / target).

Exits follow the setting stock_exit_mode (backend/stock_exits.py): fixed (the default) closes only at
reactor_stop_pct / reactor_target_pct; trailing and adaptive move the stop up behind a winner, and adaptive
also moves the target out on a strong push and scratches a loser that recovers after a deep dip.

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
from backend import stock_exits as sx                              # noqa: E402  (stdlib only)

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
        self._positions: dict = {}                                   # trade_id -> exit_manager.Position (P&L % units)
        self._exit_rules = None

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
        self._exit_rules = sx.rules()
        gone = set(self._positions) - {t["id"] for t in trades}
        for trade_id in gone:
            self._positions.pop(trade_id, None)
        try:
            sx.forget(gone)
        except Exception:                                            # noqa: BLE001 - housekeeping only
            pass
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
        if rules["mode"] == "auto" and float(tick.bid_size) == 0:    # nobody is buying (lower circuit): a sale couldn't fill now
            return
        exits = self._exit_rules or sx.rules()
        for t in self._trades.get(sym, []):
            if exits.mode == "fixed":
                kind = px.evaluate(t["entry_price"], bid, t["entry_date"], now.date(), {**rules, "max_days": 10**6},
                                   quantity=t["quantity"])
                if kind is None:
                    continue
                pnl = px.pnl_pct(t["entry_price"], bid, t["quantity"])           # after charges, as the app shows it
                detail = (f"bid Rs {bid:.2f} vs entry Rs {t['entry_price']:.2f} ({pnl:+.2f}% after charges), {t['quantity']} sh, "
                          f"rule {rules['stop_pct'] if kind == 'stop' else rules['target_pct']:+g}%, mode {rules['mode']}")
            else:
                pnl = px.pnl_pct(t["entry_price"], bid, t["quantity"])
                pos = self._positions.get(t["id"])
                if pos is None:
                    pos = self._positions[t["id"]] = sx.load(t["id"], rules["stop_pct"], rules["target_pct"])
                kind = sx.step(t["id"], pnl, pos, exits)
                if kind is None:
                    continue
                detail = (f"bid Rs {bid:.2f} vs entry Rs {t['entry_price']:.2f} ({pnl:+.2f}% after charges), {t['quantity']} sh, "
                          f"stop {pos.stop:+.2f}% (first {rules['stop_pct']:+g}%), target {pos.target:+.2f}%, "
                          f"best {pos.best_r * abs(rules['stop_pct']):+.2f}%, exits {exits.mode}, mode {rules['mode']}")
            if px.record_event(t["id"], sym, kind, bid, detail):
                self.decisions.append((t["id"], sym, kind, bid))
                self.log.warning(f"{kind.upper()} {sym}: {detail}")
                if rules["mode"] == "auto" and px.close_trade_at(t["id"], bid, kind):
                    self._trades[sym] = [x for x in self._trades.get(sym, []) if x["id"] != t["id"]]   # closed: stop watching it
                    self._positions.pop(t["id"], None)
