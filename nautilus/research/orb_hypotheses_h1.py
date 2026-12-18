"""H1-only hypothesis testing for Equity ORB and Index Futures ORB.

STRICT DISCIPLINE:
- This script ONLY evaluates on H1 (2026-06-01 .. 2026-09-07). H2 is untouched until we pick
  candidate rules with clear, pre-stated economic reasons.
- Reports both Gross (mid, before spread & fees) and Net (after spread & fees) so we know
  whether an entry has true edge or is only killed by overtrading/costs.

Run from nautilus/:
  .venv-naut/bin/python -m research.orb_hypotheses_h1
"""

from __future__ import annotations

import csv
from collections import defaultdict
from datetime import date, time as dtime
from pathlib import Path

import numpy as np
import pandas as pd

CACHE = Path("~/.tradingagents/cache/candles").expanduser()
SYMBOLS = ("RELIANCE", "HDFCBANK", "ICICIBANK", "INFY", "TCS", "SBIN", "BHARTIARTL", "ITC", "LT", "AXISBANK")

# Exact instrument keys for the 10 core equities
SYM_KEYS = {
    "RELIANCE": "NSE_EQ_INE002A01018_1m.csv",
    "HDFCBANK": "NSE_EQ_INE040A01034_1m.csv",
    "ICICIBANK": "NSE_EQ_INE090A01021_1m.csv",
    "INFY": "NSE_EQ_INE009A01021_1m.csv",
    "TCS": "NSE_EQ_INE467B01029_1m.csv",
    "SBIN": "NSE_EQ_INE062A01020_1m.csv",
    "BHARTIARTL": "NSE_EQ_INE397D01024_1m.csv",
    "ITC": "NSE_EQ_INE154A01025_1m.csv",
    "LT": "NSE_EQ_INE018A01030_1m.csv",
    "AXISBANK": "NSE_EQ_INE238A01034_1m.csv",
}

EQ_FEE = 0.00027       # per side (instruments.py)
EQ_HALF_SP = 0.00015   # half of 0.03% spread (backtest.py)
RISK_RS = 1000.0
MAX_NOTIONAL = 200_000.0


def load_csv(fname: str) -> pd.DataFrame:
    df = pd.read_csv(CACHE / fname, header=None, names=["ts", "o", "h", "l", "c", "v"])
    df["day"] = df["ts"].str.slice(0, 10)
    df["hhmm"] = df["ts"].str.slice(11, 16)
    return df


def prepare_all() -> tuple[dict, pd.DataFrame]:
    nifty = load_csv("NSE_INDEX_Nifty_50_1m.csv")
    nf_daily = _build_daily(nifty)
    nf_intra = _build_nifty_intra(nifty)

    stocks = {}
    for sym, fname in SYM_KEYS.items():
        df = load_csv(fname)
        daily = _build_daily(df)
        stocks[sym] = {"df": df, "daily": daily, "days": _split_days(df)}
    return stocks, {"daily": nf_daily, "intra": nf_intra}


def _build_daily(df: pd.DataFrame) -> dict[str, dict]:
    d = df.groupby("day", sort=True).agg(o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"), v=("v", "sum"))
    pc = d["c"].shift(1)
    tr = pd.concat([d["h"] - d["l"], (d["h"] - pc).abs(), (d["l"] - pc).abs()], axis=1).max(axis=1)
    atr14 = tr.rolling(14, min_periods=5).mean().shift(1)
    atr_med20 = atr14.rolling(20, min_periods=10).median()
    ema10 = d["c"].ewm(span=10, adjust=False).mean().shift(1)
    ema20 = d["c"].ewm(span=20, adjust=False).mean().shift(1)
    ema50 = d["c"].ewm(span=50, adjust=False).mean().shift(1)
    ret5 = (d["c"].shift(1) / d["c"].shift(6) - 1.0) * 100.0
    ret20 = (d["c"].shift(1) / d["c"].shift(21) - 1.0) * 100.0
    out = {}
    for day, o, p, a14, am, e10, e20, e50, r5, r20 in zip(
        d.index, d["o"], pc, atr14, atr_med20, ema10, ema20, ema50, ret5, ret20
    ):
        has_p = pd.notna(p) and p > 0
        out[day] = {
            "open": float(o),
            "prev_close": float(p) if has_p else None,
            "gap": ((float(o) - float(p)) / float(p) * 100.0) if has_p else None,
            "atr14": float(a14) if pd.notna(a14) else None,
            "high_vol": (float(a14) > float(am)) if (pd.notna(a14) and pd.notna(am)) else None,
            "ema10_dir": (1 if float(p) > float(e10) else -1) if (has_p and pd.notna(e10)) else 0,
            "ema20_dir": (1 if float(p) > float(e20) else -1) if (has_p and pd.notna(e20)) else 0,
            "ema50_dir": (1 if float(p) > float(e50) else -1) if (has_p and pd.notna(e50)) else 0,
            "ret5": float(r5) if pd.notna(r5) else None,
            "ret20": float(r20) if pd.notna(r20) else None,
        }
    return out


def _build_nifty_intra(df: pd.DataFrame) -> dict[str, dict]:
    out = {}
    for day, g in df.groupby("day", sort=True):
        g = g.sort_values("hhmm")
        or15 = g[(g["hhmm"] >= "09:15") & (g["hhmm"] < "09:30")]
        or30 = g[(g["hhmm"] >= "09:15") & (g["hhmm"] < "09:45")]
        bars = dict(zip(g["hhmm"], g["c"]))
        out[day] = {
            "o": float(g["o"].iloc[0]),
            "hi15": float(or15["h"].max()) if not or15.empty else None,
            "lo15": float(or15["l"].min()) if not or15.empty else None,
            "hi30": float(or30["h"].max()) if not or30.empty else None,
            "lo30": float(or30["l"].min()) if not or30.empty else None,
            "bars": bars,
        }
    return out


def _split_days(df: pd.DataFrame) -> dict[str, dict]:
    out = {}
    for day, g in df.groupby("day", sort=True):
        g = g.sort_values("hhmm")
        hhmm = g["hhmm"].to_numpy()
        o = g["o"].to_numpy(dtype=float)
        h = g["h"].to_numpy(dtype=float)
        l = g["l"].to_numpy(dtype=float)
        c = g["c"].to_numpy(dtype=float)
        v = g["v"].to_numpy(dtype=float)
        tp = (h + l + c) / 3.0
        cv = np.cumsum(v)
        vwap = np.where(cv > 0, np.cumsum(tp * v) / np.where(cv > 0, cv, 1.0), c)
        # trailing 15-bar avg volume (shifted by 1)
        v_s = pd.Series(v)
        vol_ma = v_s.rolling(15, min_periods=5).mean().shift(1).to_numpy()
        out[day] = {"hhmm": hhmm, "o": o, "h": h, "l": l, "c": c, "v": v, "vwap": vwap, "vol_ma": vol_ma}
    return out


def simulate_equity(stocks: dict, nf: dict, start: str, end: str, cfg: dict) -> dict:
    """Fast 1-minute simulator closely matching EquityIntradayORB + adaptive/fixed exits."""
    or_end = cfg.get("or_end", "09:30")
    entry_start = cfg.get("entry_start", or_end)
    entry_end = cfg.get("entry_end", "14:30")
    confirm = cfg.get("confirm", "tick")       # "tick" | "1m" | "5m"
    sides = cfg.get("sides", ("LONG", "SHORT"))
    max_rng_pct = cfg.get("max_rng_pct", 0.02)
    min_rng_pct = cfg.get("min_rng_pct", 0.0)
    min_or_atr = cfg.get("min_or_atr", 0.0)
    max_or_atr = cfg.get("max_or_atr", 99.0)
    nf_daily_filter = cfg.get("nf_daily_filter", False)
    nf_intra_filter = cfg.get("nf_intra_filter", False)
    st_daily_filter = cfg.get("st_daily_filter", False)
    vwap_filter = cfg.get("vwap_filter", False)
    min_vol_ratio = cfg.get("min_vol_ratio", 0.0)
    skip_with_gap = cfg.get("skip_with_gap", False)
    max_gap_pct = cfg.get("max_gap_pct", 99.0)
    min_gap_pct = cfg.get("min_gap_pct", 0.0)
    max_pos = cfg.get("max_pos", 3)
    rr = cfg.get("rr", 1.5)
    exit_mode = cfg.get("exit_mode", "adaptive")  # "adaptive" | "fixed" | "trailing"
    use_time_stop = cfg.get("use_time_stop", True)
    use_scratch = cfg.get("use_scratch", True)
    trail_r = cfg.get("trail_r", 1.0)
    be_r = cfg.get("be_r", 1.0)
    universe = cfg.get("universe", SYMBOLS)

    all_days = sorted({d for s in universe for d in stocks[s]["days"] if start <= d <= end})
    trades = []

    for day in all_days:
        # Collect candidate entries across symbols by minute, so max_pos=3 is respected chronologically
        cands = []
        nf_d = nf["daily"].get(day, {})
        nf_i = nf["intra"].get(day, {})

        for sym in universe:
            st = stocks[sym]
            d_arr = st["days"].get(day)
            d_feat = st["daily"].get(day, {})
            if d_arr is None or len(d_arr["hhmm"]) < 100:
                continue

            gap = d_feat.get("gap")
            if gap is not None and abs(gap) > max_gap_pct:
                continue
            if gap is not None and abs(gap) < min_gap_pct:
                continue

            hhmm = d_arr["hhmm"]
            o, h, l, c, v, vwap, vol_ma = d_arr["o"], d_arr["h"], d_arr["l"], d_arr["c"], d_arr["v"], d_arr["vwap"], d_arr["vol_ma"]
            or_mask = (hhmm >= "09:15") & (hhmm < or_end)
            if not np.any(or_mask):
                continue
            hi = float(np.max(h[or_mask]))
            lo = float(np.min(l[or_mask]))
            rng = hi - lo
            if rng <= 0 or rng / hi > max_rng_pct or rng / hi < min_rng_pct:
                continue
            atr14 = d_feat.get("atr14")
            if atr14 and atr14 > 0:
                if rng / atr14 < min_or_atr or rng / atr14 > max_or_atr:
                    continue

            # Find first entry bar
            n = len(hhmm)
            entry_idx = None
            entry_side = None
            entry_px_mid = None

            for idx in range(n):
                t_str = hhmm[idx]
                if t_str < entry_start or t_str >= entry_end:
                    continue

                if confirm == "tick":
                    # Check H/L against range (convention: check O then L/H)
                    hit_long = h[idx] > hi
                    hit_short = l[idx] < lo
                    if not hit_long and not hit_short:
                        continue
                    if hit_long and hit_short:
                        side = "LONG" if o[idx] >= (hi + lo) / 2 else "SHORT"
                    elif hit_long:
                        side = "LONG"
                    else:
                        side = "SHORT"
                    px_mid = hi if side == "LONG" else lo
                    # if open already beyond range, fill at open
                    if side == "LONG" and o[idx] > hi:
                        px_mid = o[idx]
                    elif side == "SHORT" and o[idx] < lo:
                        px_mid = o[idx]
                elif confirm == "1m":
                    if c[idx] > hi:
                        side = "LONG"
                    elif c[idx] < lo:
                        side = "SHORT"
                    else:
                        continue
                    if idx + 1 >= n:
                        continue
                    px_mid = o[idx + 1]
                    idx = idx + 1
                elif confirm == "5m":
                    # Only check at 5-min bar close (minute % 5 == 4)
                    mm = int(t_str[3:5])
                    if mm % 5 != 4:
                        continue
                    if c[idx] > hi:
                        side = "LONG"
                    elif c[idx] < lo:
                        side = "SHORT"
                    else:
                        continue
                    if idx + 1 >= n:
                        continue
                    px_mid = o[idx + 1]
                    idx = idx + 1
                else:
                    raise ValueError(confirm)

                if side not in sides:
                    continue
                sign = 1 if side == "LONG" else -1

                # Pre-entry filters
                if skip_with_gap and gap is not None and gap * sign > 0.1:
                    continue
                if nf_daily_filter and nf_d.get("ema20_dir", 0) != sign:
                    continue
                if st_daily_filter and d_feat.get("ema20_dir", 0) != sign:
                    continue
                if vwap_filter:
                    check_i = idx - 1 if confirm in ("1m", "5m") else idx
                    if (side == "LONG" and c[check_i] <= vwap[check_i]) or (side == "SHORT" and c[check_i] >= vwap[check_i]):
                        continue
                if nf_intra_filter:
                    nf_c = nf_i.get("bars", {}).get(t_str)
                    nf_hi = nf_i.get("hi15" if or_end == "09:30" else "hi30")
                    nf_lo = nf_i.get("lo15" if or_end == "09:30" else "lo30")
                    if nf_c is None or nf_hi is None or nf_lo is None:
                        continue
                    if (side == "LONG" and nf_c <= nf_hi) or (side == "SHORT" and nf_c >= nf_lo):
                        continue
                if min_vol_ratio > 0:
                    check_i = idx - 1 if confirm in ("1m", "5m") else idx
                    if confirm == "5m":
                        # 5m bar volume vs prior 5m bars avg
                        v5 = np.sum(v[max(0, check_i - 4):check_i + 1])
                        v_prev = vol_ma[check_i] * 5.0 if np.isfinite(vol_ma[check_i]) else np.nan
                        vr = (v5 / v_prev) if (np.isfinite(v_prev) and v_prev > 0) else 0.0
                    else:
                        vr = (v[check_i] / vol_ma[check_i]) if (np.isfinite(vol_ma[check_i]) and vol_ma[check_i] > 0) else 0.0
                    if vr < min_vol_ratio:
                        continue

                entry_idx = idx
                entry_side = side
                entry_px_mid = float(px_mid)
                break

            if entry_idx is not None:
                cands.append((hhmm[entry_idx], sym, entry_idx, entry_side, entry_px_mid, hi, lo, d_arr))

        # Sort candidates chronologically, respect max_pos open simultaneously
        cands.sort(key=lambda x: x[0])
        open_until = []  # exit hhmm strings of currently open trades
        for e_hhmm, sym, e_idx, side, px_mid, hi, lo, d_arr in cands:
            open_until = [ex for ex in open_until if ex > e_hhmm]
            if len(open_until) >= max_pos:
                continue

            sign = 1 if side == "LONG" else -1
            entry_fill = px_mid * (1.0 + sign * EQ_HALF_SP)
            stop = lo if side == "LONG" else hi
            risk = abs(entry_fill - stop)
            if risk <= 0:
                continue
            qty = int(min(RISK_RS // risk, MAX_NOTIONAL // entry_fill))
            if qty <= 0:
                continue
            target = entry_fill + sign * rr * risk

            # Simulate exit on subsequent 1m bars
            hhmm = d_arr["hhmm"]
            o, h, l, c = d_arr["o"], d_arr["h"], d_arr["l"], d_arr["c"]
            n = len(hhmm)
            cur_stop, cur_target = stop, target
            best_r, worst_r, exts = 0.0, 0.0, 0
            e_min = int(e_hhmm[:2]) * 60 + int(e_hhmm[3:5])
            exit_px_mid = float(c[-1])
            exit_hhmm = hhmm[-1]
            reason = "squareoff"

            for j in range(e_idx + 1, n):
                t_str = hhmm[j]
                if t_str >= "15:15":
                    exit_px_mid = float(o[j])
                    exit_hhmm = t_str
                    reason = "squareoff"
                    break

                # Conservative bar path: adverse first then favorable
                path = (l[j], h[j], c[j]) if (side == "LONG" and c[j] >= o[j]) or (side == "SHORT" and c[j] < o[j]) else (h[j], l[j], c[j])
                # Wait: backtest.py convention is bullish O,L,H,C / bearish O,H,L,C
                low_first = (c[j] >= o[j])
                pts = (o[j], l[j], h[j], c[j]) if low_first else (o[j], h[j], l[j], c[j])
                cur_min = int(t_str[:2]) * 60 + int(t_str[3:5])

                exited = False
                for p_mid in pts:
                    # bid for long, ask for short
                    p_quote = p_mid * (1.0 - sign * EQ_HALF_SP)
                    r_now = (p_quote - entry_fill) * sign / risk
                    best_r = max(best_r, r_now)
                    worst_r = min(worst_r, r_now)

                    if exit_mode == "trailing":
                        if best_r >= trail_r:
                            new_st = entry_fill + sign * (best_r - trail_r) * risk
                            cur_stop = max(cur_stop, new_st) if side == "LONG" else min(cur_stop, new_st)
                    elif exit_mode == "adaptive":
                        if be_r > 0 and best_r >= be_r:
                            be_px = entry_fill + sign * 0.05 * risk
                            cur_stop = max(cur_stop, be_px) if side == "LONG" else min(cur_stop, be_px)
                        t_r = abs(cur_target - entry_fill) / risk
                        if t_str < "14:45" and exts < 2 and best_r >= t_r - 0.25 and r_now >= t_r - 0.25:
                            cur_target = entry_fill + sign * (t_r + 1.0) * risk
                            exts += 1
                        dist = 0.5 if exts else trail_r
                        if dist > 0 and best_r >= 1.5:
                            new_st = entry_fill + sign * (best_r - dist) * risk
                            cur_stop = max(cur_stop, new_st) if side == "LONG" else min(cur_stop, new_st)
                        if use_scratch and worst_r <= -0.6 and r_now >= -0.1 and best_r < (be_r or 1.0):
                            exit_px_mid, exit_hhmm, reason, exited = p_mid, t_str, "scratch", True
                            break
                        if use_time_stop and (cur_min - e_min) >= 60 and r_now < 0 and best_r < 0.5:
                            exit_px_mid, exit_hhmm, reason, exited = p_mid, t_str, "time stop", True
                            break

                    if (side == "LONG" and p_quote <= cur_stop) or (side == "SHORT" and p_quote >= cur_stop):
                        stop_moved = abs(cur_stop - stop) > 1e-6
                        exit_px_mid, exit_hhmm, reason, exited = p_mid, t_str, ("trailing stop" if stop_moved else "stop"), True
                        break
                    if (side == "LONG" and p_quote >= cur_target) or (side == "SHORT" and p_quote <= cur_target):
                        exit_px_mid, exit_hhmm, reason, exited = p_mid, t_str, "target", True
                        break
                if exited:
                    break

            exit_fill = exit_px_mid * (1.0 - sign * EQ_HALF_SP)
            gross_mid = (exit_px_mid - px_mid) * sign * qty
            fees = EQ_FEE * (entry_fill + exit_fill) * qty
            net = (exit_fill - entry_fill) * sign * qty - fees
            open_until.append(exit_hhmm)
            trades.append({"day": day, "sym": sym, "side": side, "net": net, "gross_mid": gross_mid, "reason": reason})

    return summarize(trades)


def summarize(trades: list[dict]) -> dict:
    if not trades:
        return {"n": 0, "win": 0.0, "net": 0, "mid": 0, "pf": None, "pf_mid": None, "dd": 0}
    nets = [t["net"] for t in trades]
    mids = [t["gross_mid"] for t in trades]
    w = [p for p in nets if p > 0]
    l = [p for p in nets if p <= 0]
    wm = [p for p in mids if p > 0]
    lm = [p for p in mids if p <= 0]
    eq = peak = dd = 0.0
    for p in nets:
        eq += p
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return {
        "n": len(trades),
        "win": round(100.0 * len(w) / len(trades), 1),
        "net": round(sum(nets)),
        "mid": round(sum(mids)),
        "pf": round(sum(w) / -sum(l), 2) if l and sum(l) < 0 else None,
        "pf_mid": round(sum(wm) / -sum(lm), 2) if lm and sum(lm) < 0 else None,
        "dd": round(dd),
    }


if __name__ == "__main__":
    stocks, nf = prepare_all()
    H1_START, H1_END = "2026-06-01", "2026-09-07"

    # Pre-stated hypotheses based on our H1 loss breakdown:
    HYPOTHESES = [
        ("00. Baseline (Nautilus parity check)", {}),
        ("01. No time-stop (time_stop killed 65% trades)", {"use_time_stop": False}),
        ("02. Fixed 1.5R exits", {"exit_mode": "fixed"}),
        ("03. Entry window 09:45-12:30 (skip 09:30-09:45 & late)", {"entry_start": "09:45", "entry_end": "12:30", "use_time_stop": False}),
        ("04. 30-min OR (09:15-09:45) + no time-stop", {"or_end": "09:45", "entry_end": "12:30", "use_time_stop": False}),
        ("05. 5m candle close confirm + no time-stop", {"confirm": "5m", "use_time_stop": False}),
        ("06. 5m close + 30-min OR + no time-stop", {"confirm": "5m", "or_end": "09:45", "entry_end": "12:30", "use_time_stop": False}),
        ("07. Nifty daily EMA20 trend filter + 5m close + nts", {"confirm": "5m", "nf_daily_filter": True, "use_time_stop": False}),
        ("08. Nifty intraday OR align + 5m close + nts", {"confirm": "5m", "nf_intra_filter": True, "use_time_stop": False}),
        ("09. Stock daily EMA20 trend + 5m close + nts", {"confirm": "5m", "st_daily_filter": True, "use_time_stop": False}),
        ("10. Long-only + Nifty daily EMA20 + 5m close + nts", {"sides": ("LONG",), "confirm": "5m", "nf_daily_filter": True, "use_time_stop": False}),
        ("11. Skip with-gap breakouts + 5m close + nts", {"confirm": "5m", "skip_with_gap": True, "use_time_stop": False}),
        ("12. Breakout 5m vol >= 1.5x + 5m close + nts", {"confirm": "5m", "min_vol_ratio": 1.5, "use_time_stop": False}),
        ("13. Breakout 5m vol >= 2.0x + 5m close + nts", {"confirm": "5m", "min_vol_ratio": 2.0, "use_time_stop": False}),
        ("14. VWAP aligned + 5m close + nts", {"confirm": "5m", "vwap_filter": True, "use_time_stop": False}),
        ("15. Combined: 30m OR + 5m close + Nifty daily + vol>=1.5 + nts", {"or_end": "09:45", "entry_end": "12:30", "confirm": "5m", "nf_daily_filter": True, "min_vol_ratio": 1.5, "use_time_stop": False}),
        ("16. Combined: 30m OR + 5m close + skip_with_gap + vwap + nts", {"or_end": "09:45", "entry_end": "12:30", "confirm": "5m", "skip_with_gap": True, "vwap_filter": True, "use_time_stop": False}),
        ("17. Fixed 2.0R + 30m OR + 5m close + Nifty daily", {"or_end": "09:45", "entry_end": "12:30", "confirm": "5m", "nf_daily_filter": True, "exit_mode": "fixed", "rr": 2.0}),
        ("18. Fixed 2.0R + 15m OR + 5m close + skip_with_gap + vol>=1.5", {"entry_end": "12:30", "confirm": "5m", "skip_with_gap": True, "min_vol_ratio": 1.5, "exit_mode": "fixed", "rr": 2.0}),
        ("19. Trailing 1.0R + 30m OR + 5m close + Nifty daily", {"or_end": "09:45", "entry_end": "12:30", "confirm": "5m", "nf_daily_filter": True, "exit_mode": "trailing", "trail_r": 1.0}),
        ("20. LONG-only + 30m OR + 5m close + Nifty daily + nts", {"sides": ("LONG",), "or_end": "09:45", "entry_end": "12:30", "confirm": "5m", "nf_daily_filter": True, "use_time_stop": False}),
    ]

    print(f"H1 ({H1_START} .. {H1_END}) Equity ORB Hypotheses:")
    for name, cfg in HYPOTHESES:
        m = simulate_equity(stocks, nf, H1_START, H1_END, cfg)
        print(f"  {name:62s} | n={m['n']:3d} win={m['win']:4.1f}% net={m['net']:+8,d} (pf={str(m['pf']):>4s}) "
              f"mid={m['mid']:+8,d} (pf_mid={str(m['pf_mid']):>4s}) dd={m['dd']:7,d}")
