# Nautilus reactor (India, paper only)

`india_nt/` plugs NautilusTrader into the paper trader for the Indian market.

- `data.py`   Upstox Market Data Feed V3 adapter (read-only token saved in the app). Publishes NSE quotes.
- `instruments.py`  NSE equities from Upstox's daily instrument file (INR, exchange tick size).
- `reactor.py`  Strategy that watches the app's open paper trades and reacts: stop / target.
- `run_live.py`  TradingNode: Upstox data in, Reactor on. **No execution client, no orders.**

Modes (`reactor_mode` in the app's settings table): `alert` (default) records an event and the scheduler
sends it to Telegram; `auto` also closes the paper trade at the live bid. Rules: `reactor_stop_pct` (-5),
`reactor_target_pct` (8). Active only 09:15 to 15:30 IST on weekdays.

Setup: `uv venv --python 3.13 .venv-naut && uv pip install --python .venv-naut/bin/python nautilus_trader upstox-python-sdk websockets pytest`
The Groww feed also needs `growwapi` and `aiohttp`: its socket library imports `aiohttp`, and without it the feed never connects
(the log repeats "Could not import aiohttp transport").
Tests: `.venv-naut/bin/python -m pytest tests -q` (same Strategy class runs in Nautilus's BacktestEngine).
Service: `ops/com.tradingagent.reactor.plist`.

## Index futures (Nifty, Bank Nifty), intraday, paper only
`fno_orb.py`: opening-range breakout on the nearest-expiry contract. Orders go to Nautilus's sandbox venue (NFO):
simulated fills on live Upstox quotes, never to a broker. Quantity is in units (1 Nifty lot = 65, Bank Nifty = 30).
Margin (12% of notional) and fees (0.0125% per side) are approximations, not Upstox's real numbers.
Settings (app settings table): `fno_enabled` (1), `fno_lots` (1), `fno_rr` (1.5), `fno_daily_loss_cap` (10000).
Entries 09:30-14:30 IST, square-off 15:15, one trade per index per day. Report: `python -m backend.paper_scheduler --fno`.

## Equity intraday and index options (paper only)
- `eq_orb.py`: opening-range breakout on 10 liquid stocks (long and short, MIS style). Risk Rs 1,000 per trade / stop distance,
  max Rs 2,00,000 per position, 3 open at once, daily loss cap Rs 5,000, square-off 15:15. Settings `eq_*`.
- `opt_orb.py`: buys an at-the-money Nifty CALL on an upside break or PUT on a downside break (long options only, defined risk).
  Nearest expiry at least 2 days away, premium stop -30% / target +60%, spread filter 8%, max premium Rs 15,000. Settings `opt_*`.
  The shared ORB daily-trend and narrow-range filters (`orb_filter_trend`, `orb_filter_narrow`) apply to both Nifty and Bank Nifty options;
  when enabled, missing daily history blocks the entry.
  `research/options_model.py` compares the main options ORB on both indices, with filters on and off. It estimates premiums from spot
  candles and trailing realized volatility; it is not a replay of actual option quotes or fills, and uses current lot sizes historically.
- `opt_or30.py` and `opt_noise.py`: experimental options rules kept for research, disabled by default and not loaded by the live node.
  Their historical replay uses estimated option premiums, not historical option quotes. `eq_sip.py` (`sip_*`): a volume-breakout
  paper strategy, off by default (`sip_enabled=0`), never sent to a broker.
- All orders go to Nautilus's sandbox venues (NFO and NSE, Rs 10 lakh each). Nothing can reach a broker.

## Exits (`backend/exit_manager.py`)
- The three modes (fixed, trailing, adaptive) and every setting are described in the module's docstring.
- The swing stock book (`reactor.py`) has a fixed stop and target and does not use the exit manager.

## Hedges (`india_nt/hedge.py`), paper only, off by default
- **Market hedge** (`hedge_mkt_*`): when open stock trades in the equity intraday books lean long or short by at least
  `hedge_mkt_min_exposure` rupees, it holds Nifty futures the other way, sized to `hedge_mkt_ratio` x the lean in whole lots
  (at most `hedge_mkt_max_lots`). One Nifty lot is worth roughly Rs 17 lakh, so a lean under half a lot is not hedged.
  Checked once a minute from 09:30, closed at 15:15.
- **Options protection** (`hedge_opt_*`): when an index futures trade opens, buys the nearest-expiry put (long) or call (short)
  just beyond its stop, the same units, if the premium costs at most `hedge_opt_max_cost`. Sold when the futures trade closes.
- Both write to `hedge_paper_trades` and use the sandbox venue only. They are never mirrored to shadow, sandbox or live broker
  orders. No historical backtest: options history is not available, and the market hedge depends on the equity book's live lean.

## Upstox API usage policy (checked 2026-12-15)
[Policy](https://upstox.com/developer/api-documentation/api-usage-policy), [rate limits](https://upstox.com/developer/api-documentation/rate-limiting).
- Upstox data is for your own private use: storing it, backtesting and paper trading are allowed. Showing it to anyone else is not,
  free or paid. Do not host the app for others, send alerts to a shared chat, or commit `~/.tradingagents/cache/candles`.
- Feed: 2 connections per user and 2,000 instruments in `full` mode. The node uses 1 connection and about 30 instruments.
- Candles and quotes: 50 requests a second, 500 a minute, 2,000 per 30 minutes, and 500 instruments per quote request.
  `history.py` sends at most one a second and waits at least a minute after a 429. Repeated breaches can suspend API access.
- Order APIs need a registered static IP. This project never calls them.

## Backtests
`.venv-naut/bin/python -m india_nt.backtest` (index futures proxied by spot) and `... equity`. Real Upstox 1-minute candles,
same Strategy classes, each report is split into halves. See the printed limits at the top of `backtest.py`.

## Stocks locked at a circuit

When nobody is selling (upper circuit) or nobody is buying (lower circuit), paper orders on that side don't fill. An entry is skipped but
stays possible if the other side returns. An exit waits and fills at the first price someone offers, the next day if need be. This relies
on the order book, so it doesn't work on price-only data. Backtests have no order book, so they estimate locks from the candles
(`backend/circuits.py`).

## Kite's streaming limits

- One stream connection per node. Kite allows 3 per API key and 3,000 instruments each, and the node uses one connection and a few dozen
  instruments. `run_live.py` refuses to start a second node (a lock file in `~/.tradingagents`), so two copies can't open two
  connections, which is also what Upstox refuses with a 403.
- 30 seconds without data closes and reopens the stream. While it is down, prices come from `GET /quote` (one call a second at most).
