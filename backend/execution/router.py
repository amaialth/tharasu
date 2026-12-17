"""Send an order intent where its book's mode says: nowhere (paper), the shadow ledger, the Upstox sandbox, or Kite.

Modes, per book (settings exec_mode_futures / exec_mode_equity / exec_mode_options):
  paper   the default: the strategy's sandbox fills are all there is, nothing is recorded here
  shadow  check the limits, build the exact Kite or Upstox request (exec_broker_<book>,
          default kite) and record it in `shadow_orders` as "would place". No network call.
  sandbox shadow, and for an Upstox book also send each "would place" order to Upstox's sandbox
          (upstox_sandbox.py) on a background thread and store Upstox's answer on the row. The sandbox
          is not a trading account: nothing sent there can become a real order. A Kite book in
          sandbox mode is recorded as shadow, since Kite has no sandbox.

  live    shadow, and for a Kite book also a REAL Kite order (live.py): only while the book is armed for
          today, Kite is logged in for today and the entry passed the limits, at the live size caps.
          Once a live entry has filled, that trade's stop, stop moves and exit go to Kite even if the
          book is switched out of live mode, so a live position is never left without its stop.
          An Upstox book in live mode is recorded as shadow: live Upstox orders aren't built yet.

Any other value is treated as shadow and the row says so.
Never raises: this runs inside the node's fill and quote handlers.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from backend.execution import payloads
from backend.execution.limits import Limits, check
from backend.execution.orders import OrderIntent
from backend.execution.symbols import broker_symbol

IST = ZoneInfo("Asia/Kolkata")
BOOKS = ("futures", "equity", "options")
MODES = ("paper", "shadow", "sandbox", "live")
BROKERS = ("kite", "upstox")
INTRADAY_TABLES = ("fno_paper_trades", "eq_intraday_trades", "opt_paper_trades")


def _db_path() -> str:
    from backend import paper_exits

    return paper_exits.DB_PATH


@contextmanager
def _db():
    c = sqlite3.connect(_db_path(), timeout=20)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def ensure() -> None:
    with _db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS shadow_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, book TEXT, trade_ref TEXT, kind TEXT, broker TEXT,
            instrument TEXT, broker_symbol TEXT, side TEXT, quantity INTEGER, order_type TEXT, price REAL, trigger_price REAL,
            status TEXT, reason TEXT, payload TEXT, note TEXT, shadow_order_id TEXT)""")
        from backend.execution import live, upstox_sandbox

        upstox_sandbox.ensure_columns(c)
        live.ensure(c)


def _setting(key: str) -> str | None:
    from backend import paper_exits

    return paper_exits.setting_raw(key)


def mode(book: str) -> str:
    value = (_setting(f"exec_mode_{book}") or "paper").lower()
    return value if value in MODES else "shadow"


def broker(book: str) -> str:
    value = (_setting(f"exec_broker_{book}") or "kite").lower()
    return value if value in BROKERS else "kite"


def limits() -> Limits:
    return Limits.from_json(_setting("exec_limits"))


def _counts(today_ist: str) -> tuple[int, int, float]:
    """(entry orders recorded today, open intraday trades, realised P&L today) from the local database."""
    orders = opened = 0
    realised = 0.0
    with _db() as c:
        try:
            orders = c.execute("SELECT COUNT(*) FROM shadow_orders WHERE kind='ENTRY' AND status='would_place' "
                               "AND date(ts,'+330 minutes')=?", (today_ist,)).fetchone()[0]
        except sqlite3.OperationalError:
            pass
        for t in INTRADAY_TABLES:
            try:
                opened += c.execute(f"SELECT COUNT(*) FROM {t} WHERE status='open'").fetchone()[0]
                realised += c.execute(f"SELECT COALESCE(SUM(pnl),0) FROM {t} WHERE status='closed' "
                                      "AND date(exit_ts,'+330 minutes')=?", (today_ist,)).fetchone()[0]
            except sqlite3.OperationalError:
                continue
    return orders, opened, realised


def _stop_id(trade_ref: str) -> str | None:
    with _db() as c:
        row = c.execute("SELECT shadow_order_id FROM shadow_orders WHERE trade_ref=? AND kind='STOP' AND status='would_place' "
                        "ORDER BY id DESC LIMIT 1", (trade_ref,)).fetchone()
    return row["shadow_order_id"] if row else None


def send(intent: OrderIntent, now: datetime | None = None, *, price_hint: float | None = None, lot_size: int = 1,
         open_excluding_this: bool = True) -> dict | None:
    """Route one intent. Returns the recorded shadow row (as a dict), or None in paper mode or on error."""
    try:
        from backend.execution import live

        book_mode = (_setting(f"exec_mode_{intent.book}") or "paper").lower()
        open_live = intent.kind != "ENTRY" and live.has_open_trade(intent.trade_ref)
        if book_mode == "paper" and not open_live:
            return None
        ensure()
        now = (now or datetime.now(timezone.utc)).astimezone(IST)
        chosen = "kite" if open_live else broker(intent.book)
        sym = broker_symbol(intent.instrument)
        orders_today, opened, realised = _counts(now.date().isoformat())
        if open_excluding_this and intent.kind == "ENTRY":
            opened = max(0, opened - 1)          # the paper trade this entry mirrors is already open
        refusal = check(intent, limits(), now, orders_today=orders_today, open_positions=opened,
                        realised_today=realised, price_hint=price_hint, lot_size=lot_size)
        gap = payloads.missing(chosen, sym)
        stop_id = _stop_id(intent.trade_ref) if intent.kind in ("STOP_MODIFY", "CANCEL_STOP") else None
        status = "blocked" if refusal else "unmapped" if gap else "would_place"
        to_sandbox = book_mode == "sandbox" and chosen == "upstox" and status == "would_place"
        kite_sandbox = "Kite has no sandbox: recorded as shadow" if book_mode == "sandbox" and chosen != "upstox" else None
        to_live = not refusal and (open_live or (book_mode == "live" and chosen == "kite"))
        upstox_live = "live Upstox orders aren't built yet: recorded as shadow" if book_mode == "live" and chosen == "upstox" else None
        notes = [n for n in (sym.note, gap, kite_sandbox, upstox_live,
                             None if book_mode in MODES else f"mode '{book_mode}' isn't available yet: recorded as shadow") if n]
        row = {
            "ts": now.astimezone(timezone.utc).isoformat(timespec="milliseconds"), "book": intent.book, "trade_ref": intent.trade_ref,
            "kind": intent.kind, "broker": chosen, "instrument": intent.instrument,
            "broker_symbol": sym.kite_symbol if chosen == "kite" else sym.upstox_key, "side": intent.side,
            "quantity": intent.quantity, "order_type": intent.order_type, "price": intent.price, "trigger_price": intent.trigger_price,
            "status": status, "reason": refusal or intent.reason, "payload": json.dumps(payloads.build(chosen, intent, sym, stop_id)),
            "note": "; ".join(notes), "shadow_order_id": f"shadow-{uuid.uuid4().hex[:10]}" if status == "would_place" else None,
            "sandbox_status": "queued" if to_sandbox else None,
            "live_status": "queued" if to_live else None,
        }
        with _db() as c:
            row["id"] = c.execute(f"INSERT INTO shadow_orders ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                                  tuple(row.values())).lastrowid
        if to_sandbox:
            from backend.execution import upstox_sandbox

            upstox_sandbox.enqueue(row["id"])
        if to_live:
            live.enqueue({"shadow_id": row["id"], "book": intent.book, "kind": intent.kind, "trade_ref": intent.trade_ref,
                          "instrument": intent.instrument, "side": intent.side, "quantity": intent.quantity,
                          "order_type": intent.order_type, "trigger_price": intent.trigger_price})
        return row
    except Exception:          # noqa: BLE001 - recording a shadow order must never disturb trading
        return None


def recent(limit: int = 100) -> list[dict]:
    ensure()
    with _db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM shadow_orders ORDER BY id DESC LIMIT ?", (limit,))]


def status_today(now: datetime | None = None) -> dict:
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    orders_today, opened, realised = _counts(now.date().isoformat())
    return {"modes": {b: mode(b) for b in BOOKS}, "brokers": {b: broker(b) for b in BOOKS},
            "limits": json.loads(limits().as_json()), "entry_orders_today": orders_today,
            "open_positions": opened, "realised_today": round(realised, 2), "live_available": True,
            "sandbox_token": _sandbox_token_status(), "live": _live_status(now)}


def _live_status(now) -> dict:
    try:
        from backend.execution import live

        return live.status(now)
    except Exception:          # noqa: BLE001
        return {}


def _sandbox_token_status() -> dict:
    try:
        from backend.execution import upstox_sandbox

        return upstox_sandbox.token_status()
    except Exception:          # noqa: BLE001
        return {"configured": False}
