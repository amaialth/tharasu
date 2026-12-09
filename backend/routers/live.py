"""One stream for the whole app: prices, picks, market state, autonomy.

Screens subscribe here instead of each polling their own endpoint, so every
module sees the same numbers at the same second.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.heartbeat import heartbeat

router = APIRouter(prefix="/api/live", tags=["live"])


@router.get("/status")
def status():
    """Is the heartbeat running, and when did it last touch each module?"""
    return heartbeat.status()


@router.websocket("/ws")
async def live_ws(websocket: WebSocket):
    """Push every heartbeat frame to this client.

    The first frame is the current state of the world, so a screen that opens
    late is never blank while it waits for the next tick.
    """
    await websocket.accept()
    queue = heartbeat.subscribe()
    try:
        # Send the latest of each kind, so a screen that opens late is populated
        # immediately instead of waiting for the next five-minute scan.
        for frame in (heartbeat.last_frame, heartbeat.last_picks_frame):
            if frame:
                await websocket.send_json(frame)
        while True:
            try:
                frame = await asyncio.wait_for(queue.get(), timeout=30)
            except asyncio.TimeoutError:
                await websocket.send_json({"type": "ping"})
                continue
            await websocket.send_json(frame)
    except WebSocketDisconnect:
        return
    except Exception:  # noqa: BLE001 - one dead socket must not affect others
        pass
    finally:
        heartbeat.unsubscribe(queue)
