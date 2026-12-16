"""Daily intraday watch list, node side. Pure helpers: the backend (backend/intraday_watchlist.py) builds the list each morning and
stores it as the `intraday_watchlist` setting; the equity strategies read it here and add those stocks while they run."""

from __future__ import annotations

import json
import re

SYMBOL = re.compile(r"^[A-Z0-9&\-]{1,20}$")


def symbols(raw, day: str) -> list[str]:
    """Symbols in the stored list if it was built for `day`, else []. Never raises; anything odd means "no list"."""
    try:
        doc = json.loads(raw or "")
    except (TypeError, ValueError):
        return []
    if not isinstance(doc, dict) or doc.get("date") != day or not isinstance(doc.get("symbols"), list):
        return []
    return [s for s in doc["symbols"] if isinstance(s, str) and SYMBOL.match(s)]


def plan(want: list[str], have_extra: list[str]) -> tuple[list[str], list[str]]:
    """(to add, to drop): `want` is today's list, `have_extra` the extra stocks currently watched."""
    return [s for s in want if s not in have_extra], [s for s in have_extra if s not in want]
