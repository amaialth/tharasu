"""Historical backtests of the intraday strategies on Upstox 1-minute candles, using the SAME Strategy classes
as the live node, inside Nautilus's BacktestEngine.

Honest limits, printed with every report:
  * 1-minute candles carry no order of events inside the minute. Each candle becomes 4 quotes: bullish O,L,H,C and
    bearish O,H,L,C (the usual convention), so a stop and a target inside one minute resolve against bullish/bearish bars.
  * Index futures are proxied by the SPOT index (futures trade at a small premium) with the CURRENT lot size.
  * Spread is a flat assumption; costs are approximations (see instruments_fno / instruments).
  * No market impact and no partial fills. Stocks locked at a circuit limit are found from the candles (backend/circuits.py), so it is an
    estimate: a locked candle has nobody on the other side, and nothing fills against it.
"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "nautilus"))
TMP = tempfile.mkdtemp(prefix="bt_")
os.environ["TRADING_AGENT_DB"] = os.path.join(TMP, "bt.db")           # backtests never touch the real database

from nautilus_trader.backtest.engine import BacktestEngine            # noqa: E402
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig  # noqa: E402
from nautilus_trader.model.currencies import INR                       # noqa: E402
from nautilus_trader.model.data import QuoteTick                       # noqa: E402
from nautilus_trader.model.enums import AccountType, OmsType           # noqa: E402
from nautilus_trader.model.objects import Money, Price, Quantity       # noqa: E402

from backend.circuits import locked_minutes                            # noqa: E402
from india_nt import history                                           # noqa: E402
from india_nt.instruments_fno import NFO, load_index_futures           # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))


CANDLE_ORDERS = ("convention", "low_first", "high_first")


def _locks(candles) -> list[int]:
    """1 (locked up), -1 (locked down) or 0 for each candle, session by session. The first session has no previous close, so none."""
    out: list[int] = []
    prev_close, i = None, 0
    while i < len(candles):
        j = i
        while j < len(candles) and candles[j][0][:10] == candles[i][0][:10]:
            j += 1
        day = candles[i:j]
        out += locked_minutes([c[2] for c in day], [c[3] for c in day], prev_close)
        prev_close, i = day[-1][4], j
    return out


def candles_to_ticks(iid, candles, spread: float, precision: int = 2, order: str = "convention") -> list[QuoteTick]:
    """Four quotes per candle. `order` decides which extreme comes first inside the minute:
    "convention" (bullish O,L,H,C / bearish O,H,L,C), or every candle "low_first" / "high_first".
    Running both fixed orders brackets the result: a candle that touches a stop and a target can
    otherwise favour one side (low-first fills a short's target before its stop)."""
    if order not in CANDLE_ORDERS:
        raise ValueError(f"order must be one of {CANDLE_ORDERS}")
    ticks = []
    half = spread / 2
    locks = _locks(candles)
    for n, (ts, o, h, l, c, _v) in enumerate(candles):
        # quantity 0 = nobody on that side: the simulated venue won't fill against it (as the live feeds do, quote_poll.book_row)
        bids, asks = 0 if locks[n] == -1 else 1000, 0 if locks[n] == 1 else 1000
        t0 = datetime.fromisoformat(ts).timestamp()
        low_first = (c >= o) if order == "convention" else (order == "low_first")
        path = (o, l, h, c) if low_first else (o, h, l, c)
        for i, p in enumerate(path):
            ns = int((t0 + i * 15) * 1e9)
            ticks.append(QuoteTick(iid, Price(p - half, precision), Price(p + half, precision),
                                   Quantity.from_int(bids), Quantity.from_int(asks), ns, ns))
    return ticks


def fresh_db(settings: dict | None = None) -> str:
    path = os.environ["TRADING_AGENT_DB"]
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    for k, v in (settings or {}).items():
        con.execute("INSERT INTO settings VALUES (?,?)", (k, str(v)))
    con.commit()
    con.close()
    return path


def metrics(rows: list[tuple]) -> dict:
    """rows: (exit_ts, pnl) net of fees, oldest first."""
    pnls = [r[1] for r in rows]
    if not pnls:
        return {"trades": 0}
    wins, losses = [p for p in pnls if p > 0], [p for p in pnls if p <= 0]
    eq = peak = dd = 0.0
    for p in pnls:
        eq += p
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    by_month = defaultdict(float)
    for ts, p in rows:
        by_month[ts[:7]] += p
    return {"trades": len(pnls), "win_rate": round(100 * len(wins) / len(pnls), 1), "net": round(sum(pnls)),
            "avg_win": round(sum(wins) / len(wins)) if wins else 0, "avg_loss": round(sum(losses) / len(losses)) if losses else 0,
            "profit_factor": round(sum(wins) / -sum(losses), 2) if losses and sum(losses) < 0 else None,
            "max_drawdown": round(dd), "months": {k: round(v) for k, v in sorted(by_month.items())}}


def run_fno(und: str, index_key: str, start: date, end: date, spread: float, rr: float = 1.5, lots: int = 1,
            order: str = "convention", exit_mode: str = "adaptive") -> dict:
    import importlib
    import backend.paper_exits as px
    import india_nt.fno_orb as orb
    import india_nt.fno_store as fs
    for m in (px, fs, orb):
        importlib.reload(m)
    fresh_db({"fno_rr": rr, "fno_lots": lots, "fno_daily_loss_cap": 10**9, "exit_mode": exit_mode})   # cap off: measure the raw rule
    candles = history.load(index_key, start, end)
    fc, _key, lot = next(v for k, v in load_index_futures((und,), months=1, now_ms=datetime(2026, 5, 1, tzinfo=IST).timestamp() * 1000).items())
    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NFO, oms_type=OmsType.NETTING, account_type=AccountType.MARGIN, base_currency=INR,
                  starting_balances=[Money(10_000_000, INR)], default_leverage=Decimal(1))
    eng.add_instrument(fc)
    eng.add_data(candles_to_ticks(fc.id, candles, spread, order=order))
    eng.add_strategy(orb.IndexFutORB(orb.IndexFutORBConfig(underlyings=(und,), roll_days=0)))
    eng.run()
    eng.dispose()
    con = sqlite3.connect(os.environ["TRADING_AGENT_DB"])
    rows = con.execute("SELECT exit_ts, pnl, reason, side FROM fno_paper_trades WHERE status='closed' ORDER BY exit_ts").fetchall()
    con.close()
    out = metrics([(r[0], r[1]) for r in rows])
    out["reasons"] = {k: sum(1 for r in rows if r[2] == k) for k in {r[2] for r in rows}}
    out["long_short"] = {"LONG": sum(1 for r in rows if r[3] == "LONG"), "SHORT": sum(1 for r in rows if r[3] == "SHORT")}
    out["days"] = len({c[0][:10] for c in candles})
    out["lot"] = lot
    return out


def run_equity(symbols, start: date, end: date, spread_pct: float = 0.0003, rr: float = 1.5, order: str = "convention",
               exit_mode: str = "adaptive", settings: dict | None = None, allow_short: bool = True) -> dict:
    import importlib
    import backend.paper_exits as px
    import india_nt.eq_orb as eq
    import india_nt.fno_store as fs
    import india_nt.orb_base as ob
    for m in (px, fs, ob, eq):
        importlib.reload(m)
    from india_nt.instruments import NSE, load_equities
    fresh_db({"eq_rr": rr, "eq_daily_loss_cap": 10**9, "eq_max_positions": 3, "exit_mode": exit_mode, **(settings or {})})
    eq.EquityIntradayORB.ALLOW_SHORT = allow_short
    eqs = load_equities(list(symbols))
    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NSE, oms_type=OmsType.NETTING, account_type=AccountType.MARGIN, base_currency=INR,
                  starting_balances=[Money(10_000_000, INR)], default_leverage=Decimal(1))
    days = set()
    ticks = []
    for sym in symbols:
        inst, key = eqs[sym]
        eng.add_instrument(inst)
        candles = history.load(key, start, end)
        days |= {c[0][:10] for c in candles}
        ref = candles[len(candles) // 2][4]
        ticks += candles_to_ticks(inst.id, candles, round(ref * spread_pct, 2), order=order)
    ticks.sort(key=lambda t: t.ts_init)
    eng.add_data(ticks)
    eng.add_strategy(eq.EquityIntradayORB(eq.EquityIntradayORBConfig(symbols=tuple(symbols))))
    eng.run()
    eng.dispose()
    con = sqlite3.connect(os.environ["TRADING_AGENT_DB"])
    rows = con.execute("SELECT exit_ts, pnl, reason, side, instrument FROM eq_intraday_trades WHERE status='closed' ORDER BY exit_ts").fetchall()
    con.close()
    out = metrics([(r[0], r[1]) for r in rows])
    out["reasons"] = {k: sum(1 for r in rows if r[2] == k) for k in {r[2] for r in rows}}
    out["long_short"] = {"LONG": sum(1 for r in rows if r[3] == "LONG"), "SHORT": sum(1 for r in rows if r[3] == "SHORT")}
    out["days"] = len(days)
    return out


def run_extra(strategy: str, symbols, start: date, end: date, settings: dict | None = None, spread_pct: float = 0.0003,
              order: str = "convention") -> dict:
    """One of the extra equity strategies (GapStrategy, TrendCrossStrategy, VwapPullbackStrategy) or the plain ORB with
    breakout filters on, replayed on the same candles as run_equity. VWAP gets each candle's volume as VolumeUpdate data.
    The strategy learns its daily context (prior close, ATR, trend) from the replayed days, so the first ~10 days are warm-up."""
    import importlib
    import backend.paper_exits as px
    import india_nt.eq_orb as eq
    import india_nt.extra_strategies as ex
    import india_nt.fno_store as fs
    import india_nt.orb_base as ob
    for m in (px, fs, ob, eq, ex):
        importlib.reload(m)
    from nautilus_trader.model.data import CustomData
    from nautilus_trader.model.identifiers import ClientId
    from india_nt import volume
    from india_nt.instruments import NSE, load_equities
    fresh_db({"eq_daily_loss_cap": 10**9, "eq_max_positions": 3, "exit_mode": "adaptive", **(settings or {})})
    mod = ex if hasattr(ex, strategy) else eq
    cls, cfg = getattr(mod, strategy), getattr(mod, strategy + "Config")
    eqs = load_equities(list(symbols))
    eng = BacktestEngine(config=BacktestEngineConfig(logging=LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NSE, oms_type=OmsType.NETTING, account_type=AccountType.MARGIN, base_currency=INR,
                  starting_balances=[Money(10_000_000, INR)], default_leverage=Decimal(1))
    days, ticks, vols = set(), [], []
    for sym in symbols:
        inst, key = eqs[sym]
        eng.add_instrument(inst)
        candles = history.load(key, start, end)
        days |= {c[0][:10] for c in candles}
        ref = candles[len(candles) // 2][4]
        ticks += candles_to_ticks(inst.id, candles, round(ref * spread_pct, 2), order=order)
        cum, day = 0.0, None
        for c in candles:                                   # running volume for the day, stamped just after the candle's last quote
            if c[0][:10] != day:
                day, cum = c[0][:10], 0.0
            cum += c[5]
            vols.append(CustomData(volume.DATA_TYPE, volume.VolumeUpdate(inst.id, cum, int((datetime.fromisoformat(c[0]).timestamp() + 59) * 1e9))))
    ticks.sort(key=lambda t: t.ts_init)
    eng.add_data(ticks)
    vols.sort(key=lambda d: d.ts_init)
    eng.add_data(vols, client_id=ClientId("VOL"))
    eng.add_strategy(cls(cfg(symbols=tuple(symbols))))
    eng.run()
    eng.dispose()
    con = sqlite3.connect(os.environ["TRADING_AGENT_DB"])
    rows = con.execute("SELECT exit_ts, pnl, reason, side FROM eq_intraday_trades WHERE status='closed' ORDER BY exit_ts").fetchall()
    con.close()
    out = metrics([(r[0], r[1]) for r in rows])
    out["reasons"] = {k: sum(1 for r in rows if r[2] == k) for k in {r[2] for r in rows}}
    out["long_short"] = {"LONG": sum(1 for r in rows if r[3] == "LONG"), "SHORT": sum(1 for r in rows if r[3] == "SHORT")}
    out["days"] = len(days)
    return out


EXTRA_CASES = {          # name -> (strategy class, settings). Rules were fixed before these were run; nothing here is tuned.
    "ORB baseline": ("EquityIntradayORB", {}),
    "ORB + daily-trend filter": ("EquityIntradayORB", {"orb_filter_trend": 1}),
    "ORB + narrow-range filter": ("EquityIntradayORB", {"orb_filter_narrow": 1}),
    "Gap follow": ("GapStrategy", {"gap_enabled": 1, "gap_mode": "follow"}),
    "Gap fade": ("GapStrategy", {"gap_enabled": 1, "gap_mode": "fade"}),
    "EMA trend": ("TrendCrossStrategy", {"trend_enabled": 1}),
    "VWAP pullback": ("VwapPullbackStrategy", {"vwap_enabled": 1}),
}


def main_extra(start: date, end: date, halves: bool = False) -> None:
    """Each case over the full period; `halves` adds the first-half / second-half split (three times the run time).
    Results are saved after every case, so a long run can be read while it is still going."""
    from india_nt.eq_orb import DEFAULT_UNIVERSE
    mid = start + (end - start) / 2
    results = {}
    for name, (cls, settings) in EXTRA_CASES.items():
        full = run_extra(cls, DEFAULT_UNIVERSE, start, end, settings)
        results[f"{name}: full period"] = full
        print(fmt(f"{name} {start}..{end}", full), flush=True)
        if halves:
            h1 = run_extra(cls, DEFAULT_UNIVERSE, start, mid, settings)
            h2 = run_extra(cls, DEFAULT_UNIVERSE, mid + timedelta(days=1), end, settings)
            results[f"{name}: first half"], results[f"{name}: second half"] = h1, h2
            print(fmt("  first half ", h1), flush=True)
            print(fmt("  second half", h2), flush=True)
        save("extra_strategies", f"Extra equity strategies and ORB filters, {len(DEFAULT_UNIVERSE)} stocks", start, end, results)


def split_halves(und, key, start, end, spread, rr=1.5):
    mid = start + (end - start) / 2
    return run_fno(und, key, start, mid, spread, rr), run_fno(und, key, mid + timedelta(days=1), end, spread, rr)


OUT = Path("~/.tradingagents/backtests").expanduser()
LIMITS = ["1-minute candles have no order of events inside the minute; each candle becomes 4 quotes (bullish O,L,H,C / bearish O,H,L,C). "
          "The 'candle order' rows replay every candle low-first and then high-first; treat the worse of the two as the cautious figure.",
          "Index futures are proxied by the SPOT index, with the current lot size; the real futures trade at a small premium.",
          "Flat spread and approximate costs; no market impact or partial fills. Stocks locked at a circuit limit are estimated from the candles.",
          "Rules were chosen before looking at these results; the first-half / second-half split is the only out-of-sample check.",
          "Rows without 'exits:' use the adaptive exits (backend/exit_manager); the 'exits:' rows rerun the full period with fixed exits and with a plain trailing stop, for comparison."]


def save(name: str, title: str, start, end, results: dict) -> None:
    import json
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps({
        "name": name, "title": title, "start": str(start), "end": str(end),
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "limits": LIMITS, "results": results}, indent=1))


def fmt(name: str, m: dict) -> str:
    if not m.get("trades"):
        return f"{name}: no trades"
    return (f"{name}: {m['trades']} trades over {m.get('days', '?')} days, win {m['win_rate']}%, net Rs {m['net']:+,}, "
            f"avg win {m['avg_win']:+,} / avg loss {m['avg_loss']:+,}, profit factor {m['profit_factor']}, max drawdown Rs {m['max_drawdown']:,}, "
            f"exits {m.get('reasons')}, long/short {m.get('long_short')}")


def main_equity(start: date, end: date) -> None:
    from india_nt.eq_orb import DEFAULT_UNIVERSE
    mid = start + (end - start) / 2
    full = run_equity(DEFAULT_UNIVERSE, start, end)
    print(fmt(f"EQUITY intraday ({len(DEFAULT_UNIVERSE)} stocks) {start}..{end}", full))
    h1 = run_equity(DEFAULT_UNIVERSE, start, mid)
    h2 = run_equity(DEFAULT_UNIVERSE, mid + timedelta(days=1), end)
    print(fmt("EQUITY first half ", h1))
    print(fmt("EQUITY second half", h2))
    print("  monthly net:", full.get("months"))
    lo = run_equity(DEFAULT_UNIVERSE, start, end, order="low_first")
    hi = run_equity(DEFAULT_UNIVERSE, start, end, order="high_first")
    print(fmt("EQUITY candle order low first ", lo))
    print(fmt("EQUITY candle order high first", hi))
    save("equity_intraday", f"Equity intraday opening-range breakout, {len(DEFAULT_UNIVERSE)} stocks", start, end,
         {"full period": full, "first half": h1, "second half": h2,
          "candle order: low first": lo, "candle order: high first": hi,
          "exits: fixed": run_equity(DEFAULT_UNIVERSE, start, end, exit_mode="fixed"),
          "exits: trailing stop": run_equity(DEFAULT_UNIVERSE, start, end, exit_mode="trailing")})


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "extra":
        main_extra(date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else date(2026, 9, 1),
                   date.fromisoformat(sys.argv[3]) if len(sys.argv) > 3 else date(2026, 12, 11), halves="--halves" in sys.argv)
        sys.exit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "equity":
        main_equity(date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else date(2026, 6, 1),
                    date.fromisoformat(sys.argv[3]) if len(sys.argv) > 3 else date(2026, 12, 11))
        sys.exit(0)
    start = date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else date(2026, 6, 1)
    end = date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else date(2026, 12, 11)
    for und, key, spread in (("NIFTY", "NSE_INDEX|Nifty 50", 1.0), ("BANKNIFTY", "NSE_INDEX|Nifty Bank", 2.0)):
        a, b = split_halves(und, key, start, end, spread)
        full = run_fno(und, key, start, end, spread)
        save(f"futures_{und.lower()}", f"{und} index futures opening-range breakout (spot proxy)", start, end,
             {"full period": full, "first half": a, "second half": b,
              "reward:risk 1.0": run_fno(und, key, start, end, spread, 1.0), "reward:risk 2.0": run_fno(und, key, start, end, spread, 2.0),
              "candle order: low first": run_fno(und, key, start, end, spread, order="low_first"),
              "candle order: high first": run_fno(und, key, start, end, spread, order="high_first"),
              "exits: fixed": run_fno(und, key, start, end, spread, exit_mode="fixed"),
              "exits: trailing stop": run_fno(und, key, start, end, spread, exit_mode="trailing")})
        print(fmt(f"{und} full  {start}..{end}", full))
        print(fmt(f"{und} first half ", a))
        print(fmt(f"{und} second half", b))
        print("  monthly net:", full.get("months"))
        for rr in (1.0, 2.0):
            print(fmt(f"{und} rr={rr}", run_fno(und, key, start, end, spread, rr)))
