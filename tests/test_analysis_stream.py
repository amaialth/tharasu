"""The analysis stream must survive langgraph's real chunk shape.

The regression this guards: asking for a list of stream modes makes langgraph
yield ``(mode, payload)`` tuples. Reading the payload off the tuple itself gives
a string, and the very next ``chunk.get(...)`` dies with
``'str' object has no attribute 'get'`` — which surfaced on the Deep Analysis
page as a run that errored out immediately.
"""

from unittest.mock import patch

import pytest

import backend.routers.analysis as analysis_module
from backend import agent_graph


class FakeGraph:
    """Mimics langgraph: (mode, payload) tuples, updates keyed by node name."""

    def __init__(self, nodes, final="BUY"):
        self.nodes = nodes
        self.final = final
        self.modes_requested = None

    def stream(self, init_state, **kwargs):
        self.modes_requested = kwargs.get("stream_mode")
        state = {"messages": [], "final_trade_decision": self.final}
        yield ("values", dict(state))
        for node in self.nodes:
            yield ("updates", {node: {"messages": []}})
            yield ("values", dict(state))


class FakeTrader:
    def __init__(self, graph):
        self.graph = graph

    def process_signal(self, text):
        return "BUY"


class FakePropagator:
    def __init__(self, *args, **kwargs):
        pass

    def create_initial_state(self, ticker, trade_date):
        return {}

    def get_graph_args(self):
        return {"config": {}}


@pytest.fixture
def run(tmp_path):
    """Run one analysis through the real function, with the LLM graph faked."""

    def _run(nodes):
        graph = FakeGraph(nodes)
        task_id = f"t-{abs(hash(tuple(nodes)))}"
        analysis_module._tasks[task_id] = {"status": "pending"}
        with patch(
            "tradingagents.graph.trading_graph.TradingAgentsGraph",
            return_value=FakeTrader(graph),
        ), patch(
            "tradingagents.graph.propagation.Propagator", FakePropagator
        ), patch.object(analysis_module, "save_analysis", lambda *a, **k: None):
            analysis_module._run_analysis_sync(task_id, "X.NS", "2026-11-27", {})
        return task_id, graph

    return _run


def test_tuple_stream_does_not_crash(run):
    """The exact regression: a tuple chunk used to raise AttributeError."""
    task_id, _ = run(["Market Analyst", "Portfolio Manager"])
    task = analysis_module._tasks[task_id]
    assert task["status"] == "completed", task.get("error")
    assert task["result"]["signal"] == "BUY"


def test_nodes_come_from_the_updates_stream(run):
    task_id, graph = run(["Market Analyst", "Trader", "Portfolio Manager"])
    assert graph.modes_requested == ["values", "updates"]
    events = agent_graph.buffer.events(analysis_module._tasks[task_id]["graph_run_id"])
    started = [e["source_node"] for e in events if e["event_type"] == "NODE_STARTED"]
    # The deterministic head and tail bracket the orchestrator's own nodes.
    assert started == [
        "market_data", "indicators",
        "market_analyst", "trader_decider", "portfolio_manager",
        "risk_guardrail", "broker_router",
    ]


def test_handoff_edges_follow_execution_order(run):
    task_id, _ = run(["Bull Researcher", "Research Manager"])
    events = agent_graph.buffer.events(analysis_module._tasks[task_id]["graph_run_id"])
    edges = [(e["source_node"], e["target_node"]) for e in events if e["event_type"] == "EDGE_MESSAGE"]
    assert ("indicators", "market_analyst") in edges
    assert ("bull_researcher", "research_manager") in edges


def test_run_ends_with_the_deterministic_tail(run):
    task_id, _ = run(["Portfolio Manager"])
    events = agent_graph.buffer.events(analysis_module._tasks[task_id]["graph_run_id"])
    types = [e["event_type"] for e in events]
    assert "GUARDRAIL_VERDICT" in types
    assert "ORDER_ROUTED" in types
    routed = next(e for e in events if e["event_type"] == "ORDER_ROUTED")
    assert routed["mode"] == "PAPER"


def test_failed_run_is_recorded_as_failed(run):
    task_id, _ = run(["Portfolio Manager"])
    run_id = analysis_module._tasks[task_id]["graph_run_id"]
    assert run_id
    # A fresh run that raises must still close its buffer entry, not leave it open.
    analysis_module._tasks["boom"] = {"status": "pending"}
    with patch(
        "tradingagents.graph.trading_graph.TradingAgentsGraph",
        side_effect=RuntimeError("no data"),
    ), patch.object(analysis_module, "save_analysis", lambda *a, **k: None):
        analysis_module._run_analysis_sync("boom", "X.NS", "2026-11-27", {})
    task = analysis_module._tasks["boom"]
    assert task["status"] == "error"
    assert "no data" in task["error"]
    events = agent_graph.buffer.events(task["graph_run_id"])
    assert any(e["event_type"] == "RUN_FAILED" for e in events)
