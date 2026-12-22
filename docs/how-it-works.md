# How Tharasu works

The detail behind the [README](../README.md): how picks are scored, what the daily risk gauge says, and how the app checks itself.
Everything here is for research and paper trading. See the [risk notice](../DISCLAIMER.md).

## The Multi-Agent Pipeline

```
Market Analyst → Social Analyst → News Analyst → Fundamentals Analyst
    ↓  (any subset can be enabled/disabled)
Bull Researcher ←→ Bear Researcher (debate, 1-3 rounds)
    ↓
Research Manager (judge: Buy/Sell/Hold + trading plan)
    ↓
Trader (entry/SL/target/position size/time horizon)
    ↓
Aggressive ←→ Conservative ←→ Neutral (risk debate, 1-3 rounds)
    ↓
Portfolio Manager (final: Strong Buy/Buy/Hold/Sell/Short)
    ↓
[Optional after trade closes]
Reflect & Remember → 5 agent memories updated with actual P&L outcome
```

## Unified Recommendation Engine

Scans all stocks in NIFTY 100 and scores each one:

**Bullish signals add points:**
- Volume-confirmed breakout: +3.0
- Volume spike bullish: +2.0
- Near major support: +2.0
- Gap filled (reversal): +1.5
- RSI oversold: +1.5
- Cyclical bullish month: +1.5
- Strong uptrend: +1.0

**Bearish signals subtract:**
- Breakdown below support: -2.5
- Volume spike bearish: -2.0
- Near major resistance: -1.5
- RSI overbought: -1.0
- Strong downtrend: -1.0

Ratings: STRONG BUY (score ≥ +4), BUY (+2 to +4), SELL (-2 to -4), STRONG SELL (≤ -4).

Estimated probability: 50% baseline + 4% per score point + 2% per aligned signal (capped at 85%). This is a formula, not a measured win rate. Where there are at least 20 closed paper trades to compare with, the app shows how often similar picks actually won instead.

## Smart Filters Layered on Top

Two market-wide filters automatically adjust every recommendation before showing it to you:

**1. FII/DII Institutional Flow** — Large institutional buying or selling adjusts every score. The sizes below are judgement calls, not tested predictions:

| Today's Flow | Score Adjustment | Effect |
|-------------|------------------|--------|
| FII selling > Rs.2,000 Cr | -1.5 | Demotes BUYs to NEUTRAL |
| FII selling > Rs.1,000 Cr | -1.0 | Reduces conviction |
| FII buying > Rs.2,000 Cr | +1.5 | Promotes BUYs to STRONG BUY |
| FII buying > Rs.1,000 Cr | +1.0 | Adds tailwind |
| DIIs partially offsetting | +0.5x reduction | "Mixed" bias |

Figures come from NSE through the optional `nsepython` library (`pip install -e ".[fii]"`), cached for an hour. Without it, enter them by hand.

**2. Earnings + Economic Calendar** — Avoids trading into known volatility:

| Event in Next N Days | Score Penalty |
|---------------------|---------------|
| Stock earnings (≤2 days) | -2.5 |
| Union Budget (≤1 day) | -2.0 |
| RBI Monetary Policy (today) | -1.5 |
| US Fed FOMC (today) | -1.0 |
| F&O monthly expiry (today) | -0.5 |

Hardcoded RBI/Budget/Fed dates (published yearly). Per-stock earnings dates pulled from yfinance.

**3. Sector Concentration Checker** — Prevents over-exposure to one sector:

| State | Penalty |
|-------|---------|
| Adding trade would breach 30% sector limit | -1.5 |
| Adding trade would exceed 3 positions per sector | -1.5 |
| Approaching 80% of limit | -0.5 |

Tracks paper trades + open analysis trades. Lowers the score when you would get 5 STRONG BUYs all in IT sector (which would be one concentrated bet, not five separate trades).

**Real example:** On a day when FIIs sold Rs.8,000 Cr and INFY has earnings tomorrow:
- Pure technical score: STRONG BUY (+5.0)
- After FII filter: BUY (+3.5)
- After earnings filter: NEUTRAL (+1.0) — filtered out

Automatic paper trades have their own, separate limit of 5 open trades per sector (`backend/paper_rules.py`).

## The daily risk gauge

The panel at the top of Today says how far Nifty may move, **not which way**. The rule is in `backend/market_risk.py`:

```
expected range % = 0.95 x sqrt(India VIX / 16 x average daily range of the last 5 sessions)
```

| Expected range | Level | Position size |
|---|---|---|
| Up to 1.2% | Normal | 100% |
| Above 1.2% | Elevated | 1.2 / expected range |
| 1.8% or more | High | 1.2 / expected range |

It was chosen on data up to 2017 and checked on 2018 to 2026. In that period Nifty closed more than 1.5% up or down on 6% of normal
days, 22% of elevated days and 55% of high-risk days. Nothing tested predicted direction. Fund flows, events and sector share are
listed as notes and never change the level. Rerun the check with `python -m backend.market_risk_backtest`.

**Verdict calibration** scores every past session with the same rule: expected range against what happened.

## The feedback loop

### Signal Performance — auto-tunes the recommender

Every paper trade stores which signals fired (`triggered_signals` JSON). After 5-day P&L is known, each signal is credited or blamed for the outcome (multi-attribution — every signal in a trade gets one observation).

Aggregated stats per signal:

| Stat | Meaning |
|------|---------|
| `n` | Number of closed trades the signal appeared in |
| `win_rate` | Raw fraction that won |
| `wilson_lower_80` | Honest lower bound at 80% confidence — handles small samples |
| `avg_return_5d_pct` | Mean realized return when the signal fired |
| `suggested_weight` | New weight derived from Wilson lower bound |
| `verdict` | `TUNE_UP` / `TUNE_DOWN` / `KEEP` / `INSUFFICIENT_DATA` |

Suggestion formula preserves direction (a bullish signal stays bullish) and scales magnitude by `(wilson - 0.30) / 0.20`, capped at 2.5×. Minimum 10 trades per signal before any change is suggested — below that, data is too noisy.

Click **Apply Suggested Weights** to persist overrides into the `settings` table. The recommender's `_refresh_active_weights()` reloads them at the start of every `recommend()` call. So the weights follow your own trade results.

### Market Regime Classifier — conditional signal performance

Solves the "signal averaging" problem: a signal might win 70% in bull markets and 35% in bear, but the lifetime average of 52% is mush.

Every trading day is classified into one of four regimes:

| Regime | Trigger | What it means for trading |
|--------|---------|---------------------------|
| 🟢 **BULL** | Nifty > 50 SMA > 200 SMA, normal vol | Trend favors longs. Breakout signals reliable. |
| 🔴 **BEAR** | Nifty < 50 SMA < 200 SMA, normal vol | Trend favors shorts. Bounce signals fail more often. |
| 🟡 **SIDEWAYS** | SMAs not aligned (mixed trend) | Range-bound. Mean-reversion works, breakouts fakeout. |
| 🟣 **HIGH_VOL** | Realized 20d vol > 1.5× the 120d baseline | Extreme moves dominate. Reduce size, most signals less reliable. Overrides the trend label. |

The Dashboard has a color-coded **Regime Badge** showing today's classification + the volatility readout (e.g., *"Vol 18.5% (baseline 10.4%)"*).

Every paper trade is tagged with `regime_at_entry` automatically. The `/signals` page splits each signal's win rate by regime in a 4-column grid:

```
Signal                      BULL    BEAR    SIDE    HIGH    Spread
Volume Spike (Bullish)      75%     25%     57%     43%     50%   ⚡ regime-dependent
                            (12)    (4)     (7)     (8)
Breakout (Vol Confirmed)    72%     65%     68%     58%     14%   works across regimes
                            (15)    (8)     (9)     (12)
```

Signals with **spread > 20%** (and n≥5 in 2+ regimes) are flagged ⚡ **regime-dependent** — meaning the blanket weight in the main signal table is misleading. You should only act on these signals when the favorable regime is active.

How to use it day-to-day:

1. Glance at the Dashboard regime badge before trading.
2. Open `/signals`, scroll to the regime breakdown.
3. For each ⚡ signal you care about, note which regime it works in.
4. Manually skip those signals when the wrong regime is active.

**Conditional regime weights are now live** — when you click *Apply All Regime Suggestions* on `/signals`, the recommender automatically picks per-regime overrides at runtime based on today's regime. See the next subsection.

### Conditional Regime Weights — three-layer merge

The recommender now resolves weights at runtime through three layers:

```
1. DEFAULT_WEIGHTS              ← hardcoded baseline
2. recommender_tuned_weights    ← Tier 1.1: global signal tuning
3. recommender_regime_weights[current_regime]  ← Tier 4.1: conditional
```

Each layer can override the previous one. Today's regime is detected automatically (BULL / BEAR / SIDEWAYS / HIGH_VOL) and the matching layer-3 dict is applied.

**When are regime overrides suggested?** Conservatively — the system only proposes a regime-specific weight when ALL of:
- `n ≥ 5` trades observed in that regime for the signal
- Wilson lower bound differs from 50% by more than 10%
- Suggested weight differs from the base by more than 0.25

This prevents overreaction from small samples while still surfacing genuine regime-conditional behavior.

**Example flow:**

```
Today: HIGH_VOL regime
  Base tuned weight: rsi_overbought = -1.0
  HIGH_VOL data: 5 trades, 40% win rate (Wilson 18%)
  → Suggested override: -1.0 → 0.0 (signal is unreliable in HIGH_VOL)
  → After Apply: recommender ignores rsi_overbought today only

Tomorrow: regime shifts to BULL
  → recommender automatically reverts to base weight (-1.0)
  → BULL-specific overrides (if any exist) apply instead
```

The Dashboard's Top Picks header shows the active regime + override count: `NIFTY100 · HIGH_VOL ⚡3` means 3 regime-specific overrides are active right now. Hover over the badge for details.

### Memory Pruning + Decay

Each AI agent (Bull, Bear, Trader, Judge, Portfolio Manager) keeps a journal of past situations + lessons in BM25-indexed JSON files at `~/.tradingagents/memory/`. When a new analysis runs, the most lexically-similar past lessons get retrieved and injected into the prompt as context.

The risk: **stale lessons pollute decisions.** A 2024 bull-market lesson ("buy IT on dollar weakness") may be wrong in a 2026 bear regime. BM25 alone has no concept of staleness.

The app handles this with two mechanisms:

**1. Automatic age-based decay** — Every retrieval applies a multiplier:

```
final_score = max(0, BM25_score) × decay_factor

decay_factor:
  age ≤ 30 days     → 1.00 (full weight)
  30 < age ≤ 365    → linear decay 1.00 → 0.20
  age > 365 days    → 0.20 (floor)
  + 1.25× bonus if accessed in last 7 days (frecency)
```

So a 30-day-old lesson with BM25 score 8 wins over a 400-day-old lesson with score 9, even though the older one matched slightly better lexically.

**2. Manual pruning** at `/memory-admin`:

| Criterion | What it removes |
|-----------|-----------------|
| `max_age_days` | Hard cutoff (e.g., 540 = drop entries older than 18 months) |
| `min_hits` | Entries past the 30-day grace period that have been retrieved fewer than N times — catches lessons that turned out to be irrelevant |
| `min_decay` | Entries whose current decay is below this floor (e.g., 0.30) |

Always run **dry-run** first to preview. Pruning is irreversible.

The page also exposes per-agent stats (active / decayed / stale / never_hit) and lets you delete individual entries by index. Pre-existing memory files auto-migrate on first load — they're stamped with the current timestamp and zero hit count, so legacy data is preserved but starts collecting metadata going forward.

### Confidence Calibration — Brier score

The recommender attaches a `success_probability` (e.g., 65%) to every pick. This page checks whether that number is *honest* — when it says 65%, do trades actually win 65% of the time?

**Brier score** is the single-number measure:

```
brier = mean((predicted_prob - actual_outcome)²)
```

Lower is better. Reference points:

| Brier | Quality |
|-------|---------|
| ≤ 0.15 | excellent |
| ≤ 0.20 | good |
| ≤ 0.25 | fair (always-predict-50% baseline) |
| > 0.25 | poor — worse than random |

**Reliability diagram** bins trades by predicted probability (50–60%, 60–70%, …) and shows actual win rate per bucket. Perfect calibration = bars match the bucket midpoint. Overconfidence shows as bars *below* (engine claims 70%, reality is 55%). Underconfidence is the opposite.

**Verdict** compares overall predicted vs actual:

- **Overconfident** (gap < -5%): mentally derate displayed probabilities. Engine says 70% with -10% gap → treat as 60%.
- **Underconfident** (gap > +5%): trust the engine more on high-prob calls; you can size up.
- **Well-calibrated** (|gap| ≤ 5%): the numbers are honest, use them as-is.

After ~50 closed trades the picture stabilizes. Re-check monthly — calibration drifts as the engine's input distribution shifts.

### Shadow Trades — counterfactual learning

Without this, you only learn from picks you took. Every winner you skipped is invisible — false negatives that quietly poison your filtering instincts.

Every time the recommender produces a STRONG BUY (or HIGH-confidence BUY), the system **auto-records it as a shadow trade** regardless of whether you clicked Track. After 1/3/5/10 trading days, actual P&L backfills via yfinance.

The page splits stats into 4 buckets:

| Bucket | What it measures |
|--------|------------------|
| All shadow trades | Recommender's true win rate, independent of user behavior |
| You tracked | Subset where you opened a paper trade |
| You **skipped** | Subset where you didn't act |
| STRONG BUYs only | Highest-conviction picks separated from BUYs |

**Filter verdict** compares skipped vs tracked win rate:

- **Filter helps** (skipped < tracked by 10%+): your selectivity is adding value
- **Filter neutral** (within 10%): no measurable edge yet
- **Filter HURTS** (skipped > tracked by 10%+): you're systematically skipping winners — trust the recommender more

The trade table shows every shadow with its regime tag and per-horizon P&L. Rows where `user_tracked = ✗` and 5d P&L is large positive are the most painful — picks you skipped that turned into winners. Reviewing these reveals what your gut filter is missing.
