"""Upstox read-only market-data token, stored in the app's settings table.

The token is an Upstox *extended/analytics* token: read-only and long-lived (about a year), so there is
no daily login. It is used only for quotes (see backend/live_quotes.py). This module has no order calls.
The token itself is never returned by any function here: status() exposes only a masked tail and dates.
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from backend.db import get_setting, set_setting

TOKEN_KEY = "upstox_analytics_token"
VERIFIED_KEY = "upstox_token_verified_at"
UA = "Mozilla/5.0 (paper-trader; read-only quotes)"      # Cloudflare blocks the default urllib agent


class UpstoxConfigError(RuntimeError):
    """The token is missing, malformed or rejected by Upstox."""


def _token() -> str:
    return (get_setting(TOKEN_KEY) or "").strip()


def _claims(token: str) -> dict:
    """Public JWT claims (expiry etc.), unverified. Empty dict if it is not a JWT."""
    try:
        part = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except Exception:                                    # noqa: BLE001
        return {}


def _mask(token: str) -> str | None:
    return f"…{token[-4:]}" if len(token) >= 12 else None


def status() -> dict:
    token = _token()
    claims = _claims(token) if token else {}
    exp = claims.get("exp")
    expires = datetime.fromtimestamp(exp, tz=timezone.utc).date().isoformat() if exp else None
    days_left = (datetime.fromtimestamp(exp, tz=timezone.utc) - datetime.now(timezone.utc)).days if exp else None
    return {
        "configured": bool(token),
        "masked_token": _mask(token) if token else None,
        "read_only_extended": bool(claims.get("isExtended")) if token else None,
        "expires": expires,
        "days_left": days_left,
        "expired": days_left is not None and days_left < 0,
        "last_verified": get_setting(VERIFIED_KEY),
    }


def check_token(token: str) -> None:
    """One real quote call. Raises UpstoxConfigError with a short reason if Upstox does not accept the token."""
    from backend import live_quotes
    keys = live_quotes._instrument_keys()
    url = live_quotes.LTP_URL + "?" + urllib.parse.urlencode({"instrument_key": keys["TCS"]})
    req = urllib.request.Request(url, headers={"Accept": "application/json", "Authorization": f"Bearer {token}", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            body = json.load(r)
    except urllib.error.HTTPError as exc:
        reason = {401: "Upstox rejected the token (expired or revoked)", 403: "Upstox blocked the request"}.get(exc.code, f"Upstox returned HTTP {exc.code}")
        raise UpstoxConfigError(reason) from None
    except Exception as exc:                             # noqa: BLE001
        raise UpstoxConfigError(f"Could not reach Upstox ({type(exc).__name__})") from None
    if not (body or {}).get("data"):
        raise UpstoxConfigError("Upstox returned no quote data")


def save_token(token: str) -> dict:
    token = (token or "").strip()
    if len(token) < 20 or any(c.isspace() for c in token) or token.count(".") != 2:
        raise UpstoxConfigError("That does not look like an Upstox token (expected a long JWT with two dots)")
    claims = _claims(token)
    if claims.get("exp") and claims["exp"] < datetime.now(timezone.utc).timestamp():
        raise UpstoxConfigError("That token has already expired")
    check_token(token)                                    # only a token that works gets stored
    set_setting(TOKEN_KEY, token)
    set_setting(VERIFIED_KEY, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return status()


def verify() -> dict:
    token = _token()
    if not token:
        raise UpstoxConfigError("No Upstox token saved")
    check_token(token)
    set_setting(VERIFIED_KEY, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return status()


def clear_token() -> dict:
    set_setting(TOKEN_KEY, "")
    set_setting(VERIFIED_KEY, "")
    return status()
