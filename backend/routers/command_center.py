"""Mission Control API: one bootstrap payload, one SSE stream, one simulate trigger.

    GET  /api/command-center/bootstrap   topology, skills, risk board, recent runs
    GET  /api/command-center/stream      Server-Sent Events, live SwarmEvent frames
    POST /api/command-center/simulate    run a real analysis cycle on a symbol

Why SSE and not the WebSocket the analysis page uses: the command centre is a
read-only feed that must survive reconnects and proxy timeouts, and EventSource
does that natively. The publish path is the same bus either way.

Honesty constraints carried from the bus:

* ``mode`` is always PAPER. There is no live execution path in this app, so the
  bootstrap advertises PAPER as the only environment and says why.
* Nothing here opens a paper trade. ``simulate`` runs the analysis pipeline,
  which produces a *decision*; writing trades stays with the daily runner.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend import agent_graph, agent_skills
from backend.command_center_bus import bus
from backend.settings_manager import apply_llm_config_to_default, load_api_keys_into_env

router = APIRouter(prefix="/api/command-center", tags=["command-center"])

# SSE keepalive. Proxies drop quiet connections; a comment line costs nothing
# and keeps the dashboard's connection dot honest.
KEEPALIVE_SECONDS = 15


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _session_tokens() -> dict:
    """Token totals for this session, summed from what the runs actually reported.

    This used to read "tokens 0", which looked like a working counter that had
    not been used yet. It was not: the agent graph never reports token usage at
    all, so the sum was over fields that do not exist. Reporting a hard 0 for
    "we do not measure this" is a worse lie than reporting nothing, so the
    counter now says it is not measured, and counts the runs it did observe.
    """
    frames = bus.recent(limit=10_000)
    reported = [f["tokens"] for f in frames if f.get("tokens") is not None]
    costs = [f.get("cost_usd") for f in frames if f.get("cost_usd") is not None]
    runs = {f.get("run_id") for f in frames if f.get("run_id")}
    return {
        "tokens": sum(int(t) for t in reported) if reported else None,
        "cost_usd": round(sum(costs), 4) if costs else None,
        "measured": bool(reported),
        "runs": len(runs),
    }


def _known_nodes(topology: dict) -> dict:
    return {node["id"]: node for node in topology["nodes"]}


@router.post("/reset")
def reset_session():
    """Start a clean command-centre session.

    Drops the frame buffer and re-seeds the sequence, so the dashboard that
    called this shows only what happens from here on. It does not touch the
    database, the paper trades or any run in flight — only this view's memory.
    """
    bus.reset()
    bus.publish(
        "RUN_STATE",
        run_id="session",
        status="RESET",
        source="command_center",
        summary="New command-centre session: frame buffer cleared",
    )
    return {"ok": True, "session": _session_tokens()}


@router.get("/bootstrap")
def bootstrap():
    """Everything the dashboard draws on first paint, in one request."""
    topology = agent_graph.topology("PAPER")
    nodes = _known_nodes(topology)

    # Skills for every node the graph can draw, so clicking one always has an
    # answer — including the honest "no skill registered" one.
    skills = {
        node_id: {**agent_skills.skill_for(node_id), "label": meta["label"],
                  "kind": meta["kind"]}
        for node_id, meta in nodes.items()
    }

    open_paper = []
    try:
        from backend.simulation import open_positions_with_live_pnl

        open_paper = open_positions_with_live_pnl()
    except Exception:
        pass

    runs = []
    for run in agent_graph.buffer.runs()[:10]:
        runs.append({
            "run_id": run["run_id"],
            "started": run.get("started"),
            "events": run.get("events"),
            "mode": run.get("mode", "PAPER"),
            "summary": run.get("summary"),
        })

    return {
        "generated_at": _now(),
        "system": {
            "name": "INDIA-TRADING-AGENT",
            "title": "SWARM COMMAND",
            "version": "1.0",
        },
        # Only one environment exists. The UI still gets the field so it can
        # show PAPER rather than omitting the pill and looking evasive.
        "environments": [
            {
                "id": "PAPER",
                "label": "PAPER TRADING",
                "active": True,
                "note": "no live order path exists in this app",
            }
        ],
        "mode": "PAPER",
        "topology": topology,
        "skills": skills,
        "risk": {
            "rules": agent_skills.risk_rules(),
            "not_applicable": agent_skills.NOT_APPLICABLE,
        },
        "runs": runs,
        "events": bus.recent(limit=200),
        "session": _session_tokens(),
        "open_positions": [
            {
                "ticker": t.get("ticker"),
                "entry_price": t.get("entry_price"),
                "current_price": t.get("current_price"),
                "unrealized_pnl": t.get("unrealized_pnl"),
                "unrealized_pnl_pct": t.get("unrealized_pnl_pct"),
                "current_price_time": t.get("current_price_time"),
            }
            for t in open_paper
        ],
    }


@router.get("/stream")
async def stream(since_seq: int = 0):
    """Push live frames as Server-Sent Events.

    ``since_seq`` backfills from the ring buffer, so a reconnect does not lose
    the middle of a run.
    """
    bus.bind_running_loop()
    queue = bus.subscribe()
    backlog = bus.recent(limit=500, since_seq=since_seq)

    async def event_source():
        try:
            # An SSE comment first: it flushes headers so the browser's
            # EventSource reports OPEN immediately instead of after 15 s.
            yield ": connected\n\n"
            for frame in backlog:
                yield f"event: swarm\ndata: {json.dumps(frame)}\n\n"
            while True:
                try:
                    frame = await asyncio.wait_for(queue.get(), timeout=KEEPALIVE_SECONDS)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield f"event: swarm\ndata: {json.dumps(frame)}\n\n"
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            # nginx and friends buffer SSE into uselessness without this.
            "X-Accel-Buffering": "no",
        },
    )


class SimulateRequest(BaseModel):
    symbol: str = "RELIANCE.NS"
    universe: str = "nifty50"


@router.post("/simulate")
def simulate(req: SimulateRequest):
    """Run one analysis cycle so the dashboard has something real to show.

    This is a dry run in the strongest sense: the analysis pipeline produces a
    decision and a signal, and neither is written to the paper book. It also
    costs LLM tokens, which is why it is a button rather than something on a
    timer.
    """
    # The app applies the saved provider on startup; a script or a test that
    # calls this endpoint directly needs the same step, or the run falls back
    # to the built-in defaults and fails on a placeholder key.
    load_api_keys_into_env()
    apply_llm_config_to_default()

    run_id = f"sim_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
    bus.publish(
        "RUN_STATE",
        run_id=run_id,
        status="ACTIVE",
        source="command_center",
        summary=f"Simulated cycle requested for {req.symbol}",
        detail_payload={"symbol": req.symbol, "universe": req.universe, "writes": False},
    )

    try:
        from backend.routers import analysis

        # Reuse the real pipeline through its public task entry point, so a
        # simulated cycle behaves exactly like one started from the analysis
        # page (same nodes, same stream, same saved report).
        from backend.models import AnalysisRequest

        from datetime import date

        # The analysis model requires a trade date; "today" is the
        # honest default for a simulated cycle.
        # force: SIMULATE is asked to show a live run, not a saved one.
        request = AnalysisRequest(ticker=req.symbol, trade_date=date.today().isoformat(), force=True)
        task = analysis.run_analysis(request)
    except Exception as exc:  # noqa: BLE001 - report, never 500 the dashboard
        bus.publish(
            "RUN_STATE",
            run_id=run_id,
            status="REJECTED",
            source="command_center",
            summary=f"Simulation could not start: {exc}",
        )
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "run_id": run_id,
        "task_id": task.task_id,
        "symbol": req.symbol,
        "mode": "PAPER",
        "writes": False,
        "stream": "/api/command-center/stream",
    }
