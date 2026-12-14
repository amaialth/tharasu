import base64
import json
import time

import pytest

from backend.brokers import upstox


def _jwt(exp):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{enc({'alg': 'none'})}.{enc({'exp': exp, 'isExtended': True})}.sig12345"


@pytest.fixture(autouse=True)
def store(monkeypatch):
    mem = {}
    monkeypatch.setattr(upstox, "get_setting", lambda k: mem.get(k))
    monkeypatch.setattr(upstox, "set_setting", lambda k, v: mem.__setitem__(k, v))
    return mem


def test_save_stores_only_a_token_that_upstox_accepts(monkeypatch, store):
    monkeypatch.setattr(upstox, "check_token", lambda t: None)
    tok = _jwt(time.time() + 86400 * 300)
    st = upstox.save_token(tok)
    assert store[upstox.TOKEN_KEY] == tok
    assert st["configured"] and st["read_only_extended"] and st["days_left"] >= 299


def test_rejected_token_is_not_stored(monkeypatch, store):
    def boom(t):
        raise upstox.UpstoxConfigError("Upstox rejected the token (expired or revoked)")
    monkeypatch.setattr(upstox, "check_token", boom)
    with pytest.raises(upstox.UpstoxConfigError):
        upstox.save_token(_jwt(time.time() + 86400))
    assert upstox.TOKEN_KEY not in store


@pytest.mark.parametrize("bad", ["", "short", "has space in it but long enough.x.y", "nodots" * 10])
def test_malformed_tokens_refused(bad, monkeypatch):
    monkeypatch.setattr(upstox, "check_token", lambda t: None)
    with pytest.raises(upstox.UpstoxConfigError):
        upstox.save_token(bad)


def test_expired_token_refused(monkeypatch):
    monkeypatch.setattr(upstox, "check_token", lambda t: None)
    with pytest.raises(upstox.UpstoxConfigError):
        upstox.save_token(_jwt(time.time() - 10))


def test_status_never_contains_the_token(monkeypatch, store):
    monkeypatch.setattr(upstox, "check_token", lambda t: None)
    tok = _jwt(time.time() + 86400 * 100)
    upstox.save_token(tok)
    dumped = json.dumps(upstox.status())
    assert tok not in dumped and tok[10:30] not in dumped
    assert upstox.status()["masked_token"] == "…" + tok[-4:]


def test_clear_removes_it(monkeypatch, store):
    monkeypatch.setattr(upstox, "check_token", lambda t: None)
    upstox.save_token(_jwt(time.time() + 86400 * 100))
    assert upstox.clear_token()["configured"] is False


def test_no_order_api_is_referenced():
    import inspect
    from backend.routers import upstox as router
    for mod in (upstox, router):
        src = inspect.getsource(mod)
        for word in ("place_order", "/order", "modify_order", "cancel_order"):
            assert word not in src
