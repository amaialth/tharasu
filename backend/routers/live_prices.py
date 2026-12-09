"""Server-pushed live prices for the open paper book.

The table used to fetch a price once on load, so the number sat still. This
endpoint holds a WebSocket open and pushes a new snapshot whenever the market
moves, plus a heartbeat carrying the quote age so the client can tell "no
trade yet" from "the feed died".
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.simulation import open_positions_with_live_pnl
from tradingagents.utils.market_calendar import is_trading_day

router = APIRouter(prefix="/api/simulation", tags=["live-prices"])

# Seconds between pushes. The cheapest quote the app can get is a 1-minute bar,
# so pushing faster than that only burns rate limit to show the same number.
POLL_SECONDS = 15
# Pushed even when nothing changed, so the client can show quote age.
HEARTBEAT_SECONDS = 5


IST = ZoneInfo("Asia/Kolkata")


def _market_open() -> bool:
    """NSE cash session, 09:15–15:30 IST, on a trading day.

    The session is in IST no matter where this machine is: comparing it against
    the host clock's local hour would call the market shut during live trading
    for anyone not in India.
    """
    now = datetime.now(IST)
    if not is_trading_day(now.date()):
        return False
    minutes = now.hour * 60 + now.minute
    return 9 * 60 + 15 <= minutes <= 15 * 60 + 30


def _snapshot() -> dict:
    trades = open_positions_with_live_pnl()
    total = sum((t.get("unrealized_pnl") or 0) for t in trades)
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
        "total_unrealized_pnl": round(total, 2),
        "market_open": _market_open(),
        "server_time": datetime.now(timezone.utc).astimezone().isoformat(),
    }


@router.websocket("/prices/ws")
async def prices_ws(websocket: WebSocket):
    """Push the live paper book: a full snapshot whenever it changes."""
    await websocket.accept()
    last_signature = None
    last_push = 0.0

    try:
        while True:
            snapshot = await asyncio.to_thread(_snapshot)
            signature = tuple(
                (t["id"], t["current_price"]) for t in snapshot["trades"]
            )
            now = asyncio.get_event_loop().time()

            changed = signature != last_signature
            due = (now - last_push) >= HEARTBEAT_SECONDS
            if changed or due:
                await websocket.send_json(snapshot)
                last_signature = signature
                last_push = now
            elif (now - last_push) >= HEARTBEAT_SECONDS:
                await websocket.send_json({
                    "type": "heartbeat",
                    "market_open": snapshot["market_open"],
                    "server_time": snapshot["server_time"],
                })
                last_push = now

            await asyncio.sleep(POLL_SECONDS)
    except WebSocketDisconnect:
        return
    except Exception:  # noqa: BLE001 - one bad tick must not kill the app
        try:
            await websocket.close()
        except Exception:
            pass
