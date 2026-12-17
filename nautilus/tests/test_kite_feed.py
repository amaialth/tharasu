"""Kite Connect websocket: packet decoding, token mapping and error text. Packets are built by hand, byte by byte,
from the layout in https://kite.trade/docs/connect/v3/websocket/ (all fields big-endian)."""

import gzip
import struct

from india_nt import kite_feed


def _depth(levels):
    """5 bids then 5 offers; each entry is quantity(I) price(I) orders(H) padding(H)."""
    out = b""
    for qty, price, orders in levels:
        out += struct.pack(">IIHH", qty, price, orders, 0)
    return out


def _full(token, ltp, bids, asks, ts=1_700_000_000):
    head = struct.pack(">11I", token, ltp, 10, ltp, 5000, 100, 200, ltp, ltp, ltp, ltp)   # bytes 0-44
    tail = struct.pack(">5I", ts, 0, 0, 0, ts)                                          # bytes 44-64
    assert len(head + tail) == 64
    pad = [(0, 0, 0)] * (5 - len(bids))
    pad2 = [(0, 0, 0)] * (5 - len(asks))
    pkt = head + tail + _depth(list(bids) + pad + list(asks) + pad2)
    assert len(pkt) == 184
    return pkt


def _message(*packets):
    out = struct.pack(">H", len(packets))
    for p in packets:
        out += struct.pack(">H", len(p)) + p
    return out


TOKEN_EQ = (27213 << 8) | 1          # NSE cash
TOKEN_FO = (59306 << 8) | 2          # NFO
TOKEN_CUR = (1234 << 8) | 3          # currency: prices carry 4 decimals


def test_full_packet_gives_top_of_book_in_rupees():
    pkt = _full(TOKEN_EQ, 52_05, bids=[(6917, 52_00, 20)], asks=[(4100, 52_10, 9)])
    rows = kite_feed.decode(_message(pkt))
    assert rows == {TOKEN_EQ: (52.0, 52.1, 6917, 4100, 1_700_000_000_000)}


def test_empty_book_falls_back_to_last_price_with_size_one():
    pkt = _full(TOKEN_EQ, 2614_50, bids=[(10, 2614_00, 1)], asks=[])      # no offers: pre-open or upper circuit
    assert kite_feed.decode(_message(pkt))[TOKEN_EQ][:4] == (2614.5, 2614.5, 1, 1)


def test_crossed_book_is_ignored_like_the_upstox_decoder():
    pkt = _full(TOKEN_EQ, 100_00, bids=[(5, 101_00, 1)], asks=[(5, 100_00, 1)])
    assert kite_feed.decode(_message(pkt))[TOKEN_EQ][:4] == (100.0, 100.0, 1, 1)


def test_ltp_and_quote_packets_have_no_depth():
    ltp = struct.pack(">II", TOKEN_FO, 123_45)
    quote = struct.pack(">11I", TOKEN_EQ, 99_90, 1, 1, 1, 1, 1, 1, 1, 1, 1)
    assert len(ltp) == 8 and len(quote) == 44
    rows = kite_feed.decode(_message(ltp, quote))
    assert rows[TOKEN_FO][:4] == (123.45, 123.45, 1, 1)
    assert rows[TOKEN_EQ][:4] == (99.9, 99.9, 1, 1)


def test_currency_prices_divide_by_ten_million():
    ltp = struct.pack(">II", TOKEN_CUR, 83_2500000)
    assert kite_feed.decode(_message(ltp))[TOKEN_CUR][0] == 83.25


def test_zero_price_is_skipped():
    assert kite_feed.decode(_message(struct.pack(">II", TOKEN_EQ, 0))) == {}


def test_batched_message_keeps_every_instrument():
    a = _full(TOKEN_EQ, 52_05, [(1, 52_00, 1)], [(1, 52_10, 1)])
    b = _full(TOKEN_FO, 24000_00, [(65, 23999_95, 1)], [(65, 24000_05, 1)])
    rows = kite_feed.decode(_message(a, b))
    assert set(rows) == {TOKEN_EQ, TOKEN_FO} and rows[TOKEN_FO][:2] == (23999.95, 24000.05)


def test_heartbeat_and_garbage_never_raise():
    assert kite_feed.decode(b"\x00") == {}                  # the 1-byte heartbeat
    assert kite_feed.decode(b"") == {}
    assert kite_feed.decode(struct.pack(">HH", 3, 99) + b"\x01\x02") == {}      # claims 3 packets, has none
    assert kite_feed.decode(_message(b"\x00" * 13)) == {}                       # odd length: ignored, not fatal


def test_index_packet_is_decoded_without_depth():
    idx = struct.pack(">7I", (256265), 24_000_00, 0, 0, 0, 0, 0)[:28]
    assert len(idx) == 28
    assert kite_feed.decode(_message(idx))[256265][:2] == (24000.0, 24000.0)


def test_token_formula_matches_segment_ids():
    assert kite_feed.token_for("NSE_EQ", "27213") == TOKEN_EQ
    assert kite_feed.token_for("NSE_FO", "59306") == TOKEN_FO
    assert kite_feed.token_for("NSE_INDEX", "26000") is None        # Upstox index tokens differ from Kite's
    assert kite_feed.token_for("NSE_EQ", "") is None


def test_instruments_dump_overrides_the_formula():
    csv = ("instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,"
           "instrument_type,segment,exchange\n"
           "6963202,27196,EIEL,X,0,,0,0.05,1,EQ,NSE,NSE\n"
           "15197186,59365,NIFTY2612228700CE,NIFTY,0,2026-12-22,28700,0.05,65,CE,NFO-OPT,NFO\n")
    got = kite_feed.parse_dump(gzip.compress(csv.encode()))
    assert got[("NSE", "27196")] == 6963202 and got[("NFO", "59365")] == 15197186


def test_ws_url_has_both_credentials_and_is_never_logged_by_describe():
    url = kite_feed.ws_url("key123", "tok456")
    assert url == "wss://ws.kite.trade?api_key=key123&access_token=tok456"
    info = kite_feed.describe(Exception("boom tok456"), "tok456")
    assert "tok456" not in info["message"]


def test_403_means_log_in_again_and_waits_five_minutes():
    class Resp:                     # what websockets >= 14 puts on InvalidStatus
        status_code, body = 403, b""

    class Err(Exception):
        response = Resp()

    info = kite_feed.describe(Err(), "tok")
    assert info["status"] == 403 and info["retry_after"] == 300
    assert "Kite" in info["message"] and "log in" in info["message"].lower()
    assert "paid" in info["message"].lower()          # a fresh login that still gets 403 means the plan has no market data


def test_error_body_shows_kites_json_not_a_bytearray_repr():
    class Resp:                     # websockets hands the body over as a bytearray
        status_code, body = 403, bytearray(b'{"status":"error","message":"Authentication failed."}')

    class Err(Exception):
        response = Resp()

    msg = kite_feed.describe(Err(), "tok")["message"]
    assert "Authentication failed." in msg and "bytearray" not in msg


def test_full_packet_keeps_five_levels_for_the_order_book_panel():
    kite_feed.LAST_DEPTH.clear()
    pkt = _full(TOKEN_EQ, 52_05, bids=[(6917, 52_00, 20), (300, 51_95, 2)], asks=[(4100, 52_10, 9), (50, 52_15, 1), (75, 52_20, 1)])
    kite_feed.decode(_message(pkt))
    bids, asks = kite_feed.LAST_DEPTH[TOKEN_EQ]
    assert bids == [[52.0, 6917], [51.95, 300]]
    assert asks == [[52.1, 4100], [52.15, 50], [52.2, 75]]
