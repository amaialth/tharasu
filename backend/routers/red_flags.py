"""Balance-sheet red flags for the picks on screen. Information only."""

from fastapi import APIRouter, HTTPException, Query
from backend.red_flags import get_many

router = APIRouter(prefix="/api/red-flags", tags=["red-flags"])

MAX_TICKERS = 80  # a full recommendations page: four lists of 20


@router.get("/")
def red_flags(tickers: str = Query(..., description="Comma-separated picks, e.g. TCS,LT")):
    """Flags for each pick. A stock not seen this week costs three Yahoo requests."""
    names = list(dict.fromkeys(t.strip().upper() for t in tickers.split(",") if t.strip()))
    if len(names) > MAX_TICKERS:
        raise HTTPException(422, f"Ask for at most {MAX_TICKERS} stocks at a time.")
    return {"flags": get_many(names)}
