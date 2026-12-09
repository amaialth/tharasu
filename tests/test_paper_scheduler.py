"""Decision logic and failure handling of the daily paper scheduler."""

from __future__ import annotations

import tempfile
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from backend import paper_scheduler as ps

IST = ZoneInfo("Asia/Kolkata")


def at(h, m, day=9):
    return datetime(2026, 12, day, h, m, tzinfo=IST)


def test_before_run_time_waits():
    assert ps.decide(at(16, 44), None, True) == "skip_too_early"


def test_non_trading_day_never_runs():
    assert ps.decide(at(17, 0), None, False) == "skip_not_trading_day"


def test_runs_after_close_when_nothing_done():
    assert ps.decide(at(16, 45), None, True) == "run"


def test_done_day_never_runs_again():
    assert ps.decide(at(18, 0), {"status": "ok", "attempts": 1}, True) == "skip_done"


def test_failed_run_retries_after_wait_not_before():
    run = {"status": "failed", "attempts": 1, "last_attempt_at": at(16, 50).isoformat()}
    assert ps.decide(at(16, 55), run, True) == "skip_retry_wait"
    assert ps.decide(at(17, 1), run, True) == "run"


def test_gives_up_after_max_attempts():
    run = {"status": "failed", "attempts": ps.MAX_ATTEMPTS, "last_attempt_at": at(16, 50).isoformat()}
    assert ps.decide(at(20, 0), run, True) == "skip_gave_up"


def test_force_overrides_everything():
    assert ps.decide(at(3, 0), {"status": "ok", "attempts": 1}, False, force=True) == "run"


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("TRADINGAGENTS_HOME", tempfile.mkdtemp(prefix="ita-sched-"))
    sent = []
    monkeypatch.setattr(ps, "notify", lambda text: sent.append(text) or True)
    return sent


def test_failure_is_not_marked_done_and_is_reported(db, monkeypatch):
    def boom(universe="nifty100"):
        raise RuntimeError("yahoo down")

    monkeypatch.setattr("backend.paper_runner.run_daily_paper_trades", boom)
    out = ps.run_for_today(now=at(16, 46))
    assert "error" in out
    assert ps.get_run(at(16, 46).date())["status"] == "failed"
    assert "FAILED" in db[0]
    # a later tick retries, and a success marks the day done exactly once
    monkeypatch.setattr("backend.paper_runner.run_daily_paper_trades",
                        lambda universe="nifty100": {"opened": [], "skipped": [], "repriced": 0})
    later = at(16, 46) + timedelta(minutes=11)
    assert ps.run_for_today(now=later)["action"] == "run"
    assert ps.run_for_today(now=later + timedelta(minutes=15))["action"] == "skip_done"
    assert ps.get_run(later.date())["attempts"] == 2


def test_watchdog_warns_once(db):
    ps._save(at(18, 0).date(), status="failed", attempts=ps.MAX_ATTEMPTS, last_attempt_at=at(17, 0).isoformat())
    ps.run_for_today(now=at(18, 0))
    ps.run_for_today(now=at(18, 15))
    assert sum("WARNING" in m for m in db) == 1
