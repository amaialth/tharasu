# UI revamp: a trading desk, not a stack of cards

Date: 2026-12-21. Status: **built 2026-12-21**, after the request for more type, motion and interaction. Items marked *(proposed)* were not decided in conversation.

## Why
The app is opened every morning to answer three questions: how risky is today, what should I act on, and how are my
trades doing. Today those answers sit under four tall coloured banners. Every block is the same rounded grey card,
hub pages print two titles, and tabs are cut off at 1200px.

## Goals
- Risk, picks, fund flows and sector exposure visible on Today without scrolling at 1360 x 900.
- One visual system on every page, in light and dark.
- Every existing function stays reachable. No backend, API or trading-rule changes.
- Text contrast of at least 4.5:1, visible keyboard focus, usable from 375px wide.

## Not doing
- New trading features, new data, or changes to scoring, wording of risk rules, or settings.
- Restyling the 3D scene and terminal in Mission control beyond colours and type *(proposed)*.

## Approaches considered
| Approach | Trade-off |
|---|---|
| **Trading desk (chosen)** | Dense tables and one risk strip. Most layout work, fastest to scan |
| Morning briefing | Easiest to read, shows least per screen |
| Refresh, same layout | Cheapest, but the picks stay below the fold |

## The look *(proposed, shown in the mockups)*
- **Colour:** indigo-dye blue for the sidebar, buttons and selection. Green, red and amber only ever mean gain, loss and
  caution. No purple, teal, orange or gradient decoration.
- **Type:** Anek, by the Mumbai foundry Ek Type. It has the rupee sign, aligned digits, narrow widths for tables, and
  Devanagari for Hindi reports. Nothing below 12px (now 9 to 11px in over 150 places).
- **Signature:** the range bar. Expected Nifty range against the caution and high-risk limits, and each pick's price
  between support and resistance, are drawn the same way.
- **Panels:** white or slate, 1px border, no shadow, no panel inside a panel. Tables instead of rows of stat cards.

## Type, motion and interaction (added on request)
- **Type:** one family in three widths. The risk headline's letter width follows the expected range: narrow on a quiet
  day, wide on a rough one.
- **Opening:** on Today the digits roll in, the Nifty line draws and the rows arrive, all in about a second.
- **Things to use:** drag the risk gauge to see the position size for another range; open a pick to see what drove its
  score; scrub the price lines; re-rank sectors by period; search from anywhere with `/` or Cmd+K.
- **Continuity:** the sidebar marker, tab underline and toggles slide to the new choice. A theme change opens in a circle.
- **Limits:** motion only shows an arrival or a change. It is switched off for people who ask their system for less motion.

## Structure
- **Sidebar:** 188px, one line per item. Below 1024px it becomes a menu button and slide-over panel. Theme and sign out
  sit at the bottom.
- **Top bar on every page:** market session, Nifty 50, Bank Nifty, stock search (`/` to focus). Search opens Analyze.
- **Today:** risk strip (absorbs the regime badge), picks table, sectors; at the side fund flows, sector exposure, events,
  watchlist; recent analyses below. "How this is calculated" and "Why" stay as expanders. The three-step workflow moves
  into Today's help. The Quick Actions tiles go, as the sidebar already links to those pages; the position size
  calculator becomes a button in the page header.
- **Hub pages:** one title, then tabs that scroll sideways with a visible edge. A page inside a hub drops its own title;
  opened directly, it keeps it.
- **Help and next step:** plain rows at the foot of the page.

## How it is built
- Colours are tokens in `globals.css`. Tailwind's own green, red, amber, blue and grey scales are remapped to the new
  palette, so the roughly 1,100 hard-coded colour classes follow it at once. Pages are then cleaned up one by one.
- Shared pieces: `PageHeader`, `Panel`, `RangeBar`, `MarketBar`. Existing `components/ui` parts are restyled, not replaced.
- No new npm packages.

## Order
1. Tokens, type, shared parts, sidebar, top bar, hub header.
2. Today.
3. Discover and Analyze.
4. Portfolio and Paper trading.
5. Scorecard, Agents, Settings, login.

## Checks
Lint, typecheck and build. Every route opened in light and dark at 1360, 1024 and 375px, with no console errors and no
sideways page scroll. Contrast measured on the token pairs. Paid actions and trades are not triggered while testing.
