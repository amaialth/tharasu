"""Long-term backtest: two rules against simply holding an index fund, after costs and tax.

Written down before any result was seen:

  momentum   the 20 Nifty 100 stocks with the strongest 12-month (252 trading days) rise, equal weight,
             rebalanced every quarter
  filtered   the same, but all cash while the Nifty 50 is below its 200-day average, checked at each quarterly rebalance

Signals use the close on the last trading day of Mar/Jun/Sep/Dec; trades fill at the NEXT day's close.

Compared with:
  index fund    NIFTYBEES (Nifty 50 ETF, dividends reinvested, its fee included), bought once and held
  equal weight  every eligible stock from the same list, equal weight, rebalanced quarterly. It carries the same
                survivorship bias as the momentum rules, so it shows what the stock LIST earns without any picking

A rule passes only if it beats BOTH in BOTH halves, after costs and tax.

Costs: tradingagents/utils/india_costs, DP charge Rs 15.93 per sale, 0.05% slippage per side.
Tax: today's rates applied to the whole period: 20% on gains held up to a year, 12.5% over a year above Rs 1.25 lakh
a financial year, losses carried forward. Everything is sold and taxed on the last day. Dividend tax is ignored.
Fractional shares. Cash earns nothing (a 5% row is shown separately for the filtered rule).

Run from the repo root:  python nautilus/research/longterm.py
With --upstox (after nautilus/research/daily_history.py), written down before the data was seen: prices come from
Upstox and the stock list is rebuilt at every rebalance as the 100 NSE stocks with the highest median daily traded
value over the past 252 days (at least 200 days traded in them). "momentum" and "equal weight" pick from that list.
It uses only what was known then, but still misses companies that have since been delisted.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tradingagents.utils.india_costs import CostRates, leg_charges  # noqa: E402

RATES = CostRates(dp_charge=15.93, slippage=0.0005)
CAPITAL = 500_000.0
START = "2016-01-01"
TOP_N, LOOKBACK, TREND = 20, 252, 200
ETF = "NIFTYBEES"
UNIVERSE = 100
CACHE = Path("~/.tradingagents/cache/daily").expanduser()


def simulate(days, px, pick, start, end, cash_rate=0.0):
    """days: sorted date strings. px: {sym: [close or None per day]}. pick(i) -> list of symbols (equal weight),
    [] for all cash, or None to leave the portfolio alone. Returns the result dict."""
    cash, lots, last = CAPITAL, {}, {}
    st = lt = st_cf = lt_cf = taxes = costs = traded = 0.0
    curve, pending, started = [], None, False
    idx = [i for i, d in enumerate(days) if start <= d <= end]

    def fy(d):
        return int(d[:4]) - (d[5:7] < "04")

    def units(s):
        return sum(l[0] for l in lots.get(s, []))

    def sell(s, qty, d):
        nonlocal cash, st, lt, costs, traded
        price = last[s] * (1 - RATES.slippage)
        value = qty * price
        fee = leg_charges(value, False, RATES)["total"]
        cash += value - fee
        costs += fee + qty * last[s] * RATES.slippage
        traded += value
        left = qty
        while left > 1e-9 and lots.get(s):
            lot = lots[s][0]
            take = min(left, lot[0])
            gain = take * (price - lot[1]) - fee * take / qty
            if (date.fromisoformat(d) - date.fromisoformat(lot[2])).days > 365:
                lt += gain
            else:
                st += gain
            lot[0] -= take
            left -= take
            if lot[0] <= 1e-9:
                lots[s].pop(0)

    def buy(s, value, d):
        nonlocal cash, costs, traded
        price = last[s] * (1 + RATES.slippage)
        fee = leg_charges(value, True, RATES)["total"]
        qty = value / price
        cash -= value + fee
        costs += fee + qty * last[s] * RATES.slippage
        traded += value
        lots.setdefault(s, []).append([qty, (value + fee) / qty, d])

    def settle():
        """Tax owed on the year's realised gains."""
        nonlocal st, lt, st_cf, lt_cf, taxes
        s, l = st - st_cf, lt - lt_cf
        st_cf = lt_cf = 0.0
        if s < 0:                       # a short-term loss also offsets long-term gains
            l, s = l + s, 0.0
            if l < 0:
                st_cf, l = -l, 0.0      # carried forward as a short-term loss
        elif l < 0:
            lt_cf, l = -l, 0.0          # a long-term loss only offsets long-term gains
        owed = 0.20 * s + 0.125 * max(l - 125_000, 0)
        st = lt = 0.0
        taxes += owed
        return owed

    def equity():
        return cash + sum(units(s) * last[s] for s in lots)

    year = None
    for i in idx:
        d = days[i]
        for s, series in px.items():
            if series[i] is not None:
                last[s] = series[i]
        if year is not None and fy(d) != year:
            owed = settle()
            if owed > cash:             # raise the tax money by trimming every holding alike
                held = sum(units(s) * last[s] for s in lots)
                frac = min((owed - cash) / held * 1.005, 1.0) if held else 0.0
                for s in list(lots):
                    if units(s) > 1e-9:
                        sell(s, units(s) * frac, d)
            cash -= owed
        year = fy(d)
        if cash > 0 and cash_rate:
            cash *= 1 + cash_rate / 250
        if pending is not None:
            names = [s for s in pending if s in last]
            total = equity()
            target = {s: total / len(names) for s in names}
            for s in list(lots):
                have, want = units(s) * last[s], target.get(s, 0.0)
                if have - want > 1.0:
                    sell(s, units(s) * (have - want) / have, d)
            need = {s: v - units(s) * last[s] for s, v in target.items() if v - units(s) * last[s] > 1.0}
            if need:
                scale = min(1.0, max(cash, 0) / (sum(need.values()) * 1.0015))
                for s, v in need.items():
                    buy(s, v * scale, d)
            pending = None
        curve.append((d, equity()))
        # signal at this close: the first day, then each quarter's last trading day
        quarter_end = i + 1 < len(days) and days[i + 1][5:7] != d[5:7] and d[5:7] in ("03", "06", "09", "12")
        if not started or quarter_end:
            pending = pick(i)
            started = True

    d = days[idx[-1]]
    for s in list(lots):
        if units(s) > 1e-9:
            sell(s, units(s), d)
    cash -= settle()
    peak, dd = CAPITAL, 0.0
    for _d, v in curve:
        peak = max(peak, v)
        dd = min(dd, v / peak - 1)
    years = (date.fromisoformat(d) - date.fromisoformat(days[idx[0]])).days / 365.25
    avg = sum(v for _d, v in curve) / len(curve)
    by_year = {}
    for dd_, v in curve:
        by_year[dd_[:4]] = v
    return {"final": cash, "cagr": ((cash / CAPITAL) ** (1 / years) - 1) * 100, "max_dd": dd * 100,
            "tax": taxes, "costs": costs, "turnover": traded / avg / years * 100, "by_year": by_year}


def rules(days, px, nifty, turnover=None):
    """The pickers. `px` holds stocks and the ETF; `nifty` is the index closes used by the trend filter."""
    stocks = [s for s in px if s != ETF]

    def eligible(i):
        ok = [s for s in stocks if i >= LOOKBACK and px[s][i] is not None and px[s][i - LOOKBACK] is not None]
        if turnover is None:                    # fixed list
            return ok
        traded = {}
        for s in ok:
            window = [v for v in turnover[s][i - LOOKBACK + 1:i + 1] if v]
            if len(window) >= 200:
                traded[s] = median(window)
        return sorted(traded, key=traded.get, reverse=True)[:UNIVERSE]

    def momentum(i):
        return sorted(eligible(i), key=lambda s: px[s][i] / px[s][i - LOOKBACK], reverse=True)[:TOP_N]

    def filtered(i):
        if i >= TREND - 1 and nifty[i] < sum(nifty[i - TREND + 1:i + 1]) / TREND:
            return []
        return momentum(i)

    bought = []

    def index_fund(_i):
        if bought:
            return None
        bought.append(True)
        return [ETF]

    return {"momentum": lambda: momentum, "filtered": lambda: filtered, "equal weight": lambda: eligible,
            "index fund": lambda: (bought.clear(), index_fund)[1]}


def load_upstox():
    """(days, nifty closes, prices, traded value) from daily_history.py's cache."""
    files = {p.stem: {d: v for d, v in json.loads(p.read_text()) if v[0] > 0} for p in CACHE.glob("*.json")}   # zero prices are gaps
    index = files.pop("NIFTY50")
    days = sorted(index)
    px = {s: [m[d][0] if d in m else None for d in days] for s, m in files.items() if m}
    value = {s: [m[d][0] * m[d][1] if d in m else None for d in days] for s, m in files.items() if m and s != ETF}
    return days, [index[d][0] for d in days], px, value


def load_today_list():
    """The first test: today's Nifty 100 from Yahoo."""
    import yfinance as yf

    from backend.scanner import NIFTY_100
    from backend.swing_backtest import load_yahoo

    print("Loading daily bars from Yahoo...", flush=True)
    data = load_yahoo(list(NIFTY_100), 12)
    nifty_h = yf.Ticker("^NSEI").history(period="12y", auto_adjust=True)["Close"].dropna()
    etf_h = yf.Ticker(f"{ETF}.NS").history(period="12y", auto_adjust=True)["Close"].dropna()
    days = [t.date().isoformat() for t in nifty_h.index]
    nifty = [float(x) for x in nifty_h]

    etf = {t.date().isoformat(): float(v) for t, v in etf_h.items()}
    prev = None
    for d in sorted(etf):                       # Yahoo has two NIFTYBEES bars at a tenth of the price (Dec 2019)
        if prev and etf[d] < prev / 5:
            print(f"  repaired {ETF} {d}: {etf[d]} -> {etf[d] * 10}")
            etf[d] *= 10
        prev = etf[d]
    series = {s: {b[0]: b[4] for b in bars} for s, bars in data.items()}
    series[ETF] = etf
    px = {s: [m.get(d) for d in days] for s, m in series.items()}

    for s, m in series.items():                 # unadjusted corporate actions would distort momentum
        ds = sorted(m)
        for a, b in zip(ds, ds[1:]):
            if b >= "2015-01-01" and abs(m[b] / m[a] - 1) > 0.35:
                print(f"  large one-day move: {s} {b} {(m[b] / m[a] - 1) * 100:+.0f}%")

    return days, nifty, px, None


def main():
    days, nifty, px, value = load_upstox() if "--upstox" in sys.argv else load_today_list()
    picks = rules(days, px, nifty, value)
    if value:
        report_universe(days, px, picks)
    end = days[-1]
    window = [d for d in days if START <= d <= end]
    mid, after = window[len(window) // 2], window[len(window) // 2 + 1]
    print(f"{len(px) - 1} stocks, {window[0]} to {end}; halves split at {mid}; starting with Rs {CAPITAL:,.0f}\n")
    for label, a, b in (("FULL PERIOD", START, end), ("FIRST HALF", START, mid), ("SECOND HALF", after, end)):
        print(label)
        runs = [(n, simulate(days, px, picks[n](), a, b)) for n in ("momentum", "filtered", "equal weight", "index fund")]
        runs.insert(2, ("filtered, cash 5%", simulate(days, px, picks["filtered"](), a, b, cash_rate=0.05)))
        for n, r in runs:
            print(f"  {n:18} {r['cagr']:+6.1f}% a year  ends Rs {r['final']:>12,.0f}  worst fall {r['max_dd']:6.1f}%  "
                  f"tax Rs {r['tax']:>10,.0f}  costs Rs {r['costs']:>8,.0f}  turnover {r['turnover']:4.0f}%/yr")
        if label == "FULL PERIOD":
            print("\n  value at each year end (before the final sale)")
            print("  year " + "".join(f"{n:>20}" for n, _ in runs))
            for y in runs[0][1]["by_year"]:
                print(f"  {y} " + "".join(f"{r['by_year'][y]:>20,.0f}" for _, r in runs))
        print()


def report_universe(days, px, picks):
    """How much the rebuilt list differs from today's, and price jumps among its members that may be demergers."""
    from backend.scanner import NIFTY_100

    today = {s.replace(".NS", "") for s in NIFTY_100}
    eligible, members = picks["equal weight"](), set()
    ends = [i for i in range(len(days) - 1) if days[i] >= "2015-12-01" and days[i + 1][5:7] != days[i][5:7]
            and days[i][5:7] in ("03", "06", "09", "12")]
    for i in ends:
        names = eligible(i)
        members.update(names)
        if i == ends[0] or days[i][5:7] == "12":
            print(f"  list on {days[i]}: {len(names)} stocks, {len(today & set(names))} of them in today's Nifty 100")
    print(f"  {len(members)} different stocks were on the list at some point")
    for s in sorted(members):
        seen = [(d, v) for d, v in zip(days, px[s]) if v is not None]
        for (_a, u), (b, v) in zip(seen, seen[1:]):
            if b >= "2015-01-01" and abs(v / u - 1) > 0.35:
                print(f"  large one-day move: {s} {b} {(v / u - 1) * 100:+.0f}%")


if __name__ == "__main__":
    main()
