"""Balance-sheet red flags: shown and stored beside picks, never scored (network-free).

Figures are Rs. crore from the March 2026 accounts Yahoo returned in December 2026.
"""

from __future__ import annotations

import unittest
from datetime import date
from unittest.mock import patch

import pandas as pd

from backend import market_cache, paper_runner, recommender, red_flags, simulation
from tests._support import IsolatedStateTestCase, fresh_test_client, login

TODAY = date(2026, 12, 15)
FY26, FY25, FY24 = "2026-03-31", "2025-03-31", "2024-03-31"


def accounts(*, ebitda=10771, ebit=7609, interest=5623, debt=76946,
             profit=(2762, 1983), ocf=(9898, 3838), years=(FY26, FY25)) -> dict:
    """JSW Energy's accounts unless overridden. None leaves a figure out."""
    def row(year, **fields):
        return {year: {k: float(v) for k, v in fields.items() if v is not None}}

    income = row(years[0], **{"Normalized EBITDA": ebitda, "EBIT": ebit, "Interest Expense": interest,
                              "Net Income Including Noncontrolling Interests": profit[0]})
    income |= row(years[1], **{"Net Income Including Noncontrolling Interests": profit[1]})
    return {
        "income": income,
        "balance": row(years[0], **{"Total Debt": debt}),
        "cashflow": row(years[0], **{"Operating Cash Flow": ocf[0]}) | row(years[1], **{"Operating Cash Flow": ocf[1]}),
    }


def evaluate(statements, ticker="JSWENERGY", today=TODAY):
    return red_flags.evaluate(ticker, statements, today)


def check(result, check_id):
    return next(c for c in result["checks"] if c["id"] == check_id)


class DebtTests(unittest.TestCase):
    def test_debt_above_four_times_ebitda_is_flagged(self):
        c = check(evaluate(accounts()), "debt_ebitda")
        self.assertEqual((c["status"], c["value"]), ("flagged", 7.14))

    def test_exactly_four_times_is_not_flagged(self):
        self.assertEqual(check(evaluate(accounts(ebitda=100, debt=400)), "debt_ebitda")["status"], "clear")

    def test_debt_with_negative_ebitda_is_flagged_not_a_low_ratio(self):
        c = check(evaluate(accounts(ebitda=-662, debt=507)), "debt_ebitda")
        self.assertEqual((c["status"], c["value"]), ("flagged", None))

    def test_no_debt_is_clear_even_with_negative_ebitda(self):
        self.assertEqual(check(evaluate(accounts(ebitda=-662, debt=0)), "debt_ebitda")["status"], "clear")

    def test_debt_and_ebitda_from_different_years_are_not_mixed(self):
        s = accounts()
        s["balance"] = {FY25: {"Total Debt": 50186.0}}
        self.assertEqual(check(evaluate(s), "debt_ebitda")["status"], "unknown")


class InterestCoverTests(unittest.TestCase):
    def test_cover_below_one_and_a_half_is_flagged(self):
        c = check(evaluate(accounts()), "interest_cover")
        self.assertEqual((c["status"], c["value"]), ("flagged", 1.35))

    def test_exactly_one_and_a_half_is_not_flagged(self):
        self.assertEqual(check(evaluate(accounts(ebit=150, interest=100)), "interest_cover")["status"], "clear")

    def test_operating_loss_is_flagged(self):
        self.assertEqual(check(evaluate(accounts(ebit=-969, interest=46)), "interest_cover")["status"], "flagged")

    def test_no_interest_is_clear(self):
        self.assertEqual(check(evaluate(accounts(interest=0)), "interest_cover")["status"], "clear")


class CashConversionTests(unittest.TestCase):
    def status(self, **kw):
        return check(evaluate(accounts(**kw)), "cash_conversion")["status"]

    def test_two_weak_years_are_flagged(self):
        self.assertEqual(self.status(profit=(100, 100), ocf=(60, 69)), "flagged")

    def test_one_weak_year_is_not_flagged(self):
        self.assertEqual(self.status(profit=(100, 100), ocf=(60, 70)), "clear")
        self.assertEqual(self.status(profit=(100, 100), ocf=(70, 60)), "clear")

    def test_a_loss_year_is_unknown_because_the_ratio_means_nothing(self):
        self.assertEqual(self.status(profit=(100, -100), ocf=(60, -80)), "unknown")

    def test_one_strong_year_settles_it_whatever_the_other_was(self):
        self.assertEqual(self.status(profit=(100, -100), ocf=(90, -80)), "clear")

    def test_only_one_year_of_accounts_is_unknown(self):
        self.assertEqual(self.status(profit=(100, None), ocf=(60, 60)), "unknown")

    def test_years_with_a_gap_between_them_are_unknown(self):
        self.assertEqual(self.status(profit=(100, 100), ocf=(60, 60), years=(FY26, FY24)), "unknown")


class OverallStatusTests(unittest.TestCase):
    def test_flagged_counts_the_flags(self):
        r = evaluate(accounts())
        self.assertEqual((r["status"], r["flag_count"], r["unknown_count"], r["as_of"]), ("flagged", 2, 0, FY26))

    def test_all_three_clear_is_clear(self):
        self.assertEqual(evaluate(accounts(debt=100, interest=100))["status"], "clear")

    def test_one_missing_input_is_never_clear(self):
        for missing in ("ebitda", "ebit", "interest", "debt"):
            with self.subTest(missing=missing):
                good = {"debt": 100, "interest": 100, missing: None}
                self.assertEqual(evaluate(accounts(**good))["status"], "unknown")

    def test_a_flag_still_shows_when_another_input_is_missing(self):
        r = evaluate(accounts(interest=None))
        self.assertEqual((r["status"], r["flag_count"], r["unknown_count"]), ("flagged", 1, 1))

    def test_no_accounts_at_all_is_unknown(self):
        r = evaluate({"income": {}, "balance": {}, "cashflow": {}})
        self.assertEqual((r["status"], r["unknown_count"]), ("unknown", 3))

    def test_old_accounts_are_unknown(self):
        self.assertEqual(evaluate(accounts(debt=100, interest=100), today=date(2028, 1, 1))["status"], "unknown")


class SectorTests(unittest.TestCase):
    def test_banks_lenders_and_insurers_are_exempt(self):
        for ticker in ("HDFCBANK", "BAJFINANCE", "PFC", "SBILIFE", "LICI", "HDFCBANK.NS"):
            with self.subTest(ticker=ticker):
                r = evaluate(accounts(), ticker)
                self.assertEqual((r["status"], r["checks"]), ("exempt", []))

    def test_finance_sector_companies_that_do_not_lend_are_checked(self):
        for ticker in ("IEX", "HDFCAMC", "NAM-INDIA"):
            with self.subTest(ticker=ticker):
                self.assertEqual(evaluate(accounts(), ticker)["status"], "flagged")

    def test_a_stock_with_no_known_sector_is_unknown_as_it_could_be_a_bank(self):
        self.assertEqual(evaluate(accounts(), "NOTMAPPED")["status"], "unknown")


def table(by_year: dict) -> pd.DataFrame:
    """The shape yfinance returns: fields down, year-ends across, an empty oldest year."""
    df = pd.DataFrame({pd.Timestamp(y): v for y, v in by_year.items()})
    if not df.empty:
        df[pd.Timestamp("2022-03-31")] = float("nan")
    return df


class FakeYahoo:
    """Serves statements and prices, and records each stock whose statements were asked for."""

    def __init__(self):
        self.statements = {}
        self.fetched = []

    def __call__(self, symbol):
        outer, data = self, self.statements.get(symbol, accounts())

        class Ticker:
            @property
            def income_stmt(self):
                outer.fetched.append(symbol)
                if isinstance(data, Exception):
                    raise data
                return table(data["income"])

            @property
            def balance_sheet(self):
                return table(data["balance"])

            @property
            def cashflow(self):
                return table(data["cashflow"])

            def history(self, period=None, **_):
                days = pd.bdate_range(end=TODAY, periods=260, tz="Asia/Kolkata")
                # A zigzag uptrend, then a breakout on five times the volume: a BUY.
                close = pd.Series([100 + i * 0.1 + (i % 2) * 2 for i in range(259)] + [130.0], index=days)
                volume = pd.Series(1_000_000.0, index=days)
                volume.iloc[-1] = 5_000_000.0
                return pd.DataFrame({"Open": close * 0.98, "High": close * 1.01, "Low": close * 0.97,
                                     "Close": close, "Volume": volume})

        return Ticker()


EMPTY = {"income": {}, "balance": {}, "cashflow": {}}


class StateTestCase(IsolatedStateTestCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.yahoo = FakeYahoo()
        self.now = 1_800_000_000.0
        red_flags.reset()
        market_cache.reset()
        for p in (patch("yfinance.Ticker", self.yahoo),
                  patch.object(red_flags, "today_ist", lambda: TODAY),
                  patch.object(red_flags.time, "time", lambda: self.now),
                  patch("backend.market_regime.get_current_regime", lambda: {"regime": "BULL"})):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(red_flags.reset)
        self.addCleanup(market_cache.reset)


class CacheTests(StateTestCase):
    def test_accounts_are_downloaded_once_and_survive_a_restart(self):
        first = red_flags.get_red_flags("JSWENERGY")
        red_flags.reset()
        self.assertEqual(red_flags.get_red_flags("JSWENERGY"), first)
        self.assertEqual(first["flag_count"], 2)
        self.assertEqual(self.yahoo.fetched, ["JSWENERGY.NS"])

    def test_accounts_are_downloaded_again_after_a_week(self):
        red_flags.get_red_flags("JSWENERGY")
        self.now += 6 * 86400
        red_flags.get_red_flags("JSWENERGY")
        self.assertEqual(len(self.yahoo.fetched), 1)
        self.now += 2 * 86400
        red_flags.get_red_flags("JSWENERGY")
        self.assertEqual(len(self.yahoo.fetched), 2)

    def test_incomplete_accounts_are_retried_the_next_day(self):
        self.yahoo.statements["RELIANCE.NS"] = {**accounts(), "income": {}}
        self.assertEqual(red_flags.get_red_flags("RELIANCE")["status"], "unknown")
        self.now += 3600
        red_flags.get_red_flags("RELIANCE")
        self.assertEqual(len(self.yahoo.fetched), 1)
        self.now += 86400
        red_flags.get_red_flags("RELIANCE")
        self.assertEqual(len(self.yahoo.fetched), 2)

    def test_banks_and_unmapped_stocks_are_never_downloaded(self):
        red_flags.get_red_flags("HDFCBANK")
        red_flags.get_red_flags("NOTMAPPED")
        self.assertEqual(self.yahoo.fetched, [])

    def test_when_yahoo_refuses_the_rest_of_the_list_waits(self):
        # yfinance turns a 429 into empty tables, so "nothing at all" is the only sign of one.
        for refusal in (EMPTY, ConnectionError("feed down")):
            with self.subTest(refusal=type(refusal).__name__):
                red_flags.reset()
                self.yahoo.fetched.clear()
                self.yahoo.statements["TRENT.NS"] = refusal
                flags = red_flags.get_many(["TRENT", "JSWENERGY", "LT"])
                self.assertEqual({r["status"] for r in flags.values()}, {"unknown"})
                self.assertEqual(self.yahoo.fetched, ["TRENT.NS"])
                self.now += 3600
                self.assertEqual(red_flags.get_many(["TRENT", "JSWENERGY"])["JSWENERGY"]["status"], "flagged")
                self.assertEqual(self.yahoo.fetched, ["TRENT.NS", "JSWENERGY.NS"])
                with self.db.get_db() as conn:
                    conn.execute("DELETE FROM statement_cache")


class StoredWithTradeTests(StateTestCase):
    def test_a_tracked_pick_stores_its_flags(self):
        with fresh_test_client() as client:
            from tests._support import csrf_headers
            login(client)
            r = client.post("/api/simulation/paper-trade", headers=csrf_headers(client),
                            json={"ticker": "JSWENERGY", "source": "recommendation", "signal": "BUY"})
            self.assertTrue(r.json()["ok"], r.text)
        [trade] = self.db.list_paper_trades()
        self.assertEqual(trade["red_flags"]["status"], "flagged")
        self.assertEqual(trade["red_flags"]["checked_on"], "2026-12-15")

    def test_a_trade_opens_even_if_the_check_breaks(self):
        opened = simulation.open_paper_trade("JSWENERGY", signal="BUY")
        with patch.object(red_flags, "get_red_flags", side_effect=RuntimeError("boom")):
            red_flags.tag_paper_trade(opened["trade_id"], "JSWENERGY")
        self.assertIsNone(self.db.list_paper_trades()[0]["red_flags"])

    def test_older_databases_gain_the_column(self):
        with self.db.get_db() as conn:
            conn.execute("ALTER TABLE paper_trades DROP COLUMN red_flags")
        simulation.open_paper_trade("JSWENERGY", signal="BUY")
        self.assertIn("red_flags", self.db.list_paper_trades()[0])


class EndpointTests(StateTestCase):
    def test_returns_flags_for_the_picks_asked_for(self):
        with fresh_test_client() as client:
            login(client)
            body = client.get("/api/red-flags/", params={"tickers": "JSWENERGY,HDFCBANK"}).json()
            self.assertEqual({t: f["status"] for t, f in body["flags"].items()},
                             {"JSWENERGY": "flagged", "HDFCBANK": "exempt"})

    def test_refuses_a_whole_universe(self):
        with fresh_test_client() as client:
            login(client)
            r = client.get("/api/red-flags/", params={"tickers": ",".join(f"T{i}" for i in range(81))})
            self.assertEqual(r.status_code, 422)


class PicksUnchangedTests(StateTestCase):
    """The flags are information only."""

    def recommend(self):
        market_cache.reset()
        with patch.dict(recommender.UNIVERSES, {"nifty100": ["JSWENERGY", "LT", "TRENT"]}):
            scan = recommender.recommend("nifty100", min_signals=1, apply_market_bias=False,
                                         apply_event_filter=False, apply_concentration_check=False)
        for bucket in ("strong_buys", "buys", "sells", "strong_sells"):
            scan[bucket].sort(key=lambda r: r["ticker"])  # ties come back in thread order
        return scan

    def test_scan_is_identical_with_and_without_flags_and_downloads_no_accounts(self):
        before = self.recommend()
        self.assertGreater(len(before["strong_buys"]) + len(before["buys"]), 0)
        self.assertEqual(self.yahoo.fetched, [])
        red_flags.get_many(["JSWENERGY", "LT", "TRENT"])
        self.assertEqual(self.recommend(), before)

    def run_day(self, statements):
        with self.db.get_db() as conn:
            conn.execute("DELETE FROM paper_trades")
            conn.execute("DELETE FROM statement_cache")
        red_flags.reset()
        for s in ("JSWENERGY.NS", "LT.NS", "TRENT.NS"):
            self.yahoo.statements[s] = statements
        picks = [{"ticker": t, "direction": "BUY", "score": score, "confidence": "MEDIUM", "success_probability": 60,
                  "signals": [{"type": f"S{i}", "direction": "BULLISH", "value": "", "weight": 1.0} for i in range(3)]}
                 for t, score in (("JSWENERGY", 3.0), ("LT", 2.5), ("TRENT", 2.0))]
        with patch.object(recommender, "recommend", lambda **_: {"buys": picks}), \
             patch.object(simulation, "refresh_paper_trade_prices", lambda: {"updated": 0}):
            paper_runner.run_daily_paper_trades(max_trades=2)
        trades = sorted(self.db.list_paper_trades(), key=lambda t: t["ticker"])
        stored = [(t.pop("red_flags") or {}).get("status") for t in trades]
        kept = [{k: t[k] for k in ("ticker", "direction", "score", "signal", "entry_price", "quantity")} for t in trades]
        return kept, stored

    def test_the_daily_run_opens_the_same_trades_whatever_the_flags_say(self):
        flagged, stored = self.run_day(accounts())
        self.assertEqual([t["ticker"] for t in flagged], ["JSWENERGY", "LT"])
        self.assertEqual(stored, ["flagged", "flagged"])
        clear, stored = self.run_day(accounts(debt=100, interest=100))
        self.assertEqual(stored, ["clear", "clear"])
        unknown, stored = self.run_day(EMPTY)
        self.assertEqual(stored, ["unknown", "unknown"])
        self.assertEqual(flagged, clear)
        self.assertEqual(flagged, unknown)

    def test_accounts_are_only_downloaded_after_every_trade_is_open(self):
        open_counts = []
        real = red_flags.tag_paper_trade

        def spy(trade_id, ticker):
            open_counts.append(len(self.db.list_paper_trades()))
            real(trade_id, ticker)

        with patch.object(red_flags, "tag_paper_trade", spy):
            self.run_day(accounts())
        self.assertEqual(open_counts, [2, 2])


if __name__ == "__main__":
    unittest.main()
