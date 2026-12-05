"""Unit tests: quantity engine, tax rules, transaction costs, corporate actions."""
from datetime import date

import pytest

from pia.engines import sizing
from pia.engines.corporate_actions import apply_bonus, apply_bonus_tax_lots, apply_split, detect_unadjusted
from pia.engines.tax import (compare_exit_strategies, estimate_sale_tax, fifo_match, rules_for,
                             transaction_costs)
from pia.models import Holding, InstrumentType, Lot


def test_trim_to_target_exact():
    # 100 sh @ 650 = 65,000 in a 2,00,000 portfolio, target 10% = 20,000 -> excess 45,000 -> ceil(69.23) = 70
    q = sizing.trim_to_target(current_qty=100, price=650, portfolio_value=200000, target_weight=0.10, verified=True)
    assert q.suggested_qty == 70 and q.remaining_qty == 30 and q.amount == 45500
    assert q.post_weight == pytest.approx(30 * 650 / 200000)
    assert q.post_weight <= 0.10


def test_trim_none_needed():
    q = sizing.trim_to_target(current_qty=10, price=100, portfolio_value=100000, target_weight=0.10, verified=True)
    assert q.suggested_qty == 0 and q.direction == "none"


def test_quantities_refuse_unverified_inputs():
    with pytest.raises(sizing.UnverifiedInput):
        sizing.trim_to_target(current_qty=10, price=100, portfolio_value=1000, target_weight=0.1, verified=False)
    with pytest.raises(sizing.UnverifiedInput):
        sizing.full_exit(current_qty=10, price=None, portfolio_value=1000, verified=True)


def test_averaging_quantity_and_new_average():
    # 100 @ 500 avg, price 400, PV 1,00,000, cap 10%: room = (10,000 - 40,000)/... < 0 -> no room
    q = sizing.averaging_quantity(current_qty=100, current_avg=500, price=400, portfolio_value=100000,
                                  max_weight=0.10, available_cash=50000, verified=True)
    assert q.suggested_qty == 0
    # PV 10,00,000: value 40,000 (4%); cap 10% -> q <= (100,000-40,000)/(400*0.9)=166.67; cash 20,000 -> 50
    q = sizing.averaging_quantity(current_qty=100, current_avg=500, price=400, portfolio_value=1000000,
                                  max_weight=0.10, available_cash=20000, verified=True)
    assert q.suggested_qty == 50
    assert q.new_avg_price == pytest.approx((100 * 500 + 50 * 400) / 150)  # 466.67
    assert q.remaining_qty == 150 and q.amount == 20000
    assert sizing.new_average_price(100, 500, 50, 400) == pytest.approx(466.6667, abs=1e-4)


def test_fractional_units_only_for_funds():
    q = sizing.trim_to_target(current_qty=100.5, price=10, portfolio_value=5000, target_weight=0.1, verified=True,
                              instrument=InstrumentType.MUTUAL_FUND)
    assert q.suggested_qty == pytest.approx(50.5, abs=0.001)


def test_default_cap_depends_on_investor():
    assert sizing.default_max_position("low", 20) < sizing.default_max_position("high", 20)
    assert sizing.default_max_position("medium", 20, small_cap=True) < sizing.default_max_position("medium", 20)


def test_tax_rule_versions_by_sale_date():
    assert rules_for(date(2024, 7, 22)).equity_stcg_rate == 0.15
    assert rules_for(date(2024, 7, 23)).equity_stcg_rate == 0.20
    assert rules_for(date(2026, 12, 5)).equity_ltcg_exemption == 125000


def test_equity_ltcg_with_exemption_and_cess():
    lots = [Lot(100, 1000, date(2023, 1, 10))]
    t = estimate_sale_tax(instrument=InstrumentType.EQUITY, sell_qty=100, sell_price=3500, sale_date=date(2026, 12, 5),
                          avg_price=1000, lots=lots)
    # gain 2,50,000 LT; exempt 1,25,000; 12.5% of 1,25,000 = 15,625; +4% cess = 16,250
    assert t.complete and t.ltcg == 250000 and t.tax == pytest.approx(16250)


def test_equity_stcg():
    t = estimate_sale_tax(instrument=InstrumentType.EQUITY, sell_qty=10, sell_price=1200, sale_date=date(2026, 12, 5),
                          avg_price=1000, lots=[Lot(10, 1000, date(2026, 6, 1))])
    assert t.stcg == 2000 and t.tax == pytest.approx(2000 * 0.20 * 1.04)


def test_exactly_twelve_months_is_short_term():
    t = estimate_sale_tax(instrument=InstrumentType.EQUITY, sell_qty=1, sell_price=200, sale_date=date(2026, 6, 1),
                          avg_price=100, lots=[Lot(1, 100, date(2025, 6, 1))])
    assert t.lots[0].term == "short"   # 365 days is not "more than 12 months"


def test_fifo_lot_matching():
    lots = [Lot(10, 300, date(2026, 1, 1)), Lot(10, 100, date(2024, 1, 1))]
    m = fifo_match(lots, 15)
    assert [(l.price, q) for l, q in m] == [(100, 10), (300, 5)]


def test_missing_dates_marks_incomplete():
    t = estimate_sale_tax(instrument=InstrumentType.EQUITY, sell_qty=10, sell_price=200, sale_date=date(2026, 12, 5),
                          avg_price=100, lots=None)
    assert not t.complete and t.unknown_term_gain == 1000
    assert any("dates missing" in n for n in t.notes)


def test_loss_has_no_tax():
    t = estimate_sale_tax(instrument=InstrumentType.EQUITY, sell_qty=10, sell_price=50, sale_date=date(2026, 12, 5),
                          avg_price=100, lots=[Lot(10, 100, date(2025, 1, 1))])
    assert t.tax == 0


def test_debt_fund_taxed_at_slab():
    t = estimate_sale_tax(instrument=InstrumentType.MUTUAL_FUND, sell_qty=100, sell_price=20, sale_date=date(2026, 12, 5),
                          avg_price=10, lots=[Lot(100, 10, date(2023, 6, 1))], slab_rate=0.30, debt_fund=True)
    assert t.tax == pytest.approx(1000 * 0.30 * 1.04)


def test_transaction_costs_itemised():
    c = transaction_costs("buy", 100000)
    assert c["items"]["stt"] == 100.0 and c["items"]["stamp_duty"] == 15.0
    s = transaction_costs("sell", 100000)
    assert "stamp_duty" not in s["items"] and s["items"]["dp_charge"] > 0
    e = transaction_costs("buy", 100000, InstrumentType.ETF)
    assert "stt" not in e["items"]
    with pytest.raises(ValueError):
        transaction_costs("short", 1)


def test_compare_exit_strategies_has_all_options():
    out = compare_exit_strategies(instrument=InstrumentType.EQUITY, quantity=100, price=500, avg_price=300,
                                  lots=[Lot(100, 300, date(2026, 3, 1))], sale_date=date(2026, 12, 5), reduce_qty=30)
    names = [o["strategy"] for o in out]
    assert names == ["full_exit", "partial_exit", "gradual_3_tranches", "hold"]
    gradual = out[2]
    partial = out[1]
    # waiting moves some lots past 12 months -> lower tax than selling all 30 now
    assert gradual["estimated_tax"] < partial["estimated_tax"]


def test_split_and_bonus_keep_invested_amount():
    h = Holding("X", "X", 100, 500.0, ltp=600.0)
    inv = h.invested
    apply_split(h, 10, 2)
    assert h.quantity == 500 and h.avg_price == 100 and h.invested == inv
    h2 = Holding("Y", "Y", 100, 300.0)
    apply_bonus(h2, 1, 1)
    assert h2.quantity == 200 and h2.avg_price == 150 and h2.invested == 30000
    lots = apply_bonus_tax_lots([Lot(100, 300, date(2024, 1, 1))], 1, 1, date(2026, 1, 1))
    assert lots[1].quantity == 100 and lots[1].price == 0.0


def test_detect_unadjusted_upload():
    assert "split" in detect_unadjusted(1000, 200)
    assert detect_unadjusted(1000, 990) is None
