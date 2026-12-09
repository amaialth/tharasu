"""Agent-graph API: topology, live event stream, and replay.

The stream reuses the analysis WebSocket connection manager, so an event
published while the analysis runs is delivered in the same order it happened
and never blocks the analysis thread.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from backend import agent_graph
from backend.ws import manager

router = APIRouter(prefix="/api/agent-graph", tags=["agent-graph"])


@router.get("/topology")
def get_topology(mode: str = "PAPER"):
    """Initial nodes, edges and the active environment (PAPER | LIVE)."""
    return agent_graph.topology("LIVE" if mode.upper() == "LIVE" else "PAPER")


@router.get("/runs")
def list_runs():
    """Recent runs, newest first, for the replay selector."""
    return {"runs": agent_graph.buffer.runs()}


@router.get("/runs/{run_id}")
def get_run(run_id: str):
    """Every recorded event for one run, in order."""
    events = agent_graph.buffer.events(run_id)
    if not events:
        raise HTTPException(status_code=404, detail="Unknown run_id")
    return {"run_id": run_id, "events": events}


async def publish(run_id: str, event: dict) -> None:
    """Send one agent-graph event to everyone watching this run."""
    await manager.send_event(run_id, event)


@router.websocket("/ws/{run_id}")
async def agent_graph_ws(websocket: WebSocket, run_id: str):
    """Live agent-graph events for a run started by the analysis endpoint.

    The first message is the topology, so the client can draw the graph before
    any event arrives. Replaying a finished run is a plain GET on /runs/{id}.
    """
    await manager.connect(websocket, run_id)
    try:
        await websocket.send_json({
            "type": "topology",
            **agent_graph.topology(),
        })
        # Keep the socket open until the client goes away; events are pushed by
        # the analysis thread through `publish`.
        while True:
            await asyncio.sleep(30)
            await websocket.send_json({"type": "ping"})
    except WebSocketDisconnect:
        manager.disconnect(websocket, run_id)
    except Exception:  # noqa: BLE001 - a dead socket must not kill the app
        manager.disconnect(websocket, run_id)
