"""News impact levels. Headlines are real ones from the app's feeds, or modelled on them."""

import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from backend.news_impact import add_impact, classify

NOW = datetime(2026, 12, 22, 4, 0, tzinfo=timezone.utc)
FRESH = "2026-12-21 21:00"


def level(title, published=FRESH, outlet=True, summary=""):
    return classify(title, summary, published, now=NOW, indian_outlet=outlet)


class HighImpact(unittest.TestCase):
    def test_events_that_move_the_market_or_one_company(self):
        for title, reason in [
            ("Nifty Bank plunges 1,000 points in its biggest 1-day fall in a month; PSU banks lead losses", "Sharp market move"),
            ("RBI cuts repo rate by 25 bps, keeps stance neutral", "RBI decision"),
            ("Fed holds rates steady, signals two cuts in 2027", "Fed decision"),
            ("SEBI bars promoter of XYZ Ltd from securities market", "Regulator action"),
            ("Infosys CEO resigns after nine years", "Top management exit"),
            ("Reliance to acquire 51% stake in green energy firm", "Takeover or merger"),
            ("US imposes 25% tariff on goods from India", "Trade tariffs on India"),
            ("Yes Bank shares tank 14% after fraud disclosure", "Fraud or default"),
        ]:
            with self.subTest(title=title):
                self.assertEqual(level(title), {"level": "high", "reason": reason})

    def test_small_company_the_stock_list_does_not_know(self):
        title = "Narayana Hrudayalaya share price tanks 13% on top-level exit; time to buy the dip or stay away?"
        self.assertEqual(level(title)["level"], "high")


class MediumImpact(unittest.TestCase):
    def test_company_and_economy_news(self):
        for title, reason in [
            ("Tata Consumer Q4 net profit falls 19% to Rs 217 cr, firm declares dividend", "Company results"),
            ("Juniper Green Energy, Tata Power sign PPA for 85 MW hybrid project", "Order or deal"),
            ("Sudarshan Chemical shares in focus as board considers bonus issue; shares rebound over 50% from March lows", "Payout or share change"),
            ("Sensex settles 377 pts lower post CAS, Nifty below 25,600", "Market move"),
        ]:
            with self.subTest(title=title):
                self.assertEqual(level(title), {"level": "medium", "reason": reason})


class LowImpact(unittest.TestCase):
    def test_lists_tips_forecasts_and_foreign_stories(self):
        for title in [
            "Stocks to buy in 2027: HDFC Bank, Nestle, and 4 others with up to 36% upside potential. Own any?",
            "5 penny stocks plunge up to 66% in the last 1 year",
            "Patanjali Foods among 7 stocks that hit 52-week low and slipped up to 24% in a month",
            "Nifty prediction for tomorrow: Can index crash to 25,000? Experts warn of deeper correction",
            "Anthropic shares turn volatile ahead of Nasdaq 100 inclusion, fall 12% in premarket",
            "Australian Stock Market Today: ASX Futures Edge Up On Hawkish Fed Rate Expectations",
            "",
        ]:
            with self.subTest(title=title):
                self.assertEqual(level(title)["level"], "low")

    def test_foreign_company_from_a_search_is_low(self):
        self.assertEqual(level("Acme Robotics CEO resigns", outlet=False)["level"], "low")


class Age(unittest.TestCase):
    def test_old_news_is_never_badged(self):
        self.assertEqual(level("RBI cuts repo rate by 25 bps", published="2016-10-05 09:29"), {"level": "low", "reason": "Old news"})

    def test_undated_news_cannot_be_high(self):
        self.assertEqual(level("RBI cuts repo rate by 25 bps", published="")["level"], "medium")


class Route(unittest.TestCase):
    def test_every_article_keeps_its_fields_and_gains_an_impact(self):
        article = {"title": "Hello", "summary": "", "published_at": "", "source_type": "rss", "url": "u"}
        self.assertEqual(add_impact([article]), [{**article, "impact": {"level": "low", "reason": ""}}])

    def test_yahoo_epoch_dates_are_read(self):
        from backend import news_sources
        item = {"title": "T", "publisher": "P", "link": "https://e.com", "providerPublishTime": 1797890400}
        with patch.object(news_sources.yf, "Search") as search:
            search.return_value.news = [item]
            got = news_sources._fetch_yf_news_for_query("q")
        self.assertEqual(got[0]["published_at"], datetime.fromtimestamp(1797890400, timezone.utc).strftime("%Y-%m-%d %H:%M"))


if __name__ == "__main__":
    unittest.main()
