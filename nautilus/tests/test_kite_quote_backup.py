"""Kite quote backup (GET /quote) for when the stream is down, and the one-node lock that keeps the broker connections
within Kite's and Upstox's limits. The network is faked."""

import gzip
import io
import json
import subprocess
import sys
from pathlib import Path

from india_nt import kite_feed

DUMP = ("instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
        "424961,1660,ITC,ITC,0,,0,0.05,1,EQ,NSE,NSE\n"
        "13238786,51714,NIFTY26DECFUT,NIFTY,0,2026-12-29,0,0.1,65,FUT,NFO-FUT,NFO\n")

PAYLOAD = {"status": "success", "data": {
    "NSE:ITC": {"last_price": 300.5, "last_trade_time": "2026-12-15 10:00:05",
                "depth": {"buy": [{"price": 300.45, "quantity": 900}], "sell": [{"price": 300.55, "quantity": 400}]}},
    "NFO:NIFTY26DECFUT": {"last_price": 26010.0, "depth": {"buy": [{"price": 0, "quantity": 0}], "sell": []}},
    "NSE:OTHER": {"last_price": 1.0, "depth": {}},
}}


def test_symbols_from_the_instruments_dump():
    assert kite_feed.symbols_from_dump(gzip.compress(DUMP.encode())) == {424961: "NSE:ITC", 13238786: "NFO:NIFTY26DECFUT"}


def test_quotes_become_the_same_rows_as_the_stream():
    rows = kite_feed.parse_quotes(PAYLOAD, {"NSE:ITC": "NSE_EQ|INE154A01025", "NFO:NIFTY26DECFUT": "NSE_FO|51714"})
    bid, ask, bq, aq, ltt = rows["NSE_EQ|INE154A01025"]
    assert (bid, ask, bq, aq) == (300.45, 300.55, 900, 400)
    assert ltt == 1797309005000                                  # 2026-12-15 10:00:05 IST
    assert rows["NSE_FO|51714"][:4] == (26010.0, 26010.0, 1, 1)  # empty book: the last price stands in
    assert len(rows) == 2                                        # unknown names are ignored


def test_poll_stays_under_one_quote_call_a_second():
    assert kite_feed.quote_interval(30, True) == kite_feed.QUOTE_MIN_INTERVAL
    assert kite_feed.quote_interval(1200, True) >= 3 * 1.0       # 3 calls a round, at most one a second
    assert kite_feed.quote_interval(30, False) == kite_feed.QUOTE_OFF_HOURS


def test_fetch_sends_names_and_keeps_the_token_in_the_header():
    seen = {}

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(req, timeout):
        seen["url"], seen["auth"] = req.full_url, req.get_header("Authorization")
        return R(json.dumps({"status": "success", "data": {}}).encode())

    kite_feed.fetch_quotes("key", "secret", ["NSE:ITC", "NFO:NIFTY26DECFUT"], opener=opener)
    assert seen["url"] == "https://api.kite.trade/quote?i=NSE%3AITC&i=NFO%3ANIFTY26DECFUT"
    assert seen["auth"] == "token key:secret" and "secret" not in seen["url"]


def test_a_second_node_refuses_to_start(tmp_path):
    lock = tmp_path / "node.lock"
    code = ("import sys, time; sys.path.insert(0, %r); from india_nt.run_live import single_instance; "
            "from pathlib import Path; h = single_instance(Path(%r)); print('locked', flush=True); time.sleep(30)")
    root = str(Path(__file__).resolve().parents[1])
    first = subprocess.Popen([sys.executable, "-c", code % (root, str(lock))], stdout=subprocess.PIPE, text=True)
    try:
        assert first.stdout.readline().strip() == "locked"
        second = subprocess.run([sys.executable, "-c", code % (root, str(lock))], capture_output=True, text=True, timeout=60)
        assert second.returncode == 3
        assert "Another trading node is already running" in second.stderr
    finally:
        first.kill()
        first.wait()
