# Terms and risk notice

Please read this before you use the software, share its output or contribute. It explains how the project is meant to be used and what
you are responsible for. The code itself is licensed under the [Apache License 2.0](LICENSE), and nothing here adds to or limits the
rights that licence gives you. This page is general information, not legal advice.

## Not financial advice

- Tharasu is a tool for education, research and paper trading. Its scores, signals, "Buy" and "Sell" labels, probabilities and AI
  reports are the output of rules and language models. They are not recommendations made to you by the authors or contributors.
- The authors and contributors do not act as investment advisers, research analysts or brokers for users of this software.
- AI models make mistakes and can state them with confidence. Data can be late, incomplete or wrong.
- Results from backtests and paper trades are simulated. They leave out things that happen in real markets, and past results don't
  tell you what will happen next. The project's own tests of its intraday breakout strategies lost money after costs.

## Real orders are your decision

- Everything is paper trading by default. **Live mode can send real orders to Zerodha Kite, with real money.** It only does so after you
  connect Kite, set a book to Live and arm it by typing LIVE, each day.
- If you turn it on, you are responsible for every order it sends, including those caused by bugs, wrong data, a lost connection or a
  stopped computer. Futures and options can lose more than you expect.
- Check your broker's terms and the current SEBI and exchange rules on automated trading before you use it.

## Sharing output or running it for others

Giving buy or sell calls to other people, or running a service that does, may need registration with SEBI in India or a regulator
elsewhere. That can apply even if you don't charge. Get professional advice first.

## Data has its own terms

The Apache licence covers the code, not the data it fetches. You need your own accounts and must follow each provider's terms.

| Source | What to know |
|---|---|
| Yahoo Finance (through `yfinance`) | Meant for personal and research use, not for redistribution |
| Upstox | API data is for your own private use. Don't show it to other users, share it or commit it |
| Zerodha Kite, Groww | Use your own account and follow their API terms |
| NSE fund-flow figures (through `nsepython`) | Optional install. The library is GPL-licensed, and NSE's website has its own terms |
| News feeds | Headlines, short summaries and links only. Rights stay with the publishers |

## Your keys and costs

You bring your own AI and broker keys. AI providers and brokers bill you directly, and prices shown in the app are estimates. Text you
analyze is sent to the AI provider you choose.

## No warranty

The software is provided "as is", without warranties of any kind, and to the extent the law allows, the authors and contributors are
not liable for losses or damages from using it. The [LICENSE](LICENSE) has the exact wording.
