"""Choose the live price feed (Upstox or Kite) from Settings. GET shows the choice and token status; PUT switches and restarts the node."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend import feed_switch

router = APIRouter(prefix="/api/feed", tags=["feed"])


class FeedChoice(BaseModel):
    provider: str
    confirm_open_positions: bool = False


@router.get("")
def get_feed():
    return feed_switch.state()


@router.put("")
def put_feed(body: FeedChoice):
    try:
        return feed_switch.switch(body.provider, confirm_open_positions=body.confirm_open_positions)
    except feed_switch.FeedError as exc:
        raise HTTPException(status_code=409 if exc.code == "open_positions" else 400,
                            detail=str(exc))
