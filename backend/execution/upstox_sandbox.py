"""Sandbox mode: send each shadow order for an Upstox book to Upstox's sandbox and record its answer.

Upstox's sandbox (https://api-sandbox.upstox.com) takes place, modify and cancel order calls with a sandbox token
from a separate sandbox app. It is not the user's trading account: nothing sent there can become a real order,
because every request in this module is built on SANDBOX_HOST and send() refuses any other address. A sandbox token
lasts 30 days.

What it adds over shadow mode: Upstox itself accepts or rejects each order, so a wrong instrument key, product or
field shows up as a rejection with Upstox's reason before phase 3 sends real Upstox orders.

The node calls router.send() inside its fill and quote handlers, so requests go out on one background thread, in
order: a stop placed before its move, a move before its cancel. A stop move or cancel uses the sandbox order id
Upstox gave the stop, read from the stop's row.

The token is stored in settings (`upstox_sandbox_token`), is never logged, and is never returned by any function.
"""

from __future__ import annotations

import base64
import json
import queue
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

SANDBOX_HOST = "https://api-sandbox.upstox.com"
TOKEN_KEY = "upstox_sandbox_token"
SAVED_KEY = "upstox_sandbox_token_saved_at"
LIVE_TOKEN_KEY = "upstox_analytics_token"
UA = "Mozilla/5.0 (paper-trader; sandbox orders)"
TOKEN_DAYS = 30
COLUMNS = {"sandbox_status": "TEXT", "sandbox_order_id": "TEXT", "sandbox_message": "TEXT", "sandbox_ts": "TEXT"}


class SandboxConfigError(RuntimeError):
    """The sandbox token is missing or malformed."""


# --- token ---------------------------------------------------------------------------------------------------------

def _setting(key: str) -> str:
    from backend import paper_exits

    return (paper_exits.setting_raw(key) or "").strip()


def _claims(token: str) -> dict:
    try:
        part = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except Exception:                                    # noqa: BLE001
        return {}


def token_status() -> dict:
    token = _setting(TOKEN_KEY)
    exp = _claims(token).get("exp") if token else None
    expires = datetime.fromtimestamp(exp, tz=timezone.utc) if exp else None
    return {
        "configured": bool(token),
        "masked": f"…{token[-4:]}" if len(token) >= 12 else None,
        "expires": expires.date().isoformat() if expires else None,
        "expired": bool(expires and expires < datetime.now(timezone.utc)),
        "saved_at": _setting(SAVED_KEY) or None,
    }


def save_token(token: str) -> dict:
    token = (token or "").strip()
    if len(token) < 20 or any(c.isspace() for c in token):
        raise SandboxConfigError("That doesn't look like an Upstox sandbox token")
    if token == _setting(LIVE_TOKEN_KEY):
        raise SandboxConfigError("That is your market-data token. Sandbox mode needs the token of a separate Upstox sandbox app")
    exp = _claims(token).get("exp")
    if exp and exp < datetime.now(timezone.utc).timestamp():
        raise SandboxConfigError("That sandbox token has already expired")
    from backend.db import set_setting

    set_setting(TOKEN_KEY, token)
    set_setting(SAVED_KEY, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return token_status()


def clear_token() -> dict:
    from backend.db import set_setting

    set_setting(TOKEN_KEY, "")
    set_setting(SAVED_KEY, "")
    return token_status()


# --- requests ------------------------------------------------------------------------------------------------------

def build_request(payload: dict, sandbox_stop_id: str | None = None) -> tuple[str, str, dict | None]:
    """(method, url, json body) for an Upstox payload from payloads.upstox(). Modify and cancel use the sandbox id."""
    call = payload.get("call")
    body = {k: v for k, v in payload.items() if k != "call"}
    if call == "POST /v2/order/place":
        return "POST", f"{SANDBOX_HOST}/v2/order/place", body
    if call == "PUT /v2/order/modify":
        body["order_id"] = sandbox_stop_id
        return "PUT", f"{SANDBOX_HOST}/v2/order/modify", body
    if call == "DELETE /v2/order/cancel":
        return "DELETE", f"{SANDBOX_HOST}/v2/order/cancel?" + urllib.parse.urlencode({"order_id": sandbox_stop_id}), None
    raise ValueError(f"not an Upstox order call: {call}")


def _reason(raw: bytes) -> str:
    try:
        data = json.loads(raw or b"{}")
        errs = data.get("errors") or []
        if errs:
            e = errs[0]
            return " ".join(str(x) for x in (e.get("errorCode"), e.get("message")) if x)[:300]
        return str(data.get("message") or data)[:300]
    except ValueError:
        return " ".join(raw.decode("utf-8", "replace").split())[:300]


def send(method: str, url: str, body: dict | None, token: str, opener=None) -> dict:
    """One sandbox request. {"outcome": accepted|rejected|error, "order_id", "http_status", "message"}."""
    if not url.startswith(SANDBOX_HOST + "/"):
        raise ValueError("sandbox requests go only to the Upstox sandbox")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Accept": "application/json", "Content-Type": "application/json", "User-Agent": UA,
        "Authorization": f"Bearer {token}"})
    opener = opener or urllib.request.urlopen
    try:
        with opener(req, timeout=15) as r:
            answer = json.load(r)
            status = getattr(r, "status", 200)
    except urllib.error.HTTPError as exc:
        return {"outcome": "rejected", "order_id": None, "http_status": exc.code,
                "message": f"HTTP {exc.code}: {_reason(exc.read() or b'')}"}
    except Exception as exc:                             # noqa: BLE001 - network trouble is recorded, not raised
        return {"outcome": "error", "order_id": None, "http_status": None,
                "message": f"couldn't reach the Upstox sandbox ({type(exc).__name__})"}
    order_id = ((answer or {}).get("data") or {}).get("order_id") if isinstance((answer or {}).get("data"), dict) else None
    if (answer or {}).get("status") == "success":
        return {"outcome": "accepted", "order_id": order_id, "http_status": status, "message": "accepted"}
    return {"outcome": "rejected", "order_id": order_id, "http_status": status, "message": _reason(json.dumps(answer).encode())}


# --- the rows ------------------------------------------------------------------------------------------------------

def ensure_columns(conn) -> None:
    have = {r[1] for r in conn.execute("PRAGMA table_info(shadow_orders)")}
    for name, kind in COLUMNS.items():
        if name not in have:
            conn.execute(f"ALTER TABLE shadow_orders ADD COLUMN {name} {kind}")


def _mark(row_id: int, status: str, message: str, order_id: str | None = None) -> None:
    from backend.execution.router import _db

    with _db() as c:
        c.execute("UPDATE shadow_orders SET sandbox_status=?, sandbox_message=?, sandbox_order_id=?, sandbox_ts=? WHERE id=?",
                  (status, message, order_id, datetime.now(timezone.utc).isoformat(timespec="milliseconds"), row_id))


def _stop_sandbox_id(trade_ref: str) -> str | None:
    from backend.execution.router import _db

    with _db() as c:
        row = c.execute("SELECT sandbox_order_id FROM shadow_orders WHERE trade_ref=? AND kind='STOP' "
                        "AND sandbox_status='accepted' AND sandbox_order_id IS NOT NULL ORDER BY id DESC LIMIT 1",
                        (trade_ref,)).fetchone()
    return row["sandbox_order_id"] if row else None


def process(row_id: int, opener=None) -> dict | None:
    """Send one recorded shadow row to the sandbox and store the answer on the row. Never raises."""
    from backend.execution.router import _db

    try:
        with _db() as c:
            row = c.execute("SELECT * FROM shadow_orders WHERE id=?", (row_id,)).fetchone()
        if row is None:
            return None
        token = _setting(TOKEN_KEY)
        if not token:
            _mark(row_id, "not_sent", "no sandbox token saved")
            return {"outcome": "not_sent"}
        payload = json.loads(row["payload"] or "{}")
        stop_id = None
        if row["kind"] in ("STOP_MODIFY", "CANCEL_STOP"):
            stop_id = _stop_sandbox_id(row["trade_ref"])
            if not stop_id:
                _mark(row_id, "not_sent", "the stop it changes never reached the sandbox")
                return {"outcome": "not_sent"}
        result = send(*build_request(payload, stop_id), token, opener=opener)
        _mark(row_id, result["outcome"], result["message"], result["order_id"] or (stop_id if result["outcome"] == "accepted" else None))
        return result
    except Exception as exc:                             # noqa: BLE001 - never disturb trading
        try:
            _mark(row_id, "error", f"sandbox step failed ({type(exc).__name__})")
        except Exception:                                # noqa: BLE001
            pass
        return None


# --- the background sender -------------------------------------------------------------------------------------------

_QUEUE: "queue.Queue[int]" = queue.Queue()
_WORKER: threading.Thread | None = None
_LOCK = threading.Lock()


def _work() -> None:
    while True:
        row_id = _QUEUE.get()
        try:
            process(row_id)
        finally:
            _QUEUE.task_done()


def enqueue(row_id: int) -> None:
    """Queue a recorded row for the sandbox. Returns at once; one thread sends rows in the order they were queued."""
    global _WORKER
    with _LOCK:
        if _WORKER is None or not _WORKER.is_alive():
            _WORKER = threading.Thread(target=_work, name="upstox-sandbox", daemon=True)
            _WORKER.start()
    _QUEUE.put(row_id)
