"""Mission Control API: one bootstrap payload and one SSE stream. It only shows live runs.

    GET  /api/command-center/bootstrap   topology, skills, risk board, recent runs
    GET  /api/command-center/stream      Server-Sent Events, live SwarmEvent frames

Why SSE and not the WebSocket the analysis page uses: the command centre is a
read-only feed that must survive reconnects and proxy timeouts, and EventSource
does that natively. The publish path is the same bus either way.

Honesty constraints carried from the bus:

* ``mode`` is always PAPER. There is no live execution path in this app, so the
  bootstrap advertises PAPER as the only environment and says why.
* Nothing here starts or opens anything. The page shows real analyses (started
  from Analyze) and the paper books as they happen; the SIMULATE trigger was
  removed so the view is live only.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from backend import agent_graph, agent_skills
from backend.command_center_bus import bus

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
