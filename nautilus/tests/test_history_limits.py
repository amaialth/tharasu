"""Candle downloads stay inside Upstox's rate limits (2,000 requests per 30 minutes is the tightest window)."""

import io
import json
import urllib.error
from datetime import date

import pytest

from india_nt import history


@pytest.fixture
def sleeps(monkeypatch, tmp_path):
    out = []
    monkeypatch.setattr(history, "CACHE", tmp_path)
    monkeypatch.setattr(history, "read_token", lambda: "t")
    monkeypatch.setattr(history.time, "sleep", out.append)
    return out


def test_every_request_is_paced_under_the_30_minute_limit(monkeypatch, sleeps):
    calls = []
    monkeypatch.setattr(history, "_fetch", lambda *a: calls.append(a) or [])
    history.load("NSE_EQ|X", date(2026, 1, 1), date(2026, 6, 30))
    assert len(calls) > 1 and len(sleeps) == len(calls)
    assert all(1800 / s < 2000 for s in sleeps)


def test_429_waits_for_the_window_to_reset_then_retries(monkeypatch, sleeps):
    replies = [429, 200]

    def fake_open(req, timeout=0):
        if replies.pop(0) == 429:
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)
        return io.BytesIO(json.dumps({"data": {"candles": [["x"]]}}).encode())

    monkeypatch.setattr(history.urllib.request, "urlopen", fake_open)
    assert history._fetch("NSE_EQ|X", date(2026, 1, 1), date(2026, 1, 2), "t") == [["x"]]
    assert len(sleeps) == 1 and sleeps[0] >= 60
