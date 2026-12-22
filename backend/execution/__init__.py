"""Order testing layer: paper, shadow and Upstox sandbox. No real orders.

Standard library only, so the Nautilus node and the app both import it.

- router.py      routes each order intent by its book's mode (paper, shadow, sandbox)
- limits.py      the checks every entry must pass
- payloads.py    the exact Kite or Upstox request, recorded in shadow mode and never sent to either
- upstox_sandbox.py  sandbox mode: Upstox shadow orders sent to Upstox's sandbox, which is not a trading account
"""
