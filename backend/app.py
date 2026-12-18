"""FastAPI application for the Indian Market Trading Agent."""

import sys
import os
import time

# Market dates follow India, not the machine's clock. The backend calls
# date.today() and datetime.now() in many places (verdict snapshots, shadow
# trades, paper-trade horizons, Kite token checks). On a machine in another
# time zone those return the wrong trading day for half of every 24 hours:
# at 11:30 PM in New York it is already 10:00 AM the next day in Mumbai.
# APP_TZ overrides it; set APP_TZ to an empty string to keep the machine's zone.
_APP_TZ = os.environ.get("APP_TZ", "Asia/Kolkata")
if _APP_TZ and hasattr(time, "tzset"):
    os.environ["TZ"] = _APP_TZ
    time.tzset()

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"), override=True)

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from contextlib import asynccontextmanager
from backend.db import ensure_db
from backend.auth import AuthMiddleware, allowed_origins
from backend.routers import market_data, analysis, watchlist, backtest, strategies, scanner, performance, recommender, settings as settings_router, news as news_router, simulation as simulation_router, insights as insights_router, fii_dii as fii_dii_router, calendar as calendar_router, concentration as concentration_router, daily_verdict as daily_verdict_router, signal_performance as signal_performance_router, verdict_calibration as verdict_calibration_router, regime as regime_router, confidence_calibration as confidence_calibration_router, shadow_trades as shadow_trades_router, memory as memory_router, auth as auth_router, kite as kite_router, upstox as upstox_router, intraday as intraday_router, equity_portfolio as equity_portfolio_router, positions as positions_router, telegram as telegram_router, trace as trace_router, agent_graph as agent_graph_router, live_prices as live_prices_router, live as live_router, command_center as command_center_router, red_flags as red_flags_router, swing_paper as swing_paper_router, execution as execution_router, feed as feed_router, groww as groww_router
from backend.routers import watcher as watcher_router
from backend.settings_manager import load_api_keys_into_env, apply_llm_config_to_default
from tradingagents.utils.ticker import InvalidTickerError


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_db()
    # Load API keys from DB (UI takes priority over .env)
    load_api_keys_into_env()
    # Apply saved LLM config to DEFAULT_CONFIG
    apply_llm_config_to_default()

    # One heartbeat keeps every module in step and drives the autonomous
    # after-close paper run. Tests and scripts that import the app must not
    # start a background poller, so it is opt-in by environment.
    import os
    from backend.heartbeat import heartbeat
    if os.environ.get("TRADINGAGENTS_HEARTBEAT", "1") != "0":
        heartbeat.start()
    try:
        yield
    finally:
        heartbeat.stop()


app = FastAPI(
    title="Indian Market Trading Agent",
    description="AI-powered short-term trading decisions for NSE/BSE",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-CSRF-Token"],
)

# This middleware covers every /api HTTP route and every /api WebSocket route.
# WebSocket failures are sent as a close frame before endpoint code can accept
# the connection, so analysis/backtest/scanner streams cannot bypass auth.
app.add_middleware(AuthMiddleware)


@app.exception_handler(InvalidTickerError)
async def invalid_ticker(request: Request, exc: InvalidTickerError):
    # normalize_ticker is the single gate for user-supplied symbols; a bad one
    # is the caller's mistake, not a server error.
    return JSONResponse(status_code=400, content={"detail": str(exc)})


app.include_router(auth_router.router)
app.include_router(market_data.router)
app.include_router(analysis.router)
app.include_router(watchlist.router)
app.include_router(backtest.router)
app.include_router(strategies.router)
app.include_router(scanner.router)
app.include_router(performance.router)
app.include_router(recommender.router)
app.include_router(settings_router.router)
app.include_router(news_router.router)
app.include_router(simulation_router.router)
app.include_router(insights_router.router)
app.include_router(fii_dii_router.router)
app.include_router(calendar_router.router)
app.include_router(concentration_router.router)
app.include_router(daily_verdict_router.router)
app.include_router(signal_performance_router.router)
app.include_router(verdict_calibration_router.router)
app.include_router(regime_router.router)
app.include_router(confidence_calibration_router.router)
app.include_router(shadow_trades_router.router)
app.include_router(memory_router.router)
app.include_router(kite_router.router)
app.include_router(upstox_router.router)
app.include_router(feed_router.router)
app.include_router(groww_router.router)
app.include_router(intraday_router.router)
app.include_router(equity_portfolio_router.router)
app.include_router(positions_router.router)
app.include_router(telegram_router.router)
app.include_router(trace_router.router)
app.include_router(watcher_router.router)
app.include_router(agent_graph_router.router)
app.include_router(live_prices_router.router)
app.include_router(live_router.router)
app.include_router(command_center_router.router)
app.include_router(execution_router.router)
app.include_router(red_flags_router.router)
app.include_router(swing_paper_router.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "indian-trading-agent"}


@app.get("/api/config")
def get_config():
    from tradingagents.default_config import DEFAULT_CONFIG
    safe_keys = [
        "llm_provider", "deep_think_llm", "quick_think_llm",
        "market", "default_exchange", "trading_style",
        "max_debate_rounds", "max_risk_discuss_rounds",
        "dry_run", "order_execution_enabled",
        "max_position_value", "max_loss_per_trade", "max_daily_loss",
        "max_open_positions",
    ]
    out = {k: DEFAULT_CONFIG.get(k) for k in safe_keys}
    # The max_* limits above guard a live order path that is switched off, so
    # they never applied to the paper books. These are the limits that do.
    try:
        from dataclasses import asdict
        from backend.paper_rules import load_rules
        out["paper_limits"] = asdict(load_rules())
    except Exception as exc:  # noqa: BLE001 - the settings page must still load
        print(f"[Config] paper limits unavailable: {exc!r}", flush=True)
        out["paper_limits"] = None
    return out
