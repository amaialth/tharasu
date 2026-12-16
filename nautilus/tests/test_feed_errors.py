"""The feed says which HTTP status Upstox answered with, not just "InvalidStatus"."""

import io
import urllib.error

from india_nt import feed_errors


class _Response:
    def __init__(self, status_code, body=b""):
        self.status_code = status_code
        self.body = body


class InvalidStatus(Exception):
    """Shaped like websockets.exceptions.InvalidStatus (websockets 14+)."""

    def __init__(self, status_code, body=b""):
        super().__init__(f"server rejected WebSocket connection: HTTP {status_code}")
        self.response = _Response(status_code, body)


def test_403_on_the_handshake_names_a_second_connection():
    info = feed_errors.describe(InvalidStatus(403, b'{"status":"error"}'), "feed")
    assert info["status"] == 403
    assert "another feed connection" in info["message"]
    assert '{"status":"error"}' in info["message"]
    assert info["retry_after"] == 0


def test_401_waits_for_a_new_token_instead_of_hammering():
    info = feed_errors.describe(InvalidStatus(401), "feed")
    assert info["status"] == 401
    assert "new analytics token" in info["message"]
    assert info["retry_after"] == feed_errors.TOKEN_RETRY


def test_authorize_http_error_is_read_from_urllib():
    err = urllib.error.HTTPError("https://example.invalid", 401, "Unauthorized", {}, io.BytesIO(b"bad token"))
    info = feed_errors.describe(err, "authorize")
    assert info["status"] == 401
    assert "authorize call" in info["message"]
    assert "bad token" in info["message"]


def test_rate_limit_and_server_errors():
    assert feed_errors.describe(InvalidStatus(429))["retry_after"] == feed_errors.RATE_LIMIT_RETRY
    info = feed_errors.describe(InvalidStatus(503))
    assert info["status"] == 503 and "server" in info["message"]


def test_plain_network_error_keeps_its_name():
    info = feed_errors.describe(ConnectionResetError("peer reset"))
    assert info["status"] is None
    assert "ConnectionResetError: peer reset" in info["message"]


def test_long_bodies_are_cut():
    info = feed_errors.describe(InvalidStatus(403, b"x" * 5000))
    assert len(info["message"]) < 600
