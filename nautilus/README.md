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
