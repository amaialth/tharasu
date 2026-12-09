"""Event bus for the Mission Control command centre.

One bus, two audiences: an SSE endpoint that pushes frames to the dashboard, and
the existing agent-graph WebSocket that the analysis page already uses. A run
publishes to the bus and does not care who is listening or how many.

Design constraints, in order of importance:

* **Never block the run.** Publishing appends to an in-memory ring and hands the
  frame to each subscriber queue with ``put_nowait``. A slow reader misses a
  frame; the model run never waits for a browser.
* **Never invent a state.** A frame that the run did not produce is not emitted.
  Where the pipeline is deterministic and has no LLM confidence, ``confidence``
  is ``None`` rather than a plausible-looking number.
* **Say which environment.** ``mode`` is always PAPER: this app has no live
  execution path, so a LIVE label would be a lie the UI could display.

Frame types (the requirement's ``SwarmEvent.type``):
    EDGE_HANDOFF   one agent handed work to another
    NODE_STATE     a node started, progressed or finished
    DEBATE_MSG     a bull/bear/risk argument landed
    RISK_CHECK     one guardrail's verdict
    ORDER_EVENT    an order was routed (PAPER) or refused
    RUN_STATE      a run began or ended
    BUS_RESET      the buffer was cleared (new command-centre session)
"""

from __future__ import annotations

import asyncio
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any, Literal

EventType = Literal[
    "EDGE_HANDOFF", "NODE_STATE", "DEBATE_MSG", "RISK_CHECK", "ORDER_EVENT", "RUN_STATE",
]

# Bounded so a long session cannot grow without limit, generous enough that the
# dashboard can backfill a full panel on connect.
MAX_FRAMES = 2000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class EventBus:
    """Ring buffer of recent frames plus per-subscriber queues."""

    def __init__(self, maxlen: int = MAX_FRAMES):
        self._frames: deque[dict] = deque(maxlen=maxlen)
        self._subscribers: list[asyncio.Queue] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()
        self.seq = 0

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Remember the app's loop so worker threads can enqueue safely."""
        self._loop = loop

    def bind_running_loop(self) -> asyncio.AbstractEventLoop | None:
        """Bind to the caller's loop the first time a request arrives.

        A publish can happen before anyone has asked for the stream (a routine,
        for instance, runs the paper trades unobserved). Binding lazily here
        means a frame published from a worker thread still reaches the browser
        the moment one connects.
        """
        if self._loop is None:
            try:
                self._loop = asyncio.get_running_loop()
            except RuntimeError:
                return None
        return self._loop

    # ---------- publish ----------

    def publish(self, event_type: EventType, **fields: Any) -> dict:
        """Build, record and fan out one frame. Safe from any thread."""
        with self._lock:
            self.seq += 1
            frame = {
                "seq": self.seq,
                "type": event_type,
                "mode": fields.pop("mode", "PAPER"),
                "timestamp": fields.pop("timestamp", None) or _now(),
                **fields,
            }
            self._frames.append(frame)
            subscribers = list(self._subscribers)

        for queue in subscribers:
            self._deliver(queue, frame)
        return frame

    def _deliver(self, queue: asyncio.Queue, frame: dict) -> None:
        """Put a frame on a subscriber queue from whichever thread we are on."""
        def _put() -> None:
            try:
                queue.put_nowait(frame)
            except asyncio.QueueFull:
                pass  # a slow reader skips a frame; the run never waits

        loop = self._loop
        if loop is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            _put()
        else:
            # Called from the analysis worker thread.
            loop.call_soon_threadsafe(_put)

    # ---------- subscribe ----------

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        with self._lock:
            self._subscribers.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        with self._lock:
            if queue in self._subscribers:
                self._subscribers.remove(queue)

    # ---------- read ----------

    def recent(self, limit: int = 200, since_seq: int = 0) -> list[dict]:
        with self._lock:
            frames = [f for f in self._frames if f["seq"] > since_seq]
        return frames[-limit:]

    def reset(self) -> None:
        """Drop the buffer and restart the sequence — a new session starts clean.

        The sequence restarts with the buffer. If it kept climbing, a dashboard
        reconnecting with ``since_seq=0`` would replay nothing and look like a
        dead feed rather than a fresh session.
        """
        with self._lock:
            self._frames.clear()
            self.seq = 0


bus = EventBus()
