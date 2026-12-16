"""The agent watcher's switches and today's queue. Nothing here can place an order."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend import watcher, watcher_store
from backend.db import get_setting, set_setting
from tradingagents.utils.market_calendar import today_ist

router = APIRouter(prefix="/api/watcher", tags=["watcher"])

SHOWN = ("symbol", "state", "source", "reason", "signal", "outcome", "queued_at")


class WatcherSettings(BaseModel):
    enabled: bool | None = None
    trade: bool | None = None
    cap: int | None = None


@router.get("/")
def get_watcher():
    watcher_store.ensure_tables()
    day = today_ist().isoformat()
    return {"enabled": get_setting("watcher_enabled") == "1", "trade": get_setting("watcher_trade") == "1",
            "cap": watcher.daily_cap(), "used": watcher_store.count_started(day),
            "entries": [{k: e[k] for k in SHOWN} for e in watcher_store.entries(day)]}


@router.put("/settings")
def put_settings(body: WatcherSettings):
    if body.cap is not None and not 1 <= body.cap <= 50:
        raise HTTPException(status_code=400, detail="The daily cap must be between 1 and 50.")
    if body.enabled is not None:
        set_setting("watcher_enabled", "1" if body.enabled else "0")
    if body.trade is not None:
        set_setting("watcher_trade", "1" if body.trade else "0")
    if body.cap is not None:
        set_setting("watcher_daily_cap", str(body.cap))
    return get_watcher()
