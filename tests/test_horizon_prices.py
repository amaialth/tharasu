"""The N-th trading close after entry must come from real bars, not the calendar.

Regression guard: the calendar's 2026 holiday list was marked "approx" and was
wrong in both directions, so `_price_n_days_later` resolved the 5-day price onto
the wrong bar for 14 of 35 checked entry dates. That silently corrupts
pnl_5d_pct and every win rate the calibration loop reports.
"""

from datetime import date, timedelta

import pytest

from backend.simulation import _price_n_days_later
from tradingagents.utils.market_calendar import NSE_HOLIDAYS, is_trading_day


class _FakeTimestamp:
    """Minimal stand-in for pandas.Timestamp: the code under test calls .date()."""

    def __init__(self, day):
        self._day = day

    def date(self):
        return self._day


class _FakeHistory:
    """Stands in for the DataFrame yfinance returns."""

    def __init__(self, rows: dict):
        self._rows = rows  # date -> close
        self.index = [_FakeTimestamp(d) for d in sorted(rows)]

    @property
    def empty(self) -> bool:
        return not self._rows

    def __len__(self):
        return len(self._rows)

    # pandas exposes .loc as an attribute, so it must be a property: a method
    # would make `hist.loc[idx, "Close"]` raise TypeError instead of returning
    # a price, and the function under test swallows that as "no price".
    @property
    def loc(self):
        return _FakeLoc(self._rows)


class _FakeLoc:
    def __init__(self, rows: dict):
        self._rows = rows

    def __getitem__(self, key):
        idx, col = key
        return self._rows[idx._day][col]


class _FakeTicker:
    def __init__(self, rows: dict):
        self._rows = rows

    def history(self, start=None, end=None):
        return _FakeHistory(self._rows)


def _install(monkeypatch, rows: dict):
    import yfinance

    # yfinance is imported inside the function under test, so patch the module
    # attribute rather than a name on backend.simulation.
    monkeypatch.setattr(yfinance, "Ticker", lambda symbol: _FakeTicker(rows))


def test_horizon_price_skips_holidays_by_bar_count(monkeypatch):
    """A missing holiday in the calendar must not shift the target bar.

    Bars: Mon 5, Tue 6, (Wed 7 is a holiday with no bar), Thu 8, Fri 9.
    Entry is Monday. The 1st trading day after is Tuesday; the 3rd is Friday.
    """
    rows = {
        date(2026, 10, 5): {"Close": 100.0},
        date(2026, 10, 6): {"Close": 101.0},
        # 2026-10-07 missing: unscheduled closure the calendar cannot know about
        date(2026, 10, 8): {"Close": 102.0},
        date(2026, 10, 9): {"Close": 103.0},
    }
    _install(monkeypatch, rows)

    assert _price_n_days_later("TEST.NS", "2026-10-05", 1) == 101.0
    assert _price_n_days_later("TEST.NS", "2026-10-05", 2) == 102.0
    assert _price_n_days_later("TEST.NS", "2026-10-05", 3) == 103.0


def test_horizon_price_returns_none_when_not_enough_bars(monkeypatch):
    rows = {
        date(2026, 10, 5): {"Close": 100.0},
        date(2026, 10, 6): {"Close": 101.0},
    }
    _install(monkeypatch, rows)
    assert _price_n_days_later("TEST.NS", "2026-10-05", 5) is None


def test_horizon_price_ignores_entry_day_itself(monkeypatch):
    """Bar n means n trading days AFTER entry, not the entry close."""
    rows = {
        date(2026, 10, 5): {"Close": 100.0},
        date(2026, 10, 6): {"Close": 101.0},
    }
    _install(monkeypatch, rows)
    assert _price_n_days_later("TEST.NS", "2026-10-05", 1) == 101.0


@pytest.mark.parametrize(
    "holiday",
    [
        date(2026, 10, 20),  # Dussehra: was missing from the old 2026 list
        date(2026, 11, 10),  # Diwali Balipratipada: missing
        date(2026, 11, 24),  # Guru Nanak Jayanti: missing
        date(2026, 9, 14),   # Ganesh Chaturthi: missing
    ],
)
def test_2026_holiday_list_covers_dates_nse_did_not_trade(holiday):
    assert holiday in NSE_HOLIDAYS
    assert not is_trading_day(holiday)


@pytest.mark.parametrize("traded", [date(2026, 3, 30), date(2026, 11, 9)])
def test_2026_holiday_list_does_not_close_days_nse_traded(traded):
    """The old list marked these closed, but NSE traded on them."""
    assert traded not in NSE_HOLIDAYS
    assert is_trading_day(traded)


def test_next_trading_day_skips_weekend_and_holiday():
    from tradingagents.utils.market_calendar import next_trading_day

    # Fri 2026-11-06 -> Mon 2026-11-09 is a trading day, but Tue 11-10 is a holiday
    assert next_trading_day(date(2026, 11, 6)) == date(2026, 11, 9)
    assert next_trading_day(date(2026, 11, 9)) == date(2026, 11, 11)
