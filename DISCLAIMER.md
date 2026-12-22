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

## Paper trading only

- Tharasu does paper trading: trades are simulated with market prices. It has no code that can place an order in a real trading account.
- You can connect a broker to read your holdings and live prices. The optional Sandbox mode sends test orders to Upstox's sandbox, which is
  not a trading account.
- If you trade with real money because of something you saw here, that is your own decision and your own risk. Futures and options can
  lose more than you expect.
- The licence lets people change the code. A version that places real orders is not this project, and whoever makes or runs it is
  responsible for it.

## SEBI rules to know about

This is a plain summary of what we read in December 2026, not legal advice. Rules change, and we found nothing in these documents that
says how they treat free, open-source software that people run themselves. Read the originals and ask a professional about your case.

- **Giving calls to others.** SEBI requires registration for anyone in the business of providing research services for consideration.
  Those services include buy, sell and hold calls, price targets and model portfolios. "Consideration" covers any economic benefit,
  direct or indirect, not only a fee. Disclosure rules can also apply to opinions on securities given through public media, which
  includes the internet. See [SEBI's research analyst FAQs](https://www.sebi.gov.in/sebi_data/faqfiles/jul-2025/1753269723942.pdf).
- **From outside India.** The same FAQs say a person outside India needs an agreement with a SEBI-registered research analyst before
  issuing research on Indian securities.
- **Automated orders.** This app doesn't send any. If you build something that does, SEBI's [circular on retail algo trading](https://www.sebi.gov.in/sebi_data/attachdocs/feb-2025/1738665456458.pdf)
  covers algos that retail investors write themselves. Above a set order rate they must be registered with the exchange through the
  broker, and a registered one may be used only for yourself, your spouse, dependent children and dependent parents, not for other
  investors. Providers that let investors place algo orders through a broker's API have to be empanelled with the exchanges. The
  circular doesn't say whether running code someone else published counts as writing it yourself.

So, when you use this project:

- Run it on your own computer, for yourself.
- Don't publish or sell its picks, signals or reports, and don't run it as a service, unless you know you are allowed to.

The project itself is free. It doesn't sell signals, manage money, run the app for anyone or earn from brokers, and its pages and
discussions are not a place for stock tips.

## Data has its own terms

The Apache licence covers the code, not the data it fetches. You need your own accounts and must follow each provider's terms.

| Source | What to know |
|---|---|
| Yahoo Finance (through `yfinance`) | Meant for personal and research use, not for redistribution |
| Upstox | API data is for your own private use. Don't show it to other users, share it or commit it |
| Zerodha Kite, Groww | Read only. Use your own account and follow their API terms |
| NSE fund-flow figures (through `nsepython`) | Optional install. The library is GPL-licensed, and NSE's website has its own terms |
| News feeds | Headlines, short summaries and links only. Rights stay with the publishers |

## Your keys and costs

You bring your own AI and broker keys. AI providers and brokers bill you directly, and prices shown in the app are estimates. Text you
analyze is sent to the AI provider you choose.

## No warranty

The software is provided "as is", without warranties of any kind, and to the extent the law allows, the authors and contributors are
not liable for losses or damages from using it. The [LICENSE](LICENSE) has the exact wording.
