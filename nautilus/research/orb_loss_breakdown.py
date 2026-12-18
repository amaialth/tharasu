"""Loss breakdown diagnostic for Equity & Index-Futures Opening-Range Breakout (ORB).

Runs the exact Nautilus BacktestEngine + Strategy classes (EquityIntradayORB and IndexFutORB),
extracts every trade from SQLite, and breaks down gross P&L, commissions/spread costs, and net P&L by:
  - stock / underlying
  - weekday
  - entry time bucket
  - gap size & gap alignment
  - market trend (Nifty daily EMA + Nifty intraday OR alignment + stock daily EMA)
  - volatility (OR width %, OR/ATR14 ratio, ATR14 vs 20d median)
  - breakout volume ratio (equities only; 1m volume vs prior 20-bar average)
  - side (LONG/SHORT) and exit reason (stop, trailing stop, time stop, scratch, target, squareoff)

Run from nautilus/:
  .venv-naut/bin/python -m research.orb_loss_breakdown
"""

from __future__ import annotations

import json
import os
import sqlite3
import warnings
from collections import defaultdict
from datetime import date, datetime, time as dtime, timedelta, timezone
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

warnings.filterwarnings("ignore")

import numpy as np
import pandas as pd

from india_nt import backtest as B, history
from india_nt.eq_orb import DEFAULT_UNIVERSE
from india_nt.instruments import NSE, load_equities
from india_nt.instruments_fno import NFO, load_index_futures


@lru_cache(maxsize=None)
def _load_cached(key: str, start: date, end: date) -> list[tuple[str, float, float, float, float, float]]:
    """Read directly from ~/.tradingagents/cache/candles CSV without network calls."""
    import csv
    path = history.CACHE / f"{history._slug(key)}_1m.csv"
    s0, s1 = start.isoformat(), end.isoformat()
    out = []
    with open(path) as f:
        for row in csv.reader(f):
            d = row[0][:10]
            if s0 <= d <= s1:
                out.append((row[0], float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5])))
    out.sort(key=lambda r: r[0])
    return out


history.load = _load_cached

IST = timezone(timedelta(hours=5, minutes=30))
OUT_PATH = Path("~/.tradingagents/research/orb_loss_breakdown.json").expanduser()


def _candles_to_df(candles: list[tuple]) -> pd.DataFrame:
    df = pd.DataFrame(candles, columns=["ts", "o", "h", "l", "c", "v"])
    df["day"] = df["ts"].str.slice(0, 10)
    df["hhmm"] = df["ts"].str.slice(11, 16)
    return df


def _daily_features(df: pd.DataFrame) -> dict[str, dict]:
    """Daily OHLCV and strictly prior-day indicators keyed by YYYY-MM-DD."""
    d = df.groupby("day", sort=True).agg(
        o=("o", "first"),
        h=("h", "max"),
        l=("l", "min"),
        c=("c", "last"),
        v=("v", "sum"),
    )
    pc = d["c"].shift(1)
    tr = pd.concat([d["h"] - d["l"], (d["h"] - pc).abs(), (d["l"] - pc).abs()], axis=1).max(axis=1)
    atr14 = tr.rolling(14, min_periods=5).mean()
    atr_med20 = atr14.rolling(20, min_periods=10).median()
    ema10 = d["c"].ewm(span=10, adjust=False).mean()
    ema20 = d["c"].ewm(span=20, adjust=False).mean()

    prev_close = pc
    prev_atr14 = atr14.shift(1)
    prev_atr_med = atr_med20.shift(1)
    prev_ema10 = ema10.shift(1)
    prev_ema20 = ema20.shift(1)

    or_df = df[(df["hhmm"] >= "09:15") & (df["hhmm"] < "09:30")]
    or_vol = or_df.groupby("day")["v"].sum().reindex(d.index).fillna(0.0)
    or_vol_ma10 = or_vol.rolling(10, min_periods=3).mean().shift(1)

    out: dict[str, dict] = {}
    for day, row_o, pc_v, a14, amed, e10, e20, ov, ov_ma in zip(
        d.index, d["o"], prev_close, prev_atr14, prev_atr_med, prev_ema10, prev_ema20, or_vol, or_vol_ma10
    ):
        has_pc = pd.notna(pc_v) and pc_v > 0
        gap = ((float(row_o) - float(pc_v)) / float(pc_v) * 100.0) if has_pc else None
        a14_v = float(a14) if pd.notna(a14) else None
        amed_v = float(amed) if pd.notna(amed) else None
        e10_v = float(e10) if pd.notna(e10) else None
        e20_v = float(e20) if pd.notna(e20) else None
        out[day] = {
            "open": float(row_o),
            "prev_close": float(pc_v) if has_pc else None,
            "gap_pct": gap,
            "atr14": a14_v,
            "atr_med20": amed_v,
            "high_vol_regime": (a14_v > amed_v) if (a14_v is not None and amed_v is not None) else None,
            "trend_ema10": (1 if float(pc_v) > e10_v else -1) if (has_pc and e10_v is not None) else 0,
            "trend_ema20": (1 if float(pc_v) > e20_v else -1) if (has_pc and e20_v is not None) else 0,
            "or_vol_ratio": (float(ov) / float(ov_ma)) if (pd.notna(ov_ma) and ov_ma > 0) else None,
        }
    return out


def _intraday_lookup(df: pd.DataFrame) -> dict[str, dict]:
    """Fast vectorized per-day intraday lookup for OR high/low and 1m close + volume ratio."""
    df = df.sort_values(["day", "hhmm"]).copy()
    df["vol_ma20"] = df.groupby("day")["v"].transform(lambda s: s.rolling(20, min_periods=5).mean().shift(1))
    df["vol_ratio"] = np.where(df["vol_ma20"] > 0, df["v"] / df["vol_ma20"], np.nan)

    or_mask = (df["hhmm"] >= "09:15") & (df["hhmm"] < "09:30")
    or_stats = df[or_mask].groupby("day").agg(or_hi=("h", "max"), or_lo=("l", "min"))
    or_hi_map = or_stats["or_hi"].to_dict()
    or_lo_map = or_stats["or_lo"].to_dict()

    out: dict[str, dict] = {}
    for day, hhmm, c, vr in zip(df["day"], df["hhmm"], df["c"], df["vol_ratio"]):
        d_entry = out.get(day)
        if d_entry is None:
            d_entry = {
                "or_hi": float(or_hi_map[day]) if day in or_hi_map else None,
                "or_lo": float(or_lo_map[day]) if day in or_lo_map else None,
                "bars": {},
            }
            out[day] = d_entry
        d_entry["bars"][hhmm] = (float(c), float(vr) if pd.notna(vr) else None)
    return out


def _cache_settings(px_mod, settings: dict) -> None:
    """Cache settings in memory for backtest speed (12M fewer SQLite opens, identical results)."""
    merged = {**px_mod.DEFAULTS, **{k: str(v) for k, v in settings.items()}}
    raw = {k: str(v) for k, v in settings.items() if v not in (None, "")}
    px_mod.setting = lambda k: merged.get(k, px_mod.DEFAULTS[k])
    px_mod.setting_raw = lambda k: raw.get(k)


def run_equity_trades(symbols, start: date, end: date, settings: dict | None = None, order: str = "convention") -> list[dict]:
    import importlib
    import backend.paper_exits as px
    import india_nt.eq_orb as eq
    import india_nt.fno_store as fs
    import india_nt.orb_base as ob
    for m in (px, fs, ob, eq):
        importlib.reload(m)

    load_start = start - timedelta(days=60)
    cfg = {"eq_rr": 1.5, "eq_daily_loss_cap": 10**9, "eq_max_positions": 3, "exit_mode": "adaptive", **(settings or {})}
    B.fresh_db(cfg)
    _cache_settings(px, cfg)
    fs.realised_today_ist = lambda day, table="fno_paper_trades": 0.0
    eqs = load_equities(list(symbols))
    eng = B.BacktestEngine(config=B.BacktestEngineConfig(logging=B.LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NSE, oms_type=B.OmsType.NETTING, account_type=B.AccountType.MARGIN, base_currency=B.INR,
                  starting_balances=[B.Money(10_000_000, B.INR)], default_leverage=Decimal(1))
    ticks = []
    spreads: dict[str, float] = {}
    candle_dfs: dict[str, pd.DataFrame] = {}
    for sym in symbols:
        inst, key = eqs[sym]
        eng.add_instrument(inst)
        candles = history.load(key, load_start, end)
        candle_dfs[sym] = _candles_to_df(candles)
        trade_candles = [c for c in candles if start.isoformat() <= c[0][:10] <= end.isoformat()]
        ref = trade_candles[len(trade_candles) // 2][4]
        sp = round(ref * 0.0003, 2)
        spreads[sym] = sp
        ticks += B.candles_to_ticks(inst.id, trade_candles, sp, order=order)
    ticks.sort(key=lambda t: t.ts_init)
    eng.add_data(ticks)
    eng.add_strategy(eq.EquityIntradayORB(eq.EquityIntradayORBConfig(symbols=tuple(symbols))))
    print(f"Running equity ORB ({len(ticks):,} ticks)...", flush=True)
    eng.run()
    eng.dispose()

    con = sqlite3.connect(os.environ["TRADING_AGENT_DB"])
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute("SELECT * FROM eq_intraday_trades WHERE status='closed' ORDER BY entry_ts").fetchall()]
    con.close()
    print(f"Equity ORB done: {len(rows)} trades. Enriching...", flush=True)
    return _enrich_trades(rows, candle_dfs, spreads, load_start, end)


def run_fno_trades(und: str, index_key: str, spread: float, start: date, end: date, settings: dict | None = None, order: str = "convention") -> list[dict]:
    import importlib
    import backend.paper_exits as px
    import india_nt.fno_orb as orb
    import india_nt.fno_store as fs
    import india_nt.orb_base as ob
    for m in (px, fs, ob, orb):
        importlib.reload(m)

    load_start = start - timedelta(days=60)
    cfg = {"fno_rr": 1.5, "fno_lots": 1, "fno_daily_loss_cap": 10**9, "exit_mode": "adaptive", **(settings or {})}
    B.fresh_db(cfg)
    _cache_settings(px, cfg)
    fs.realised_today_ist = lambda day, table="fno_paper_trades": 0.0
    candles_all = history.load(index_key, load_start, end)
    candles = [c for c in candles_all if start.isoformat() <= c[0][:10] <= end.isoformat()]
    fc, _key, _lot = next(v for k, v in load_index_futures((und,), months=1, now_ms=datetime(2026, 5, 1, tzinfo=IST).timestamp() * 1000).items())
    eng = B.BacktestEngine(config=B.BacktestEngineConfig(logging=B.LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NFO, oms_type=B.OmsType.NETTING, account_type=B.AccountType.MARGIN, base_currency=B.INR,
                  starting_balances=[B.Money(10_000_000, B.INR)], default_leverage=Decimal(1))
    eng.add_instrument(fc)
    eng.add_data(B.candles_to_ticks(fc.id, candles, spread, order=order))
    eng.add_strategy(orb.IndexFutORB(orb.IndexFutORBConfig(underlyings=(und,), roll_days=0)))
    print(f"Running {und} ORB ({len(candles):,} 1m bars)...", flush=True)
    eng.run()
    eng.dispose()

    con = sqlite3.connect(os.environ["TRADING_AGENT_DB"])
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute("SELECT * FROM fno_paper_trades WHERE status='closed' ORDER BY entry_ts").fetchall()]
    con.close()
    print(f"{und} ORB done: {len(rows)} trades. Enriching...", flush=True)
    return _enrich_trades(rows, {und: _candles_to_df(candles_all)}, {und: spread}, load_start, end)


def _enrich_trades(rows: list[dict], candle_dfs: dict[str, pd.DataFrame], spreads: dict[str, float], load_start: date, end: date) -> list[dict]:
    nifty_df = _candles_to_df(history.load("NSE_INDEX|Nifty 50", load_start, end))
    nifty_daily = _daily_features(nifty_df)
    nifty_intra = _intraday_lookup(nifty_df)

    daily_map = {sym: _daily_features(df) for sym, df in candle_dfs.items()}
    intra_map = {sym: _intraday_lookup(df) for sym, df in candle_dfs.items()}

    enriched = []
    for r in rows:
        sym = r["underlying"]
        entry_dt = datetime.fromisoformat(r["entry_ts"]).astimezone(IST)
        exit_dt = datetime.fromisoformat(r["exit_ts"]).astimezone(IST)
        day = entry_dt.date().isoformat()
        hhmm = entry_dt.strftime("%H:%M")

        df_day = daily_map.get(sym, {}).get(day, {})
        nf_day = nifty_daily.get(day, {})
        nf_in = nifty_intra.get(day, {})
        st_in = intra_map.get(sym, {}).get(day, {})

        charges = float(r.get("charges") or 0.0)
        net = float(r["pnl"] or 0.0)
        gross_after_spread = net + charges
        spread_cost = float(spreads.get(sym, 0.0)) * int(r["units"] or 0)
        gross_mid = gross_after_spread + spread_cost

        or_hi = r.get("or_high")
        or_lo = r.get("or_low")
        or_w = (or_hi - or_lo) if (or_hi is not None and or_lo is not None) else None
        or_pct = (or_w / or_hi * 100.0) if (or_w and or_hi) else None
        atr14 = df_day.get("atr14")
        or_atr = (or_w / atr14) if (or_w and atr14 and atr14 > 0) else None
        atr_pct = (atr14 / df_day["prev_close"] * 100.0) if (atr14 and df_day.get("prev_close")) else None

        side_sign = 1 if r["side"] == "LONG" else -1
        gap_pct = df_day.get("gap_pct")
        gap_aligned = None
        if gap_pct is not None and abs(gap_pct) >= 0.1:
            gap_aligned = "with_gap" if (gap_pct * side_sign > 0) else "counter_gap"
        elif gap_pct is not None:
            gap_aligned = "flat_open"

        nf_trend20 = nf_day.get("trend_ema20", 0)
        nf_daily_align = "with_nifty_daily" if (nf_trend20 * side_sign > 0) else "against_nifty_daily" if nf_trend20 != 0 else "unknown"

        nf_bar = nf_in.get("bars", {}).get(hhmm)
        nf_or_hi, nf_or_lo = nf_in.get("or_hi"), nf_in.get("or_lo")
        nf_intra_align = "unknown"
        if nf_bar and nf_or_hi and nf_or_lo:
            nf_c = nf_bar[0]
            nf_intra_dir = 1 if nf_c > nf_or_hi else -1 if nf_c < nf_or_lo else 0
            if nf_intra_dir == 0:
                nf_intra_align = "nifty_inside_OR"
            elif nf_intra_dir == side_sign:
                nf_intra_align = "with_nifty_OR"
            else:
                nf_intra_align = "against_nifty_OR"

        st_trend20 = df_day.get("trend_ema20", 0)
        st_daily_align = "with_stock_ema20" if (st_trend20 * side_sign > 0) else "against_stock_ema20" if st_trend20 != 0 else "unknown"

        st_bar = st_in.get("bars", {}).get(hhmm)
        vol_ratio = st_bar[1] if st_bar else None

        enriched.append({
            "underlying": sym,
            "day": day,
            "weekday": entry_dt.strftime("%a"),
            "entry_time": hhmm,
            "entry_min": entry_dt.hour * 60 + entry_dt.minute,
            "hold_min": round((exit_dt - entry_dt).total_seconds() / 60.0, 1),
            "side": r["side"],
            "reason": r["reason"],
            "units": int(r["units"] or 0),
            "net": net,
            "charges": charges,
            "spread_cost": round(spread_cost, 2),
            "gross_after_spread": round(gross_after_spread, 2),
            "gross_mid": round(gross_mid, 2),
            "best_r": r.get("best_r"),
            "worst_r": r.get("worst_r"),
            "r_multiple": r.get("r_multiple"),
            "gap_pct": gap_pct,
            "gap_aligned": gap_aligned,
            "or_pct": or_pct,
            "or_atr": or_atr,
            "atr_pct": atr_pct,
            "high_vol_regime": df_day.get("high_vol_regime"),
            "nf_high_vol": nf_day.get("high_vol_regime"),
            "nf_daily_align": nf_daily_align,
            "nf_intra_align": nf_intra_align,
            "st_daily_align": st_daily_align,
            "vol_ratio": vol_ratio,
            "or_vol_ratio": df_day.get("or_vol_ratio"),
        })
    return enriched


def _bucket_stats(trades: list[dict], key_fn) -> dict[str, dict]:
    groups = defaultdict(list)
    for t in trades:
        groups[key_fn(t)].append(t)
    out = {}
    for k, ts in sorted(groups.items(), key=lambda kv: sum(x["net"] for x in kv[1])):
        nets = [x["net"] for x in ts]
        gross = [x["gross_after_spread"] for x in ts]
        gross_mid = [x["gross_mid"] for x in ts]
        wins = [p for p in nets if p > 0]
        losses = [p for p in nets if p <= 0]
        gw = [p for p in gross if p > 0]
        gl = [p for p in gross if p <= 0]
        r_vals = [x["r_multiple"] for x in ts if x["r_multiple"] is not None]
        best_vals = [x["best_r"] for x in ts if x["best_r"] is not None]
        out[str(k)] = {
            "n": len(ts),
            "win_pct": round(100 * len(wins) / len(ts), 1),
            "net": round(sum(nets)),
            "charges": round(sum(x["charges"] for x in ts)),
            "spread": round(sum(x["spread_cost"] for x in ts)),
            "gross_after_spread": round(sum(gross)),
            "gross_mid": round(sum(gross_mid)),
            "pf_net": round(sum(wins) / -sum(losses), 2) if losses and sum(losses) < 0 else None,
            "pf_gross": round(sum(gw) / -sum(gl), 2) if gl and sum(gl) < 0 else None,
            "avg_net": round(sum(nets) / len(ts), 1),
            "avg_r": round(float(np.mean(r_vals)), 2) if r_vals else None,
            "avg_best_r": round(float(np.mean(best_vals)), 2) if best_vals else None,
        }
    return out


def _time_bucket(t: dict) -> str:
    m = t["entry_min"]
    if m < 9 * 60 + 45:
        return "09:30-09:45"
    if m < 10 * 60 + 15:
        return "09:45-10:15"
    if m < 11 * 60:
        return "10:15-11:00"
    if m < 12 * 60 + 30:
        return "11:00-12:30"
    return "12:30-14:30"


def _gap_bucket(t: dict) -> str:
    g = t["gap_pct"]
    if g is None:
        return "unknown"
    a = abs(g)
    if a < 0.3:
        return "<0.3%"
    if a < 1.0:
        return "0.3-1.0%"
    if a < 2.0:
        return "1.0-2.0%"
    return ">2.0%"


def _or_pct_bucket(t: dict) -> str:
    v = t["or_pct"]
    if v is None:
        return "unknown"
    if v < 0.4:
        return "<0.4%"
    if v < 0.8:
        return "0.4-0.8%"
    if v < 1.2:
        return "0.8-1.2%"
    return ">1.2%"


def _or_atr_bucket(t: dict) -> str:
    v = t["or_atr"]
    if v is None:
        return "unknown"
    if v < 0.35:
        return "<0.35 ATR"
    if v < 0.55:
        return "0.35-0.55 ATR"
    if v < 0.80:
        return "0.55-0.80 ATR"
    return ">0.80 ATR"


def _vol_bucket(t: dict) -> str:
    v = t["vol_ratio"]
    if v is None:
        return "unknown"
    if v < 0.8:
        return "<0.8x"
    if v < 1.5:
        return "0.8-1.5x"
    if v < 2.5:
        return "1.5-2.5x"
    return ">2.5x"


def _atr_pct_bucket(t: dict) -> str:
    v = t["atr_pct"]
    if v is None:
        return "unknown"
    if v < 1.5:
        return "<1.5% ATR"
    if v < 2.2:
        return "1.5-2.2% ATR"
    return ">2.2% ATR"


def analyze_book(trades: list[dict]) -> dict:
    summary = _bucket_stats(trades, lambda _: "ALL")["ALL"]
    return {
        "summary": summary,
        "by_stock": _bucket_stats(trades, lambda t: t["underlying"]),
        "by_side": _bucket_stats(trades, lambda t: t["side"]),
        "by_reason": _bucket_stats(trades, lambda t: t["reason"]),
        "by_weekday": _bucket_stats(trades, lambda t: t["weekday"]),
        "by_entry_time": _bucket_stats(trades, _time_bucket),
        "by_gap_size": _bucket_stats(trades, _gap_bucket),
        "by_gap_align": _bucket_stats(trades, lambda t: t["gap_aligned"] or "unknown"),
        "by_nifty_daily": _bucket_stats(trades, lambda t: t["nf_daily_align"]),
        "by_nifty_intra": _bucket_stats(trades, lambda t: t["nf_intra_align"]),
        "by_stock_daily": _bucket_stats(trades, lambda t: t["st_daily_align"]),
        "by_or_pct": _bucket_stats(trades, _or_pct_bucket),
        "by_or_atr": _bucket_stats(trades, _or_atr_bucket),
        "by_vol_regime": _bucket_stats(trades, lambda t: "high_vol" if t["high_vol_regime"] else "low_vol" if t["high_vol_regime"] is False else "unknown"),
        "by_nf_vol_regime": _bucket_stats(trades, lambda t: "nf_high_vol" if t["nf_high_vol"] else "nf_low_vol" if t["nf_high_vol"] is False else "unknown"),
        "by_atr_pct": _bucket_stats(trades, _atr_pct_bucket),
        "by_breakout_vol": _bucket_stats(trades, _vol_bucket),
        "by_month": _bucket_stats(trades, lambda t: t["day"][:7]),
    }


def print_breakdown(title: str, bd: dict) -> None:
    s = bd["summary"]
    print(f"\n==================== {title} ====================")
    print(f"Trades: {s['n']} | Win: {s['win_pct']}% | Net: Rs {s['net']:+,} (PF {s['pf_net']}) | "
          f"Charges: Rs {s['charges']:,} | Spread: Rs {s['spread']:,} | "
          f"Gross(after spread): Rs {s['gross_after_spread']:+,} (PF {s['pf_gross']}) | "
          f"Gross(mid): Rs {s['gross_mid']:+,} | AvgR: {s['avg_r']} | AvgBestR: {s['avg_best_r']}")
    for dim in ["by_reason", "by_side", "by_stock", "by_weekday", "by_entry_time",
                "by_gap_size", "by_gap_align", "by_nifty_daily", "by_nifty_intra",
                "by_stock_daily", "by_or_pct", "by_or_atr", "by_vol_regime", "by_nf_vol_regime",
                "by_atr_pct", "by_breakout_vol", "by_month"]:
        print(f"\n  [{dim}]")
        for k, v in bd[dim].items():
            print(f"    {k:20s}: n={v['n']:4d}  win={v['win_pct']:5.1f}%  net={v['net']:+9,d}  "
                  f"gross={v['gross_after_spread']:+9,d}  mid={v['gross_mid']:+9,d}  "
                  f"pf={str(v['pf_net']):>5s}  avg={v['avg_net']:+7.1f}  avgR={str(v['avg_r']):>5s}  bestR={str(v['avg_best_r']):>5s}")


if __name__ == "__main__":
    start, mid, end = date(2026, 6, 1), date(2026, 9, 7), date(2026, 12, 15)
    full_eq = run_equity_trades(DEFAULT_UNIVERSE, start, end)
    h1_eq = [t for t in full_eq if t["day"] <= mid.isoformat()]
    h2_eq = [t for t in full_eq if t["day"] > mid.isoformat()]
    full_nf = run_fno_trades("NIFTY", "NSE_INDEX|Nifty 50", 1.0, date(2026, 1, 1), end)
    full_bn = run_fno_trades("BANKNIFTY", "NSE_INDEX|Nifty Bank", 2.0, date(2026, 1, 1), end)

    results = {
        "equity_h1": analyze_book(h1_eq),
        "equity_h2": analyze_book(h2_eq),
        "equity_full": analyze_book(full_eq),
        "nifty_full": analyze_book(full_nf),
        "banknifty_full": analyze_book(full_bn),
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(results, indent=1))

    for title, bd in results.items():
        print_breakdown(title, bd)
