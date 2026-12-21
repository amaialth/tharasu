"""Daily Verdict API."""

from fastapi import APIRouter
from backend.daily_verdict import compute_daily_verdict

router = APIRouter(prefix="/api/daily-verdict", tags=["daily-verdict"])


@router.get("/")
def get_verdict():
    """Today's market risk and the position size that fits it. Also records it once per trading day."""
    result = compute_daily_verdict()
    try:
        from backend.verdict_calibration import snapshot_today
        snapshot_today(result)
    except Exception as e:
        print(f"[Daily Verdict] could not record the verdict: {e}", flush=True)
    return result
