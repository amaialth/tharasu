"""The SSE transport, tested where the assertion actually has a loop.

This lives in its own module on purpose: the in-process ASGI streaming only
delivers frames while a pytest-asyncio loop is running, so the test is a
coroutine rather than a thread poking a synchronous TestClient (which
delivered nothing and, worse, passed as "no frames" rather than failing).
"""

import asyncio
import json

import pytest

from backend.app import app
from backend.command_center_bus import bus


def _parse_sse(chunk: str) -> list[dict]:
    """Pull the JSON frames out of an SSE chunk, ignoring comments."""
    frames = []
    for block in chunk.split("\n\n"):
        data = [line[5:] for line in block.splitlines() if line.startswith("data:")]
        for payload in data:
            frames.append(json.loads(payload))
    return frames


async def _read_stream(seen: list[str], stop: asyncio.Event) -> None:
    sent = [{"type": "http", "asgi": {"version": "3.0"}, "method": "GET",
             "path": "/api/command-center/stream", "raw_path": b"/",
             "root_path": "", "scheme": "http", "query_string": b"",
             "headers": [(b"host", b"localhost")], "server": ("localhost", 80),
             "client": ("testclient", 50000)}]

    async def receive():
        await stop.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body":
            body = message.get("body", b"").decode()
            if body:
                seen.append(body)

    await app(scope=sent[0], receive=receive, send=send)


@pytest.mark.anyio
async def test_a_published_frame_reaches_an_open_sse_stream():
    """If the transport breaks, every panel on the dashboard is a still image."""
    seen: list[str] = []
    stop = asyncio.Event()
    reader = asyncio.create_task(_read_stream(seen, stop))

    await asyncio.sleep(0.05)  # let the subscriber attach
    bus.publish(
        "EDGE_HANDOFF",
        run_id="t1", source="bull_researcher", target="bear_researcher",
        node_kind="llm", status="ACTIVE", summary="probe",
        confidence=None, tokens=None, latency_ms=None, detail_payload={},
    )
    await asyncio.sleep(0.05)
    stop.set()
    await asyncio.wait_for(reader, timeout=5)

    blob = "".join(seen)
    assert "text/event-stream" not in blob  # headers come separately
    assert "event: swarm" in blob, f"no swarm event in {blob[:300]!r}"
    frames = [f for chunk in blob.split("event: swarm") for f in _parse_sse(chunk)]
    assert any(f.get("type") == "EDGE_HANDOFF" for f in frames), frames
