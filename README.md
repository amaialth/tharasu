# Tharasu

**A paper trading and research app for the Indian stock market (NSE and BSE), built by its contributors and run on your own computer.**

Tharasu (தராசு) is Tamil for a balance scale. The app weighs the bull case against the bear case, and risk against position size, before
you act. It ranks stocks with free rule-based signals, can run a team of AI agents on the ones you pick, and follows every idea as a
paper trade so you can see whether it worked.

[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)

> **Not financial advice.** This is for education and research. It is a **paper trading** app: it can't place
> real orders. Read [DISCLAIMER.md](DISCLAIMER.md) before you use it, including the SEBI rules on sharing buy or sell calls.

![A 30-second tour: the risk gauge, the picks and their reasons, the paper trading terminal, and a check of skill against luck](docs/images/demo.gif)

*Everything in this tour is sample data: the companies, prices and results are made up. [Download it as a video](docs/images/demo.mp4?raw=true).*

## What it does

| Area | What you get | AI cost |
|---|---|---|
| **Today** | How far Nifty may move, a position size to match, ranked picks, fund flows, events | Free |
| **Discover** | Picks from the Nifty 50, Nifty 100 or BSE 250, a gap, volume and breakout scanner, support and resistance, news with impact badges | Free |
| **Analyze** | A 10-agent AI report on one stock: analysts, a bull and bear debate, a risk debate and a decision. Also charts | You pay your AI provider |
| **Portfolio** | Your holdings from Zerodha Kite or added by hand, and your trade history | Free |
| **Paper trading** | Swing trades that follow the picks, and intraday futures, options and stock strategies on live prices | Free |
| **Scorecard** | Which signals worked, and whether the stated probabilities were honest | Free |
| **Agents** | The live trading node, a watcher that looks for trades by itself, and what the agents remember | Free, except analyses the watcher runs |

[How it works](docs/how-it-works.md) explains the scoring and the checks.

## Does it make money?

Nobody has shown that it does. The project publishes its own tests, including the bad ones: a
[5-year comparison](docs/strategy-comparison-2026-12-21.md) found that the intraday breakout strategies lost money after costs. Treat
every signal as an idea to test, not one to follow.

## Quick start

You need Python 3.11.5 or newer and Node.js 20.9 or newer. An AI key is only needed for Analyze.

```bash
git clone https://github.com/amaialth/tharasu.git
cd tharasu

python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt   # exact, tested versions
pip install -e .

(cd frontend && npm ci)
./start.sh
```

Then open [http://localhost:3000](http://localhost:3000). `start.sh` runs the backend on port 8000 and the app on port 3000, and stops
both when you press Ctrl+C. It frees those two ports first, so close anything else that uses them.

<details>
<summary>Start the two parts by hand instead</summary>

```bash
uvicorn backend.app:app --port 8000       # terminal 1
cd frontend && npm run dev                # terminal 2
```
</details>

### Add an AI provider

Open **Settings**, paste a key and press **Test**. Anthropic, OpenAI, Google Gemini, xAI, DeepSeek, Qwen and OpenRouter work with a key.
Ollama runs models on your own computer without one. Keys can also go in `.env` (see [.env.example](.env.example)).

### Optional extras

| Extra | Install | Notes |
|---|---|---|
| Zerodha Kite | `pip install -e ".[kite]"` | Your holdings and live prices, read only. `kiteconnect` needs an old `autobahn` with known security advisories, which is why it is optional |
| Fund flows (FII/DII) | `pip install -e ".[fii]"` | Uses `nsepython`, which is GPL-3.0. Without it, you enter the figures by hand |
| Intraday trading node | See [nautilus/README.md](nautilus/README.md) | Live prices from Upstox, Kite or Groww with your own account. Has its own environment |
| Background jobs on a Mac | `ops/install.sh` | The daily paper run, the agent watcher and the trading node |

For Kite, create an app at [developers.kite.trade](https://developers.kite.trade/apps) and set its redirect URL to exactly
`http://localhost:8000/api/kite/callback`. Then add the key and secret under **Portfolio** and connect. Kite asks you to log in once a day.

### Browser login

On your own computer the app opens without a login. Set `TRADINGAGENTS_LOCAL_AUTH_SECRET` to add one. The agent watcher only works
without a login.

Before anyone else can reach it, set `TRADINGAGENTS_AUTH_MODE=public`, `FRONTEND_URL` to your HTTPS address, and
`TRADINGAGENTS_AUTH_USERNAME` and `TRADINGAGENTS_AUTH_PASSWORD`. Without them, every request is refused. Don't host it for other people
with Upstox prices switched on: Upstox data is for your private use only.

## Your data

- Everything is stored on your computer in `~/.tradingagents`. There is no tracking or telemetry.
- Keys are stored unencrypted in a database only your user account can read. They are sent only to the service they belong to.
- Text you analyze goes to the AI provider you choose.
- Market data belongs to its providers and has its own terms. See the table in [DISCLAIMER.md](DISCLAIMER.md#data-has-its-own-terms).

## Where things are

```
backend/         FastAPI server: picks, risk gauge, paper trades, news, settings
backend/execution/  Order testing: paper, shadow and Upstox sandbox. No real orders
frontend/        Next.js app
nautilus/        Intraday strategies, live prices and backtests (NautilusTrader)
tradingagents/   The AI agent pipeline, adapted from TradingAgents
docs/            How it works, test results, trading rules
tests/           Backend tests
```

[CLAUDE.md](CLAUDE.md) has detailed notes for developers and AI coding tools.

## Contributing

Tharasu grows through its contributors: new signals, strategies, data sources, tests, fixes and documentation are all welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md) and the
[code of conduct](CODE_OF_CONDUCT.md). Good places to begin:

- The 2027 NSE holiday list in `tradingagents/utils/market_calendar.py`
- News feeds that have stopped updating, and better impact rules
- Honest tests of the signals, with costs and separate time periods
- Setup on Windows and Linux

Report security problems privately, as described in [SECURITY.md](SECURITY.md).

## Credits and licence

Tharasu is licensed under the [Apache License 2.0](LICENSE). It is derived from
[Indian Market Trading Agent](https://github.com/pradeepsiddappa/indian-trading-agent) by Pradeep Siddappa and contributors, which builds
on [TradingAgents](https://github.com/TauricResearch/TradingAgents) by TauricResearch
([paper](https://arxiv.org/abs/2412.20138)). [NOTICE](NOTICE) lists all included work. Charts use
[TradingView Lightweight Charts](https://www.tradingview.com/lightweight-charts/).
