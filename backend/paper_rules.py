"""Limits for the swing paper account, checked in code before a trade opens.

A trade that breaks a limit is refused, and the reason is recorded. The limits are the numbers in `Rules`; a person can change them there
or through the `paper_rules` setting. No report or agent changes them.

Paper only: nothing in this project sends a real order.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

SETTING_KEY = "paper_rules"
PAUSED_KEY = "paper_paused"
HIGH_WATER_KEY = "paper_equity_high"


@dataclass(frozen=True)
class Rules:
    account_capital: float = 1_000_000.0   # Rs 10 lakh paper account
    max_position_pct: float = 10.0         # per stock, % of account
    min_cash_pct: float = 2.0              # always keep this much uninvested
    max_orders_per_day: int = 20
    max_drawdown_pct: float = 10.0         # from the equity high: stop opening trades
    min_price_inr: float = 50.0            # skip stocks cheaper than this
    # Skip stocks where one share costs more than this. A trade is Rs 10,000,
    # but sizing buys at least one share, so BOSCHLTD went in at Rs 57,700:
    # one trade outweighed five others and dominated the book's results.
    max_one_share_inr: float = 20_000.0
    max_per_sector: int = 5                # open paper trades in one sector: many together are one bet, not several
    allow_short: bool = False              # long-only: no shorting, no options, no margin


def load_rules() -> Rules:
    from backend.db import get_setting

    raw = get_setting(SETTING_KEY)
    if not raw:
        return Rules()
    try:
        data = json.loads(raw)
    except ValueError:
        return Rules()
    base = asdict(Rules())
    base.update({k: v for k, v in data.items() if k in base})
    return Rules(**base)


def is_paused() -> bool:
    from backend.db import get_setting

    return get_setting(PAUSED_KEY) == "1"


def set_paused(paused: bool) -> None:
    from backend.db import set_setting

    set_setting(PAUSED_KEY, "1" if paused else None)


def _latest_pnl_pct(row) -> float:
    for col in ("pnl_10d_pct", "pnl_5d_pct", "pnl_3d_pct", "pnl_1d_pct"):
        if row[col] is not None:
            return float(row[col])
    return 0.0


def account_state(rules: Rules | None = None) -> dict:
    """Cash, invested, equity (marked at each trade's latest available horizon).

    A closed trade counts its realised P&L (paper_exits), after charges.
    Otherwise approximate by design: a trade is marked at its last backfilled horizon
    (1/3/5/10 day), not at a live quote, and expired trades keep their last mark.
    """
    from backend.db import get_db
    from backend.paper_exits import EXITS_SCHEMA

    rules = rules or load_rules()
    with get_db() as conn:
        conn.execute(EXITS_SCHEMA)
        rows = conn.execute(
            "SELECT t.status, t.invested, t.pnl_1d_pct, t.pnl_3d_pct, t.pnl_5d_pct, t.pnl_10d_pct, e.pnl_amount AS realised "
            "FROM paper_trades t LEFT JOIN paper_exits e ON e.trade_id = t.id AND t.status != 'active'"
        ).fetchall()
    invested = 0.0
    pnl = 0.0
    for r in rows:
        inv = float(r["invested"] or 0)
        # The stored percentages are already signed for shorts (db.update_paper_trade_prices).
        pnl += r["realised"] if r["realised"] is not None else inv * _latest_pnl_pct(r) / 100.0
        if r["status"] == "active":
            invested += inv
    equity = rules.account_capital + pnl
    cash = equity - invested
    return {
        "capital": rules.account_capital,
        "invested": round(invested, 2),
        "cash": round(cash, 2),
        "cash_pct": round(100 * cash / equity, 2) if equity else 0.0,
        "equity": round(equity, 2),
        "pnl": round(pnl, 2),
    }


def update_high_water(equity: float) -> float:
    from backend.db import get_setting, set_setting

    try:
        high = float(get_setting(HIGH_WATER_KEY) or 0)
    except ValueError:
        high = 0.0
    if equity > high:
        high = equity
        set_setting(HIGH_WATER_KEY, str(round(high, 2)))
    return high


def check_sector(ticker: str, rules: Rules | None = None, also_open: list[str] = ()) -> str | None:
    """Return a reason to refuse this trade if its sector is full, or None.

    Counts the open paper trades, plus any in `also_open` that are not saved yet
    (a dry run). Stocks with no known sector are not one group, so they have no limit.
    Trades already over the limit are left alone; they only block new ones.
    """
    from backend.concentration import TICKER_TO_SECTOR
    from backend.db import list_paper_trades

    rules = rules or load_rules()
    sector = TICKER_TO_SECTOR.get(ticker.upper())
    if sector is None:
        return None
    held = [t["ticker"].upper() for t in list_paper_trades(status="active")]
    held += [t.upper() for t in also_open if t.upper() not in held]
    count = sum(TICKER_TO_SECTOR.get(t) == sector for t in held)
    if count >= rules.max_per_sector:
        return f"{sector} already has {count} open trades (limit {rules.max_per_sector})"
    return None


def check_account(rules: Rules | None = None) -> dict:
    """Account-level gate. {"ok": False, "reason": ...} stops the whole run."""
    rules = rules or load_rules()
    if is_paused():
        return {"ok": False, "reason": "paused (kill switch is on)"}
    st = account_state(rules)
    high = update_high_water(max(st["equity"], rules.account_capital))
    drawdown = 100 * (high - st["equity"]) / high if high else 0.0
    st["drawdown_pct"] = round(drawdown, 2)
    if drawdown >= rules.max_drawdown_pct:
        return {"ok": False, "reason": f"drawdown {drawdown:.1f}% from the equity high hit the {rules.max_drawdown_pct:.0f}% limit", "state": st}
    return {"ok": True, "state": st}


def check_trade(price: float, quantity_value: float, state: dict, opened_today: int, rules: Rules | None = None) -> str | None:
    """Return a reason to refuse this trade, or None if it is allowed."""
    rules = rules or load_rules()
    if price < rules.min_price_inr:
        return f"price Rs {price:.2f} is under the Rs {rules.min_price_inr:.0f} floor"
    if price > rules.max_one_share_inr:
        return f"one share costs Rs {price:,.0f}, over the Rs {rules.max_one_share_inr:,.0f} per-share cap"
    if opened_today >= rules.max_orders_per_day:
        return f"daily order limit ({rules.max_orders_per_day}) reached"
    equity = state["equity"] or rules.account_capital
    if 100 * quantity_value / equity > rules.max_position_pct:
        return f"position would be over {rules.max_position_pct:.0f}% of the account"
    min_cash = equity * rules.min_cash_pct / 100.0
    if state["cash"] - quantity_value < min_cash:
        return f"would leave less than the {rules.min_cash_pct:.0f}% cash buffer"
    return None
