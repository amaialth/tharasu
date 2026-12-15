"""Recommendation Engine API — combines all strategies into ranked trade ideas."""

import threading
import time

from fastapi import APIRouter, Query
from backend.recommender import recommend, _analyze_stock

router = APIRouter(prefix="/api/recommend", tags=["recommend"])

# A full scan takes 30 to 60 seconds. Today ran one on every load while
# Discover's Top Picks showed nothing until you ran your own, so the two
# screens disagreed. Both now share the last scan for a few minutes.
CACHE_SECONDS = 600
_cache: dict[tuple[str, int], tuple[float, dict]] = {}
_lock = threading.Lock()


@router.get("/")
def get_recommendations(
    universe: str = Query("nifty100", description="nifty50, nifty100, or bse250"),
    min_signals: int = Query(2, description="Min aligned signals to recommend"),
    fresh: bool = Query(False, description="Ignore the cached scan and run a new one"),
):
    """Get ranked trade recommendations combining all strategies."""
    key = (universe, min_signals)
    now = time.time()
    with _lock:
        hit = _cache.get(key)
    if hit and not fresh and now - hit[0] < CACHE_SECONDS:
        return {**hit[1], "cached_at": hit[0]}
    result = recommend(universe, min_signals)
    with _lock:
        _cache[key] = (time.time(), result)
    return result


@router.get("/stock/{ticker}")
def analyze_single_stock(ticker: str):
    """Get recommendation for a single stock."""
    result = _analyze_stock(ticker)
    if not result:
        return {"error": f"Could not analyze {ticker}"}
    return result
