"""Upstox market-data adapter for Nautilus (data only, read-only). Prices come from Upstox's Market Data
Feed V3 websocket with a read-only extended/analytics token saved in the app. There is no execution client:
when fills are needed later they will be simulated by Nautilus's sandbox venue, never sent to a broker."""

from __future__ import annotations

import asyncio
import time
import json
import sqlite3
import urllib.request
import uuid
from pathlib import Path

import websockets
from nautilus_trader.cache.cache import Cache
from nautilus_trader.common.component import LiveClock, MessageBus
from nautilus_trader.common.providers import InstrumentProvider
from nautilus_trader.config import InstrumentProviderConfig
from india_nt import feed_errors, quote_poll, status
from nautilus_trader.data.messages import SubscribeQuoteTicks, UnsubscribeQuoteTicks
from nautilus_trader.live.config import LiveDataClientConfig
from nautilus_trader.live.data_client import LiveMarketDataClient
from nautilus_trader.live.factories import LiveDataClientFactory
from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.identifiers import ClientId, InstrumentId
from nautilus_trader.model.objects import Price, Quantity

from india_nt.instruments import NSE, load_equities
from india_nt.instruments_fno import load_index_futures
from india_nt.instruments_opt import load_index_options

UA = "Mozilla/5.0 (paper-trader; read-only quotes)"
AUTH_URL = "https://api.upstox.com/v3/feed/market-data-feed/authorize"
DB = Path("~/.tradingagents/trading_agent.db").expanduser()
UPSTOX = "UPSTOX"


def read_token() -> str:
    """The token lives in the app's settings table. Never logged."""
    con = sqlite3.connect(DB, timeout=10)
    try:
        row = con.execute("SELECT value FROM settings WHERE key='upstox_analytics_token'").fetchone()
    finally:
        con.close()
    return (row[0] if row and row[0] else "").strip()


def index_spot(key: str = "NSE_INDEX|Nifty 50", fallback: float = 26000.0) -> float:
    """Latest index price (REST last-traded price) used only to choose which option strikes to load."""
    import urllib.parse
    try:
        url = "https://api.upstox.com/v3/market-quote/ltp?" + urllib.parse.urlencode({"instrument_key": key})
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": UA, "Authorization": f"Bearer {read_token()}"})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.load(r)["data"]
        return float(next(iter(data.values()))["last_price"])
    except Exception:                                    # noqa: BLE001 - a wrong spot only shifts which strikes are loaded
        return fallback


def decode_feed(raw: bytes) -> dict[str, tuple[float, float, int, int, int]]:
    """Protobuf FeedResponse -> {instrument_key: (bid, ask, bid_qty, ask_qty, ltt_ms)}. Skips feeds with no price."""
    from upstox_client.feeder.proto import MarketDataFeedV3_pb2 as pb
    msg = pb.FeedResponse()
    msg.ParseFromString(raw)
    out = {}
    for key, feed in msg.feeds.items():
        ltpc = feed.fullFeed.marketFF.ltpc if feed.HasField("fullFeed") else feed.ltpc
        ltp = float(ltpc.ltp)
        if ltp <= 0:
            continue
        bid = ask = ltp
        bq = aq = 1
        levels = feed.fullFeed.marketFF.marketLevel.bidAskQuote if feed.HasField("fullFeed") else []
        if len(levels):
            q = levels[0]
            if q.bidP > 0 and q.askP > 0 and q.bidP <= q.askP:
                bid, ask, bq, aq = float(q.bidP), float(q.askP), max(int(q.bidQ), 1), max(int(q.askQ), 1)
        out[key] = (bid, ask, bq, aq, int(ltpc.ltt or 0))
    return out


# The feed gives only the top of the book, and a close order that meets a top size of 1 share filled 1 of 526 and left the rest
# open. Paper orders are small next to the real depth of these liquid contracts, so quote at least this much at the top.
DEPTH_FLOOR = 100_000

class UpstoxInstrumentProvider(InstrumentProvider):
    def __init__(self, symbols: list[str]):
        super().__init__(config=InstrumentProviderConfig(load_all=True))
        self._symbols = symbols
        self.keys: dict[InstrumentId, str] = {}

    async def load_all_async(self, filters: dict | None = None) -> None:
        for sym, (eq, key) in load_equities(self._symbols or None).items():
            self.add(eq)
            self.keys[eq.id] = key
        for sym, (fc, key, _lot) in load_index_futures().items():
            self.add(fc)
            self.keys[fc.id] = key
        for sym, (oc, key, _lot) in load_index_options(index_spot()).items():
            self.add(oc)
            self.keys[oc.id] = key
        try:                                              # broker names for shadow/live orders (backend/execution)
            from backend.execution import symbols as xs
            for iid, key in self.keys.items():
                xs.register(str(iid), key)
        except Exception:                                 # noqa: BLE001 - never block loading instruments
            pass


class UpstoxDataClientConfig(LiveDataClientConfig, frozen=True):
    symbols: tuple[str, ...] = ()


class UpstoxDataClient(LiveMarketDataClient):
    def __init__(self, loop, msgbus: MessageBus, cache: Cache, clock: LiveClock, provider: UpstoxInstrumentProvider, config):
        super().__init__(loop=loop, client_id=ClientId(UPSTOX), venue=None, msgbus=msgbus, cache=cache, clock=clock,
                         instrument_provider=provider, config=config)
        self._provider = provider
        self._ws = None
        self._runner: asyncio.Task | None = None
        self._wanted: set[str] = set()
        self._by_key: dict[str, InstrumentId] = {}
        self._last: dict[str, tuple] = {}
        self._ticks = 0
        self._next_log = 0.0
        self._poller: asyncio.Task | None = None

    async def _connect(self) -> None:
        await self._instrument_provider.initialize()
        for inst in self._provider.list_all():
            self._handle_data(inst)
        self._by_key = {key: iid for iid, key in self._provider.keys.items()}
        self._runner = self.create_task(self._run(), log_msg="upstox feed")

    async def _disconnect(self) -> None:
        if self._runner:
            self._runner.cancel()
        self._stop_polling()
        if self._ws:
            await self._ws.close()

    async def _subscribe_quote_ticks(self, command: SubscribeQuoteTicks) -> None:
        key = self._provider.keys.get(command.instrument_id)
        if not key:
            self._log.error(f"no Upstox key for {command.instrument_id}")
            return
        self._wanted.add(key)
        await self._send("sub", [key])

    async def _unsubscribe_quote_ticks(self, command: UnsubscribeQuoteTicks) -> None:
        key = self._provider.keys.get(command.instrument_id)
        if key:
            self._wanted.discard(key)
            await self._send("unsub", [key])

    async def _send(self, method: str, keys: list[str]) -> None:
        if self._ws is None or not keys:
            return
        msg = {"guid": uuid.uuid4().hex[:20], "method": method, "data": {"mode": "full", "instrumentKeys": keys}}
        await self._ws.send(json.dumps(msg).encode())          # binary frame, as the API requires

    def _authorize(self) -> str:
        req = urllib.request.Request(AUTH_URL, headers={"Accept": "application/json", "User-Agent": UA,
                                                        "Authorization": f"Bearer {read_token()}"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r)["data"]["authorized_redirect_uri"]

    async def _run(self) -> None:
        delay = 2
        while True:
            wait = delay
            step = "authorize"
            try:
                uri = await self._loop.run_in_executor(None, self._authorize)
                step = "feed"
                async with websockets.connect(uri, max_size=None, ping_interval=20) as ws:
                    self._ws = ws
                    delay = 2
                    status.FEED.update(connected=True, instruments=len(self._wanted), since=time.time(),
                                       last_error=None, last_error_status=None)
                    status.FEED["reconnects"] += 1
                    self._stop_polling()
                    self._log.info(f"Upstox feed connected, {len(self._wanted)} instruments")
                    await self._send("sub", sorted(self._wanted))
                    async for raw in ws:
                        if isinstance(raw, bytes):
                            self._on_feed(raw)
            except asyncio.CancelledError:
                raise
            except Exception as exc:                            # noqa: BLE001 - reconnect on anything
                info = feed_errors.describe(exc, step)
                wait = max(delay, info["retry_after"])
                status.FEED.update(last_error=info["message"], last_error_status=info["status"], last_error_at=time.time())
                self._log.warning(f"Upstox feed down: {info['message']} Retry in {wait}s")
                self._start_polling()
            finally:
                self._ws = None
                status.FEED["connected"] = False
            await asyncio.sleep(wait)
            delay = min(delay * 2, 60)

    # While the websocket is refused, keep prices flowing from the REST full-quote API (see quote_poll.py).
    def _start_polling(self) -> None:
        if self._poller is None or self._poller.done():
            self._log.warning("Upstox feed down: polling REST quotes as a backup until the feed connects")
            self._poller = self.create_task(self._poll(), log_msg="upstox quote poll")

    def _stop_polling(self) -> None:
        if self._poller is not None and not self._poller.done():
            self._poller.cancel()
            self._log.info("Upstox feed back: stopped polling REST quotes")
        self._poller = None
        status.FEED.update(source="websocket", poll_interval=None)

    async def _poll(self) -> None:
        next_warn = 0.0
        while True:
            keys = sorted(self._wanted)
            wait = quote_poll.interval(len(keys))
            status.FEED.update(source="rest_poll", poll_interval=wait)
            try:
                if keys:
                    token = read_token()
                    for chunk in quote_poll.batches(keys):
                        payload = await self._loop.run_in_executor(None, quote_poll.fetch, chunk, token)
                        self._on_rows(quote_poll.parse_quotes(payload), "poll")
            except asyncio.CancelledError:
                raise
            except Exception as exc:                            # noqa: BLE001 - keep polling; the websocket may come back
                info = feed_errors.describe(exc, "quotes")
                wait = max(wait, info["retry_after"])
                if time.time() > next_warn:
                    next_warn = time.time() + 60
                    self._log.warning(f"Upstox quote poll failed: {info['message']}")
            await asyncio.sleep(wait)

    def _on_feed(self, raw: bytes) -> None:
        self._on_rows(decode_feed(raw), "feed")

    def _on_rows(self, rows: dict, source: str) -> None:
        now = self._clock.timestamp_ns()
        if now / 1e9 > self._next_log:
            self._next_log = now / 1e9 + 30
            via = "Upstox feed" if source == "feed" else "Upstox quote poll (backup)"
            self._log.info(f"{via} alive: {self._ticks} quote ticks so far, {len(self._wanted)} instruments")
        for key, row in rows.items():
            iid = self._by_key.get(key)
            if iid is None or self._last.get(key) == row:
                continue
            self._last[key] = row
            bid, ask, bq, aq, _ = row
            bq, aq = max(bq, DEPTH_FLOOR), max(aq, DEPTH_FLOOR)
            self._ticks += 1
            status.FEED.update(ticks=self._ticks, last_tick=time.time())
            self._handle_data(QuoteTick(iid, Price(bid, 2), Price(ask, 2), Quantity.from_int(bq), Quantity.from_int(aq), now, now))


class UpstoxLiveDataClientFactory(LiveDataClientFactory):
    @staticmethod
    def create(loop, name, config, msgbus, cache, clock):
        provider = UpstoxInstrumentProvider(list(config.symbols))
        return UpstoxDataClient(loop, msgbus, cache, clock, provider, config)
