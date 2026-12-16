"""While the websocket is refused, REST quotes stand in for it with the same rows and within Upstox's rate limits."""

from datetime import datetime

from india_nt import quote_poll

IST = quote_poll.IST

PAYLOAD = {
    "status": "success",
    "data": {
        # Keyed by symbol; the instrument key comes from instrument_token.
        "NSE_EQ:NHPC": {
            "instrument_token": "NSE_EQ|INE848E01016", "symbol": "NHPC", "last_price": 52.05,
            "last_trade_time": "1697624972130",
            "depth": {"buy": [{"quantity": 6917, "price": 52.0, "orders": 20}],
                      "sell": [{"quantity": 4100, "price": 52.1, "orders": 9}]},
        },
        # Empty sell side (pre-open or upper circuit): the last price stands in for both sides.
        "NSE_EQ:RELIANCE": {
            "instrument_token": "NSE_EQ|INE002A01018", "last_price": 2614.5, "last_trade_time": "1697624972000",
            "depth": {"buy": [{"quantity": 10, "price": 2614.0}], "sell": [{"quantity": 0, "price": 0}]},
        },
        "NSE_FO:NIFTY25DECFUT": {"instrument_token": "NSE_FO|12345", "last_price": 0, "depth": {}},
        "bad": "not a dict",
    },
}


def test_rows_match_the_websocket_shape_and_keys():
    rows = quote_poll.parse_quotes(PAYLOAD)
    assert rows["NSE_EQ|INE848E01016"] == (52.0, 52.1, 6917, 4100, 1697624972130)


def test_empty_side_falls_back_to_last_price():
    assert quote_poll.parse_quotes(PAYLOAD)["NSE_EQ|INE002A01018"] == (2614.5, 2614.5, 1, 1, 1697624972000)


def test_no_price_is_skipped():
    rows = quote_poll.parse_quotes(PAYLOAD)
    assert "NSE_FO|12345" not in rows and len(rows) == 2


def test_crossed_book_uses_last_price():
    payload = {"data": {"X": {"instrument_token": "K", "last_price": 100.0,
                              "depth": {"buy": [{"price": 101, "quantity": 5}], "sell": [{"price": 99, "quantity": 5}]}}}}
    assert quote_poll.parse_quotes(payload)["K"][:2] == (100.0, 100.0)


def test_batches_of_500():
    chunks = quote_poll.batches([f"K{i:04d}" for i in range(1201)])
    assert [len(c) for c in chunks] == [500, 500, 201]


def test_interval_stays_under_the_rate_limit():
    market = datetime(2026, 12, 16, 10, 0, tzinfo=IST)            # Wednesday
    assert quote_poll.interval(80, market) == quote_poll.MIN_INTERVAL
    for n in (500, 1500, 5000):
        calls = -(-n // quote_poll.BATCH)
        per_min = calls * 60 / quote_poll.interval(n, market)
        assert per_min <= quote_poll.MAX_REQUESTS_PER_MIN


def test_off_hours_poll_slowly():
    assert quote_poll.interval(80, datetime(2026, 12, 16, 7, 30, tzinfo=IST)) == quote_poll.OFF_HOURS_INTERVAL
    assert quote_poll.interval(80, datetime(2026, 12, 19, 10, 0, tzinfo=IST)) == quote_poll.OFF_HOURS_INTERVAL  # Saturday
    assert quote_poll.in_session(datetime(2026, 12, 16, 9, 0, tzinfo=IST))
    assert not quote_poll.in_session(datetime(2026, 12, 16, 15, 40, tzinfo=IST))


def test_fetch_sends_token_only_in_the_header(monkeypatch):
    seen = {}

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"status": "success", "data": {}}'

    def fake_urlopen(req, timeout):
        seen["url"], seen["auth"] = req.full_url, req.get_header("Authorization")
        return R()

    monkeypatch.setattr(quote_poll.urllib.request, "urlopen", fake_urlopen)
    assert quote_poll.fetch(["NSE_EQ|A", "NSE_EQ|B"], "secret") == {"status": "success", "data": {}}
    assert "secret" not in seen["url"] and seen["auth"] == "Bearer secret"
    assert "NSE_EQ%7CA%2CNSE_EQ%7CB" in seen["url"]


def test_volumes_come_from_the_same_payload_and_skip_empty_ones():
    payload = {"data": {"NSE_EQ:NHPC": {"instrument_token": "NSE_EQ|INE848E01016", "volume": 1234567},
                        "NSE_EQ:X": {"instrument_token": "NSE_EQ|X", "volume": 0},
                        "NSE_EQ:Y": {"instrument_token": "NSE_EQ|Y"},
                        "bad": "not a dict"}}
    assert quote_poll.parse_volumes(payload) == {"NSE_EQ|INE848E01016": 1234567.0}
    assert quote_poll.parse_volumes({}) == {}
