# Strategy comparison: every intraday strategy on 5 years of 1-minute data

Generated 2026-12-21 by `nautilus/research/strategy_comparison.py` (data: Upstox 1-minute candles 2022-01-03 to 2026-12-16, cached in `~/.tradingagents/cache/candles_long`).
Raw trades: `~/.tradingagents/research/strategy_comparison_trades.csv`. Numbers are paper results, not advice.

## How it was tested
- One engine for all strategies, so they are comparable. Entry rules are the app's own pure signal code (`india_nt/signals.py`).
- One exit model for all: stop or target (reward:risk 1.5, or 2.0 where the strategy uses it), else 15:15 close. This is **not** the live adaptive exit manager.
- Signals read on the close of each 1-minute candle and entered at that close; one trade per instrument per day.
- Costs are the app's own fee rates (futures 0.0125% a side, equity 0.027% a side) plus a flat spread (Nifty 1 pt, BankNifty 2 pt, equity 0.03%).
- Index = spot as a proxy for futures, 1 lot (Nifty 65, BankNifty 30). Equity = Rs 1,00,000 per trade, 10 core stocks pooled, no 3-position cap (so more trades than live).
- Strategy rules and costs were fixed before the run; nothing was tuned. `expR` is average net result per trade in units of the trade's own risk; `t` tests whether it differs from zero (about -2 or lower = reliably negative).


## NIFTY

| Strategy | Trades | Win % | Profit factor | Exp. R | t | Net Rs | Before costs Rs | Net 2022-24 | Net 2025-26 | Max DD Rs |
|---|---|---|---|---|---|---|---|---|---|---|
| ORB 15-min | 1,209 | 45.4 | 0.89 | -0.061 | -2.04 | -361,113 | +142,954 | -169,674 | -191,439 | 461,399 |
| ORB + trend filter | 807 | 44.0 | 0.83 | -0.082 | -2.29 | -374,894 | -38,467 | -65,585 | -309,309 | 454,788 |
| ORB + narrow filter | 853 | 45.5 | 0.91 | -0.051 | -1.37 | -193,250 | +158,990 | -224,942 | +31,692 | 233,971 |
| ORB + both filters | 582 | 44.3 | 0.87 | -0.070 | -1.62 | -181,760 | +58,191 | -115,324 | -66,436 | 195,246 |
| ORB 30-min | 1,180 | 48.9 | 0.95 | -0.024 | -0.9 | -155,374 | +336,048 | -14,608 | -140,766 | 349,207 |
| PDH/PDL breakout | 983 | 39.1 | 0.83 | -0.122 | -3.08 | -403,016 | +7,091 | -336,864 | -66,151 | 464,533 |
| PDH/PDL failed breakout | 273 | 41.0 | 1.09 | -0.128 | -1.46 | +29,444 | +145,010 | +67,976 | -38,533 | 55,871 |
| Gap follow | 165 | 49.7 | 1.03 | -0.050 | -0.67 | +11,460 | +76,632 | +18,989 | -7,529 | 70,382 |
| Gap fade | 64 | 37.5 | 0.78 | -0.061 | -0.3 | -45,170 | -19,806 | -38,221 | -6,948 | 64,269 |
| EMA trend (5-min 9/21) | 927 | 37.4 | 0.81 | -0.203 | -4.26 | -213,132 | +172,327 | -132,355 | -80,776 | 238,040 |
| VWAP pullback | 0 | | | | | no trades (no volume on index) | | | | |

## BANKNIFTY

| Strategy | Trades | Win % | Profit factor | Exp. R | t | Net Rs | Before costs Rs | Net 2022-24 | Net 2025-26 | Max DD Rs |
|---|---|---|---|---|---|---|---|---|---|---|
| ORB 15-min | 1,197 | 44.4 | 0.91 | -0.059 | -2.1 | -365,521 | +142,081 | -269,246 | -96,275 | 451,527 |
| ORB + trend filter | 796 | 43.5 | 0.88 | -0.069 | -1.98 | -330,756 | +5,209 | -185,589 | -145,167 | 371,637 |
| ORB + narrow filter | 725 | 43.3 | 0.91 | -0.066 | -1.69 | -194,983 | +107,464 | -182,503 | -12,480 | 292,595 |
| ORB + both filters | 515 | 41.2 | 0.83 | -0.089 | -1.96 | -279,726 | -65,183 | -186,498 | -93,228 | 288,385 |
| ORB 30-min | 1,153 | 46.1 | 0.93 | -0.042 | -1.61 | -269,385 | +218,972 | -145,437 | -123,948 | 406,591 |
| PDH/PDL breakout | 994 | 38.2 | 0.85 | -0.103 | -2.61 | -461,872 | -40,696 | -363,016 | -98,856 | 502,568 |
| PDH/PDL failed breakout | 322 | 41.0 | 1.12 | -0.049 | -0.61 | +57,150 | +194,678 | +80,296 | -23,146 | 62,473 |
| Gap follow | 206 | 46.1 | 0.98 | -0.072 | -1.08 | -12,018 | +71,026 | -77,806 | +65,788 | 106,459 |
| Gap fade | 84 | 34.5 | 0.6 | -0.256 | -1.77 | -137,685 | -104,409 | -84,972 | -52,714 | 161,996 |
| EMA trend (5-min 9/21) | 979 | 32.7 | 0.75 | -0.262 | -5.83 | -395,872 | +18,762 | -240,547 | -155,325 | 430,305 |
| VWAP pullback | 0 | | | | | no trades (no volume on index) | | | | |

## 10 CORE STOCKS (pooled)

| Strategy | Trades | Win % | Profit factor | Exp. R | t | Net Rs | Before costs Rs | Net 2022-24 | Net 2025-26 | Max DD Rs |
|---|---|---|---|---|---|---|---|---|---|---|
| ORB 15-min | 11,340 | 44.3 | 0.82 | -0.083 | -9.94 | -738,905 | +206,670 | -460,963 | -277,942 | 765,444 |
| ORB + trend filter | 6,835 | 44.2 | 0.83 | -0.077 | -7.15 | -407,168 | +162,820 | -232,391 | -174,777 | 437,284 |
| ORB + narrow filter | 5,413 | 43.0 | 0.8 | -0.112 | -8.24 | -368,653 | +82,826 | -229,056 | -139,597 | 374,781 |
| ORB + both filters | 3,508 | 43.1 | 0.79 | -0.106 | -6.38 | -237,472 | +55,147 | -138,733 | -98,739 | 241,554 |
| ORB 30-min | 10,689 | 44.4 | 0.81 | -0.073 | -9.53 | -686,057 | +205,274 | -400,120 | -285,937 | 704,880 |
| PDH/PDL breakout | 9,193 | 37.9 | 0.77 | -0.158 | -12.08 | -690,234 | +76,275 | -417,410 | -272,824 | 697,043 |
| PDH/PDL failed breakout | 3,528 | 34.2 | 0.64 | -0.440 | -18.42 | -264,180 | +29,993 | -158,230 | -105,950 | 264,409 |
| Gap follow | 2,289 | 47.9 | 0.96 | -0.022 | -1.21 | -33,617 | +157,271 | +9,636 | -43,253 | 70,189 |
| Gap fade | 988 | 40.7 | 0.87 | -0.107 | -2.38 | -45,088 | +37,320 | -42,104 | -2,984 | 55,464 |
| EMA trend (5-min 9/21) | 9,757 | 33.0 | 0.57 | -0.463 | -32.85 | -815,735 | -2,168 | -493,284 | -322,451 | 818,382 |
| VWAP pullback | 10,154 | 41.3 | 0.52 | -0.488 | -39.52 | -805,530 | +41,103 | -486,967 | -318,563 | 808,152 |

## Other books (different engines, so not directly comparable with the tables above)

**Options ORB (buy the nearest option), modelled premiums** from `research/options_model.py`. Expired option prices are not available, so premiums are Black-Scholes from realised volatility; treat as indicative only. Net Rs, 1 lot:

| Index | Filters | 2022-23 | 2024-25 | 2026 |
|---|---|---|---|---|
| Nifty | off | -12,166 (PF 0.96) | -25,266 (PF 0.93) | +20,817 (PF 1.12) |
| Nifty | trend + narrow | +27,855 (PF 1.25) | -21,880 (PF 0.84) | +9,418 (PF 1.24) |
| BankNifty | off | -93,123 (PF 0.77) | +1,881 (PF 1.00) | -31,302 (PF 0.76) |
| BankNifty | trend + narrow | -63,609 (PF 0.56) | +5,843 (PF 1.05) | -5,138 (PF 0.86) |

**Swing books** (daily bars, 99 stocks, 10 years, from `~/.tradingagents/backtests/swing_*.json`): the 20-day breakout loses with its first exits and is about break-even with the usual exits plus the 200-day filter (PF 1.05); the 2-day RSI pullback with the usual exits and the 200-day filter is the only one positive in both halves (PF 1.10: first half 1.15, second 1.06; 1,976 trades, win 62.6%, net Rs +53k); bullish engulfing loses in both halves (PF 0.83).

**Live paper results so far** (forward, all books): only about a week of data. Index futures ORB: 6 closed trades, all but one winners (+Rs 21k); index options: 9 trades, mostly losers (-Rs 25k); equity intraday: 45 trades, small net loss; swing recommendations: 48 trades with a 5-day result, average -1.2%, 42% winners. Too few trades to conclude anything.

## What the numbers say
1. **No intraday strategy is reliably profitable after costs on this engine.** Of 31 strategy-and-market rows with trades, only three are positive over 5 years (Nifty and BankNifty failed breakout, Nifty gap follow), and those are small.
2. **Costs are the main problem, not direction.** Most index and equity rows are positive or near zero before costs (ORB 15-min: +Rs 143k Nifty, +Rs 142k BankNifty, +Rs 207k stocks) but negative after (-Rs 361k, -Rs 366k, -Rs 739k). The app's own round-trip costs (about Rs 490 a trade on a Nifty lot) are larger than the average gross gain per trade.
3. **Longer opening ranges and fewer trades hold up best.** ORB 30-min beats ORB 15-min on every index and stock row (Nifty -155k vs -361k; BankNifty -269k vs -366k; stocks -686k vs -739k). That matches the video's finding that longer ranges do better.
4. **The trend and narrow-range filters do not clearly help.** They cut losses mostly by cutting trades. Trend alone made Nifty worse (-375k vs -361k); narrow cut losses on all three markets but stayed negative; both together cut trade count by about half and stayed negative on every row (Nifty -182k, BankNifty -280k, stocks -237k).
5. **PDH/PDL breakout loses** (about zero before costs). **PDH/PDL failed breakout** is the only index idea that is positive over 5 years (Nifty +29k, BankNifty +57k, PF 1.09 / 1.12) but it is positive in 2022-24 and negative in 2025 and 2026 on Nifty, so it is not stable; on stocks it loses.
6. **EMA trend and VWAP pullback are the worst** (expR -0.26 to -0.49, t-stats -6 to -40): their stops are small, so costs take half or more of each trade's risk. VWAP is stocks-only because indices carry no volume.
7. **Gap follow is about break-even; gap fade loses.** Gap follow trades rarely (a few dozen a year on an index), so its results are not reliable.
8. **Long versus short:** Nifty ORB loses on both sides; BankNifty ORB 15 and 30-min lose mostly on the short side (-291k and -346k) while longs are near zero or positive on the 30-min.

## Caveats
- The exit model is simpler than the live adaptive exits, and the entry is on the candle close, not the next quote. The earlier Nautilus replay with live exits (2026 H2) also showed losses for ORB, but that is a different, shorter test.
- Equity win rates here (about 44%) are higher than the live book's (about 21%) because the exits differ. Do not read this table's win rates as the live book's.
- Circuit limits are estimated from the candles, not known. See "Stocks locked at a circuit" below.
- Spot proxy for futures; flat spread; fees approximate; no market impact or slippage beyond the spread; 1 lot index and Rs 1 lakh per stock trade.
- Earlier results in this session used a cost of 1.5 points (Nifty) and 4 points (BankNifty) per round trip. That was too low. The app's fee rate gives about 9 and 18 points. The earlier PDH/PDL numbers were therefore too good and should be replaced by the ones here.

## Stocks locked at a circuit (added 22 December 2026)

A reader pointed out that a backtest which fills at the upper circuit buys shares nobody was selling, and that this can flatter a breakout test. These tests did fill there. They no longer do.

**How a lock is found.** The price history has no order book and no circuit limits in it. A stock counts as locked when it trades at one price for at least 3 minutes in a row, at the day's high or low, at least 1.9% from the previous close. Across 186 NSE stocks over 5 years that picks out 929 stock-days, with the most common moves at 5% and 10%, where the limits are. It is an estimate: a quiet stock can look locked, and a lock with trades one tick below the limit is missed.

**What changes.** A buy is refused while the next candle is locked up, a short while it is locked down. An exit that is due in a lock waits for the first candle that isn't, the next day if need be.

| Test | Stocks | Filling anyway | Not filling in locked stocks |
|---|---|---|---|
| ORB 15-min | 10 core | 11,340 trades, -738,905 | the same |
| PDH/PDL breakout | 10 core | 9,196 trades, -690,008 | 9,193 trades, -690,234 |
| The other 9 strategies | 10 core | | the same |
| ORB 15-min | all 186 | 123,032 trades, -6,780,117 | the same |
| ORB 30-min | all 186 | 108,932 trades, -5,739,090 | 108,931 trades, -5,738,398 |
| PDH/PDL breakout | all 186 | 111,133 trades, -7,272,211 | 110,934 trades, -7,228,784 |
| Gap follow | all 186 | 26,578 trades, -1,500,809 | the same |
| 6 swing tests | Nifty 100, 10 years | | the same |

- **The conclusions above don't change.** The 10 core stocks had only 6 such runs in 5 years.
- **On day trades the fills were not flattering.** The 199 PDH/PDL trades removed across 186 stocks had lost Rs 43,427 between them. A day trade bought at the limit is usually sold at that same price at 15:15, so it only loses its costs.
- **It can still matter for small stocks held overnight**, where a lock is often followed by a gap the same way. That has not been tested: the stocks here are mostly large and mid-sized. Daily bars also only show a stock that was locked all day.
- The options and index tables have no stock circuits in them and were not rerun.

Run it with `python -m research.strategy_comparison --compare` in `nautilus/`.

## Follow-up (22 December 2026): what each index's paper book runs

From `nautilus/research/index_setup_choice.py`. Settings were chosen on 2022-24 and checked on 2025-26, on the whole book for each index (one strategy holds a contract at a time). Net Rs, 1 lot, after costs.

| Setup | 2022-24 | 2025-26 |
|---|---|---|
| Nifty: ORB + 30-min retest (before) | -10,158 | -44,010 |
| **Nifty: retest only (now)** | +97,661 (PF 1.16) | -14,451 (PF 0.97) |
| Bank Nifty: ORB + failed breakout, live exits (before) | -166,678 | -65,616 |
| Bank Nifty: failed breakout only, old numbers, live exits | +75,403 (PF 1.35) | -8,256 (PF 0.95) |
| **Bank Nifty: failed breakout only, 30-min window, 0.3 x ATR cap, 3R, fixed exits (now)** | +159,687 (PF 1.40) | +8,417 (PF 1.03) |

- The futures ORB is off on both indices: each book did better without it in both periods.
- Nifty's retest keeps its numbers. The best of 108 combinations on 2022-24 did worse than the current one in 2025-26, and the two periods' rankings were negatively correlated (-0.33), so tuning it is fitting noise.
- Bank Nifty's new numbers were the best of 81 on 2022-24 and also won in 2025-26, but there the result is about break-even and not statistically different from zero.
- 2025-26 had already been looked at for the old numbers, so it is a check, not a clean holdout. Only forward paper trades are.
