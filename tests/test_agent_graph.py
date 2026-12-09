"""The agent graph must describe the real orchestrator, and stream real events.

Two things are checked here:
  * the topology covers every node the orchestrator can run, so the diagram
    cannot silently omit an agent;
  * a run publishes the typed event vocabulary in order, and the ring buffer
    keeps it for replay.
"""

import asyncio

import pytest
from fastapi.testclient import TestClient

from backend import agent_graph
from backend.app import app
from backend.routers import agent_graph as agent_graph_router


@pytest.fixture(scope="module")
def client():
    return TestClient(app, base_url="http://localhost", headers={"host": "localhost"})


def test_topology_covers_every_orchestrator_node():
    from tradingagents.graph.setup import GraphSetup  # noqa: F401  (import proves it exists)

    topo = agent_graph.topology()
    node_ids = {n["id"] for n in topo["nodes"]}
    # Every orchestrator node name must map onto a node the graph draws.
    for orchestrator_name in agent_graph.ORCHESTRATOR_NODE_MAP:
        assert agent_graph.slug(orchestrator_name) in node_ids


def test_topology_marks_deterministic_and_llm_nodes_apart():
    topo = agent_graph.topology()
    kinds = {n["id"]: n["kind"] for n in topo["nodes"]}
    for scripted in ("market_data", "indicators", "risk_guardrail", "broker_router"):
        assert kinds[scripted] == "deterministic"
    for llm in ("market_analyst", "bull_researcher", "portfolio_manager"):
        assert kinds[llm] == "llm"


def test_every_edge_points_at_a_real_node():
    topo = agent_graph.topology()
    ids = {n["id"] for n in topo["nodes"]}
    for edge in topo["edges"]:
        assert edge["source"] in ids, edge
        assert edge["target"] in ids, edge


def test_topology_endpoint_reports_the_mode(client):
    body = client.get("/api/agent-graph/topology").json()
    assert body["mode"] == "PAPER"
    assert body["nodes"] and body["edges"]


def test_run_records_the_event_vocabulary_in_order():
    run_id = agent_graph.buffer.new_run("RELIANCE.NS", mode="PAPER")
    agent_graph.node_started(run_id, "market_analyst", "Market Analyst")
    agent_graph.node_completed(run_id, "market_analyst", "report ready",
                               confidence=0.7, tokens_used=615, latency_ms=420)
    agent_graph.edge_message(run_id, "market_analyst", "bull_researcher", "handoff")
    agent_graph.guardrail_verdict(run_id, approved=True, reason="BUY approved")
    agent_graph.order_routed(run_id, "PAPER", "no broker order sent")

    events = agent_graph.buffer.events(run_id)
    assert [e["event_type"] for e in events] == [
        "RUN_STARTED", "NODE_STARTED", "NODE_COMPLETED", "EDGE_MESSAGE",
        "GUARDRAIL_VERDICT", "ORDER_ROUTED",
    ]
    completed = events[2]
    assert completed["metrics"]["tokens_used"] == 615
    assert completed["metrics"]["confidence"] == 0.7
    # Every event carries the envelope the spec asks for.
    for event in events:
        assert event["run_id"] == run_id
        assert event["timestamp"]
        assert event["mode"] == "PAPER"


def test_rejected_guardrail_is_reported_as_rejected():
    run_id = agent_graph.buffer.new_run("X.NS")
    event = agent_graph.guardrail_verdict(run_id, approved=False, reason="SELL is a short")
    assert event["status"] == "rejected"


def test_run_can_be_replayed_from_the_endpoint(client):
    run_id = agent_graph.buffer.new_run("REPLAY.NS")
    agent_graph.node_started(run_id, "trader_decider", "Trader")

    body = client.get(f"/api/agent-graph/runs/{run_id}").json()
    assert body["run_id"] == run_id
    assert len(body["events"]) == 2

    listed = client.get("/api/agent-graph/runs").json()["runs"]
    assert any(r["run_id"] == run_id for r in listed)


def test_unknown_run_is_404(client):
    assert client.get("/api/agent-graph/runs/nope").status_code == 404


def test_publishing_with_no_listener_is_harmless():
    run_id = agent_graph.buffer.new_run("QUIET.NS")
    event = agent_graph.node_started(run_id, "news_analyst", "News")
    asyncio.run(agent_graph_router.publish(run_id, event))  # must not raise


def test_websocket_starts_with_the_topology(client):
    run_id = agent_graph.buffer.new_run("WS.NS")
    with client.websocket_connect(f"/api/agent-graph/ws/{run_id}") as ws:
        first = ws.receive_json()
        assert first["type"] == "topology"
        assert any(n["id"] == "risk_guardrail" for n in first["nodes"])


def test_buffer_is_bounded():
    """Old runs are dropped so a long session cannot grow without limit."""
    buf = agent_graph.RunBuffer(max_runs=3, max_events=10)
    ids = [buf.new_run(f"T{i}.NS") for i in range(5)]
    assert len(buf.runs()) == 3
    assert buf.events(ids[0]) == []          # evicted
    assert buf.events(ids[-1]) != []         # still there


# ---------------------------------------------------------------------------
# Mission Control: the bus, the skills/risk board, and the SSE contract.
# ---------------------------------------------------------------------------


def test_bus_publishes_a_frame_with_the_swarm_event_fields():
    from backend.command_center_bus import EventBus

    bus = EventBus()
    frame = bus.publish(
        "EDGE_HANDOFF",
        run_id="run_1",
        source="bear_researcher",
        target="signal_decider",
        node_kind="llm",
        status="ACTIVE",
        confidence=0.78,
        latency_ms=380,
        tokens=512,
        summary="Bear counter-argument submitted.",
        detail_payload={},
    )
    for field in ("seq", "type", "mode", "timestamp", "run_id", "source", "target",
                  "node_kind", "status", "confidence", "latency_ms", "tokens", "summary"):
        assert field in frame
    assert frame["mode"] == "PAPER"


def test_bus_without_a_loop_never_blocks_or_raises():
    """A run must not care whether anyone is watching."""
    from backend.command_center_bus import EventBus

    bus = EventBus()
    assert bus.publish("NODE_STATE", source="market_data")["type"] == "NODE_STATE"


def test_bus_ring_buffer_is_bounded_and_ordered():
    from backend.command_center_bus import EventBus

    bus = EventBus(maxlen=5)
    for i in range(12):
        bus.publish("NODE_STATE", source=f"node_{i}")
    recent = bus.recent(limit=100)
    assert len(recent) == 5
    assert recent[-1]["source"] == "node_11"
    assert [f["seq"] for f in recent] == sorted(f["seq"] for f in recent)


def test_bus_backfills_only_frames_after_since_seq():
    from backend.command_center_bus import EventBus

    bus = EventBus()
    first = bus.publish("NODE_STATE", source="a")
    bus.publish("NODE_STATE", source="b")
    later = bus.recent(since_seq=first["seq"])
    assert [f["source"] for f in later] == ["b"]


def test_bootstrap_carries_topology_skills_risk_and_no_live_environment(client):
    body = client.get("/api/command-center/bootstrap").json()

    node_ids = {n["id"] for n in body["topology"]["nodes"]}
    assert node_ids == set(body["skills"]), "every drawable node needs a skill entry"
    assert body["risk"]["rules"], "the guardrail board cannot be empty"
    assert body["risk"]["not_applicable"], "checks the app does not run must be listed"

    # There is no live order path, so LIVE must never be offered as an option.
    assert [e["id"] for e in body["environments"]] == ["PAPER"]
    assert body["mode"] == "PAPER"


def test_bootstrap_matches_the_rules_the_code_actually_enforces(client):
    from backend.paper_runner import DEFAULT_MAX_TRADES, MIN_ALIGNED

    rules = {r["id"]: r for r in client.get("/api/command-center/bootstrap").json()["risk"]["rules"]}
    assert str(DEFAULT_MAX_TRADES) in rules["trade_cap"]["limit"]
    assert str(MIN_ALIGNED) in rules["aligned_signals"]["limit"]


def test_unregistered_node_gets_an_honest_skill_entry():
    from backend.agent_skills import skill_for

    entry = skill_for("not_a_node")
    assert entry["runtime"] == "unknown"
    assert entry["skill"] is None
    assert "No skill registered" in entry["prompt"]


def test_every_prompt_names_its_own_runtime_truthfully():
    """An 'LLM agent' entry must not be a deterministic module, or vice versa."""
    from backend.agent_graph import NODE_KIND
    from backend.agent_skills import SKILLS

    for node_id, entry in SKILLS.items():
        if NODE_KIND[node_id] == "llm":
            assert entry["runtime"] == "orchestrator", node_id
        else:
            assert entry["runtime"] == "module", node_id


def test_stream_sends_sse_frames_and_keepalive_shape():
    """The endpoint must speak SSE, not JSON polling."""
    from backend.routers.command_center import stream

    assert stream is not None
    # Contract: one `event: swarm` per frame, `data:` holding a JSON object.
    import inspect

    source = inspect.getsource(stream)
    assert "text/event-stream" in source
    assert "event: swarm" in source
    assert "keepalive" in source


def test_reset_restarts_the_sequence_so_a_new_session_reads_as_fresh():
    """A cleared buffer must not look like a dead feed.

    If the sequence kept climbing across a reset, a dashboard reconnecting with
    since_seq=0 would replay nothing and the panels would sit empty with the
    connection dot green.
    """
    from backend.command_center_bus import EventBus

    test_bus = EventBus()
    test_bus.publish("RUN_STATE", run_id="a", status="ACTIVE")
    assert test_bus.seq == 1

    test_bus.reset()
    assert test_bus.seq == 0
    assert test_bus.recent() == []

    frame = test_bus.publish("RUN_STATE", run_id="b", status="ACTIVE")
    assert frame["seq"] == 1


def test_session_tokens_report_none_when_the_runs_measure_nothing():
    """'0 tokens' is a lie when the graph never reports usage.

    The agent graph has no token accounting, so the counter must say it is not
    measured rather than displaying a confident zero.
    """
    from backend.routers import command_center

    original = command_center.bus
    from backend.command_center_bus import EventBus

    test_bus = EventBus()
    try:
        command_center.bus = test_bus
        test_bus.publish("NODE_STATE", run_id="run-1", status="active")

        session = command_center._session_tokens()
        assert session["tokens"] is None
        assert session["measured"] is False
        assert session["runs"] == 1

        test_bus.publish("NODE_STATE", run_id="run-1", status="approved", tokens=1200)
        session = command_center._session_tokens()
        assert session["tokens"] == 1200
        assert session["measured"] is True
    finally:
        command_center.bus = original
