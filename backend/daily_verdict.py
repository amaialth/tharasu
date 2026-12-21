"""Daily verdict: how risky is today's market, and what position size fits that?

The colour comes only from expected market movement (backend/market_risk.py), which is the part that held up in a backtest:
  GREEN  normal risk, full size | YELLOW elevated, smaller size | RED high risk, smaller still
It does not say whether the market will rise or fall, and it is never a reason to buy.

Fund flows, events, sector concentration and the number of setups are listed as notes. They do not change the colour. They used to: two
"caution" flags meant STAND DOWN, and two of them were on almost every day (12 of 13 recorded days were red), so the verdict said nothing.
"""

import json
from datetime import timedelta

from backend import market_risk
from tradingagents.utils.market_calendar import is_trading_day, next_trading_day, today_ist

LABELS = {"GREEN": "NORMAL RISK", "YELLOW": "ELEVATED RISK", "RED": "HIGH RISK", "UNKNOWN": "NOT AVAILABLE"}
SECTOR_LIMIT_PCT = 30


def _flows_note() -> str | None:
    from backend.fii_dii import get_market_bias
    b = get_market_bias()
    if b.get("today_fii_net") is None:
        return None
    return f"FIIs {b['today_fii_net']:+,.0f} Cr, DIIs {b['today_dii_net'] or 0:+,.0f} Cr" + (f" on {b['data_date']}" if b.get("data_date") else "")


def _events_note(day) -> str | None:
    from backend.calendar_data import get_market_events_in_range
    names = {"RBI_POLICY": "RBI policy", "FOMC": "Fed decision", "BUDGET": "Union Budget", "FNO_EXPIRY": "Monthly F&O expiry"}
    out = []
    for e in get_market_events_in_range(day, day + timedelta(days=3)):
        left = (type(day).fromisoformat(e["date"]) - day).days
        out.append(f"{names.get(e['type'], e['type'])} {'today' if left == 0 else 'tomorrow' if left == 1 else f'in {left} days'}")
    return ", ".join(out) or None


def _concentration_notes() -> list[tuple[str, str]]:
    """Sectors holding over 30% of the money, for real holdings and paper trades separately."""
    from backend.concentration import DEFAULT_TOTAL_CAPITAL, get_open_positions
    out = []
    positions = get_open_positions()
    for topic, mine in (("Real holdings", [p for p in positions if p["source"] != "paper_trade"]), ("Paper trades", [p for p in positions if p["source"] == "paper_trade"])):
        if not mine:
            continue
        sectors: dict[str, float] = {}
        for p in mine:
            sectors[p["sector"]] = sectors.get(p["sector"], 0) + float(p.get("position_value") or 0)
        capital = DEFAULT_TOTAL_CAPITAL if topic == "Paper trades" else sum(sectors.values())
        if capital <= 0:
            continue
        over = [f"{s} {v / capital * 100:.0f}%" for s, v in sorted(sectors.items(), key=lambda x: -x[1]) if v / capital * 100 > SECTOR_LIMIT_PCT]
        out.append((topic, f"{len(mine)} open; " + (f"over {SECTOR_LIMIT_PCT}% of capital in one sector: {', '.join(over)}" if over else f"no sector over {SECTOR_LIMIT_PCT}% of capital")))
    return out


def _setups_note() -> str:
    from backend.recommender import recommend
    r = recommend(universe="nifty50", min_signals=2)
    buys, sells = len(r["strong_buys"]) + len(r["buys"]), len(r["sells"]) + len(r.get("strong_sells", []))
    return f"{buys} buy and {sells} sell setups in NIFTY 50" + (" - nothing to buy is not the same as a risky market" if not buys else "")


def _notes(day) -> list[dict]:
    notes = []
    for topic, fn in (("Fund flows", _flows_note), ("Events", lambda: _events_note(day)), ("", _concentration_notes), ("Setups", _setups_note)):
        try:
            got = fn()
        except Exception as e:                                      # noqa: BLE001 - a note must never cost us the verdict
            print(f"[Daily Verdict] {topic or 'Concentration'} note failed: {e!r}", flush=True)
            continue
        notes += [{"topic": t, "text": x} for t, x in (got if isinstance(got, list) else [(topic, got)]) if x]
    return notes


def compute_daily_verdict(with_notes: bool = True) -> dict:
    """The verdict for today's session (or the next one, on a day off)."""
    today = today_ist()
    day = today if is_trading_day(today) else next_trading_day(today)
    try:
        risk = market_risk.assess(day, *market_risk.load_market())
    except Exception as e:                                          # noqa: BLE001
        print(f"[Daily Verdict] risk gauge failed: {e!r}", flush=True)
        risk = None
    verdict = risk["verdict"] if risk else "UNKNOWN"
    past = market_risk.HISTORY.get(verdict)
    size = risk["position_size"] if risk else None
    if risk is None:
        action = "No recent Nifty prices, so today's risk can't be judged."
    elif size >= 1:
        action = "Ordinary day. Use your normal position size, if you have a setup you like."
    else:
        action = f"Bigger swings are likely, up or down. Use about {size * 100:.0f}% of your normal size to keep the money at risk the same."
    reasons = []
    if risk:
        reasons.append(f"India VIX {risk['vix']}" if risk["vix"] else "India VIX is missing, so this uses recent ranges only")
        reasons.append(f"Nifty moved {risk['avg_range_5d_pct']}% a day (high to low) over the last 5 sessions")
        if risk["budget_day"]:
            reasons.append("Union Budget day: ranges have been about 1.5x wider")
    if risk:
        try:                                                        # the intraday node can't work this out itself; it reads the saved colour
            from backend.db import set_setting
            set_setting("daily_verdict_latest", json.dumps({"date": day.isoformat(), "verdict": verdict}))
        except Exception as e:                                      # noqa: BLE001
            print(f"[Verdict] could not save the latest verdict: {e!r}", flush=True)
    return {"date": day.isoformat(), "verdict": verdict, "label": LABELS[verdict], "action": action, "recommended_position_size_pct": size,
            "expected_range_pct": risk["expected_range_pct"] if risk else None, "reasons": reasons, "history": past,
            "data_until": risk["data_until"] if risk else None, "nifty_close": risk["nifty_close"] if risk else None,
            "thresholds": {"yellow_above": market_risk.FULL_SIZE_UPTO, "red_from": market_risk.RED_FROM}, "notes": _notes(day) if with_notes else []}
