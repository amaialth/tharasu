"""Test pre-stated ORB improvement hypotheses on H1 ONLY (2026-06-01 .. 2026-09-07) using real Nautilus BacktestEngine.

NO PEEKING AT H2 (2026-09-08 .. 2026-12-15) OR MAR-MAY (2026-03-02 .. 2026-05-31).
Each hypothesis is stated with its reason before testing.

Run from nautilus/:
  .venv-naut/bin/python -m research.orb_test_h1
"""

from __future__ import annotations

import csv
import importlib
import os
import sqlite3
import time
import warnings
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

IST = timezone(timedelta(hours=5, minutes=30))


@lru_cache(maxsize=None)
def _load_cached(key: str, start: date, end: date) -> list[tuple[str, float, float, float, float, float]]:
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


def build_context(symbols: tuple[str, ...], start: date, end: date) -> dict:
    """Precompute strictly causal daily and 1m/5m intraday context for symbols + Nifty."""
    load_start = start - timedelta(days=90)
    eqs = load_equities(list(symbols))

    def _df(candles):
        df = pd.DataFrame(candles, columns=["ts", "o", "h", "l", "c", "v"])
        df["day"] = df["ts"].str.slice(0, 10)
        df["hhmm"] = df["ts"].str.slice(11, 16)
        return df

    def _daily(df):
        d = df.groupby("day", sort=True).agg(o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"))
        pc = d["c"].shift(1)
        tr = pd.concat([d["h"] - d["l"], (d["h"] - pc).abs(), (d["l"] - pc).abs()], axis=1).max(axis=1)
        atr14 = tr.rolling(14, min_periods=5).mean().shift(1)
        atr_med20 = atr14.rolling(20, min_periods=10).median()
        ema10 = d["c"].ewm(span=10, adjust=False).mean().shift(1)
        ema20 = d["c"].ewm(span=20, adjust=False).mean().shift(1)
        out = {}
        for day, o, p, a14, am, e10, e20 in zip(d.index, d["o"], pc, atr14, atr_med20, ema10, ema20):
            has_p = pd.notna(p) and p > 0
            out[day] = {
                "open": float(o),
                "prev_close": float(p) if has_p else None,
                "gap_pct": ((float(o) - float(p)) / float(p) * 100.0) if has_p else None,
                "atr14": float(a14) if pd.notna(a14) else None,
                "atr_pct": (float(a14) / float(p) * 100.0) if (has_p and pd.notna(a14)) else None,
                "high_vol": (float(a14) > float(am)) if (pd.notna(a14) and pd.notna(am)) else None,
                "ema10_dir": (1 if float(p) > float(e10) else -1) if (has_p and pd.notna(e10)) else 0,
                "ema20_dir": (1 if float(p) > float(e20) else -1) if (has_p and pd.notna(e20)) else 0,
            }
        return out

    def _intra(df):
        df = df.sort_values(["day", "hhmm"]).copy()
        df["vma20"] = df.groupby("day")["v"].transform(lambda s: s.rolling(20, min_periods=5).mean().shift(1))
        df["vr1m"] = np.where(df["vma20"] > 0, df["v"] / df["vma20"], np.nan)
        # 5-bar sum volume ratio vs prior 20-bar avg * 5
        df["v5"] = df.groupby("day")["v"].transform(lambda s: s.rolling(5, min_periods=5).sum())
        df["vma20_5"] = df.groupby("day")["v"].transform(lambda s: s.rolling(20, min_periods=5).mean().shift(5)) * 5.0
        df["vr5m"] = np.where(df["vma20_5"] > 0, df["v5"] / df["vma20_5"], np.nan)
        # cumulative VWAP
        df["tpv"] = ((df["h"] + df["l"] + df["c"]) / 3.0) * df["v"]
        df["cv"] = df.groupby("day")["v"].cumsum()
        df["ctpv"] = df.groupby("day")["tpv"].cumsum()
        df["vwap"] = np.where(df["cv"] > 0, df["ctpv"] / df["cv"], df["c"])

        or15 = df[(df["hhmm"] >= "09:15") & (df["hhmm"] < "09:30")].groupby("day").agg(hi=("h", "max"), lo=("l", "min"))
        or30 = df[(df["hhmm"] >= "09:15") & (df["hhmm"] < "09:45")].groupby("day").agg(hi=("h", "max"), lo=("l", "min"))
        hi15, lo15 = or15["hi"].to_dict(), or15["lo"].to_dict()
        hi30, lo30 = or30["hi"].to_dict(), or30["lo"].to_dict()

        out = {}
        for day, hhmm, c, vr1, vr5, vw in zip(df["day"], df["hhmm"], df["c"], df["vr1m"], df["vr5m"], df["vwap"]):
            d = out.get(day)
            if d is None:
                d = {
                    "hi15": float(hi15[day]) if day in hi15 else None,
                    "lo15": float(lo15[day]) if day in lo15 else None,
                    "hi30": float(hi30[day]) if day in hi30 else None,
                    "lo30": float(lo30[day]) if day in lo30 else None,
                    "bars": {},
                }
                out[day] = d
            d["bars"][hhmm] = (float(c), float(vr1) if pd.notna(vr1) else None, float(vr5) if pd.notna(vr5) else None, float(vw))
        return out

    nf_df = _df(_load_cached("NSE_INDEX|Nifty 50", load_start, end))
    ctx = {"nifty_daily": _daily(nf_df), "nifty_intra": _intra(nf_df), "stocks_daily": {}, "stocks_intra": {}, "eqs": eqs}
    ticks = []
    for sym in symbols:
        inst, key = eqs[sym]
        candles_all = _load_cached(key, load_start, end)
        sdf = _df(candles_all)
        ctx["stocks_daily"][sym] = _daily(sdf)
        ctx["stocks_intra"][sym] = _intra(sdf)
        tc = [c for c in candles_all if start.isoformat() <= c[0][:10] <= end.isoformat()]
        ref = tc[len(tc) // 2][4]
        ticks += B.candles_to_ticks(inst.id, tc, round(ref * 0.0003, 2), order="convention")
    ticks.sort(key=lambda t: t.ts_init)
    ctx["ticks"] = ticks
    return ctx


def run_variant(ctx: dict, symbols: tuple[str, ...], settings: dict, rule: dict) -> dict:
    import backend.paper_exits as px
    import india_nt.eq_orb as eq
    import india_nt.fno_store as fs
    import india_nt.orb_base as ob
    for m in (px, fs, ob, eq):
        importlib.reload(m)

    cfg = {"eq_rr": 1.5, "eq_daily_loss_cap": 10**9, "eq_max_positions": 3, "exit_mode": "adaptive", **settings}
    B.fresh_db(cfg)
    merged = {**px.DEFAULTS, **{k: str(v) for k, v in cfg.items()}}
    raw = {k: str(v) for k, v in cfg.items() if v not in (None, "")}
    px.setting = lambda k: merged.get(k, px.DEFAULTS[k])
    px.setting_raw = lambda k: raw.get(k)
    fs.realised_today_ist = lambda day, table="fno_paper_trades": 0.0

    # Patch ORBBase._maybe_enter & on_quote_tick (only if 30m OR or entry_start/end) cleanly
    orig_enter = ob.ORBBase._maybe_enter
    if rule.get("or30"):
        ob.OR_END = dtime(9, 45)
    if rule.get("entry_end"):
        ob.ENTRY_END = rule["entry_end"]

    state_5m = {}

    def patched_enter(self, iid, s, bid, ask, day):
        now = self._now()
        t = now.time()
        hhmm = now.strftime("%H:%M")
        sym = s["und"]

        if rule.get("entry_start") and t < rule["entry_start"]:
            return

        hi, lo = s["hi"], s["lo"]
        if not hi or not lo:
            return
        rng = hi - lo
        if rng <= 0:
            return

        # Range width filters
        if rule.get("min_or_pct") and (rng / hi) < rule["min_or_pct"]:
            return
        if rule.get("max_or_pct") and (rng / hi) > rule["max_or_pct"]:
            return

        sd = ctx["stocks_daily"].get(sym, {}).get(day, {})
        nd = ctx["nifty_daily"].get(day, {})
        ni = ctx["nifty_intra"].get(day, {})
        si = ctx["stocks_intra"].get(sym, {}).get(day, {})

        atr14 = sd.get("atr14")
        if rule.get("min_or_atr") and (not atr14 or rng / atr14 < rule["min_or_atr"]):
            return
        if rule.get("min_atr_pct") and (sd.get("atr_pct") is None or sd["atr_pct"] < rule["min_atr_pct"]):
            return
        if rule.get("skip_thu") and now.weekday() == 3:
            return
        if rule.get("allowed_syms") and sym not in rule["allowed_syms"]:
            return

        # Determine prospective side
        if rule.get("confirm_5m"):
            # Track 5m candle closes from ticks
            bucket = (now.hour * 60 + now.minute) // 5
            mid = (bid + ask) / 2.0
            st5 = state_5m.setdefault((sym, day), {"b": bucket, "last": mid, "up": False, "dn": False})
            if bucket != st5["b"]:
                st5["up"] = st5["last"] > hi
                st5["dn"] = st5["last"] < lo
                st5["b"] = bucket
                st5["close_hhmm"] = f"{(st5['b']*5 - 1)//60:02d}:{(st5['b']*5 - 1)%60:02d}"
            st5["last"] = mid
            if ask > hi and st5["up"]:
                side = "LONG"
            elif bid < lo and st5["dn"]:
                side = "SHORT"
            else:
                return
        else:
            if ask > hi:
                side = "LONG"
            elif bid < lo:
                side = "SHORT"
            else:
                return

        sign = 1 if side == "LONG" else -1
        if rule.get("long_only") and side != "LONG":
            return

        # Gap filter
        gap = sd.get("gap_pct")
        if rule.get("skip_with_gap") and gap is not None and gap * sign > 0.1:
            return
        if rule.get("max_gap") and gap is not None and abs(gap) > rule["max_gap"]:
            return

        # Nifty intraday OR alignment
        if rule.get("with_nifty_or"):
            nf_bar = ni.get("bars", {}).get(hhmm)
            nf_hi = ni.get("hi30" if rule.get("or30") else "hi15")
            nf_lo = ni.get("lo30" if rule.get("or30") else "lo15")
            if not nf_bar or not nf_hi or not nf_lo:
                return
            nf_c = nf_bar[0]
            if (sign == 1 and nf_c <= nf_hi) or (sign == -1 and nf_c >= nf_lo):
                return

        # Nifty daily trend alignment
        if rule.get("with_nifty_daily") and nd.get("ema20_dir", 0) != sign:
            return

        # Stock daily trend alignment
        if rule.get("with_stock_daily") and sd.get("ema20_dir", 0) != sign:
            return

        # Volume filter (on current 1m bar or prior 5m bar)
        if rule.get("min_vol_1m") or rule.get("min_vol_5m"):
            sbar = si.get("bars", {}).get(hhmm)
            if not sbar:
                return
            if rule.get("min_vol_1m") and (sbar[1] is None or sbar[1] < rule["min_vol_1m"]):
                return
            if rule.get("min_vol_5m") and (sbar[2] is None or sbar[2] < rule["min_vol_5m"]):
                return

        # VWAP alignment
        if rule.get("vwap_align"):
            sbar = si.get("bars", {}).get(hhmm)
            if not sbar:
                return
            if (sign == 1 and sbar[0] <= sbar[3]) or (sign == -1 and sbar[0] >= sbar[3]):
                return

        return orig_enter(self, iid, s, bid, ask, day)

    ob.ORBBase._maybe_enter = patched_enter

    eng = B.BacktestEngine(config=B.BacktestEngineConfig(logging=B.LoggingConfig(log_level="ERROR")))
    eng.add_venue(venue=NSE, oms_type=B.OmsType.NETTING, account_type=B.AccountType.MARGIN, base_currency=B.INR,
                  starting_balances=[B.Money(10_000_000, B.INR)], default_leverage=Decimal(1))
    for sym in symbols:
        eng.add_instrument(ctx["eqs"][sym][0])
    eng.add_data(ctx["ticks"])
    eng.add_strategy(eq.EquityIntradayORB(eq.EquityIntradayORBConfig(symbols=symbols)))
    eng.run()
    eng.dispose()

    con = sqlite3.connect(os.environ["TRADING_AGENT_DB"])
    rows = con.execute("SELECT exit_ts, pnl, reason, side, charges, units FROM eq_intraday_trades WHERE status='closed' ORDER BY exit_ts").fetchall()
    con.close()

    m = B.metrics([(r[0], r[1]) for r in rows])
    charges = sum((r[4] or 0.0) for r in rows)
    m["gross"] = round((m.get("net", 0) or 0) + charges)
    m["charges"] = round(charges)
    return m


if __name__ == "__main__":
    H1_START, H1_END = date(2026, 6, 1), date(2026, 9, 7)
    ctx = build_context(DEFAULT_UNIVERSE, H1_START, H1_END)

    NTS = {"exit_time_stop_min": 0}
    NTS_NS = {"exit_time_stop_min": 0, "exit_scratch_after_r": 0}

    TESTS = [
        ("00. Baseline (live default)", {}, {}),
        ("01. No time-stop (nts)", NTS, {}),
        ("02. No time-stop + no scratch", NTS_NS, {}),
        ("03. Fixed 1.5R", {"exit_mode": "fixed"}, {}),
        ("04. nts + Nifty intraday OR aligned", NTS, {"with_nifty_or": True}),
        ("05. nts + skip with-gap (>0.1%)", NTS, {"skip_with_gap": True}),
        ("06. nts + min OR >= 0.8%", NTS, {"min_or_pct": 0.008}),
        ("07. nts + min OR >= 0.45 ATR", NTS, {"min_or_atr": 0.45}),
        ("08. nts + 30m OR (09:15-09:45)", NTS, {"or30": True}),
        ("09. nts + skip 09:30-09:45", NTS, {"entry_start": dtime(9, 45)}),
        ("10. nts + 5m close confirm", NTS, {"confirm_5m": True}),
        ("11. nts + 1m vol >= 1.5x", NTS, {"min_vol_1m": 1.5}),
        ("12. nts + Nifty OR + skip_with_gap", NTS, {"with_nifty_or": True, "skip_with_gap": True}),
        ("13. nts + Nifty OR + min OR>=0.8%", NTS, {"with_nifty_or": True, "min_or_pct": 0.008}),
        ("14. nts + skip_with_gap + min OR>=0.8%", NTS, {"skip_with_gap": True, "min_or_pct": 0.008}),
        ("15. nts + Nifty OR + skip_with_gap + min OR>=0.8%", NTS, {"with_nifty_or": True, "skip_with_gap": True, "min_or_pct": 0.008}),
        ("16. nts + Nifty OR + 5m close + min OR>=0.8%", NTS, {"with_nifty_or": True, "confirm_5m": True, "min_or_pct": 0.008}),
        ("17. nts + Nifty OR + skip_with_gap + min_atr>=2.0%", NTS, {"with_nifty_or": True, "skip_with_gap": True, "min_atr_pct": 2.0}),
        ("18. Fixed 2.0R + Nifty OR + skip_with_gap + OR>=0.8%", {"exit_mode": "fixed", "eq_rr": 2.0}, {"with_nifty_or": True, "skip_with_gap": True, "min_or_pct": 0.008}),
        ("19. nts_ns + Nifty OR + skip_with_gap + OR>=0.8%", NTS_NS, {"with_nifty_or": True, "skip_with_gap": True, "min_or_pct": 0.008}),
    ]

    print(f"H1 ({H1_START}..{H1_END}) Nautilus Real Engine Tests:", flush=True)
    for label, st, rl in TESTS:
        t0 = time.time()
        m = run_variant(ctx, DEFAULT_UNIVERSE, st, rl)
        dt = time.time() - t0
        if not m.get("trades"):
            print(f"  {label:52s} | n=  0 ({dt:.1f}s)", flush=True)
        else:
            print(f"  {label:52s} | n={m['trades']:3d} win={m['win_rate']:4.1f}% net={m['net']:+7,d} gross={m['gross']:+7,d} pf={str(m['profit_factor']):>4s} dd={m['max_drawdown']:6,d} ({dt:.1f}s)", flush=True)
