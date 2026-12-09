"""The app's heartbeat: one loop that keeps every module in step.

Nothing here is a new source of truth. Each tick re-reads what the modules
already know — prices, the open book, the market state, today's picks — and
pushes the result to anyone watching, so no screen has to poll and no two
screens can disagree.

What runs on each tick, and how often:

    every 5 s   live quotes for the open book (intraday bars), pushed
    every 5 min today's recommendation snapshot for the scanned universe
    every tick  market state: open/closed, IST clock, staleness of the data
    every day   at 16:45 IST on a trading day, open the day's paper trades

The last one is the autonomy: the app opens its own paper trades after the
close without a human clicking anything. It is guarded so that it runs once per
day, never on a weekend or holiday, and never twice if the process restarts.

Honesty about latency: Yahoo's cheapest quote is a 1-minute bar that lags by
about 45 seconds, so "live" here means "as fresh as the free feed allows" — the
tick interval is 5 seconds, not the data's resolution. Kite's tick feed would be
truly real-time but needs the paid market-data add-on on the Kite developer
account; until that is on, this is what the app can honestly claim.
"""

from __future__ import annotations

import asyncio
import json
import threading
from datetime import date, datetime, time as dtime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

# How often to refresh the open book's quotes.
QUOTE_SECONDS = 5
# How often to re-scan for today's picks. Five minutes: the recommender is
# cheap but not free, and the underlying signals are daily bars.
RECO_SCAN_SECONDS = 300
# How often to push a state frame even when nothing changed.
STATE_SECONDS = 5
# The paper runner's trigger, in IST.
AUTONOMY_AT = dtime(16, 45)
# Settings key holding the IST date the paper runner last ran for.
AUTONOMY_SETTING_KEY = "paper_runner_last_run_date"


def _now_ist() -> datetime:
    return datetime.now(IST)


def market_state() -> dict:
    """Open/closed, IST clock, and the freshness of what the app is showing."""
    from tradingagents.utils.market_calendar import is_trading_day

    now = _now_ist()
    minutes = now.hour * 60 + now.minute
    trading_day = is_trading_day(now.date())
    is_open = trading_day and 9 * 60 + 15 <= minutes <= 15 * 60 + 30
    return {
        "now_ist": now.isoformat(timespec="seconds"),
        "trading_day": trading_day,
        "market_open": is_open,
        # The app's autonomous step is after the close, on a trading day only.
        "autonomy_due": trading_day and minutes >= AUTONOMY_AT.hour * 60 + AUTONOMY_AT.minute,
    }


class Heartbeat:
    """One background loop, many subscribers.

    Modules read the latest frame instead of fetching on their own; the loop is
    the only thing that talks to Yahoo on a timer.
    """

    def __init__(self):
        self._subscribers: list[asyncio.Queue] = []
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop = threading.Event()

        self.last_frame: dict = {}
        self.last_picks_frame: dict = {}
        self.last_quotes_at: str | None = None
        self.last_scan_at: str | None = None
        self.last_autonomy_at: str | None = None
        self.autonomy_result: dict | None = None
        self._autonomy_ran_for: date | None = None
        self.ticks = 0

    # ---------- subscribers ----------

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=8)
        with self._lock:
            self._subscribers.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        with self._lock:
            if queue in self._subscribers:
                self._subscribers.remove(queue)

    def _publish(self, frame: dict) -> None:
        self.last_frame = frame
        if frame.get("type") == "picks":
            self.last_picks_frame = frame
        with self._lock:
            queues = list(self._subscribers)
        for queue in queues:
            try:
                queue.put_nowait(frame)
            except asyncio.QueueFull:
                # A slow reader gets the next frame instead of blocking the loop.
                pass

    # ---------- work ----------

    def _quotes(self) -> dict:
        from backend.simulation import open_positions_with_live_pnl

        trades = open_positions_with_live_pnl()
        self.last_quotes_at = _now_ist().isoformat(timespec="seconds")
        return {
            "type": "prices",
            "trades": [
                {
                    "id": t["id"],
                    "ticker": t["ticker"],
                    "entry_price": t["entry_price"],
                    "current_price": t.get("current_price"),
                    "current_price_time": t.get("current_price_time"),
                    "price_interval": t.get("price_interval"),
                    "unrealized_pnl": t.get("unrealized_pnl"),
                    "unrealized_pnl_pct": t.get("unrealized_pnl_pct"),
                }
                for t in trades
            ],
            "count": len(trades),
            "total_unrealized_pnl": round(
                sum((t.get("unrealized_pnl") or 0) for t in trades), 2
            ),
        }

    def _picks(self) -> dict:
        """Today's recommendation snapshot — the same numbers every screen shows."""
        from backend.recommender import recommend

        rec = recommend(universe="nifty100")
        self.last_scan_at = _now_ist().isoformat(timespec="seconds")

        # recommend() groups by strength, it has no single "picks" list. Reading
        # the wrong key silently produced an empty frame every five minutes.
        buckets = [
            ("STRONG BUY", rec.get("strong_buys") or []),
            ("BUY", rec.get("buys") or []),
        ]
        top = [
            {
                "ticker": p.get("ticker"),
                "direction": p.get("direction") or label,
                "score": p.get("score"),
                "confidence": p.get("confidence"),
            }
            for label, group in buckets
            for p in group[:5]
        ]
        return {
            "type": "picks",
            "universe": "nifty100",
            "total": len(rec.get("strong_buys") or []) + len(rec.get("buys") or []),
            "with_signals": rec.get("total_with_signals"),
            "market_bias": rec.get("market_bias"),
            "top": top[:10],
        }

    def _maybe_autonomy(self, state: dict) -> dict | None:
        """After the close, on a trading day, open the day's paper trades once."""
        if not state["autonomy_due"]:
            return None
        # The daily run now belongs to backend.paper_scheduler (a separate launchd
        # job that retries, reports and survives web restarts). Running it here as
        # well would open two batches, so this path is opt-in.
        import os

        if os.environ.get("TRADINGAGENTS_INPROC_AUTONOMY", "0") != "1":
            return None
        today = _now_ist().date()
        if self._autonomy_ran_for == today:
            return None
        # The claim is also saved in the database: the service is restarted
        # automatically, and an in-memory claim alone let every restart after
        # the close open another batch of trades the same day.
        from backend.db import get_setting, set_setting

        if get_setting(AUTONOMY_SETTING_KEY) == today.isoformat():
            self._autonomy_ran_for = today
            return None
        # Claim the day before doing the work, so two threads (or a restart
        # mid-run) cannot both run it.
        self._autonomy_ran_for = today
        set_setting(AUTONOMY_SETTING_KEY, today.isoformat())
        try:
            from backend.paper_runner import run_daily_paper_trades

            result = run_daily_paper_trades(universe="nifty100")
        except Exception as exc:  # noqa: BLE001 - an autonomy failure is reported
            result = {"error": repr(exc)}
        self.last_autonomy_at = _now_ist().isoformat(timespec="seconds")
        self.autonomy_result = result
        return result

    # ---------- loop ----------

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        loop.run_until_complete(self._loop_forever())

    async def _loop_forever(self) -> None:
        next_scan = 0.0
        while not self._stop.is_set():
            started = loop_time = asyncio.get_event_loop().time()
            try:
                state = await asyncio.to_thread(market_state)

                quotes = await asyncio.to_thread(self._quotes)
                self._publish({**quotes, "state": state})

                if loop_time >= next_scan:
                    picks = await asyncio.to_thread(self._picks)
                    self._publish({**picks, "state": state})
                    next_scan = loop_time + RECO_SCAN_SECONDS

                autonomy = await asyncio.to_thread(self._maybe_autonomy, state)
                if autonomy is not None:
                    self._publish({
                        "type": "autonomy",
                        "result": autonomy,
                        "state": state,
                    })

                self.ticks += 1
            except Exception as exc:  # noqa: BLE001 - the heartbeat must not die
                self._publish({"type": "error", "message": repr(exc)})

            elapsed = asyncio.get_event_loop().time() - started
            await asyncio.sleep(max(0.0, QUOTE_SECONDS - elapsed))

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="heartbeat", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def status(self) -> dict:
        return {
            "running": bool(self._thread and self._thread.is_alive()),
            "ticks": self.ticks,
            "quote_seconds": QUOTE_SECONDS,
            "scan_seconds": RECO_SCAN_SECONDS,
            "last_quotes_at": self.last_quotes_at,
            "last_scan_at": self.last_scan_at,
            "last_autonomy_at": self.last_autonomy_at,
            "autonomy_result": self.autonomy_result,
            "autonomy_at_ist": AUTONOMY_AT.strftime("%H:%M"),
            **market_state(),
        }


heartbeat = Heartbeat()
