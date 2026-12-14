"""Upstox read-only market-data token: status, save, verify, remove. No order routes."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.brokers import upstox

router = APIRouter(prefix="/api/upstox", tags=["upstox"])


class TokenBody(BaseModel):
    token: str


@router.get("/status")
def get_status():
    return upstox.status()


@router.put("/token")
def put_token(body: TokenBody):
    try:
        return upstox.save_token(body.token)
    except upstox.UpstoxConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/verify")
def post_verify():
    try:
        return upstox.verify()
    except upstox.UpstoxConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/token")
def delete_token():
    return upstox.clear_token()
