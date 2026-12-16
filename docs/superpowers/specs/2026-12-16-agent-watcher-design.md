# Agent watcher: the app looks for trades by itself

Date: 2026-12-16. Status: **approved 2026-12-16**. Items marked *(proposed)* were not decided in conversation.

## Why
Today the agents run only when asked. They should keep watching stocks and news through market hours, analyse what
matters with the full agent pipeline, and open a **paper** trade on a Buy. No real orders, ever.

## Goals
- Watch news and signals every few minutes from 09:15 to 15:30 IST without anyone opening the app.
- Use the local model (Qwen3.5 9B) only to screen: what deserves a full analysis.
- Run the existing 12-agent pipeline on those few, visible on Agents > Mission control.
- Open a paper trade on a Buy, under the existing safety limits, and say what happened on Telegram.

## Not doing
- Real orders, shorting, options. The intraday strategies are unchanged.
- The local model never decides a trade.
- Agents running nonstop on the same stocks.
- The "Claude subscription" provider. It is a second piece of work, after this one runs.

## How it works
1. **Collect** *(every 5 minutes, free)*: the app's news sources and the recommender's Nifty 100 signals.
2. **Screen** *(local)*: only items not seen before go to Qwen, one at a time. It returns the stock, yes/no and a one-line
   reason. A reply that does not parse, or names a stock outside the universe, counts as no.
3. **Queue**: yes answers plus new strong signals, ranked. One entry per stock per day. Stocks already held are skipped.
4. **Analyse**: one at a time through `POST /api/analysis/run`, so it saves to history and shows on Mission control.
   Model: the app's current setting (Gemini). *(proposed)* Cap: 10 a day. No new run after 15:00 IST.
5. **Trade**: only a `BUY` rating *(proposed: not `OVERWEIGHT`)*, only while the market is open, and only if
   `paper_rules.check_account` and `check_trade` pass. Saved with source `agent_watcher` so results can be measured
   separately. The existing -5% stop and +8% target apply.
6. **Tell**: a Telegram message for each analysis with its outcome. A morning brief before the open.

## Parts
| Part | What it is |
|---|---|
| `backend/watcher.py` | One tick: collect, screen, queue, analyse, trade. Run by a new launchd job every 5 minutes |
| Local model service | `llama-server` under launchd on `127.0.0.1:8081`, holding about 6 GB of memory |
| Two tables | Seen items (so nothing is screened twice) and the queue with each entry's state and reason |
| Switches | `watcher_enabled` (off until you turn it on), daily cap. The existing pause switch also stops its trades |
| Page | A small queue panel on Mission control: waiting, running, bought, skipped and why |

A separate job rather than the web server, so a server restart does not silently stop it (the same reason
`paper_scheduler.py` is separate).

## When things fail
- Local model down: news screening stops and Telegram says so once. Strong signals still queue.
- An analysis fails or runs over 20 minutes: marked failed, not retried that day.
- No price, or a safety limit refuses: no trade, reason recorded.
- News is untrusted text. It can at most put a stock in the queue; the cap limits what that can cost.

## Approaches considered
| Approach | Trade-off | Picked |
|---|---|---|
| Local screening, then full agents on a capped queue | Catches intraday news, bounded cost | **Yes** |
| Agents on the top picks once a day | Cheapest, misses intraday news | No |
| Agents nonstop on everything | About 90 runs a day, mostly the same data | No |
| All agents on the local model | Free, but about 20 minutes per run | No |

## Checks before it is switched on
- Unit tests for dedup, queue ranking, the cap, the cut-off time and every refusal path.
- Screening quality: run one day of real news through Qwen and read what it kept and dropped.
- One full analysis end to end, measuring its Gemini cost and duration. The cap is set from that.
- One day with trading off (queue and messages only) before it may open trades.

## Unknown today
- What one Gemini analysis costs.
- Whether Qwen screens well enough; only one report and one tool call have been tested.
- Whether these trades make money. Nothing so far shows the agents' picks do.
