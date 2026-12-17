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
from india_nt import feed_errors, groww_feed, kite_feed, quote_poll, status, volume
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
KITE = "KITE"
GROWW = "GROWW"


def read_setting(key: str) -> str:
    """One value from the app's settings table. Tokens live here; never log them."""
    con = sqlite3.connect(DB, timeout=10)
    try:
        row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    finally:
        con.close()
    return (row[0] if row and row[0] else "").strip()


def read_token() -> str:
    return read_setting("upstox_analytics_token")


def feed_provider() -> str:
    """Which broker feeds the node: 'upstox' (default), 'kite' or 'groww'. Change it in Settings or with ./start-all.sh feed <name>."""
    value = read_setting("feed_provider").lower()
    return value if value in ("upstox", "kite", "groww") else "upstox"


# Index options the node loads: (underlying, Upstox index key, strike width either side of the index price).
OPTION_INDICES = (("NIFTY", "NSE_INDEX|Nifty 50", 1000.0), ("BANKNIFTY", "NSE_INDEX|Nifty Bank", 2500.0))


def index_spot(key: str = "NSE_INDEX|Nifty 50", fallback: float | None = None) -> float | None:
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


# The feed's top 5 bid and offer levels per instrument key, noted while decoding, for the Terminal's order book panel.
LAST_DEPTH: dict[str, tuple[list, list]] = {}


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
            LAST_DEPTH[key] = ([[float(l.bidP), int(l.bidQ)] for l in list(levels)[:5] if l.bidP > 0],
                               [[float(l.askP), int(l.askQ)] for l in list(levels)[:5] if l.askP > 0])
        out[key] = (bid, ask, bq, aq, int(ltpc.ltt or 0))
        if feed.HasField("fullFeed"):
            volume.note(key, feed.fullFeed.marketFF.vtt)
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
        for underlying, index_key, width in OPTION_INDICES:
            for sym, (oc, key, _lot) in load_index_options(index_spot(index_key), underlying, width=width).items():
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
    LABEL = "Upstox"
    CLIENT = UPSTOX

    def __init__(self, loop, msgbus: MessageBus, cache: Cache, clock: LiveClock, provider: UpstoxInstrumentProvider, config):
        super().__init__(loop=loop, client_id=ClientId(self.CLIENT), venue=None, msgbus=msgbus, cache=cache, clock=clock,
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
        self._vol_sent: dict[str, float] = {}
        status.FEED["client"] = self.CLIENT                      # strategies subscribe to VolumeUpdate through this client

    async def _subscribe(self, command) -> None:
        """Custom data (VolumeUpdate) is pushed by this client; there is nothing to start."""

    async def _unsubscribe(self, command) -> None:
        """See _subscribe."""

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
        status.FEED["instruments"] = len(self._wanted)          # also right while only the REST backup is running
        await self._send("sub", [key])

    async def _unsubscribe_quote_ticks(self, command: UnsubscribeQuoteTicks) -> None:
        key = self._provider.keys.get(command.instrument_id)
        if key:
            self._wanted.discard(key)
            status.FEED["instruments"] = len(self._wanted)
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
                        for k, v in quote_poll.parse_volumes(payload).items():
                            volume.note(k, v)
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

    def _emit_volume(self, key: str, iid, now: int) -> None:
        """Publish the day's cumulative volume when it changed. Never raises into the quote path."""
        try:
            cum = volume.latest.get(key)
            if iid is not None and cum and cum != self._vol_sent.get(key):
                self._vol_sent[key] = cum
                self._handle_data(volume.CustomData(volume.DATA_TYPE, volume.VolumeUpdate(iid, cum, now)))
        except Exception:                                       # noqa: BLE001
            pass

    def _on_rows(self, rows: dict, source: str) -> None:
        now = self._clock.timestamp_ns()
        if now / 1e9 > self._next_log:
            self._next_log = now / 1e9 + 30
            via = f"{self.LABEL} feed" if source == "feed" else f"{self.LABEL} quote poll (backup)"
            self._log.info(f"{via} alive: {self._ticks} quote ticks so far, {len(self._wanted)} instruments")
        for key, row in rows.items():
            iid = self._by_key.get(key)
            self._emit_volume(key, iid, now)
            depth = LAST_DEPTH.pop(key, None)
            if depth is not None and iid is not None:
                status.DEPTH[str(iid)] = {"bids": depth[0], "asks": depth[1], "ts": time.time()}
            if iid is None or self._last.get(key) == row:
                continue
            self._last[key] = row
            bid, ask, bq, aq, _ = row
            bq, aq = max(bq, DEPTH_FLOOR), max(aq, DEPTH_FLOOR)
            self._ticks += 1
            status.FEED.update(ticks=self._ticks, last_tick=time.time())
            self._handle_data(QuoteTick(iid, Price(bid, 2), Price(ask, 2), Quantity.from_int(bq), Quantity.from_int(aq), now, now))


class KiteDataClient(UpstoxDataClient):
    """Same node, Kite Connect prices. Instruments still come from Upstox's public instrument file; each one is mapped to its
    Kite instrument token (from Kite's instruments dump, or by the exchange_token<<8|segment formula) so strategies are
    unchanged. Read-only, like the Upstox client.

    Staying inside Kite's limits (https://kite.trade/docs/connect/v3/websocket/): one stream connection per node (Kite
    allows 3 per API key, and run_live.py refuses to start a second node), well under 3,000 instruments, and a 30 s
    silence closes and reopens it. While the stream is down, prices come from GET /quote (1 call a second allowed), as
    the Upstox client does with its quote API. Order updates that Kite sends on the stream are stored for live mode."""

    LABEL = "Kite"
    CLIENT = KITE

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._token_of: dict[str, int] = {}          # Upstox key -> Kite instrument token
        self._key_of: dict[int, str] = {}            # Kite instrument token -> Upstox key
        self._name_of: dict[str, str] = {}           # Upstox key -> "NSE:ITC", for the quote backup

    def _map_tokens(self, api_key: str, access_token: str) -> None:
        from india_nt.instruments import instrument_rows
        meta = {r["instrument_key"]: (r.get("segment", ""), r.get("exchange_token")) for r in instrument_rows()}
        dumps: dict = {}
        for exchange in sorted({kite_feed.EXCHANGE[seg] for seg, _ in meta.values() if seg in kite_feed.EXCHANGE}):
            try:
                dumps.update(kite_feed.fetch_dump(api_key, access_token, exchange))
            except Exception as exc:                 # noqa: BLE001 - the formula still works without the dump
                self._log.warning(f"Kite instruments dump for {exchange} unavailable ({type(exc).__name__}); using the token formula")
        missing = 0
        for key in self._provider.keys.values():
            seg, ext = meta.get(key, ("", None))
            token = dumps.get((kite_feed.EXCHANGE.get(seg, ""), str(ext))) or kite_feed.token_for(seg, ext)
            if token is None:
                missing += 1
                continue
            self._token_of[key] = token
            self._key_of[token] = key
        names: dict = {}
        for exchange in ("NSE", "NFO"):
            try:
                names.update(kite_feed.cached_symbols(exchange))
            except Exception:                        # noqa: BLE001 - only the quote backup needs these
                pass
        self._name_of = {k: names[t] for k, t in self._token_of.items() if t in names}
        self._log.info(f"Kite tokens mapped for {len(self._token_of)} of {len(self._provider.keys)} instruments"
                       + (f" ({missing} have no Kite token and get no prices)" if missing else ""))

    async def _connect(self) -> None:
        await self._instrument_provider.initialize()
        for inst in self._provider.list_all():
            self._handle_data(inst)
        self._by_key = {key: iid for iid, key in self._provider.keys.items()}
        status.FEED.update(provider="kite")
        self._runner = self.create_task(self._run_kite(), log_msg="kite feed")

    def _start_polling(self) -> None:
        if self._poller is None or self._poller.done():
            self._log.warning("Kite feed down: polling Kite quotes as a backup until the stream connects")
            self._poller = self.create_task(self._poll_kite(), log_msg="kite quote poll")

    async def _poll_kite(self) -> None:
        next_warn = 0.0
        while True:
            pairs = [(k, self._name_of[k]) for k in sorted(self._wanted) if k in self._name_of]
            wait = kite_feed.quote_interval(len(pairs), quote_poll.in_session())
            status.FEED.update(source="rest_poll", poll_interval=wait)
            secret = ""
            try:
                api_key, secret = read_setting("kite_api_key"), read_setting("kite_access_token")
                if pairs and api_key and secret:
                    key_of = {name: k for k, name in pairs}
                    names = [name for _, name in pairs]
                    for i in range(0, len(names), kite_feed.QUOTE_BATCH):
                        payload = await self._loop.run_in_executor(None, kite_feed.fetch_quotes, api_key, secret,
                                                                   names[i:i + kite_feed.QUOTE_BATCH])
                        self._on_rows(kite_feed.parse_quotes(payload, key_of), "poll")
                        await asyncio.sleep(1.1)             # Kite allows one quote call a second
            except asyncio.CancelledError:
                raise
            except Exception as exc:                         # noqa: BLE001 - keep polling; the stream may come back
                info = kite_feed.describe(exc, secret)
                wait = max(wait, min(info["retry_after"], 60))
                if time.time() > next_warn:
                    next_warn = time.time() + 60
                    self._log.warning(f"Kite quote poll failed: {info['message']}")
            await asyncio.sleep(wait)

    async def _send(self, method: str, keys: list[str]) -> None:
        tokens = [self._token_of[k] for k in keys if k in self._token_of]
        if self._ws is None or not tokens:
            return
        action = {"sub": "subscribe", "unsub": "unsubscribe"}[method]
        await self._ws.send(json.dumps({"a": action, "v": tokens}))
        if method == "sub":
            await self._ws.send(json.dumps({"a": "mode", "v": ["full", tokens]}))

    async def _run_kite(self) -> None:
        delay = 2
        while True:
            wait = delay
            secret = ""
            try:
                api_key, secret = read_setting("kite_api_key"), read_setting("kite_access_token")
                if not api_key or not secret:
                    raise RuntimeError("no Kite API key or access token saved: log in to Kite in Settings")
                if not self._token_of:
                    await self._loop.run_in_executor(None, self._map_tokens, api_key, secret)
                async with websockets.connect(kite_feed.ws_url(api_key, secret), max_size=None, ping_interval=None) as ws:
                    self._ws = ws
                    delay = 2
                    status.FEED.update(connected=True, instruments=len(self._wanted), since=time.time(),
                                       last_error=None, last_error_status=None)
                    status.FEED["reconnects"] += 1
                    self._stop_polling()
                    self._log.info(f"Kite feed connected, {len(self._wanted)} instruments")
                    await self._send("sub", sorted(self._wanted))
                    while True:
                        # Kite sends a 1-byte heartbeat every second or two, so 30 s of silence means a dead connection.
                        raw = await asyncio.wait_for(ws.recv(), timeout=30)
                        if isinstance(raw, bytes):
                            rows = kite_feed.decode(raw)
                            for t in list(kite_feed.LAST_DEPTH):
                                book = kite_feed.LAST_DEPTH.pop(t)
                                if t in self._key_of:
                                    LAST_DEPTH[self._key_of[t]] = book
                            self._on_rows({self._key_of[t]: row for t, row in rows.items() if t in self._key_of}, "feed")
                        else:
                            self._on_text(raw)
            except asyncio.CancelledError:
                raise
            except Exception as exc:                            # noqa: BLE001 - reconnect on anything
                info = kite_feed.describe(exc, secret)
                if isinstance(exc, RuntimeError):
                    info = {"status": None, "retry_after": kite_feed.TOKEN_RETRY, "message": str(exc)}
                wait = max(delay, info["retry_after"])
                status.FEED.update(last_error=info["message"], last_error_status=info["status"], last_error_at=time.time())
                self._log.warning(f"Kite feed down: {info['message']} Retry in {wait}s")
                if self._token_of:
                    self._start_polling()
            finally:
                self._ws = None
                status.FEED["connected"] = False
            await asyncio.sleep(wait)
            delay = min(delay * 2, 60)

    def _on_text(self, raw: str) -> None:
        try:
            msg = json.loads(raw)
        except ValueError:
            return
        if isinstance(msg, dict) and msg.get("type") == "error":
            self._log.warning(f"Kite feed error message: {str(msg.get('data'))[:200]}")
        elif isinstance(msg, dict) and msg.get("type") == "order" and isinstance(msg.get("data"), dict):
            try:                                         # live mode: Kite's order update for one of the app's orders
                from backend.execution import live
                live.on_postback(msg["data"])
            except Exception:                            # noqa: BLE001 - never disturb the price stream
                pass


class GrowwDataClient(UpstoxDataClient):
    """Same node, Groww Trade API prices (market-depth stream, top of book). Instruments still come from Upstox's public file;
    Groww uses the same exchange tokens. The SDK is blocking and threaded: it is built in an executor, and its callback only
    flags new data, so decoding happens on the node's own loop. No REST backup poll. Read-only, like the other clients."""

    LABEL = "Groww"
    CLIENT = GROWW
    MIN_RETRY = 30                   # token generation is capped (150 a day), so never retry faster than this

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._inst_of: dict[str, dict] = {}                     # Upstox key -> Groww subscription dict
        self._key_of: dict[tuple[str, str, str], str] = {}      # (exchange, segment, token) -> Upstox key
        self._feed = None
        self._access_token = ""                                 # reused across reconnects, dropped on an auth failure
        self._dirty: asyncio.Event | None = None

    def _map_instruments(self) -> None:
        from india_nt.instruments import instrument_rows
        meta = {r["instrument_key"]: (r.get("segment", ""), r.get("exchange_token")) for r in instrument_rows()}
        for key in self._provider.keys.values():
            seg, ext = meta.get(key, ("", None))
            inst = groww_feed.instrument(seg, ext)
            if inst:
                self._inst_of[key] = inst
                self._key_of[(inst["exchange"], inst["segment"], inst["exchange_token"])] = key
        missing = len(self._provider.keys) - len(self._inst_of)
        self._log.info(f"Groww instruments mapped for {len(self._inst_of)} of {len(self._provider.keys)}"
                       + (f" ({missing} are not streamed: indices and other segments)" if missing else ""))

    async def _connect(self) -> None:
        await self._instrument_provider.initialize()
        for inst in self._provider.list_all():
            self._handle_data(inst)
        self._by_key = {key: iid for iid, key in self._provider.keys.items()}
        self._map_instruments()
        status.FEED.update(provider="groww")
        self._runner = self.create_task(self._run_groww(), log_msg="groww feed")

    async def _disconnect(self) -> None:
        if self._runner:
            self._runner.cancel()
        self._close_feed(self._feed)
        self._feed = None

    def _start_polling(self) -> None:
        pass                                                    # the REST backup is Upstox's; with Groww the prices simply pause

    def _on_new_data(self, *_meta) -> None:
        """Runs on the SDK's thread. Only flags that something arrived."""
        try:
            self._loop.call_soon_threadsafe(self._dirty.set)
        except Exception:                                       # noqa: BLE001 - never raise into the SDK thread
            pass

    async def _send(self, method: str, keys: list[str]) -> None:
        insts = [self._inst_of[k] for k in keys if k in self._inst_of]
        if self._feed is None or not insts:
            return
        feed = self._feed
        call = feed.subscribe_market_depth if method == "sub" else feed.unsubscribe_market_depth
        args = (insts, self._on_new_data) if method == "sub" else (insts,)
        await self._loop.run_in_executor(None, lambda: call(*args))

    @staticmethod
    def _close_feed(feed) -> None:
        """Stop the SDK's NATS connection and thread. Best effort: it has no public close."""
        nats = getattr(feed, "_nats_client", None)
        if nats is None:
            return
        try:
            from growwapi import GrowwFeed
            GrowwFeed._nats_clients.pop(getattr(feed, "_client_key", None), None)
            asyncio.run_coroutine_threadsafe(nats._socket.close(), nats._loop)
            nats._loop.call_soon_threadsafe(nats._loop.stop)
        except Exception:                                       # noqa: BLE001
            pass

    def _login_and_connect(self, api_key: str, api_secret: str):
        from growwapi import GrowwAPI, GrowwFeed
        if not self._access_token:
            self._access_token = GrowwAPI.get_access_token(api_key=api_key, secret=api_secret)
        with groww_feed.private_files():                        # the SDK writes its socket token and key seed to files
            return GrowwFeed(GrowwAPI(self._access_token))

    async def _run_groww(self) -> None:
        delay = self.MIN_RETRY
        while True:
            wait = delay
            secrets: list[str] = []
            pump = None
            try:
                api_key, api_secret = read_setting("groww_api_key"), read_setting("groww_api_secret")
                secrets = [api_key, api_secret, self._access_token]
                if not api_key or not api_secret:
                    raise RuntimeError("no Groww API key and secret saved: add them in Settings")
                self._dirty = asyncio.Event()
                self._feed = await self._loop.run_in_executor(None, self._login_and_connect, api_key, api_secret)
                secrets.append(self._access_token)
                delay = self.MIN_RETRY
                await self._send("sub", sorted(self._wanted))
                status.FEED.update(connected=True, instruments=len(self._wanted), since=time.time(),
                                   last_error=None, last_error_status=None)
                status.FEED["reconnects"] += 1
                self._log.info(f"Groww feed connected, {len(self._wanted)} instruments")
                while True:                                     # decode when the SDK says something changed; coalesce bursts
                    await self._dirty.wait()
                    self._dirty.clear()
                    await asyncio.sleep(0.2)
                    rows = groww_feed.rows_from_snapshot(self._feed.get_market_depth(), self._key_of)
                    self._on_rows(rows, "feed")
            except asyncio.CancelledError:
                raise
            except Exception as exc:                            # noqa: BLE001 - reconnect on anything
                info = groww_feed.describe(exc, secrets)
                if isinstance(exc, RuntimeError):
                    info = {"status": None, "retry_after": groww_feed.AUTH_RETRY, "message": str(exc)}
                if info["status"] in (401, 403):
                    self._access_token = ""                      # fetch a fresh one next time
                wait = max(delay, info["retry_after"])
                status.FEED.update(last_error=info["message"], last_error_status=info["status"], last_error_at=time.time())
                self._log.warning(f"Groww feed down: {info['message']} Retry in {wait}s")
            finally:
                self._close_feed(self._feed)
                self._feed = None
                status.FEED["connected"] = False
            await asyncio.sleep(wait)
            delay = min(delay * 2, 300)


class UpstoxLiveDataClientFactory(LiveDataClientFactory):
    @staticmethod
    def create(loop, name, config, msgbus, cache, clock):
        provider = UpstoxInstrumentProvider(list(config.symbols))
        return UpstoxDataClient(loop, msgbus, cache, clock, provider, config)


class KiteLiveDataClientFactory(LiveDataClientFactory):
    @staticmethod
    def create(loop, name, config, msgbus, cache, clock):
        provider = UpstoxInstrumentProvider(list(config.symbols))
        return KiteDataClient(loop, msgbus, cache, clock, provider, config)


class GrowwLiveDataClientFactory(LiveDataClientFactory):
    @staticmethod
    def create(loop, name, config, msgbus, cache, clock):
        provider = UpstoxInstrumentProvider(list(config.symbols))
        return GrowwDataClient(loop, msgbus, cache, clock, provider, config)
