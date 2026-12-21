"""Verdict calibration API: did Nifty move as much as the daily verdict said it would?"""

from fastapi import APIRouter, Query

from backend.verdict_calibration import compute_calibration

router = APIRouter(prefix="/api/verdict-calibration", tags=["verdict-calibration"])


@router.get("/")
def get_calibration(window_days: int = Query(365, ge=30, le=1900)):
    """Expected against actual daily range per colour, plus the latest sessions."""
    return compute_calibration(window_days=window_days)
