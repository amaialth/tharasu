"""Balance-sheet red flags for recommender picks. Information only.

Three checks on a company's annual accounts (Yahoo, via yfinance):
  * debt above 4x EBITDA;
  * profit before interest and tax (EBIT, which includes other income) below 1.5x interest;
  * operating cash flow below 0.7x net profit, two years running.

The limits come from a published checklist and are unproven here, so nothing in
the recommender or the paper-trade rules reads this module. The result is shown
beside each pick and stored with each new paper trade, so the 5-day results can
later be compared with and without flags.

A check with a missing input is "unknown", never "clear". Banks, lenders and
insurers are "exempt": debt is their raw material, so the ratios mean nothing.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import date

import yfinance as yf

from backend.concentration import get_sector_for_ticker
from backend.db import get_db, set_paper_trade_red_flags
from tradingagents.utils.market_calendar import today_ist
from tradingagents.utils.ticker import normalize_ticker

log = logging.getLogger("red_flags")

MAX_DEBT_TO_EBITDA = 4.0
MIN_INTEREST_COVER = 1.5
MIN_CASH_CONVERSION = 0.7

EXEMPT_SECTORS = {"Banks", "Finance"}
# In the "Finance" sector, but a power exchange and two fund managers: they don't lend.
NOT_LENDERS = {"IEX", "HDFCAMC", "NAM-INDIA"}

# March accounts are replaced by September the year after, so anything older has been missed.
MAX_ACCOUNTS_AGE_DAYS = 550

COMPLETE_TTL = 7 * 86400   # accounts change quarterly at most
INCOMPLETE_TTL = 12 * 3600  # a table was empty: Yahoo may fill it in
PAUSE_SECONDS = 1800       # after Yahoo refuses, leave it alone this long

# Each input, with the Yahoo rows that hold it in order of preference. Net profit
# includes minority shareholders' part because operating cash flow does too.
FIELDS = {
    "income": {
        "ebitda": ("Normalized EBITDA", "EBITDA"),
        "ebit": ("EBIT",),
        "interest": ("Interest Expense",),
        "profit": ("Net Income Including Noncontrolling Interests", "Net Income"),
    },
    "balance": {"debt": ("Total Debt",)},
    "cashflow": {"ocf": ("Operating Cash Flow",)},
}

_fetch_lock = threading.Lock()  # one stock at a time, and never the same one twice
_paused_until = 0.0


def reset() -> None:
    """Forget that Yahoo refused us (for tests)."""
    global _paused_until
    _paused_until = 0.0


# --- The checks (pure) ---

def _by_year(statements: dict) -> dict[str, dict[str, float]]:
    """{year end: {input: value}} with missing inputs left out."""
    years: dict[str, dict[str, float]] = {}
    for table, inputs in FIELDS.items():
        for year, rows in (statements.get(table) or {}).items():
            for name, labels in inputs.items():
                value = next((rows[label] for label in labels if rows.get(label) is not None), None)
                if value is not None:
                    years.setdefault(year, {})[name] = value
    return years


def _latest(years: dict, today: date, *needed: str) -> str | None:
    """Newest year end that has every needed input, unless it is too old to rely on."""
    usable = [y for y, inputs in years.items() if all(n in inputs for n in needed)]
    if not usable or (today - date.fromisoformat(max(usable))).days > MAX_ACCOUNTS_AGE_DAYS:
        return None
    return max(usable)


def _result(check_id: str, label: str, status: str, detail: str, value=None, year=None) -> dict:
    return {"id": check_id, "label": label, "status": status, "detail": detail,
            "value": None if value is None else round(value, 2), "as_of": year}


def _check_debt(years: dict, today: date) -> dict:
    base = ("debt_ebitda", "Debt vs EBITDA")
    year = _latest(years, today, "debt", "ebitda")
    if not year:
        return _result(*base, "unknown", "Debt or EBITDA is missing from recent accounts")
    debt, ebitda = years[year]["debt"], years[year]["ebitda"]
    if debt <= 0:
        return _result(*base, "clear", "No debt", year=year)
    if ebitda <= 0:
        return _result(*base, "flagged", "Has debt but EBITDA is negative", year=year)
    ratio = debt / ebitda
    return _result(*base, "flagged" if ratio > MAX_DEBT_TO_EBITDA else "clear",
                   f"Debt is {ratio:.2f}x EBITDA (flag above {MAX_DEBT_TO_EBITDA:g}x)", ratio, year)


def _check_interest(years: dict, today: date) -> dict:
    base = ("interest_cover", "Interest cover")
    year = _latest(years, today, "ebit", "interest")
    if not year:
        return _result(*base, "unknown", "EBIT or interest is missing from recent accounts")
    ebit, interest = years[year]["ebit"], years[year]["interest"]
    if interest <= 0:
        return _result(*base, "clear", "No interest to pay", year=year)
    cover = ebit / interest
    return _result(*base, "flagged" if cover < MIN_INTEREST_COVER else "clear",
                   f"Profit before interest and tax is {cover:.2f}x interest (flag below {MIN_INTEREST_COVER:g}x)", cover, year)


def _check_cash(years: dict, today: date) -> dict:
    base = ("cash_conversion", "Cash behind profit")
    year = _latest(years, today, "ocf", "profit")
    if not year:
        return _result(*base, "unknown", "Cash flow or net profit is missing from recent accounts")

    def ratio(y: str) -> float | None:
        """None for a loss: cash divided by a negative profit says nothing."""
        return years[y]["ocf"] / years[y]["profit"] if years[y]["profit"] > 0 else None

    before = next((y for y, inputs in years.items() if "ocf" in inputs and "profit" in inputs
                   and 300 <= (date.fromisoformat(year) - date.fromisoformat(y)).days <= 430), None)
    latest, previous = ratio(year), ratio(before) if before else None
    shown = " and ".join("a loss" if r is None else f"{r:.2f}x"
                         for r in ([latest, previous] if before else [latest]))
    detail = f"Operating cash flow vs net profit: {shown}, latest year first (flag if both below {MIN_CASH_CONVERSION:g}x)"
    if any(r is not None and r >= MIN_CASH_CONVERSION for r in (latest, previous)):
        status = "clear"
    elif latest is None or previous is None:
        status = "unknown"
    else:
        status = "flagged"
    return _result(*base, status, detail, latest, year)


def _verdict(ticker: str, status: str, checks: list[dict], today: date, reason: str | None = None) -> dict:
    return {
        "ticker": ticker,
        "status": status,  # flagged | clear | unknown | exempt
        "reason": reason,
        "flag_count": sum(c["status"] == "flagged" for c in checks),
        "unknown_count": sum(c["status"] == "unknown" for c in checks),
        "as_of": max((c["as_of"] for c in checks if c["as_of"]), default=None),
        "checked_on": today.isoformat(),
        "checks": checks,
    }


def _skip(ticker: str, today: date) -> dict | None:
    """The verdict for a stock whose accounts are not worth reading, else None."""
    sector = get_sector_for_ticker(ticker)
    if sector == "Other":
        return _verdict(ticker, "unknown", [], today, "Sector not known, so it could be a bank or lender")
    if sector in EXEMPT_SECTORS and ticker not in NOT_LENDERS:
        return _verdict(ticker, "exempt", [], today, "Banks, lenders and insurers are not checked")
    return None


def _bare(ticker: str) -> str:
    return ticker.strip().upper().removesuffix(".NS").removesuffix(".BO")


def evaluate(ticker: str, statements: dict, today: date) -> dict:
    """Run the checks on accounts shaped {"income"|"balance"|"cashflow": {year end: {row: value}}}."""
    ticker = _bare(ticker)
    skipped = _skip(ticker, today)
    if skipped:
        return skipped
    years = _by_year(statements)
    checks = [check(years, today) for check in (_check_debt, _check_interest, _check_cash)]
    statuses = {c["status"] for c in checks}
    status = next(s for s in ("flagged", "unknown", "clear") if s in statuses)
    return _verdict(ticker, status, checks, today)


# --- Download and cache ---

def _download(ticker: str) -> dict:
    """The rows we use from three annual tables (three requests). Empty where Yahoo has nothing."""
    stock = yf.Ticker(normalize_ticker(ticker))
    out: dict[str, dict] = {}
    for table, attribute in (("income", "income_stmt"), ("balance", "balance_sheet"), ("cashflow", "cashflow")):
        frame = getattr(stock, attribute)
        out[table] = {}
        if frame is None or frame.empty:
            continue
        wanted = [label for labels in FIELDS[table].values() for label in labels if label in frame.index]
        for column in frame.columns:
            rows = {label: float(v) for label, v in frame.loc[wanted, column].items() if v == v}
            if rows:
                out[table][column.date().isoformat()] = rows
    return out


def _cached(ticker: str, now: float) -> dict | None:
    with get_db() as conn:
        row = conn.execute("SELECT fetched_at, statements FROM statement_cache WHERE ticker = ?", (ticker,)).fetchone()
    if not row:
        return None
    statements = json.loads(row["statements"])
    ttl = COMPLETE_TTL if all(statements.values()) else INCOMPLETE_TTL
    return statements if now - row["fetched_at"] < ttl else None


def _statements(ticker: str) -> dict:
    global _paused_until
    with _fetch_lock:
        now = time.time()
        statements = _cached(ticker, now)
        if statements is not None:
            return statements
        if now < _paused_until:
            return {}
        try:
            statements = _download(ticker)
        except Exception as e:  # noqa: BLE001 - an outage is "unknown", not an error page
            log.warning("accounts for %s failed: %r", ticker, e)
            statements = {"income": {}, "balance": {}, "cashflow": {}}
        if not any(statements.values()):
            # yfinance hides a 429 behind empty tables, so this is what a refusal looks like.
            log.warning("no accounts at all for %s; pausing downloads for %d min", ticker, PAUSE_SECONDS // 60)
            _paused_until = now + PAUSE_SECONDS
        with get_db() as conn:
            conn.execute("INSERT OR REPLACE INTO statement_cache (ticker, fetched_at, statements) VALUES (?, ?, ?)",
                         (ticker, now, json.dumps(statements)))
        return statements


def get_red_flags(ticker: str) -> dict:
    """Flags for one stock, downloading its accounts only if the cached copy is too old."""
    ticker = _bare(ticker)
    today = today_ist()
    return _skip(ticker, today) or evaluate(ticker, _statements(ticker), today)


def get_many(tickers: list[str]) -> dict[str, dict]:
    return {t: get_red_flags(t) for t in tickers}


def tag_paper_trade(trade_id: int, ticker: str) -> None:
    """Store today's flags with a trade that is already open. Never raises.

    A trade left with no flags was not checked, which is different from "unknown".
    """
    try:
        set_paper_trade_red_flags(trade_id, get_red_flags(ticker))
    except Exception as e:  # noqa: BLE001 - the trade matters more than its label
        log.warning("could not store red flags for trade %s (%s): %r", trade_id, ticker, e)
