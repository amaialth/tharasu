"""Which broker feeds live prices to the Nautilus node: Upstox (default), Kite or Groww. The choice is the `feed_provider` setting,
which the node reads when it starts, so changing it restarts the node. The node keeps its simulated positions in memory, so a
restart drops any that are open: the switch refuses until the caller confirms. Read-only on the broker side."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from backend.db import get_setting, set_setting

PROVIDERS = ("upstox", "kite", "groww")
KEY = "feed_provider"
STATUS_PATH = Path("~/.tradingagents/live_status.json").expanduser()
LAUNCHD_LABEL = "com.tradingagent.reactor"
NODE_FRESH_SECONDS = 30          # the node rewrites its status file every few seconds


class FeedError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def current() -> str:
    value = (get_setting(KEY) or "").strip().lower()
    return value if value in PROVIDERS else "upstox"


def _upstox_status() -> dict:
    from backend.brokers import upstox
    s = upstox.status()
    return {"configured": s["configured"], "expired": s["expired"]}


def _kite_status() -> dict:
    from backend.brokers import kite
    s = kite.get_kite_status()
    return {"configured": s["configured"], "connected_today": s["connected_today"]}


def _groww_status() -> dict:
    from backend.brokers import groww
    return {"configured": groww.status()["configured"]}


def _node() -> dict:
    try:
        snap = json.loads(STATUS_PATH.read_text())
        running = time.time() - float(snap.get("ts", 0)) < NODE_FRESH_SECONDS
        feed = snap.get("feed") or {}
        return {"running": running, "provider": feed.get("provider", "upstox") if running else None,
                "open_positions": len(snap.get("positions") or []) if running else 0}
    except (OSError, ValueError, TypeError):
        return {"running": False, "provider": None, "open_positions": 0}


def state() -> dict:
    return {"provider": current(), "node": _node(), "upstox": _upstox_status(), "kite": _kite_status(), "groww": _groww_status()}


def restart_node() -> bool:
    """Ask launchd to restart the node. False when it is not a launchd job (started by hand): restart it yourself."""
    try:
        done = subprocess.run(["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/{LAUNCHD_LABEL}"],
                              capture_output=True, timeout=15)
        return done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def switch(provider: str, confirm_open_positions: bool = False, restart=restart_node) -> dict:
    provider = (provider or "").strip().lower()
    if provider not in PROVIDERS:
        raise FeedError("bad_provider", f"Unknown feed '{provider}'. Choose upstox, kite or groww.")
    node = _node()
    if provider == current() and (not node["running"] or node["provider"] == provider):
        return {**state(), "restarted": False, "note": f"Already using {provider}."}
    if node["running"] and node["open_positions"] and not confirm_open_positions:
        n = node["open_positions"]
        raise FeedError("open_positions", f"The node has {n} open simulated position{'s' if n != 1 else ''}. Switching restarts it "
                                          "and they would be lost. Close them first, or confirm to switch anyway.")
    set_setting(KEY, provider)
    restarted = False
    note = f"Feed set to {provider}."
    if node["running"]:
        restarted = bool(restart())
        note += " Node restarted." if restarted else " Could not restart the node: restart it by hand to apply the change."
    else:
        note += " The node is not running; it will use this feed when it starts."
    return {**state(), "restarted": restarted, "note": note}
