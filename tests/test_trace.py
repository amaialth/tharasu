"""The paper-trade trace must stream a complete, honest run.

These tests drive the WebSocket the same way the browser does and assert the
shape of the event stream, not the market data (which changes daily).
"""

import json

import pytest
from fastapi.testclient import TestClient

from backend.app import app
from backend.routers.trace import INDICATOR_GROUPS, NODES, _group_for


@pytest.fixture(scope="module")
def client():
    # The API only answers to loopback host names in open mode (that is the
    # DNS-rebinding guard), and TestClient's default host is "testserver".
    # Starlette's WebSocket test client does not send a Host header, which the
    # open-mode DNS-rebinding guard rejects; the browser always sends one.
    return TestClient(app, base_url="http://localhost", headers={"host": "localhost"})


def _collect(client, query: str = "universe=nifty50&dry_run=1") -> list[dict]:
    events = []
    with client.websocket_connect(f"/api/trace/ws?{query}") as ws:
        while True:
            msg = json.loads(ws.receive_text())
            events.append(msg)
            if msg["type"] in ("complete", "error"):
                break
    return events


def test_trace_streams_the_whole_pipeline(client):
    events = _collect(client)
    kinds = [e["type"] for e in events]

    assert kinds[0] == "init"
    assert kinds[-1] == "complete"
    assert "error" not in kinds

    # Every pipeline node is reported at least once.
    reported = {e["node"] for e in events if "node" in e}
    assert set(NODES) <= reported


def test_trace_reports_each_stage_running_then_done(client):
    events = _collect(client)
    for node in ("universe", "indicators", "scoring", "gate"):
        statuses = [e["status"] for e in events if e.get("node") == node and e["type"] == "stage"]
        assert "running" in statuses, f"{node} never reported running"
        assert "done" in statuses, f"{node} never reported done"


def test_trace_is_a_dry_run_unless_asked_otherwise(client):
    events = _collect(client)
    init = events[0]
    assert init["dry_run"] is True
    order = [e for e in events if e.get("node") == "order"]
    assert order and order[-1]["status"] == "skipped"
    # A dry run must never report a filled trade.
    assert not [e for e in events if e["type"] == "filled"]


def test_every_pick_reports_pass_or_skip_with_a_reason(client):
    events = _collect(client)
    picks = [e for e in events if e["type"] == "pick"]
    assert picks, "no picks at all — the gate reported nothing"
    for pick in picks:
        assert pick["status"] in ("pass", "skip")
        if pick["status"] == "skip":
            assert pick.get("reason"), f"{pick['ticker']} skipped with no reason"


def test_signals_carry_the_numbers_the_runner_used(client):
    events = _collect(client)
    signals = [e for e in events if e["type"] == "signal"]
    assert signals, "no signals emitted"
    for sig in signals:
        assert sig["ticker"]
        assert sig["group"] in INDICATOR_GROUPS
        assert sig["direction"] in ("BULLISH", "BEARISH")
        assert sig["weight"] is not None


def test_unknown_universe_falls_back_to_nifty100(client):
    events = _collect(client, "universe=does-not-exist&dry_run=1")
    assert events[0]["universe"] == "nifty100"


def test_group_for_maps_every_known_signal():
    from backend.recommender import _ACTIVE_WEIGHTS  # noqa: F401  (import proves availability)

    for group, names in INDICATOR_GROUPS.items():
        for name in names:
            assert _group_for(name) == group


def test_group_for_unknown_signal_is_other():
    assert _group_for("Something New") == "other"
