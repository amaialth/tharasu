"""A stock locked at its circuit has nobody on one side of the book. Paper trades must not fill against that."""

import sqlite3
from datetime import timedelta

from test_eq_opt import FUT_RANGE, RANGE_EQ, env, ist, option_series, q, run_eq, run_opt, sql  # noqa: F401 - env is a fixture
from test_reactor import db, run  # noqa: F401 - db is a fixture
from test_reactor import ist as at

from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.objects import Price, Quantity


def locked(iid, hhmm, price, side, days=0, sec=0):
    """side "up": buyers only (upper circuit). side "down": sellers only (lower circuit)."""
    ns = int(((ist(hhmm) + timedelta(days=days)).timestamp() + sec) * 1e9)
    bq, aq = (900, 0) if side == "up" else (0, 900)
    return QuoteTick(iid, Price(price, 2), Price(price, 2), Quantity.from_int(bq), Quantity.from_int(aq), ns, ns)


def later(tick, days):
    ns = tick.ts_event + days * 86_400 * 10**9
    return QuoteTick(tick.instrument_id, tick.bid_price, tick.ask_price, tick.bid_size, tick.ask_size, ns, ns)


TRADES = "SELECT side, entry_price, exit_price, reason, status FROM eq_intraday_trades ORDER BY id"


def test_no_buy_while_locked_at_the_upper_circuit(env):
    _px, _fs, eq, _op, path = env
    run_eq(eq, lambda i: RANGE_EQ(i) + [locked(i, "09:40", 3100, "up"), locked(i, "10:30", 3100, "up"), locked(i, "14:00", 3100, "up")])
    assert sql(path, TRADES) == []


def test_no_short_while_locked_at_the_lower_circuit(env):
    _px, _fs, eq, _op, path = env
    run_eq(eq, lambda i: RANGE_EQ(i) + [locked(i, "09:40", 2900, "down"), locked(i, "10:30", 2900, "down")])
    assert sql(path, TRADES) == []


def test_the_entry_is_still_possible_once_sellers_return(env):
    _px, _fs, eq, _op, path = env
    run_eq(eq, lambda i: RANGE_EQ(i) + [locked(i, "09:40", 3030, "up"), q(i, "09:50", 3024.5, 3025.5), q(i, "09:51", 3024.5, 3025.5)])
    rows = sql(path, TRADES)
    assert len(rows) == 1 and rows[0][:2] == ("LONG", 3025.5)


def test_a_stop_waits_for_buyers_and_fills_at_their_price(env):
    _px, _fs, eq, _op, path = env
    run_eq(eq, lambda i: RANGE_EQ(i) + [q(i, "09:40", 3024.5, 3025.5), q(i, "09:41", 3024.5, 3025.5),
                                        locked(i, "10:00", 2850, "down"), locked(i, "10:01", 2850, "down"), locked(i, "10:30", 2850, "down"),
                                        q(i, "11:00", 2840, 2841), q(i, "11:01", 2840, 2841)])
    assert sql(path, TRADES) == [("LONG", 3025.5, 2840.0, "stop", "closed")]


def test_a_stop_that_triggered_while_locked_still_sells_if_the_price_recovers(env):
    _px, _fs, eq, _op, path = env
    run_eq(eq, lambda i: RANGE_EQ(i) + [q(i, "09:40", 3024.5, 3025.5), locked(i, "10:00", 2850, "down"), q(i, "11:00", 3010, 3011), q(i, "11:01", 3010, 3011)])
    assert sql(path, TRADES) == [("LONG", 3025.5, 3010.0, "stop", "closed")]


def test_locked_through_the_close_is_sold_the_next_day_and_not_forgotten(env):
    _px, _fs, eq, _op, path = env
    run_eq(eq, lambda i: RANGE_EQ(i) + [q(i, "09:40", 3024.5, 3025.5), locked(i, "15:00", 2850, "down"), locked(i, "15:20", 2850, "down"),
                                        locked(i, "09:15", 2750, "down", days=1), later(q(i, "09:20", 2700, 2701), 1), later(q(i, "09:21", 2700, 2701), 1),
                                        later(q(i, "09:29", 2720, 2721), 1), later(q(i, "09:40", 2800, 2801), 1), later(q(i, "09:41", 2800, 2801), 1)])
    assert sql(path, TRADES) == [("LONG", 3025.5, 2700.0, "stop", "closed")]        # closed once, and no new trade in it that day


def test_an_option_with_no_buyers_is_sold_when_one_appears(env):
    _px, _fs, _eq, op, path = env

    def quotes(opts):
        out = option_series(opts, "CE", [("09:40", 100, 101), ("10:00", 100, 101), ("15:20", 85, 86), ("15:21", 85, 86)])
        for sym, (oc, _k, _l) in opts.items():
            if sym.endswith("CE"):
                out += [locked(oc.id, "15:15", 90, "down"), locked(oc.id, "15:16", 90, "down")]
        return out
    run_opt(op, FUT_RANGE + [("09:40", 26060, 26061)], quotes)
    assert sql(path, "SELECT entry_price, exit_price, reason, status FROM opt_paper_trades") == [(101.0, 85.0, "squareoff", "closed")]


def test_an_option_with_no_sellers_is_not_bought(env):
    _px, _fs, _eq, op, path = env
    run_opt(op, FUT_RANGE + [("09:40", 26060, 26061)], lambda opts: [locked(oc.id, "09:40", 100, "up", sec=1) for sym, (oc, _k, _l) in opts.items() if sym.endswith("CE")])
    assert sql(path, "SELECT COUNT(*) FROM opt_paper_trades") == [(0,)]


def test_a_swing_stop_waits_for_buyers(db):
    _px, rx, path = db
    con = sqlite3.connect(path)
    con.execute("INSERT INTO settings VALUES ('reactor_mode','auto')")
    con.commit()
    con.close()
    run(rx, {"TCS": [(at(10, 0), 940.0, 0), (at(10, 5), 940.0, 0), (at(11, 0), 930.0)]})
    con = sqlite3.connect(path)
    assert con.execute("SELECT exit_price, reason FROM paper_exits WHERE trade_id=1").fetchone() == (930.0, "stop")


def test_feeds_mark_the_empty_side():
    import struct

    from india_nt import groww_feed, kite_feed

    pkt = bytearray(184)
    struct.pack_into(">II", pkt, 0, 256265 * 256 + 1, 10500)
    struct.pack_into(">IIHH", pkt, 64, 900, 10500, 3, 0)                              # a bid, and no offers at all
    assert kite_feed._row(bytes(pkt))[1][:4] == (105.0, 105.0, 900, 0)
    assert groww_feed.depth_row({"buyBook": {"1": {"price": 105, "qty": 900}}, "sellBook": {}})[:4] == (105.0, 105.0, 900, 0)
    assert groww_feed.depth_row({"buyBook": {}, "sellBook": {}}) is None
