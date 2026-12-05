"""End-to-end tests 21-40: confirmed holdings -> research -> actions -> quantities -> audit -> restructuring."""
import copy
import math

import pytest

from pia.doctor.actions import (ACCUMULATE, AVERAGING, EXIT, HOLD, RESEARCH, STRONG_HOLD, TRIM, WATCHLIST)
from pia.doctor.run import run_doctor
from pia.engines import sizing
from pia.models import InstrumentType, InvestorProfile

from .conftest import QUALITY, H, action_for, company, grow

ADDS = (ACCUMULATE, AVERAGING)
DECLINING = dict(revenue=[9000, 9500, 9900, 10100, 10000, 9200, 8300, 7400],
                 margin=[0.18, 0.18, 0.17, 0.16, 0.15, 0.11, 0.08, 0.05],
                 debt=[6000, 6200, 6500, 7000, 7600, 8800, 10500, 12500],
                 equity=[9000, 9300, 9500, 9600, 9600, 9300, 8800, 8000],
                 cfo_ratio=[1.2, 1.1, 1.0, 1.0, 0.9, 0.7, 0.4, -0.3], pat_ratio=0.6, shares=200)
CYCLICAL = dict(revenue=[10000, 11000, 12300, 13500, 14800, 16300, 17900, 17000],
                margin=[0.20, 0.21, 0.20, 0.21, 0.22, 0.21, 0.22, 0.175], debt=[1000] * 8, cfo_ratio=1.1, pat_ratio=0.7,
                val={"sector_median_pe": 14, "own_5y_median_pe": 16})


def P(**kw):
    base = dict(age=35, horizon_years=10, risk_tolerance="moderate", monthly_income=200000, monthly_expenses=110000,
                emergency_fund_months=6, monthly_investment=0, available_cash=100000, max_position_pct=10)
    base.update(kw)
    return InvestorProfile(**base)


def run(universe, holdings, profile=None, debt=900000, **kw):
    return run_doctor(holdings, profile or P(), other_assets={"debt": debt} if debt else {}, **universe.kwargs(), **kw)


def fair_mid(r, sym):
    return next(p for p in r["positions"] if p["symbol"] == sym)["research"]["fair_value"]["fair_mid"]


# 21
def test_21_no_averaging_into_expensive_quality_company(universe):
    universe.add(company("QEXP", **QUALITY), price=1000.0)
    r = run(universe, [H("QEXP", 50, 1200.0)])       # in loss, but expensive vs indicative value
    a = action_for(r, "QEXP")
    assert a["classification"] not in ADDS
    assert not (a["quantity"] and a["quantity"]["direction"] == "buy")
    assert r["positions"][0]["research"]["fair_value"]["mos"] < 0


# 22
def test_22_no_averaging_into_deteriorating_company(universe):
    universe.add(company("DECL", **DECLINING), price=20.0)
    r = run(universe, [H("DECL", 1000, 70.0)])       # deep loss and "cheap"
    a = action_for(r, "DECL")
    assert a["classification"] == EXIT
    assert "thesis_broken" in a["reason_codes"]
    assert a["quantity"]["direction"] == "sell"


# 23
def test_23_trim_overweight_stock_exact_quantity(universe):
    universe.add(company("QOVER", **QUALITY), price=743.0)
    r = run(universe, [H("QOVER", 400, 600.0)], debt=703000)
    a = action_for(r, "QOVER")
    total = 400 * 743 + 703000 + 100000
    expected = math.ceil((400 * 743 - 0.10 * total) / 743)
    assert a["classification"] == TRIM and "concentration" in a["reason_codes"]
    assert a["quantity"]["suggested_qty"] == expected and a["quantity"]["remaining_qty"] == 400 - expected
    assert a["quantity"]["post_weight"] <= 0.10
    assert a["audit"]["verdict"] == "approved"


# 24
def test_24_exit_when_thesis_invalidated(universe):
    universe.add(company("BRKN", **DECLINING), price=45.0)
    r = run(universe, [H("BRKN", 900, 30.0)])        # in PROFIT, still an exit candidate on fundamentals
    a = action_for(r, "BRKN")
    assert a["classification"] == EXIT and a["urgency"]
    assert a["quantity"]["suggested_qty"] == 900 and a["quantity"]["remaining_qty"] == 0
    assert {t["strategy"] for t in a["tax"]} >= {"full_exit", "hold"}


# 25
def test_25_hold_temporarily_declining_quality_business(universe):
    universe.add(company("CYCL", **CYCLICAL), price=410.0)
    r = run(universe, [H("CYCL", 70, 500.0)])
    a = action_for(r, "CYCL")
    assert a["classification"] == HOLD and "temporary_weakness" in a["reason_codes"]
    assert a["quantity"] is None


# 26
def test_26_avoid_unnecessary_exit_due_to_tax(universe):
    universe.add(company("QTAX", **QUALITY), price=743.0)
    prof = P(monthly_investment=50000, available_cash=0)
    r = run(universe, [H("QTAX", 200, 100.0)], profile=prof)   # huge unrealised gain, dates unknown
    a = action_for(r, "QTAX")
    assert a["classification"] == HOLD
    assert "rebalance_with_new_money" in a["reason_codes"]
    assert a["audit"]["verdict"] == "modified" and a["quantity"] is None


# 27
def test_27_mutual_fund_overlap_detected(universe):
    universe.add(company("QA", **QUALITY), price=743.0)
    universe.add_fund("FUNDA", "Alpha Flexi Fund", [("QA", 0.20, "S"), ("X1", 0.20, "S"), ("X2", 0.15, "S")])
    universe.add_fund("FUNDB", "Beta Large Fund", [("QA", 0.18, "S"), ("X1", 0.22, "S"), ("X2", 0.15, "S")])
    r = run(universe, [H("QA", 50, 600.0), H("FUNDA", 1000, 90.0, InstrumentType.MUTUAL_FUND),
                       H("FUNDB", 1000, 90.0, InstrumentType.MUTUAL_FUND)])
    ov = r["lookthrough"]["fund_overlap"][0]
    assert ov["overlap_pct"] == pytest.approx(53.0)
    assert action_for(r, "FUNDA")["classification"] == WATCHLIST
    qa = next(e for e in r["lookthrough"]["exposures"] if e["symbol"] == "QA")
    assert qa["overlap"] and qa["direct"] > 0 and qa["via_funds"] > 0
    assert r["lookthrough"]["disclosures"][0]["as_of"] == "2026-10-31"


# 28
def test_28_sector_concentration_detected_and_blocks_adding(universe):
    for s in ("BKA", "BKB", "BKC"):
        universe.add(company(s, **QUALITY, sector="Private Banks"), price=600.0)
    prof = P(max_position_pct=20)
    r = run(universe, [H("BKA", 220, 700.0), H("BKB", 220, 700.0), H("BKC", 220, 700.0)], profile=prof, debt=150000)
    assert any("Private Banks sector" in b for b in r["concentration"]["breaches"])
    for s in ("BKA", "BKB", "BKC"):
        a = action_for(r, s)
        assert not (a["quantity"] and a["quantity"]["direction"] == "buy")


# 29
def test_29_exact_exit_quantity_matches_worked_example():
    q = sizing.trim_to_target(current_qty=100, price=650, portfolio_value=455000, target_weight=0.10, verified=True)
    assert (q.suggested_qty, q.remaining_qty, q.amount) == (30, 70, 19500.0)
    assert q.steps[-1] == "Remaining = 100 - 30 = 70"


# 30
def test_30_weighted_average_after_averaging(universe):
    universe.add(company("QCHEAP", **QUALITY), price=600.0)
    r = run(universe, [H("QCHEAP", 50, 700.0)])       # below cost AND below indicative value
    a = action_for(r, "QCHEAP")
    assert a["classification"] == AVERAGING
    assert a["averaging"]["verdict"] in ("Potentially suitable", "Suitable for further research")
    q = a["quantity"]
    assert q["direction"] == "buy" and q["suggested_qty"] > 0
    assert q["new_avg_price"] == pytest.approx((50 * 700 + q["suggested_qty"] * 600) / (50 + q["suggested_qty"]), abs=0.01)
    assert q["post_weight"] <= 0.10 + 1e-9 and q["amount"] <= 100000
    assert any("NOT the reason" in x for x in a["reasons"])


# 31
def test_31_insufficient_risk_capacity_blocks_adding(universe):
    universe.add(company("QRISK", **QUALITY), price=600.0)
    prof = P(horizon_years=2, emergency_fund_months=1, risk_tolerance="aggressive", monthly_expenses=190000)
    # equity (30%) already above the 25% ceiling for a short-horizon, low-capacity investor
    r = run(universe, [H("QRISK", 50, 650.0), H("NOFILE", 1000, 100.0, ltp=100.0)], profile=prof, debt=200000)
    assert r["risk_profile"]["governing"] == "low"
    assert any("capacity governs" in x for x in r["risk_profile"]["reasons"])
    a = action_for(r, "QRISK")
    assert a["classification"] not in ADDS
    failed = [c["question"] for c in a["averaging"]["checks"] if c["result"] == "fail"]
    assert any("risk capacity" in f for f in failed)


# 32
def test_32_insufficient_cash(universe):
    universe.add(company("QCASH", **QUALITY), price=600.0)
    r = run(universe, [H("QCASH", 50, 650.0)], profile=P(available_cash=0))
    a = action_for(r, "QCASH")
    assert a["quantity"] is None or a["quantity"]["suggested_qty"] == 0
    assert any(c["question"] == "Is there cash available?" and c["result"] == "fail" for c in a["averaging"]["checks"])


# 33
def test_33_missing_purchase_dates_make_tax_incomplete(universe):
    universe.add(company("QDATE", **QUALITY), price=743.0)
    r = run(universe, [H("QDATE", 400, 600.0)], debt=703000)
    a = action_for(r, "QDATE")
    partial = next(t for t in a["tax"] if t["strategy"] == "partial_exit")
    assert partial["tax_complete"] is False
    assert any("dates missing" in n for n in partial["tax_detail"]["notes"])


# 34
def test_34_corporate_action_detected_quantities_provisional(universe):
    universe.add(company("SPLT", **DECLINING), price=45.0)
    h = H("SPLT", 900, 200.0, ltp=225.0)   # screenshot price ~5x market: unadjusted split
    r = run(universe, [h])
    pos = r["positions"][0]
    assert any("split or bonus" in n for n in pos["price_notes"]) and not pos["price_validated"]
    a = action_for(r, "SPLT")
    assert a["quantity"] is None and a["provisional"]


# 35
def test_35_illiquid_stock_not_added(universe):
    universe.add(company("ILLQ", **QUALITY, mcap=900), price=600.0, turnover=2e6)
    r = run(universe, [H("ILLQ", 20, 650.0)])
    a = action_for(r, "ILLQ")
    assert a["classification"] not in ADDS and "illiquid" in a["reason_codes"]
    assert any("Illiquid" in x for x in a["reasons"])


# 36
def test_36_market_data_provider_failure(universe):
    universe.add(company("QFAIL", **QUALITY), price=743.0)

    class Broken:
        name = "broken-feed"

        def quote(self, symbol):
            raise ConnectionError("timeout")

    kw = universe.kwargs()
    manual = kw["price_providers"][0]
    kw["price_providers"] = [Broken(), manual]
    r = run_doctor([H("QFAIL", 400, 600.0)], P(), other_assets={"debt": 703000}, **kw)
    pos = r["positions"][0]
    assert pos["price"] == 743.0 and any("broken-feed" in n for n in pos["price_notes"])
    kw["price_providers"] = [Broken()]
    r2 = run_doctor([H("QFAIL", 400, 600.0)], P(), other_assets={"debt": 703000}, **kw)
    p2, a2 = r2["positions"][0], r2["actions"][0]
    assert p2["price"] is None and not p2["price_validated"]
    assert a2["quantity"] is None


# 37
def test_37_stale_financial_information(universe):
    universe.add(company("QOLD", **QUALITY, as_of="2023-06-30"), price=743.0)
    universe.add(company("QNEW", **QUALITY), price=743.0)
    r = run(universe, [H("QOLD", 10, 700.0), H("QNEW", 10, 700.0)])
    dc = {p["symbol"]: p["research"]["opinions"]["data_confidence"] for p in r["positions"]}
    assert dc["QOLD"]["score"] < dc["QNEW"]["score"]
    assert any("days old" in w for w in dc["QOLD"]["warnings"])


# 38
def test_38_contradictory_research_agents(universe):
    universe.add(company("QPRICY", **QUALITY), price=2400.0)
    r = run(universe, [H("QPRICY", 10, 2000.0)])
    res = r["positions"][0]["research"]
    assert any("quality business but the price looks expensive" in c for c in res["contradictions"])
    a = action_for(r, "QPRICY")
    assert a["classification"] not in ADDS
    assert any(x.startswith("Analyst disagreement") for x in a["reasons"])


# 39
def test_39_insufficient_fundamental_data(universe):
    thin = company("THIN", revenue=[900], margin=0.1)
    thin["annual"] = [{"fy": "FY2026", "revenue": 900, "pat": 60, "equity": 700, "shares": 10}]
    thin["governance"], thin["valuation"] = {}, {}
    universe.add(thin, price=250.0)
    r = run(universe, [H("THIN", 40, 200.0), H("NOFILE", 10, 100.0, ltp=120.0)])
    for s in ("THIN", "NOFILE"):
        a = action_for(r, s)
        assert a["classification"] == RESEARCH and a["quantity"] is None


# 40
def test_40_auditor_rejects_action_failing_calculation_check(universe, monkeypatch):
    universe.add(company("QBAD", **QUALITY), price=743.0)
    real = sizing.trim_to_target

    def tampered(**kw):
        q = real(**kw)
        q.suggested_qty += 5          # an engine bug the auditor must catch
        q.remaining_qty -= 5
        return q

    monkeypatch.setattr("pia.doctor.actions.sizing.trim_to_target", tampered)
    r = run(universe, [H("QBAD", 400, 600.0)], debt=703000)
    a = action_for(r, "QBAD")
    assert a["audit"]["verdict"] == "rejected"
    assert any("Quantity check failed" in n for n in a["audit"]["notes"])
    assert a["classification"] == RESEARCH and a["quantity"] is None


# ---------------------------------------------------------------- final principles

@pytest.mark.parametrize("avg", [300.0, 743.0, 1500.0])
def test_purchase_price_does_not_change_the_business_view(universe, avg):
    universe.add(company("QSAME", **QUALITY), price=743.0)
    r = run(universe, [H("QSAME", 50, avg)])
    a = action_for(r, "QSAME")
    assert a["classification"] in (HOLD, STRONG_HOLD)          # same verdict in profit, at cost, and in loss
    assert r["positions"][0]["research"]["scores"]["valuation"] == pytest.approx(
        run(universe, [H("QSAME", 50, 999.0)])["positions"][0]["research"]["scores"]["valuation"])


def test_profit_alone_never_triggers_sale(universe):
    universe.add(company("QWIN", **QUALITY), price=743.0)
    r = run(universe, [H("QWIN", 50, 50.0)])                   # +1,386% gain
    assert action_for(r, "QWIN")["classification"] in (HOLD, STRONG_HOLD)


def test_unverified_holdings_never_get_exact_quantities(universe):
    universe.add(company("QUNV", **QUALITY), price=743.0)
    r = run(universe, [H("QUNV", 400, 600.0, verified=False)], debt=703000)
    a = action_for(r, "QUNV")
    assert a["classification"] == TRIM and a["quantity"] is None and a["provisional"]


def test_restructuring_compares_current_and_proposed(universe):
    universe.add(company("QR1", **QUALITY), price=743.0)
    universe.add(company("DR1", **DECLINING), price=45.0)
    r = run(universe, [H("QR1", 400, 600.0), H("DR1", 900, 30.0)], debt=0, profile=P(available_cash=0))
    x = r["restructuring"]
    assert x["current"]["asset_allocation"]["equity"] > x["proposed"]["asset_allocation"]["equity"]
    assert x["proposed"]["largest_weight"] < x["current"]["largest_weight"]
    assert any(g["asset_class"] == "debt" for g in x["missing_or_underweight_assets"])
    assert x["cash"]["after"] > x["cash"]["before"]
    assert "Nothing has been bought or sold" in x["notes"][0]


def test_report_never_based_on_pnl(universe):
    universe.add(company("QP", **QUALITY), price=743.0)
    r1 = run(universe, [H("QP", 50, 100.0)])
    r2 = run(universe, [H("QP", 50, 5000.0)])
    h1 = {k: v["score"] for k, v in r1["summary"]["health"].items()}
    h2 = {k: v["score"] for k, v in r2["summary"]["health"].items()}
    assert h1 == h2 and r1["summary"]["unrealised_pnl"] != r2["summary"]["unrealised_pnl"]
