# Contributing

Thanks for helping. Small, tested changes are the easiest to review and merge.

## Before you start

- **Found a bug?** Open an issue with the steps to reproduce it.
- **Planning a feature?** Open an issue first, especially for a new broker, data source, trading rule or dependency.
- **Found a security problem?** Report it privately. See [SECURITY.md](SECURITY.md).

Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md).

## Making a change

1. Fork the repository and create a branch from its default branch.
2. Keep each pull request to **one change**.
3. Run the checks below.
4. Sign off your commits and open a pull request. Fill in the template.
5. Answer review comments by pushing to the same branch.

## Checks

```bash
# Backend (Python 3.11.5 or newer)
pip install -r requirements.txt pytest
python -m pytest -q tests

# Frontend (Node 20.9 or newer)
cd frontend && npm ci && npm run lint && npx tsc --noEmit && npm run build

# Trading node, only if you change nautilus/ (setup in nautilus/README.md)
cd nautilus && .venv-naut/bin/python -m pytest -q tests
```

GitHub runs the same checks on every pull request.

## Rules for this project

**Real orders.** `backend/execution/` can send real orders. Changes to when, how or how much it sends need an agreed issue first, plus
tests. Paper trading must stay the default, and the daily arming step must stay.

**Trading rules and signals.** Say what you tested: the period, the costs, and results in at least two separate periods. A change that
only looks good on one stretch of data won't be merged as an improvement. Results that show something *doesn't* work are welcome too.

**Market data.** Never commit prices or files downloaded from Upstox, Kite, Groww, Yahoo or NSE, or screenshots of someone's account.
Summary results are fine.

**Tests.** Add or update tests with your change. They must not call real services.

**Secrets and personal details.** No keys, tokens, `.env` files, account numbers or paths from your own computer.

**Dependencies.** New required packages need a licence that works with Apache 2.0, such as MIT, BSD or Apache. GPL packages can only be
optional extras. Say which licence it has in the pull request.

**Code from elsewhere.** Say where it came from and its licence, keep its copyright notice, and add it to [NOTICE](NOTICE).

**AI tools.** You can use them. You are responsible for the result: read it, test it, and be able to explain it.

**Style.** Fix lint problems instead of switching rules off. Leave out unrelated reformatting. Pass stock symbols that users type through
`normalize_ticker()`, and load daily prices with `market_cache.daily_history()`.

## Licence of your contribution

Contributions are accepted under the [Apache License 2.0](LICENSE), the same licence as the project (section 5 of the licence). You keep
the copyright to your work.

Sign off each commit with `git commit -s`. This adds a `Signed-off-by` line with your name and email, and means you agree to the
[Developer Certificate of Origin](https://developercertificate.org/): you wrote the change, or have the right to submit it. The name and
email become public. GitHub's [private email address](https://github.com/settings/emails) is fine to use.
