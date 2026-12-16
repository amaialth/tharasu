"""Groww API key and secret for the live price feed: status, save, remove. Read-only data use; no order routes."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.brokers import groww

router = APIRouter(prefix="/api/groww", tags=["groww"])


class Credentials(BaseModel):
    api_key: str
    api_secret: str


@router.get("/status")
def get_status():
    return groww.status()


@router.put("/credentials")
def put_credentials(body: Credentials):
    try:
        return groww.save(body.api_key, body.api_secret)
    except groww.GrowwConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/credentials")
def delete_credentials():
    return groww.clear()
