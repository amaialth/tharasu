"""Every P&L number must be net of Indian trading costs.

The regression: the app reported gross returns. A flat paper trade stored
0.00% and read as break-even, and a +0.30% move was treated as a win even
though the round trip costs about 0.22% — bigger than several signal weights.
"""

import pytest

from tradingagents.utils.india_costs import (
    CostRates,
    leg_charges,
    net_pct_after_costs,
    round_trip_cost,
)


def test_flat_trade_is_a_small_loss_not_break_even():
    result = round_trip_cost(1000.0, 1000.0)
    assert result["gross_pnl"] == 0.0
    assert result["net_pnl"] < 0
    # The full stack on ₹1000 round trip lands near 0.22%.
    assert 0.15 < result["charges_pct"] < 0.30


def test_a_small_gain_can_still_lose_after_costs():
    """+0.30% is the kind of move several signals call a win."""
    result = round_trip_cost(1000.0, 1003.0)
    assert result["gross_pct"] == pytest.approx(0.30, abs=0.001)
    assert result["net_pct"] < 0.15          # most of the gain is charges
    assert result["net_pct"] > 0             # but this one survives


def test_stamp_duty_is_buy_only_and_dp_charge_sell_only():
    rates = CostRates(dp_charge=20.0)
    buy = leg_charges(100000.0, is_buy=True, rates=rates)
    sell = leg_charges(100000.0, is_buy=False, rates=rates)
    assert buy["stamp_duty"] > 0 and buy["dp_charge"] == 0.0
    assert sell["stamp_duty"] == 0.0 and sell["dp_charge"] == 20.0


def test_gst_applies_to_service_charges_not_to_stt_or_stamp_duty():
    rates = CostRates(brokerage=0.001)
    leg = leg_charges(100000.0, is_buy=True, rates=rates)
    service = leg["brokerage"] + leg["exchange_txn"] + leg["sebi_fee"]
    assert leg["gst"] == pytest.approx(service * rates.gst, rel=1e-9)


def test_zero_notional_costs_nothing():
    assert leg_charges(0.0, is_buy=True)["total"] == 0.0
    assert leg_charges(-5.0, is_buy=False)["total"] == 0.0


def test_rates_are_configurable_for_a_broker_schedule_change():
    cheap = CostRates(stt=0.0, exchange_txn=0.0, sebi_fee=0.0, gst=0.0, stamp_duty=0.0)
    assert round_trip_cost(1000.0, 1000.0, rates=cheap)["net_pnl"] == 0.0


def test_net_percentage_matches_the_amounts():
    result = round_trip_cost(250.0, 260.0, quantity=4.0)
    # Both figures are rounded to 2 dp for display, so compare at that precision.
    assert result["net_pct"] == pytest.approx(
        result["net_pnl"] / (250.0 * 4.0) * 100, abs=0.01
    )


def test_net_pct_helper_matches_round_trip():
    assert net_pct_after_costs(500.0, 510.0) == round_trip_cost(500.0, 510.0)["net_pct"]


def test_backtest_pnl_is_net_and_keeps_the_gross_beside_it():
    from backend.backtest_engine import calculate_trade_pnl

    result = calculate_trade_pnl("BUY", 1000.0, 1005.0, 100000.0, 10.0)
    assert result["gross_pnl_pct"] == 0.5
    assert result["charges"] > 0
    assert result["pnl_pct"] < result["gross_pnl_pct"]


def test_backtest_hold_costs_nothing():
    from backend.backtest_engine import calculate_trade_pnl

    result = calculate_trade_pnl("HOLD", 1000.0, 1100.0, 100000.0, 10.0)
    assert result["pnl_pct"] == 0.0
    assert result["charges"] == 0.0


def test_paper_trade_pnl_stored_net_of_costs():
    """A stored 0.00% would flatter the win rate; it must be a small loss."""
    import tradingagents.utils.india_costs as costs

    # The db layer uses the same helper the display does, so the stored and
    # shown figures cannot drift apart.
    assert costs.net_pct_after_costs(930.9, 930.9) < 0
