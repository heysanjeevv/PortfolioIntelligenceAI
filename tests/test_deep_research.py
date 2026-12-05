"""Forensic checks, reverse DCF, scenarios, sector scorecards, kill criteria, Screener import and the pick journal.
No network and no Claude usage."""
from datetime import date
from pathlib import Path

import pytest

from pia.research import deep
from pia.research.analysts import compute_metrics
from pia.research.data import Fundamentals

FIX = Path(__file__).parent / "fixtures"


def _f(annual, template="industrial", sector="IT Services", gov=None, kpis=None):
    return Fundamentals(symbol="X", name="X Ltd", sector=sector, template=template, market_cap_cr=10000, annual=annual,
                        governance=gov or {"promoter_holding_pct": 50, "promoter_holding_pct_1y_ago": 50,
                                           "promoter_pledge_pct": 0}, valuation={}, sources=[], as_of=date(2026, 12, 1),
                        sector_kpis=kpis or {})


def _clean(i, **over):
    rev = 1000 * 1.12 ** i
    r = {"fy": f"FY{2022 + i}", "revenue": rev, "ebit": 0.22 * rev, "pat": 0.16 * rev, "cfo": 0.17 * rev,
         "capex": 0.04 * rev, "debt": 50, "equity": 800 + 120 * i, "interest": 5, "shares": 10,
         "total_assets": 1200 + 150 * i, "current_assets": 600 + 80 * i, "current_liabilities": 250 + 20 * i,
         "reserves": 790 + 120 * i, "receivables": 0.15 * rev, "inventory": 0.08 * rev, "cash": 100,
         "net_fixed_assets": 400 + 50 * i, "depreciation": 0.03 * rev, "other_income": 0.01 * rev,
         "cogs": 0.55 * rev, "contingent_liabilities": 40}
    r.update(over)
    return r


def test_forensic_clean_company_passes():
    f = _f([_clean(i) for i in range(5)])
    fz = deep.forensic(f)
    assert fz["score"] is not None and fz["score"] >= 75 and not fz["red_flags"]
    assert {"altman_z", "piotroski", "beneish_m"} <= set(fz["models"])
    assert fz["models"]["altman_z"]["zone"] == "safe"


def test_forensic_flags_paper_profits():
    rows = [_clean(i) for i in range(5)]
    rows[-1].update(cfo=0.02 * rows[-1]["revenue"], receivables=0.40 * rows[-1]["revenue"], other_income=0.12 * rows[-1]["revenue"])
    fz = deep.forensic(_f(rows))
    assert {"Profit backed by cash", "Money owed by customers", "Other income"} <= set(fz["red_flags"])
    assert fz["score"] < 50


def test_forensic_reports_missing_inputs_instead_of_guessing():
    rows = [{k: v for k, v in _clean(i).items() if k in ("fy", "revenue", "ebit", "pat", "cfo", "capex", "debt", "equity", "shares")}
            for i in range(5)]
    fz = deep.forensic(_f(rows))
    assert fz["score"] is None and "receivables" in fz["missing"] and not fz["models"]


def test_reverse_dcf_and_scenarios_ordered():
    f = _f([_clean(i) for i in range(5)])
    m = compute_metrics(f)
    rd = deep.reverse_dcf(f, m, price=400)
    assert rd["implied"] is not None and -0.2 <= rd["implied"] <= 0.6
    cheap, dear = deep.reverse_dcf(f, m, price=200), deep.reverse_dcf(f, m, price=600)
    assert cheap["implied"] < rd["implied"] < dear["implied"]
    beyond = deep.reverse_dcf(f, m, price=5000)       # no growth rate can explain this price
    assert beyond["implied"] is None and "No growth rate" in beyond["text"]
    sc = deep.scenarios(f, m, price=400)
    assert sc["bear"]["value"] <= sc["base"]["value"] <= sc["bull"]["value"]
    assert abs(sc["weighted"] - (0.25 * sc["bear"]["value"] + 0.5 * sc["base"]["value"] + 0.25 * sc["bull"]["value"])) < 1e-6


def test_low_return_business_gets_no_credit_for_growth():
    rows = [_clean(i, ebit=0.05 * 1000 * 1.12 ** i, debt=2000) for i in range(5)]
    f = _f(rows)
    rd = deep.reverse_dcf(f, compute_metrics(f), price=400)
    assert rd["implied"] is None and "not above" in rd["text"]
    sc = deep.scenarios(f, compute_metrics(f), price=400)
    assert sc["bear"]["value"] <= sc["base"]["value"] <= sc["bull"]["value"]


def test_lender_reverse_dcf_uses_roe():
    rows = [{"fy": f"FY{2022 + i}", "revenue": 500, "pat": 120 + 5 * i, "equity": 800 + 50 * i, "shares": 10,
             "total_assets": 9000, "gnpa_pct": 1.8, "car_pct": 17, "nim_pct": 3.6} for i in range(5)]
    f = _f(rows, template="bank", sector="Private Bank", kpis={"casa_pct": 42, "credit_cost_pct": 0.6})
    m = compute_metrics(f)
    rd = deep.reverse_dcf(f, m, price=200)
    assert rd["kind"] == "roe" and rd["implied"] > 0
    ss = deep.sector_scorecard(f, m)
    assert ss["sector"] == "bank" and any(i["label"].startswith("Low-cost deposits") for i in ss["items"])


def test_sector_norms_differ():
    rows = [_clean(i, ebit=0.12 * 1000 * 1.12 ** i) for i in range(5)]
    it, power = _f(rows, sector="IT Services"), _f(rows, sector="Power")
    m = compute_metrics(it)
    s_it, s_pw = deep.sector_scorecard(it, m), deep.sector_scorecard(power, m)
    assert s_it["sector"] == "it" and s_pw["sector"] == "power"
    assert s_pw["score"] > s_it["score"]          # 12% margin is poor for IT, fine for a utility... ROCE norms too


def test_kill_criteria_breach():
    rows = [_clean(i) for i in range(5)]
    f = _f(rows)
    m = compute_metrics(f)
    crit = deep.kill_criteria(f, m, deep.forensic(f))
    assert deep.evaluate_kill(crit, deep.current_values(f, m))["status"] == "intact"
    worse = [dict(r) for r in rows]
    worse[-1].update(ebit=0.05 * worse[-1]["revenue"], revenue=worse[-2]["revenue"] * 0.85)
    f2 = _f(worse, gov={"promoter_holding_pct": 40, "promoter_holding_pct_1y_ago": 50, "promoter_pledge_pct": 20})
    ev = deep.evaluate_kill(crit, deep.current_values(f2, compute_metrics(f2)))
    assert ev["status"] == "broken" and ev["breached"] >= 3


def test_screener_import(tmp_path):
    from pia.research.screener_import import import_screener, parse_rows, read_file
    data = (FIX / "screener_sample.xlsx").read_bytes()
    p = parse_rows(read_file(data))
    assert p["name"] == "Sample Industries Ltd" and len(p["annual"]) == 10
    last = p["annual"][-1]
    assert last["fy"] == "FY2026" and last["shares"] == 100 and last["equity"] == 100 + 2000 + 400 * 9
    assert abs(last["ebit"] - (last["revenue"] * 0.2 + 30)) < 0.05
    assert "capex" not in p["annual"][0] and p["annual"][1]["capex"] > 0
    out = import_screener("SAMPLE", data, store_dir=tmp_path, today=date(2026, 12, 1))
    assert out["saved"] and out["years"] == 10
    from pia.research.data import FundamentalsStore
    f = FundamentalsStore(tmp_path).get("SAMPLE")
    assert not f.ai_unverified and deep.forensic(f)["score"] is not None
    with pytest.raises(ValueError):
        import_screener("SAMPLE", (FIX / "amc_disclosure_sample.xlsx").read_bytes(), store_dir=tmp_path)


def test_journal_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("PIA_JOURNAL_DIR", str(tmp_path))
    from pia.research import journal
    from pia.research.data import FundamentalsStore
    if FundamentalsStore().get("INFY") is None:
        pytest.skip("needs a researched company on file")
    added = journal.add([{"symbol": "INFY", "strategy": "quality", "risk": "medium"}, {"symbol": "NOPE"}])
    if not added:
        pytest.skip("no NSE price history in this environment")
    assert [e["symbol"] for e in added] == ["INFY"] and added[0]["kill_criteria"]
    rv = journal.review()
    e = rv["entries"][0]
    assert e["thesis"]["status"] in ("intact", "weakening", "broken") and rv["summary"]["judged"] == 0
    assert journal.close(e["id"])["closed"]["price"] > 0
    assert journal.delete(e["id"]) and journal.review()["summary"]["entries"] == 0
