"""Broker execution layer: paper, shadow and (later) live orders for Kite and Upstox.

Standard library only, so the Nautilus node and the app both import it.

Phase 1 (this code) is SHADOW ONLY: an order intent is checked against the
limits, translated into the exact request Kite or Upstox would receive, and
recorded in the `shadow_orders` table as "would place". Nothing here opens a
network connection or calls a broker. There is no live mode yet; a book set to
anything other than "paper" or "shadow" is treated as shadow and says so.
"""
