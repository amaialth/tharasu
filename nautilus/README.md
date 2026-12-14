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
Tests: `.venv-naut/bin/python -m pytest tests -q` (same Strategy class runs in Nautilus's BacktestEngine).
Service: `ops/com.tradingagent.reactor.plist`.

## Index futures (Nifty, Bank Nifty), intraday, paper only
`fno_orb.py`: opening-range breakout on the nearest-expiry contract. Orders go to Nautilus's sandbox venue (NFO):
simulated fills on live Upstox quotes, never to a broker. Quantity is in units (1 Nifty lot = 65, Bank Nifty = 30).
Margin (12% of notional) and fees (0.0125% per side) are approximations, not Upstox's real numbers.
Settings (app settings table): `fno_enabled` (1), `fno_lots` (1), `fno_rr` (1.5), `fno_daily_loss_cap` (10000).
Entries 09:30-14:30 IST, square-off 15:15, one trade per index per day. Report: `python -m backend.paper_scheduler --fno`.
