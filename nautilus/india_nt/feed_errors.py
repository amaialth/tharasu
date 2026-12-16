"""Say why the Upstox feed failed, in words the Live pipeline tab can show.

The feed used to log only the exception's class name ("Upstox feed dropped (InvalidStatus)"), which hides the one fact
that matters: the HTTP status Upstox answered the handshake with. 401 means the saved token was rejected, 403 usually
means another feed connection is still open for the account, 5xx is Upstox's side. This module turns an exception into
that status, a plain message and how long to wait before trying again. No Nautilus or network imports, so it is easy to
test. Request headers are never read, so the token cannot leak into a message.
"""

from __future__ import annotations

import urllib.error

# Seconds to wait before the next try when retrying sooner cannot help.
TOKEN_RETRY = 300          # a rejected token stays rejected until a new one is saved in Settings
RATE_LIMIT_RETRY = 60


def _status_and_body(exc: BaseException) -> tuple[int | None, str]:
    """HTTP status and a short body from a websockets handshake error or a urllib HTTPError."""
    status, body = None, b""
    response = getattr(exc, "response", None)            # websockets >= 14: InvalidStatus.response
    if response is not None:
        status = getattr(response, "status_code", None)
        body = getattr(response, "body", b"") or b""
    elif getattr(exc, "status_code", None) is not None:  # older websockets: InvalidStatusCode
        status = exc.status_code
    elif isinstance(exc, urllib.error.HTTPError):        # the REST authorize call
        status = exc.code
        try:
            body = exc.read() or b""
        except Exception:                                # noqa: BLE001 - the body is a nice-to-have
            body = b""
    if isinstance(body, (bytes, bytearray)):
        body = body.decode("utf-8", "replace")
    return (int(status) if status is not None else None), " ".join(str(body).split())[:200]


def describe(exc: BaseException, where: str = "feed") -> dict:
    """{"status", "message", "retry_after"} for a failed authorize call or websocket connection.

    retry_after is the minimum wait in seconds (0 = use the normal backoff).
    """
    status, body = _status_and_body(exc)
    step = {"authorize": "authorize call", "quotes": "quote request"}.get(where, "feed connection")
    detail = f" Upstox said: {body}" if body else ""

    if status == 401:
        return {"status": 401, "retry_after": TOKEN_RETRY,
                "message": f"Upstox rejected the saved token on the {step} (401). Save a new analytics token in "
                           f"Settings; retrying every {TOKEN_RETRY // 60} min until then.{detail}"}
    if status == 403:
        return {"status": 403, "retry_after": 0,
                "message": f"Upstox refused the {step} (403). This usually means another feed connection is still "
                           "open for this account, such as a second copy of the node or an old connection Upstox has "
                           f"not dropped yet. It can also mean the token has no market-feed access.{detail}"}
    if status == 429:
        return {"status": 429, "retry_after": RATE_LIMIT_RETRY,
                "message": f"Upstox rate-limited the {step} (429); waiting {RATE_LIMIT_RETRY} s.{detail}"}
    if status is not None and status >= 500:
        return {"status": status, "retry_after": 0,
                "message": f"Upstox's server failed the {step} ({status}); retrying.{detail}"}
    if status is not None:
        return {"status": status, "retry_after": 0,
                "message": f"Upstox answered the {step} with HTTP {status}.{detail}"}
    text = " ".join(str(exc).split())[:200]
    return {"status": None, "retry_after": 0,
            "message": f"The {step} dropped ({type(exc).__name__}{': ' + text if text else ''})."}
