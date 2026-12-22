from __future__ import annotations

import tempfile
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from backend import paper_scheduler as ps

IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("TRADINGAGENTS_HOME", tempfile.mkdtemp(prefix="ita-review-"))
    from backend.db import ensure_db

    ensure_db()
    sent = []
    monkeypatch.setattr(ps, "notify", lambda text: sent.append(text) or True)
    monkeypatch.setattr("backend.swing_paper.run_today", lambda: {})     # no price download in these tests
    return sent


def test_weekly_review_sends_once_on_friday_after_1715(db):
    fri = datetime(2026, 12, 11, 17, 20, tzinfo=IST)
    assert "weekly_review" in ps.periodic(fri)
    assert "weekly_review" not in ps.periodic(fri)
    assert "Weekly paper review" in db[0]


def test_no_review_before_1715_or_on_other_days(db):
    assert "weekly_review" not in ps.periodic(datetime(2026, 12, 11, 16, 0, tzinfo=IST))
    assert "weekly_review" not in ps.periodic(datetime(2026, 12, 10, 18, 0, tzinfo=IST))


def test_safety_check_runs_on_first_trading_day_of_month(db):
    assert "safety_check" in ps.periodic(datetime(2026, 12, 1, 17, 5, tzinfo=IST))


def test_safety_check_works_where_launchctl_is_missing(db, monkeypatch):
    from backend import paper_review

    def missing(*args, **kwargs):
        raise FileNotFoundError("launchctl")
    monkeypatch.setattr(paper_review.subprocess, "run", missing)
    assert "Jobs: could not be listed" in paper_review.safety_check()


def test_safety_check_says_when_a_book_can_send_real_orders(db):
    from backend import paper_review
    from backend.db import set_setting

    assert "no real orders can be sent" in paper_review.safety_check()
    set_setting("exec_mode_options", "live")
    assert "LIVE MODE is set for options" in paper_review.safety_check()
