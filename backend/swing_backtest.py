"""Swing trading backtest: short-term (days, not minutes) long trades in NSE stocks, on daily bars.

The rules were written down before any result was seen. Run it, read both halves, and only paper-trade a rule that
holds up in both:

  pullback   the stock is in an uptrend (close above its 50-day average, and that average higher than 20 days ago)
             and has just dipped hard: 2-day RSI below 10. Buy at the next day's open.
  breakout   the close is above the highest close of the previous 20 days, on volume at least 1.5 x its 20-day
             average, and above the 50-day average. Buy at the next day's open.

  engulfing  bullish engulfing at support (added Dec 18 from a learnstockmarket.in course page, which gives no numbers;
             these were fixed before running): yesterday red, today green, today's body covers yesterday's body
             (open at or below yesterday's close, close at or above yesterday's open) and is at least 1.5 x its size;
             the stock fell over the 5 days before (yesterday's close below the close 6 days ago); and today's low is
             within 2% of the lowest low of the previous 20 days (near support). Buy at the next day's open; the stop is
             the engulfing day's low instead of the ATR stop (skipped if that is at or above the entry).

200-day filter (trend200, for every rule, added the same day): a signal counts only when the close is above its 200-day
average and the 50-day average is above the 200-day. An open trade is also sold at the close on the day the 50-day
average falls below the 200-day ("50-day below 200-day").

Every trade (all rules):
  stop       1.5 x the 14-day ATR (the stock's typical daily move) below the entry price
  target     2 x that risk above the entry price
  time exit  sold at the close after 10 trading days if neither was hit
  size       risk Rs 2,000 per trade (entry minus stop, times shares), at most Rs 1,00,000 in one stock
  limits     5 open positions at most, 2 from one sector, one position per stock; when more stocks signal than there
             are free slots, the strongest signal goes first (lowest RSI for pullbacks, highest volume ratio for breakouts)
  costs      delivery (CNC) charges from tradingagents/utils/india_costs (STT 0.1% each way, exchange, stamp duty, GST)
             plus 0.05% slippage on each side

Usual exits (exit_style="usual", written down before running, after the fixed exits above lost on both rules):
  pullback   sell at the close when it closes above its 5-day average (the rule buys a dip and sells the bounce);
             no target; a protective stop 3 x ATR below entry, used for sizing; 10-day limit kept as a backstop
  breakout   stop 2 x ATR below entry; sell at the close when it closes below the lowest close of the previous
             10 days (a trailing exit that lets a trend run); no target; no time limit beyond 60 days

Fills on daily bars, cautiously: a day that opens below the stop exits at the open (a gap); a day whose range touches
both the stop and the target counts as the stop. A "trailing" variant also raises the stop each evening to
1.5 x ATR below the close.

Circuits (circuits=True, the default): no buy at the open on a day the stock was locked at its upper limit, and no sale on a day it
was locked at the lower one; the exit rules are then checked again the next day. backend/circuits.py finds locked days
as days that traded at one price. Daily bars can't show a stock that was locked for only part of a day.

Long only: a short position in Indian cash shares can't be held overnight.

Top Picks: the app's own recommender reads live data (flows, news, sector scores) that can't be replayed honestly, so
it is not simulated here. Its real record is the paper trades the daily runner already logged; `picks_record()` sums
those instead, and says so.

Run (from the repo root, in the app's environment):
    python -m backend.swing_backtest                  # Nifty 100, last 10 years, Yahoo daily bars
    python -m backend.swing_backtest --years 5 --universe nifty50
Results print and are saved to ~/.tradingagents/backtests/swing_*.json, where Paper > Backtests shows them.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timezone
from pathlib import Path

from backend.circuits import locked_day

Bar = tuple[str, float, float, float, float, float]          # date (YYYY-MM-DD), open, high, low, close, volume
OUT = Path("~/.tradingagents/backtests").expanduser()
RULES = ("pullback", "breakout", "engulfing")
LIMITS = [
    "Daily bars only: inside a day the order of moves is unknown, so a day touching both the stop and the target counts as the stop, "
    "and a day opening below the stop exits at the open.",
    "Prices from Yahoo, adjusted for splits and dividends; the universe is today's index list, so stocks that left it are missing "
    "(survivorship bias makes results look better than they were).",
    "A day that traded at one price, away from the previous close, counts as locked at a circuit: no buy at the upper limit, no sale at the lower one. A stock locked for only part of a day can't be seen in daily bars, so some of those fills are still too good.",
    "Costs are the delivery model in tradingagents/utils/india_costs plus 0.05% slippage per side; no market impact.",
    "The 'usual exits' rows sell at the close that triggers the exit (close above the 5-day average, or below the 10-day low).",
    "The '200-day filter' rows need 200 days of history first, so their first half starts later and holds fewer trades.",
    "Rules were fixed before looking at results; the first-half / second-half split is the only out-of-sample check. "
    "Trust a rule only if both halves are positive after costs, over enough trades.",
]


@dataclass(frozen=True)
class Config:
    rule: str = "pullback"
    risk_rupees: float = 2000.0
    max_notional: float = 100_000.0
    max_positions: int = 5
    max_per_sector: int = 2
    stop_atr: float = 1.5
    target_r: float = 2.0
    max_hold: int = 10
    trailing: bool = False
    slippage: float = 0.0005
    costs: bool = True
    capital: float = 500_000.0
    exit_style: str = "fixed"          # "fixed" (stop, 2R target, 10 days) or "usual" (each rule's customary exit)
    circuits: bool = True              # don't fill in stocks locked at a circuit limit (module docstring)
    trend200: bool = False             # only trade above the 200-day average with the 50-day above it (module docstring)

    def usual(self) -> "Config":
        """This rule with its customary exit (see the module docstring)."""
        if self.rule == "pullback":
            return replace(self, exit_style="usual", stop_atr=3.0, max_hold=10)
        if self.rule == "engulfing":
            return self                               # the course page gives no customary exit: it keeps the fixed one
        return replace(self, exit_style="usual", stop_atr=2.0, max_hold=60)


@dataclass
class Trade:
    symbol: str
    rule: str
    entry_date: str
    entry: float
    qty: int
    stop: float
    target: float
    first_stop: float
    exit_date: str | None = None
    exit: float | None = None
    reason: str | None = None
    held: int = 0
    gross: float = 0.0
    net: float = 0.0
    extra: dict = field(default_factory=dict)


# ------------------------------------------------------------------ indicators (plain lists, oldest first)

def sma(xs: list[float], n: int) -> list[float | None]:
    out, run = [], 0.0
    for i, x in enumerate(xs):
        run += x
        if i >= n:
            run -= xs[i - n]
        out.append(run / n if i >= n - 1 else None)
    return out


def rsi(closes: list[float], n: int) -> list[float | None]:
    """Wilder's RSI."""
    out: list[float | None] = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains = [max(closes[i] - closes[i - 1], 0) for i in range(1, len(closes))]
    losses = [max(closes[i - 1] - closes[i], 0) for i in range(1, len(closes))]
    ag, al = sum(gains[:n]) / n, sum(losses[:n]) / n
    for i in range(n, len(closes)):
        if i > n:
            ag = (ag * (n - 1) + gains[i - 1]) / n
            al = (al * (n - 1) + losses[i - 1]) / n
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def atr(bars: list[Bar], n: int = 14) -> list[float | None]:
    trs = []
    for i, (_d, _o, h, l, c, _v) in enumerate(bars):
        prev = bars[i - 1][4] if i else c
        trs.append(max(h - l, abs(h - prev), abs(l - prev)))
    return sma(trs, n)


def trend_ok(closes: list[float], i: int, s50: list, s200: list) -> bool:
    """The 200-day filter: close above the 200-day average and the 50-day above the 200-day."""
    return bool(s200[i] and s50[i] and closes[i] > s200[i] and s50[i] > s200[i])


def engulfing_at(bars: list[Bar], i: int) -> float | None:
    """Body ratio (strength) if bar i is a bullish engulfing at support after a fall (module docstring), else None."""
    if i < 21:
        return None
    _d, o0, _h0, _l0, c0, _v0 = bars[i - 1]
    _d, o1, _h1, l1, c1, _v1 = bars[i]
    body0, body1 = o0 - c0, c1 - o1
    if body0 <= 0 or body1 <= 0:                              # yesterday red, today green
        return None
    if not (o1 <= c0 and c1 >= o0 and body1 >= 1.5 * body0):  # today's body covers yesterday's, and is much larger
        return None
    if not bars[i - 1][4] < bars[i - 6][4]:                   # a fall over the 5 days before
        return None
    if l1 > min(b[3] for b in bars[i - 20:i]) * 1.02:         # near the 20-day low (support)
        return None
    return body1 / body0


def signals(bars: list[Bar], rule: str, trend200: bool = False) -> dict[str, float]:
    """{date: strength} for days whose CLOSE triggers the rule (the trade is entered at the NEXT day's open)."""
    out = _signals(bars, rule)
    if trend200 and out:
        closes = [b[4] for b in bars]
        s50, s200 = sma(closes, 50), sma(closes, 200)
        idx = {b[0]: i for i, b in enumerate(bars)}
        out = {d: v for d, v in out.items() if trend_ok(closes, idx[d], s50, s200)}
    return out


def _signals(bars: list[Bar], rule: str) -> dict[str, float]:
    closes = [b[4] for b in bars]
    vols = [b[5] for b in bars]
    s50 = sma(closes, 50)
    out: dict[str, float] = {}
    if rule == "pullback":
        r2 = rsi(closes, 2)
        for i in range(70, len(bars)):
            if s50[i] and s50[i - 20] and closes[i] > s50[i] and s50[i] > s50[i - 20] and r2[i] is not None and r2[i] < 10:
                out[bars[i][0]] = 10 - r2[i]                 # deeper dip = stronger
    elif rule == "breakout":
        v20 = sma(vols, 20)
        for i in range(70, len(bars)):
            prior_high = max(closes[i - 20:i])
            avg_v = v20[i - 1]
            if s50[i] and avg_v and closes[i] > prior_high and closes[i] > s50[i] and vols[i] >= 1.5 * avg_v:
                out[bars[i][0]] = vols[i] / avg_v
    elif rule == "engulfing":
        for i in range(70, len(bars)):
            ratio = engulfing_at(bars, i)
            if ratio is not None:
                out[bars[i][0]] = ratio
    else:
        raise ValueError(f"unknown rule {rule}")
    return out


# ------------------------------------------------------------------ the simulation

def _cost(entry: float, exit_: float, qty: int, cfg: Config) -> tuple[float, float]:
    """(gross, net) rupees for a long round trip, net of delivery charges when cfg.costs."""
    gross = (exit_ - entry) * qty
    if not cfg.costs:
        return gross, gross
    try:
        from tradingagents.utils.india_costs import round_trip_cost
        charges = float(round_trip_cost(entry, exit_, qty)["charges"])
    except Exception:                                    # noqa: BLE001 - fall back to the main charges, STT both ways
        charges = 0.001 * (entry + exit_) * qty + 0.00015 * entry * qty
    return gross, gross - charges


def simulate(data: dict[str, list[Bar]], cfg: Config, sectors: dict[str, str] | None = None,
             start: str | None = None, end: str | None = None) -> list[Trade]:
    """Run one rule over every stock as one portfolio. Entries only between start and end (inclusive)."""
    sectors = sectors or {}
    by_sym = {s: {b[0]: i for i, b in enumerate(bars)} for s, bars in data.items()}
    atrs = {s: atr(bars) for s, bars in data.items()}
    closes = {s: [b[4] for b in bars] for s, bars in data.items()}
    sma5 = {s: sma(c, 5) for s, c in closes.items()}
    usual = cfg.exit_style == "usual"
    sigs = {s: signals(bars, cfg.rule, cfg.trend200) for s, bars in data.items()}
    s50s = {s: sma(c, 50) for s, c in closes.items()} if cfg.trend200 else {}
    s200s = {s: sma(c, 200) for s, c in closes.items()} if cfg.trend200 else {}
    days = sorted({b[0] for bars in data.values() for b in bars})
    open_: list[Trade] = []
    closed: list[Trade] = []
    pending: list[tuple[float, str]] = []                # signals from yesterday's close, entered today
    slip = cfg.slippage

    for day in days:
        # 1. exits on today's bar
        for t in list(open_):
            i = by_sym[t.symbol].get(day)
            if i is None:
                continue
            _d, o, h, l, c, _v = data[t.symbol][i]
            t.held += 1
            px = reason = None
            if cfg.circuits and i and locked_day(h, l, data[t.symbol][i - 1][4]) == -1:
                continue                                 # nobody was buying: tomorrow's bar decides again
            if o <= t.stop:
                px, reason = o, "stop (gap)"
            elif l <= t.stop:
                px, reason = t.stop, "trailing stop" if t.stop > t.first_stop else "stop"
            elif not usual and h >= t.target:
                px, reason = t.target, "target"
            elif usual and cfg.rule == "pullback" and sma5[t.symbol][i] and c > sma5[t.symbol][i]:
                px, reason = c, "close above 5-day average"
            elif usual and cfg.rule == "breakout" and i >= 10 and c < min(closes[t.symbol][i - 10:i]):
                px, reason = c, "close below 10-day low"
            elif cfg.trend200 and s200s[t.symbol][i] and s50s[t.symbol][i] and s50s[t.symbol][i] < s200s[t.symbol][i]:
                px, reason = c, "50-day below 200-day"
            elif t.held >= cfg.max_hold:
                px, reason = c, "time"
            if px is not None:
                t.exit_date, t.exit, t.reason = day, round(px * (1 - slip), 2), reason
                t.gross, t.net = _cost(t.entry, t.exit, t.qty, cfg)
                open_.remove(t)
                closed.append(t)
            elif cfg.trailing:
                a = atrs[t.symbol][i]
                if a:
                    t.stop = max(t.stop, round(c - cfg.stop_atr * a, 2))
        # 2. entries at today's open, from yesterday's signals
        in_window = (start is None or day >= start) and (end is None or day <= end)
        for strength, sym in sorted(pending, reverse=True):
            if not in_window or len(open_) >= cfg.max_positions:
                break
            if any(t.symbol == sym for t in open_):
                continue
            sec = sectors.get(sym)
            if sec and sum(1 for t in open_ if sectors.get(t.symbol) == sec) >= cfg.max_per_sector:
                continue
            i = by_sym[sym].get(day)
            if i is None or i == 0:
                continue
            if cfg.circuits and locked_day(data[sym][i][2], data[sym][i][3], data[sym][i - 1][4]) == 1:
                continue                                 # nobody was selling
            a = atrs[sym][i - 1]                         # yesterday's ATR: known before today's open
            o = data[sym][i][1]
            if not a or o <= 0:
                continue
            entry = round(o * (1 + slip), 2)
            stop = round(data[sym][i - 1][3], 2) if cfg.rule == "engulfing" else round(entry - cfg.stop_atr * a, 2)
            if stop >= entry:                            # opened at or below the engulfing day's low: no trade
                continue
            risk = entry - stop
            qty = int(min(cfg.risk_rupees / risk, cfg.max_notional / entry)) if risk > 0 else 0
            if qty <= 0:
                continue
            target = math.inf if usual else round(entry + cfg.target_r * risk, 2)
            t = Trade(sym, cfg.rule, day, entry, qty, stop, target, stop, extra={"strength": round(strength, 2)})
            # the same day can already hit the stop or target after the open
            _d, _o, h, l, c, _v = data[sym][i]
            if l <= stop:
                t.exit_date, t.exit, t.reason, t.held = day, round(stop * (1 - slip), 2), "stop", 1
                t.gross, t.net = _cost(t.entry, t.exit, t.qty, cfg)
                closed.append(t)
                continue
            if h >= t.target:
                t.exit_date, t.exit, t.reason, t.held = day, round(t.target * (1 - slip), 2), "target", 1
                t.gross, t.net = _cost(t.entry, t.exit, t.qty, cfg)
                closed.append(t)
                continue
            open_.append(t)
        # 3. tonight's signals, for tomorrow's open
        pending = [(sigs[s][day], s) for s in data if day in sigs[s]]

    for t in open_:                                     # still open at the end: marked at the last close, labelled
        bars = data[t.symbol]
        t.exit_date, t.exit, t.reason = bars[-1][0], round(bars[-1][4] * (1 - slip), 2), "end of data"
        t.gross, t.net = _cost(t.entry, t.exit, t.qty, cfg)
        closed.append(t)
    return sorted(closed, key=lambda t: (t.entry_date, t.symbol))


def summary(trades: list[Trade], cfg: Config) -> dict:
    """The same fields the Paper > Backtests panel shows for the intraday backtests, plus gross and return on capital."""
    if not trades:
        return {"trades": 0}
    nets = [t.net for t in trades]
    wins = [x for x in nets if x > 0]
    losses = [x for x in nets if x <= 0]
    run = peak = dd = 0.0
    for t in sorted(trades, key=lambda t: t.exit_date or ""):
        run += t.net
        peak = max(peak, run)
        dd = min(dd, run - peak)
    months: dict[str, float] = {}
    reasons: dict[str, int] = {}
    for t in trades:
        months[(t.exit_date or "")[:7]] = months.get((t.exit_date or "")[:7], 0.0) + t.net
        reasons[t.reason or "?"] = reasons.get(t.reason or "?", 0) + 1
    net = sum(nets)
    return {
        "trades": len(trades), "win_rate": round(100 * len(wins) / len(trades), 1), "net": round(net),
        "gross": round(sum(t.gross for t in trades)), "avg_win": round(sum(wins) / len(wins)) if wins else 0,
        "avg_loss": round(sum(losses) / len(losses)) if losses else 0,
        "profit_factor": round(sum(wins) / -sum(losses), 2) if losses and sum(losses) < 0 else None,
        "max_drawdown": round(dd), "avg_hold_days": round(sum(t.held for t in trades) / len(trades), 1),
        "return_on_capital_pct": round(net / cfg.capital * 100, 2),
        "days": len({t.entry_date for t in trades}), "reasons": reasons,
        "long_short": {"long": len(trades), "short": 0}, "months": {k: round(v) for k, v in sorted(months.items())},
    }


def run_rule(data: dict[str, list[Bar]], rule: str, sectors: dict[str, str] | None = None) -> dict:
    """Full period, the two halves, a trailing-stop variant and a no-cost run, for one rule; then the same with its usual exits."""
    days = sorted({b[0] for bars in data.values() for b in bars})
    if len(days) < 120:
        return {}
    first = days[70]                                    # the first day every indicator can be known
    k = 70 + (len(days) - 70) // 2
    mid, after_mid = days[k], days[k + 1]
    base = Config(rule=rule)
    out = {
        "full period": summary(simulate(data, base, sectors, start=first), base),
        "first half": summary(simulate(data, base, sectors, start=first, end=mid), base),
        "second half": summary(simulate(data, base, sectors, start=after_mid), base),
        "exits: trailing stop": summary(simulate(data, replace(base, trailing=True), sectors, start=first), base),
        "before costs": summary(simulate(data, replace(base, costs=False, slippage=0.0), sectors, start=first), base),
    }
    t2 = replace(base, trend200=True)
    out.update({
        "200-day filter: full period": summary(simulate(data, t2, sectors, start=first), t2),
        "200-day filter: first half": summary(simulate(data, t2, sectors, start=first, end=mid), t2),
        "200-day filter: second half": summary(simulate(data, t2, sectors, start=after_mid), t2),
    })
    u = base.usual()
    if u == base:                                       # no customary exit of its own (engulfing): nothing more to add
        return out
    u2 = replace(u, trend200=True)
    out.update({
        "usual exits + 200-day filter: full period": summary(simulate(data, u2, sectors, start=first), u2),
        "usual exits + 200-day filter: first half": summary(simulate(data, u2, sectors, start=first, end=mid), u2),
        "usual exits + 200-day filter: second half": summary(simulate(data, u2, sectors, start=after_mid), u2),
    })
    out.update({
        "usual exits: full period": summary(simulate(data, u, sectors, start=first), u),
        "usual exits: first half": summary(simulate(data, u, sectors, start=first, end=mid), u),
        "usual exits: second half": summary(simulate(data, u, sectors, start=after_mid), u),
        "usual exits: before costs": summary(simulate(data, replace(u, costs=False, slippage=0.0), sectors, start=first), u),
    })
    return out


# ------------------------------------------------------------------ Top Picks: the record, not a replay

def picks_record(conn) -> dict:
    """The daily runner's logged Top Picks paper trades: 5-day result after costs where recorded. Real, not simulated."""
    try:
        rows = [dict(r) for r in conn.execute("SELECT * FROM paper_trades ORDER BY id")]
    except Exception:                                    # noqa: BLE001
        return {"trades": 0}
    vals = []
    for r in rows:
        for key in ("pnl_5d_pct", "pnl_pct"):
            v = r.get(key)
            if v is not None:
                try:
                    vals.append(float(v))
                except (TypeError, ValueError):
                    pass
                break
    if not vals:
        return {"trades": 0}
    wins = [v for v in vals if v > 0]
    return {"trades": len(vals), "win_rate": round(100 * len(wins) / len(vals), 1),
            "avg_pct": round(sum(vals) / len(vals), 2), "median_pct": round(sorted(vals)[len(vals) // 2], 2),
            "note": "Top Picks paper trades the daily runner logged, 5-day result in % where recorded. Not a replay."}


# ------------------------------------------------------------------ data and the command line

def load_yahoo(symbols: list[str], years: int) -> dict[str, list[Bar]]:
    """Daily bars from Yahoo (the app's existing source), split- and dividend-adjusted."""
    import yfinance as yf

    out: dict[str, list[Bar]] = {}
    for s in symbols:
        try:
            hist = yf.Ticker(f"{s}.NS").history(period=f"{years}y", auto_adjust=True)
        except Exception:                                # noqa: BLE001 - one bad symbol must not stop the run
            continue
        bars = []
        for ts, row in hist.iterrows():
            o, h, l, c, v = (float(row[k]) for k in ("Open", "High", "Low", "Close", "Volume"))
            if all(map(math.isfinite, (o, h, l, c))) and c > 0:
                bars.append((ts.date().isoformat(), o, h, l, c, v))
        if len(bars) > 120:
            out[s] = bars
    return out


def sector_lookup(symbols: list[str]) -> dict[str, str]:
    out = {}
    try:
        from backend.sector_map import EXTRA_TICKER_TO_SECTOR
        out.update(EXTRA_TICKER_TO_SECTOR)
    except Exception:                                    # noqa: BLE001
        pass
    try:
        from backend.cyclical import SECTOR_MAP
        for sector, tickers in SECTOR_MAP.items():
            for t in tickers:
                out[str(t).replace(".NS", "").upper()] = sector
    except Exception:                                    # noqa: BLE001
        pass
    return {s: out[s] for s in symbols if s in out}


def save(rule: str, title: str, start: str, end: str, results: dict) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"swing_{rule}.json"
    path.write_text(json.dumps({"name": f"swing_{rule}", "title": title, "start": start, "end": end,
                                "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "limits": LIMITS, "results": results}, indent=1))
    return path


def fmt(name: str, m: dict) -> str:
    if not m.get("trades"):
        return f"{name}: no trades"
    return (f"{name}: {m['trades']} trades, win {m['win_rate']}%, net Rs {m['net']:+,} (before costs Rs {m['gross']:+,}), "
            f"PF {m['profit_factor']}, max DD Rs {m['max_drawdown']:,}, hold {m['avg_hold_days']}d, "
            f"{m['return_on_capital_pct']:+}% on Rs 5L, exits {m['reasons']}")


def main(argv: list[str] | None = None) -> int:
    import argparse

    p = argparse.ArgumentParser(description="Swing trading backtest on daily bars (paper research only).")
    p.add_argument("--years", type=int, default=10)
    p.add_argument("--universe", default="nifty100", choices=["nifty50", "nifty100"])
    a = p.parse_args(argv)
    from backend.scanner import NIFTY_50, NIFTY_100

    symbols = list(NIFTY_50 if a.universe == "nifty50" else NIFTY_100)
    print(f"Loading {len(symbols)} stocks, {a.years} years of daily bars from Yahoo...", flush=True)
    data = load_yahoo(symbols, a.years)
    if not data:
        print("No price data loaded.")
        return 1
    days = sorted({b[0] for bars in data.values() for b in bars})
    sectors = sector_lookup(list(data))
    print(f"{len(data)} stocks, {days[0]} to {days[-1]}", flush=True)
    titles = {"pullback": "Swing: pullback in an uptrend (2-day RSI under 10, above a rising 50-day average)",
              "breakout": "Swing: 20-day breakout on 1.5x volume, above the 50-day average",
              "engulfing": "Swing: bullish engulfing at support after a fall, stop at the engulfing day's low"}
    for rule in RULES:
        res = run_rule(data, rule, sectors)
        for name, m in res.items():
            print(fmt(f"{rule} {name}", m), flush=True)
        path = save(rule, f"{titles[rule]}, {len(data)} stocks", days[0], days[-1], res)
        print(f"  saved {path}", flush=True)
    try:
        from backend.db import get_db

        with get_db() as conn:
            rec = picks_record(conn)
        print("Top Picks record:", rec)
    except Exception as exc:                             # noqa: BLE001
        print(f"Top Picks record unavailable ({type(exc).__name__})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
