# Security policy

## Reporting a vulnerability

Please **don't** open a public issue for a security problem. Report it privately through this repository's **Security > Report a
vulnerability** page, with steps to reproduce and the impact you see. Never include real keys, tokens or account details.

Fixes land on the default branch, and only that branch is supported. Reporters are credited if they'd like to be.

## Where problems matter most

The app is made for one person, on their own computer. Reports about these areas are the most useful:

- **Real orders.** `backend/execution/` can send real Zerodha Kite orders once a user turns Live mode on and arms it for the day.
  Anything that could send an order without that, exceed the size limits, or leave a position without its stop is critical.
- Broker logins, access tokens and stored keys (`backend/brokers/`, `backend/settings_manager.py`)
- Login, sessions and cross-site request protection (`backend/auth.py`)
- Anything that fetches URLs or writes files
- Text from news or web pages changing what an AI agent does

## Running it safely

- Keep it on your own computer. If you must expose it, read "Browser login" in the README first: public mode needs a password.
- Keys and tokens are stored unencrypted in `~/.tradingagents/trading_agent.db`, readable only by your user account.
- Leave Live mode off unless you have read [docs/live-trading.md](docs/live-trading.md).
