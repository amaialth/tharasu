"""Execution modes and the shadow order log (phase 1: no live orders).

    GET /api/execution/status     modes, brokers and limits per book, today's counts
    PUT /api/execution/mode       {"book": "equity", "mode": "paper" | "shadow" | "sandbox"}
    PUT /api/execution/broker     {"book": "equity", "broker": "kite" | "upstox"}
    PUT /api/execution/limits     any Limits field, e.g. {"max_daily_loss": 5000}
    GET /api/execution/shadow     the latest shadow orders: what would have gone to Kite or Upstox
    PUT /api/execution/sandbox-token     {"token": "..."} the Upstox sandbox app's token (never returned)
    DELETE /api/execution/sandbox-token

Nothing here places a real order. Sandbox mode sends Upstox orders only to Upstox's sandbox, which is
not a trading account. "live" is refused until phase 2.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.db import set_setting
from backend.execution import router as xr
from backend.execution.limits import Limits

router = APIRouter(prefix="/api/execution", tags=["execution"])


class ModeUpdate(BaseModel):
    book: str
    mode: str


class BrokerUpdate(BaseModel):
    book: str
    broker: str


class SandboxToken(BaseModel):
    token: str


@router.get("/status")
def status():
    return xr.status_today()


@router.put("/mode")
def set_mode(body: ModeUpdate):
    if body.book not in xr.BOOKS:
        raise HTTPException(status_code=400, detail=f"book must be one of {xr.BOOKS}")
    if body.mode == "live":
        raise HTTPException(status_code=400, detail="Live orders aren't available yet: phase 1 is shadow mode only.")
    if body.mode not in xr.MODES:
        raise HTTPException(status_code=400, detail=f"mode must be one of {xr.MODES}")
    set_setting(f"exec_mode_{body.book}", body.mode)
    return xr.status_today()


@router.put("/broker")
def set_broker(body: BrokerUpdate):
    if body.book not in xr.BOOKS or body.broker not in xr.BROKERS:
        raise HTTPException(status_code=400, detail=f"book must be one of {xr.BOOKS}, broker one of {xr.BROKERS}")
    set_setting(f"exec_broker_{body.book}", body.broker)
    return xr.status_today()


@router.put("/limits")
def set_limits(body: dict):
    current = json.loads(xr.limits().as_json())
    merged = dict(current)
    for key, value in body.items():
        if key not in current:
            raise HTTPException(status_code=400, detail=f"unknown limit: {key}")
        default = current[key]
        try:
            if isinstance(default, list):
                merged[key] = [str(v) for v in value]
            elif isinstance(default, int) and not isinstance(default, bool):
                merged[key] = int(value)
            else:
                merged[key] = float(value)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"{key} must be a {type(default).__name__}") from None
    set_setting("exec_limits", Limits.from_json(json.dumps(merged)).as_json())
    return xr.status_today()


@router.put("/sandbox-token")
def put_sandbox_token(body: SandboxToken):
    from backend.execution import upstox_sandbox

    try:
        upstox_sandbox.save_token(body.token)
    except upstox_sandbox.SandboxConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return xr.status_today()


@router.delete("/sandbox-token")
def delete_sandbox_token():
    from backend.execution import upstox_sandbox

    upstox_sandbox.clear_token()
    return xr.status_today()


@router.get("/shadow")
def shadow(limit: int = 100):
    rows = xr.recent(max(1, min(limit, 500)))
    for r in rows:
        try:
            r["payload"] = json.loads(r["payload"] or "{}")
        except ValueError:
            pass
    return {"orders": rows, "live_available": False}
