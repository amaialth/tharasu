# Rules of the swing paper account

The swing account opens paper trades from the daily picks and from the agent watcher. It never sends a real order. The limits are checked
in `backend/paper_rules.py` before each trade, and a refused trade is recorded with its reason. This is not financial advice.

## Limits

| Setting | Default | What it does |
|---|---|---|
| `account_capital` | Rs 10,00,000 | Starting value of the paper account |
| `max_position_pct` | 10 | Largest share of the account in one trade |
| `max_per_sector` | 5 | Open trades allowed in one sector |
| `max_orders_per_day` | 20 | New trades in a day |
| `min_cash_pct` | 2 | Share of the account always kept in cash |
| `max_drawdown_pct` | 10 | No new trades once the account is this far below its highest value |
| `min_price_inr` | 50 | Skips cheaper stocks |
| `max_one_share_inr` | 20,000 | Skips stocks where a single share costs more, because one trade would dominate the results |

The account only buys: no short selling, options or borrowed money.

To change a limit, save a `paper_rules` entry in the app's settings table with just the values you want, for example
`{"max_per_sector": 3}`. Clicking **Track** on a pick is your own choice and skips these checks.

## Pausing

```bash
python -m backend.paper_scheduler --pause     # stop opening trades
python -m backend.paper_scheduler --resume
```

## What runs when (Indian time)

| Time | What |
|---|---|
| Every trading day, after 16:45 | Opens the day's paper trades and records prices of earlier ones |
| Friday, after 17:15 | Weekly review: results so far, and how they compare with the Nifty 50 |
| First trading day of the month | Safety check: background jobs, database access and limits |

On a Mac, `ops/install.sh paperrun` sets this up. The reports only describe what happened. They never change a limit.
