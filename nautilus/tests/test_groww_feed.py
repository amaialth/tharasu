"""Groww feed: top of book from the SDK's depth dicts, instrument mapping, error text and private credential files.
The depth shape was captured from the SDK's own parser (get_data_dict on a real StocksSocketResponseProtoDto)."""

import os
import stat
import tempfile

from india_nt import groww_feed

DEPTH = {"tsInMillis": 1700000000000.0,
         "buyBook": {"2": {"price": 51.95, "qty": 100.0}, "1": {"price": 52.0, "qty": 6917.0}},
         "sellBook": {"1": {"price": 52.1, "qty": 4100.0}, "3": {"price": 52.2, "qty": 5.0}}}


def test_best_bid_and_offer_are_level_one_whatever_the_key_order():
    assert groww_feed.depth_row(DEPTH) == (52.0, 52.1, 6917, 4100, 1700000000000)


def test_an_empty_side_takes_the_other_price_with_no_quantity():
    assert groww_feed.depth_row({"tsInMillis": 1.0, "buyBook": {"1": {"price": 52.0, "qty": 5.0}}, "sellBook": {}}) == (52.0, 52.0, 5, 0, 1)
    zero = {"tsInMillis": 1.0, "buyBook": {"1": {"price": 0.0, "qty": 0.0}}, "sellBook": {"1": {"price": 52.0, "qty": 1.0}}}
    assert groww_feed.depth_row(zero) == (52.0, 52.0, 0, 1, 1)


def test_empty_or_crossed_book_gives_no_tick():
    assert groww_feed.depth_row({"tsInMillis": 1.0, "buyBook": {}, "sellBook": {}}) is None
    assert groww_feed.depth_row(None) is None
    crossed = {"tsInMillis": 1.0, "buyBook": {"1": {"price": 53.0, "qty": 1.0}}, "sellBook": {"1": {"price": 52.0, "qty": 1.0}}}
    assert groww_feed.depth_row(crossed) is None


def test_quantities_are_at_least_one_and_strings_are_tolerated():
    d = {"tsInMillis": "1700000000000", "buyBook": {"1": {"price": "10.5", "qty": "0"}}, "sellBook": {"1": {"price": "10.6", "qty": 0}}}
    assert groww_feed.depth_row(d) == (10.5, 10.6, 1, 1, 1700000000000)


def test_instrument_dicts_use_groww_segments_and_string_tokens():
    assert groww_feed.instrument("NSE_EQ", 27213) == {"exchange": "NSE", "segment": "CASH", "exchange_token": "27213"}
    assert groww_feed.instrument("NSE_FO", "59306") == {"exchange": "NSE", "segment": "FNO", "exchange_token": "59306"}
    assert groww_feed.instrument("NSE_INDEX", "26000") is None
    assert groww_feed.instrument("NSE_EQ", None) is None


def test_snapshot_rows_are_keyed_by_the_upstox_key_and_skip_unknowns():
    snap = {"NSE": {"CASH": {"27213": DEPTH, "999": DEPTH}, "FNO": {"59306": {"tsInMillis": 1.0, "buyBook": {}, "sellBook": {}}}}}
    key_of = {("NSE", "CASH", "27213"): "NSE_EQ|INE0LLY01014", ("NSE", "FNO", "59306"): "NSE_FO|59306"}
    assert groww_feed.rows_from_snapshot(snap, key_of) == {"NSE_EQ|INE0LLY01014": (52.0, 52.1, 6917, 4100, 1700000000000)}
    assert groww_feed.rows_from_snapshot({}, key_of) == {} and groww_feed.rows_from_snapshot(None, key_of) == {}


def test_auth_failure_says_to_approve_the_key_and_scrubs_secrets():
    class GrowwAPIAuthenticationException(Exception):
        code = "401"

    info = groww_feed.describe(GrowwAPIAuthenticationException("bad secret-xyz key-abc"), ["secret-xyz", "key-abc"])
    assert info["status"] == 401 and info["retry_after"] == 300
    assert "approv" in info["message"].lower()
    assert "secret-xyz" not in info["message"] and "key-abc" not in info["message"]


def test_rate_limit_and_unknown_errors():
    class GrowwAPIRateLimitException(Exception):
        code = "429"

    assert groww_feed.describe(GrowwAPIRateLimitException(), [])["retry_after"] == 60
    other = groww_feed.describe(ValueError("boom tok-1"), ["tok-1"])
    assert other["status"] is None and "tok-1" not in other["message"] and "ValueError" in other["message"]


def test_credential_files_are_created_owner_only():
    """The SDK writes the socket token and key seed to files with the process umask; private_files() makes them 0600."""
    with tempfile.TemporaryDirectory() as d:
        before = os.umask(0o022)
        try:
            with groww_feed.private_files():
                path = os.path.join(d, "a.creds")
                with open(path, "w") as f:
                    f.write("secret")
            assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
            assert os.umask(0o022) == 0o022                  # the old umask is back after the block
        finally:
            os.umask(before)
