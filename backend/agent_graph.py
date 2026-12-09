"""Typed event stream for the Deep Analysis multi-agent graph.

The analysis endpoint already streams coarse progress (heartbeat, report,
debate, signal). That is enough for a checklist, not for a graph: it never says
which agent node is running, or which node just handed work to which.

This module adds the missing vocabulary — NODE_STARTED, NODE_COMPLETED,
EDGE_MESSAGE, GUARDRAIL_VERDICT, ORDER_ROUTED — and a ring buffer of recent
runs so a finished run can be replayed. It is deliberately dependency-free and
never blocks the analysis thread: publishing is a list append, sending is the
WebSocket manager's existing job.
"""

from __future__ import annotations

import threading
import uuid
from collections import deque
from datetime import datetime
from typing import Any, Literal

Mode = Literal["PAPER", "LIVE"]

# Two node kinds, and the UI colours them differently on purpose: a scripted
# guardrail and an LLM opinion must never look alike at a glance.
NODE_KIND: dict[str, Literal["deterministic", "llm"]] = {
    "market_data": "deterministic",
    "indicators": "deterministic",
    "risk_guardrail": "deterministic",
    "broker_router": "deterministic",
    "market_analyst": "llm",
    "social_analyst": "llm",
    "news_analyst": "llm",
    "fundamentals_analyst": "llm",
    "bull_researcher": "llm",
    "bear_researcher": "llm",
    "research_manager": "llm",
    "trader_decider": "llm",
    "aggressive_analyst": "llm",
    "neutral_analyst": "llm",
    "conservative_analyst": "llm",
    "portfolio_manager": "llm",
}

NODE_LABEL: dict[str, str] = {
    "market_data": "Market data feed",
    "indicators": "Technical preprocessor",
    "risk_guardrail": "Deterministic risk guardrail",
    "broker_router": "Paper / live router",
    "market_analyst": "Market analyst",
    "social_analyst": "Social analyst",
    "news_analyst": "News analyst",
    "fundamentals_analyst": "Fundamentals analyst",
    "bull_researcher": "Bull researcher",
    "bear_researcher": "Bear researcher",
    "research_manager": "Research manager",
    "trader_decider": "Trader / decider",
    "aggressive_analyst": "Aggressive analyst",
    "neutral_analyst": "Neutral analyst",
    "conservative_analyst": "Conservative analyst",
    "portfolio_manager": "Portfolio manager",
}

# The orchestrator's node names (tradingagents/graph/setup.py) mapped onto the
# graph vocabulary. Anything unmapped is still reported, under a slug of its
# own name, rather than being dropped.
ORCHESTRATOR_NODE_MAP: dict[str, str] = {
    "Market Analyst": "market_analyst",
    "Social Analyst": "social_analyst",
    "News Analyst": "news_analyst",
    "Fundamentals Analyst": "fundamentals_analyst",
    "Bull Researcher": "bull_researcher",
    "Bear Researcher": "bear_researcher",
    "Research Manager": "research_manager",
    "Trader": "trader_decider",
    "Aggressive Analyst": "aggressive_analyst",
    "Neutral Analyst": "neutral_analyst",
    "Conservative Analyst": "conservative_analyst",
    "Portfolio Manager": "portfolio_manager",
}

EDGES: list[tuple[str, str, str]] = [
    # (from, to, kind) — kind is "flow" or "debate"
    ("market_data", "indicators", "flow"),
    ("indicators", "market_analyst", "flow"),
    ("indicators", "news_analyst", "flow"),
    ("indicators", "social_analyst", "flow"),
    ("indicators", "fundamentals_analyst", "flow"),
    ("market_analyst", "bull_researcher", "flow"),
    ("market_analyst", "bear_researcher", "flow"),
    ("news_analyst", "bull_researcher", "flow"),
    ("news_analyst", "bear_researcher", "flow"),
    ("social_analyst", "bull_researcher", "flow"),
    ("social_analyst", "bear_researcher", "flow"),
    ("fundamentals_analyst", "bull_researcher", "flow"),
    ("fundamentals_analyst", "bear_researcher", "flow"),
    ("bull_researcher", "bear_researcher", "debate"),
    ("bear_researcher", "bull_researcher", "debate"),
    ("bull_researcher", "research_manager", "flow"),
    ("bear_researcher", "research_manager", "flow"),
    ("research_manager", "trader_decider", "flow"),
    ("trader_decider", "aggressive_analyst", "flow"),
    ("trader_decider", "conservative_analyst", "flow"),
    ("trader_decider", "neutral_analyst", "flow"),
    ("aggressive_analyst", "portfolio_manager", "flow"),
    ("conservative_analyst", "portfolio_manager", "flow"),
    ("neutral_analyst", "portfolio_manager", "flow"),
    ("portfolio_manager", "risk_guardrail", "flow"),
    ("risk_guardrail", "broker_router", "flow"),
]


def topology(mode: Mode = "PAPER") -> dict:
    """Initial graph: nodes, edges and the active environment."""
    return {
        "mode": mode,
        "nodes": [
            {"id": node_id, "label": NODE_LABEL[node_id], "kind": kind}
            for node_id, kind in NODE_KIND.items()
        ],
        "edges": [
            {"source": s, "target": t, "kind": kind} for s, t, kind in EDGES
        ],
    }


def slug(node_name: str) -> str:
    """Orchestrator node name → graph node id."""
    if node_name in ORCHESTRATOR_NODE_MAP:
        return ORCHESTRATOR_NODE_MAP[node_name]
    return (
        node_name.strip().lower().replace(" ", "_").replace("-", "_")
    )


class RunBuffer:
    """Recent events per run, so a finished run can be scrubbed and replayed."""

    def __init__(self, max_runs: int = 20, max_events: int = 4000):
        self._runs: dict[str, deque[dict]] = {}
        self._order: deque[str] = deque()
        self._max_runs = max_runs
        self._max_events = max_events
        self._lock = threading.Lock()

    def new_run(self, ticker: str, mode: Mode = "PAPER") -> str:
        run_id = str(uuid.uuid4())
        with self._lock:
            self._runs[run_id] = deque(maxlen=self._max_events)
            self._order.append(run_id)
            while len(self._order) > self._max_runs:
                old = self._order.popleft()
                self._runs.pop(old, None)
        self.append(run_id, {
            "event_type": "RUN_STARTED",
            "status": "active",
            "mode": mode,
            "payload_summary": f"Analysis run started for {ticker}",
        })
        return run_id

    def append(self, run_id: str, event: dict) -> dict:
        """Attach the envelope and record it. Returns the full event."""
        full = {
            "run_id": run_id,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            **event,
        }
        with self._lock:
            if run_id in self._runs:
                self._runs[run_id].append(full)
        return full

    def events(self, run_id: str) -> list[dict]:
        with self._lock:
            return list(self._runs.get(run_id, []))

    def runs(self) -> list[dict]:
        with self._lock:
            out = []
            for run_id in reversed(self._order):
                evs = self._runs.get(run_id) or []
                first = evs[0] if evs else {}
                out.append({
                    "run_id": run_id,
                    "events": len(evs),
                    "started": first.get("timestamp"),
                    "mode": first.get("mode", "PAPER"),
                    "summary": first.get("payload_summary"),
                })
            return out


buffer = RunBuffer()


def node_started(run_id: str, node: str, summary: str = "", mode: Mode = "PAPER") -> dict:
    return buffer.append(run_id, {
        "event_type": "NODE_STARTED",
        "source_node": node,
        "status": "active",
        "mode": mode,
        "payload_summary": summary,
    })


def node_completed(
    run_id: str,
    node: str,
    summary: str = "",
    *,
    confidence: float | None = None,
    tokens_used: int | None = None,
    latency_ms: int | None = None,
    mode: Mode = "PAPER",
) -> dict:
    metrics: dict[str, Any] = {}
    if confidence is not None:
        metrics["confidence"] = confidence
    if tokens_used is not None:
        metrics["tokens_used"] = tokens_used
    if latency_ms is not None:
        metrics["latency_ms"] = latency_ms
    return buffer.append(run_id, {
        "event_type": "NODE_COMPLETED",
        "source_node": node,
        "status": "approved",
        "mode": mode,
        "metrics": metrics or None,
        "payload_summary": summary,
    })


def edge_message(run_id: str, source: str, target: str, summary: str = "", mode: Mode = "PAPER") -> dict:
    return buffer.append(run_id, {
        "event_type": "EDGE_MESSAGE",
        "source_node": source,
        "target_node": target,
        "status": "active",
        "mode": mode,
        "payload_summary": summary,
    })


def guardrail_verdict(run_id: str, approved: bool, reason: str, mode: Mode = "PAPER") -> dict:
    return buffer.append(run_id, {
        "event_type": "GUARDRAIL_VERDICT",
        "source_node": "risk_guardrail",
        "status": "approved" if approved else "rejected",
        "mode": mode,
        "payload_summary": reason,
    })


def order_routed(run_id: str, mode: Mode, summary: str, detail: dict | None = None) -> dict:
    return buffer.append(run_id, {
        "event_type": "ORDER_ROUTED",
        "source_node": "broker_router",
        "status": "approved" if mode == "PAPER" else "active",
        "mode": mode,
        "payload_summary": summary,
        "full_reasoning": detail,
    })
