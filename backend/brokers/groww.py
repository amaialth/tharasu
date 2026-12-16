"""Groww Trade API credentials for the live price feed (read-only use). The API key and secret are stored in the app's settings
table on this machine and are never returned by the API. The node (nautilus/india_nt/groww_feed.py) reads them to log in."""

from backend.db import get_setting, set_setting

KEY = "groww_api_key"
SECRET = "groww_api_secret"


class GrowwConfigError(ValueError):
    pass


def status() -> dict:
    key = get_setting(KEY) or ""
    configured = bool(key and get_setting(SECRET))
    return {"configured": configured, "masked_key": f"...{key[-4:]}" if configured else None}


def save(api_key: str, api_secret: str) -> dict:
    api_key, api_secret = (api_key or "").strip(), (api_secret or "").strip()
    if not api_key or not api_secret:
        raise GrowwConfigError("Enter both the Groww API key and the API secret.")
    set_setting(KEY, api_key)
    set_setting(SECRET, api_secret)
    return status()


def clear() -> dict:
    set_setting(KEY, None)
    set_setting(SECRET, None)
    return status()
