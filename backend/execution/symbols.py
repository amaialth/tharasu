"""Broker names for the node's instruments.

The node names instruments its own way (RELIANCE.NSE, NIFTY29DEC26.NFO,
NIFTY22DEC2626000PE.NFO) and knows each one's Upstox instrument key from the
Upstox master file. Kite wants its own trading symbol, which follows fixed
rules for NSE derivatives:

  equity             RELIANCE                    (the NSE symbol)
  monthly future     NIFTY26DECFUT               (name, 2-digit year, month, FUT)
  monthly option     NIFTY26DEC26000PE           (name, year, month, strike, CE/PE)
  weekly option      NIFTY2612226000PE           (name, year, month code 1-9/O/N/D, 2-digit day, strike, CE/PE)

A weekly expiry is any expiry that isn't the month's last one. These symbols
are derived, not looked up: phase 2 checks each against Kite's own instrument
list before the first real order.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
WEEKLY_MONTH_CODE = {1: "1", 2: "2", 3: "3", 4: "4", 5: "5", 6: "6", 7: "7", 8: "8", 9: "9", 10: "O", 11: "N", 12: "D"}

_FUT = re.compile(r"^(?P<und>[A-Z&]+?)(?P<dd>\d{2})(?P<mon>[A-Z]{3})(?P<yy>\d{2})$")
_OPT = re.compile(r"^(?P<und>[A-Z&]+?)(?P<dd>\d{2})(?P<mon>[A-Z]{3})(?P<yy>\d{2})(?P<strike>\d+)(?P<kind>CE|PE)$")

# Upstox instrument keys, registered by the node as it loads instruments.
_UPSTOX_KEYS: dict[str, str] = {}
# Every expiry date the node knows per underlying, to tell weekly from monthly.
_EXPIRIES: dict[str, set[date]] = {}


@dataclass(frozen=True)
class BrokerSymbol:
    kite_exchange: str
    kite_symbol: str | None
    upstox_key: str | None
    note: str = ""


def register(instrument: str, upstox_key: str | None) -> None:
    """Remember an instrument's Upstox key and, for derivatives, its expiry."""
    if upstox_key:
        _UPSTOX_KEYS[instrument] = upstox_key
    parsed = _parse(instrument.split(".")[0])
    if parsed and parsed.get("expiry"):
        _EXPIRIES.setdefault(parsed["und"], set()).add(parsed["expiry"])


def _parse(sym: str) -> dict | None:
    for pattern, kind in ((_OPT, "option"), (_FUT, "future")):
        m = pattern.match(sym)
        if m and m["mon"] in MONTHS:
            d = m.groupdict()
            try:
                d["expiry"] = date(2000 + int(d["yy"]), MONTHS.index(d["mon"]) + 1, int(d["dd"]))
            except ValueError:
                continue
            d["type"] = kind
            return d
    return None


def _is_monthly(und: str, expiry: date) -> bool:
    """True when no known expiry of the same underlying falls later in the same month.

    With no other expiry known, the calendar decides: the month's last week.
    """
    import calendar

    others = (_EXPIRIES.get(und) or set()) - {expiry}
    if others:
        return not any(e.year == expiry.year and e.month == expiry.month and e > expiry for e in others)
    return expiry.day + 7 > calendar.monthrange(expiry.year, expiry.month)[1]


def broker_symbol(instrument: str) -> BrokerSymbol:
    """Kite exchange and symbol, and the Upstox key, for a node instrument id."""
    sym, _, venue = instrument.partition(".")
    key = _UPSTOX_KEYS.get(instrument)
    if venue == "NSE":
        return BrokerSymbol("NSE", sym, key)
    parsed = _parse(sym)
    if venue != "NFO" or not parsed:
        return BrokerSymbol(venue or "?", None, key, note=f"no broker mapping for {instrument}")
    yy, und, exp = parsed["yy"], parsed["und"], parsed["expiry"]
    if parsed["type"] == "future":
        return BrokerSymbol("NFO", f"{und}{yy}{parsed['mon']}FUT", key, note="derived symbol")
    if _is_monthly(und, exp):
        return BrokerSymbol("NFO", f"{und}{yy}{parsed['mon']}{parsed['strike']}{parsed['kind']}", key, note="derived symbol, monthly expiry")
    return BrokerSymbol("NFO", f"{und}{yy}{WEEKLY_MONTH_CODE[exp.month]}{exp.day:02d}{parsed['strike']}{parsed['kind']}", key,
                        note="derived symbol, weekly expiry")


def _reset_for_tests() -> None:
    _UPSTOX_KEYS.clear()
    _EXPIRIES.clear()
