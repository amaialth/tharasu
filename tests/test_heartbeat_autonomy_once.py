"""The daily paper runner runs once per IST day, even across restarts.

The backend runs as an auto-restarting service, so a guard kept only in memory
let every restart after 16:45 IST open another batch of trades.
"""

from __future__ import annotations

import tempfile

import pytest


@pytest.fixture
def runs(monkeypatch):
    monkeypatch.setenv("TRADINGAGENTS_INPROC_AUTONOMY", "1")
    monkeypatch.setenv("TRADINGAGENTS_HOME", tempfile.mkdtemp(prefix="ita-autonomy-"))
    from backend.db import ensure_db

    ensure_db()
    calls = []
    monkeypatch.setattr(
        "backend.paper_runner.run_daily_paper_trades",
        lambda universe="nifty100": calls.append(universe) or {"opened": 1},
    )
    return calls


DUE = {"autonomy_due": True}


def test_runs_once_per_day_in_one_process(runs):
    from backend.heartbeat import Heartbeat

    hb = Heartbeat()
    assert hb._maybe_autonomy(DUE) == {"opened": 1}
    assert hb._maybe_autonomy(DUE) is None
    assert len(runs) == 1


def test_restart_does_not_run_again_the_same_day(runs):
    from backend.heartbeat import Heartbeat

    Heartbeat()._maybe_autonomy(DUE)
    restarted = Heartbeat()  # fresh process state, same database
    assert restarted._maybe_autonomy(DUE) is None
    assert len(runs) == 1


def test_not_due_does_nothing(runs):
    from backend.heartbeat import Heartbeat

    assert Heartbeat()._maybe_autonomy({"autonomy_due": False}) is None
    assert runs == []


def test_inproc_autonomy_is_off_by_default(runs, monkeypatch):
    from backend.heartbeat import Heartbeat

    monkeypatch.delenv("TRADINGAGENTS_INPROC_AUTONOMY")
    assert Heartbeat()._maybe_autonomy(DUE) is None
    assert runs == []
