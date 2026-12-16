"""Broker execution layer: paper, shadow, Upstox sandbox and live Kite orders.

Standard library only, so the Nautilus node and the app both import it.

- router.py      routes each order intent by its book's mode (paper, shadow, sandbox, live)
- limits.py      the checks every entry must pass, and the live size caps
- payloads.py    the exact Kite or Upstox request, recorded in shadow mode
- upstox_sandbox.py  sandbox mode: Upstox shadow orders sent to Upstox's sandbox
- kite_live.py   Kite REST order calls and Kite's instrument list (live mode)
- live.py        live mode: arming, the order steps per trade, the kill switch

Live orders are real. They go out only for a Kite book in live mode that is armed for today (typed LIVE in the
app, lapses the next day), with Kite logged in for today, from the static IP registered with Kite.
"""
