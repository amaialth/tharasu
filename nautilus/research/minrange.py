"""Does skipping narrow opening ranges help? Same model, split and costs as research/screen.py (first half tune, second half untouched).
Plain opening-range breakout (close beyond the 09:15-09:30 range, stop at the other side), skipping days whose range is narrower than MINRNG
of price. Every threshold tried is listed. Fixed exits only: the live adaptive exits are not modelled here."""
import os
import datetime as dtm, json, sys
sys.path.insert(0, ".")
from research import screen as S

_orig = S.signal
def signal(kind, p, day, b, prev_close):
    if kind != "orb_min":
        return _orig(kind, p, day, b, prev_close)
    orb = b[b.index.time < S.T(9, 30)]
    hi, lo = orb.h.max(), orb.l.min()
    if (hi - lo) / ((hi + lo) / 2) < p["minrng"]:
        return None
    return _orig("orb", p, day, b, prev_close)
S.signal = signal

if __name__ == "__main__":
    data = S.load()
    start, mid, end = dtm.date(2026, 6, 1), dtm.date(2026, 9, 7), dtm.date(2026, 12, 11)
    rows = []
    for minrng in (0.0, 0.0015, 0.0025, 0.0035, 0.005, 0.0075):
        for rr, trail in ((1.5, 0), (0, 1.5)):
            p = {"minrng": minrng}
            h1 = S.backtest(data, "orb_min", p, rr, trail, start, mid)
            h2 = S.backtest(data, "orb_min", p, rr, trail, mid + dtm.timedelta(days=1), end)
            rows.append({"minrng": minrng, "rr": rr, "trail": trail, "h1": h1, "h2": h2})
            print(f"minrng={minrng:.4f} rr={rr} trail={trail} | H1 n={h1['trades']:4d} net={h1['net']:8d} pf={h1['pf']} avg={h1.get('avg')} | H2 n={h2['trades']:4d} net={h2['net']:8d} pf={h2['pf']} avg={h2.get('avg')}", flush=True)
    json.dump(rows, open(os.path.expanduser("~/.tradingagents/research/minrange_results.json"), "w"), indent=1)
