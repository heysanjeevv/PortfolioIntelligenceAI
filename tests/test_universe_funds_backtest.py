"""Nifty 500 membership and suitability, fund disclosure import, backtest, plain-language explanations,
and the research desk agent. No network and no Claude usage."""
import importlib
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures"


def test_parse_index_list():
    from pia.market.members import parse_list
    raw = b"\xef\xbb\xbfCompany Name,Industry,Symbol,Series,ISIN Code\nInfosys Ltd.,Information Technology,INFY,EQ,INE009A01021\n"
    assert parse_list(raw) == [{"symbol": "INFY", "name": "Infosys Ltd.", "industry": "Information Technology",
                                "isin": "INE009A01021"}]


def test_members_download_writes_tiers(tmp_path):
    from pia.market import members
    files = {"ind_nifty50list.csv": "INFY", "ind_nifty100list.csv": "INFY\nTCS", "ind_nifty500list.csv": "INFY\nTCS\nKPITTECH"}

    def fetch(url):
        name = url.rsplit("/", 1)[1]
        rows = "\n".join(f"{s} Ltd,IT,{s},EQ,INE0000{i}A01011" for i, s in enumerate(files[name].split("\n")))
        return ("Company Name,Industry,Symbol,Series,ISIN Code\n" + rows).encode()
    res = members.download(fetch, tmp_path)
    assert res["counts"] == {"nifty50": 1, "nifty100": 2, "nifty500": 3}
    import csv
    rows = {r["symbol"]: r for r in csv.DictReader((tmp_path / "index_members.csv").open())}
    assert rows["INFY"]["nifty50"] == "1" and rows["KPITTECH"]["nifty100"] == ""


def test_suitability_by_risk():
    from pia.builder.stocks import RISK_RULES, suitability
    calm = {"volatility": 0.2, "beta": 0.8, "avg_daily_value_cr": 200}
    wild = {"volatility": 0.5, "beta": 1.5, "avg_daily_value_cr": 30}
    assert suitability(calm, "Nifty 50", RISK_RULES["low"]) is None
    assert "outside" in suitability(calm, "Nifty 500", RISK_RULES["low"])
    assert "volatile" in suitability(wild, "Nifty 500", RISK_RULES["medium"])
    assert suitability(wild, "Nifty 500", RISK_RULES["high"]) is None
    assert suitability(None, "Nifty 50", RISK_RULES["high"]) == "not enough price history"


def test_price_facts():
    from pia.market.scan import price_facts
    d0 = date(2026, 1, 1)
    hist = [(d0 + timedelta(days=i), 100 + i * 0.1, 5e8) for i in range(250)]
    nifty = {(d0 + timedelta(days=i)).isoformat(): 1000 + i for i in range(250)}
    pf = price_facts(hist, nifty)
    assert pf["max_drawdown"] == 0 and pf["above_200dma"] is True and pf["avg_daily_value_cr"] == 50
    assert round(pf["ret_1y"], 3) == round((100 + 24.9) / 100 - 1, 3)
    assert price_facts(hist[:10], nifty) is None


def test_disclosure_import(tmp_path):
    from pia.market.disclosure import import_file, isin_kind
    assert isin_kind("INE009A01021") == "equity" and isin_kind("INE123A07AB4") == "debt"
    assert isin_kind("IN0020240019") == "debt" and isin_kind("US02079K3059") == "foreign_equity"
    data = (FIX / "amc_disclosure_sample.xlsx").read_bytes()
    out = import_file("amc.xlsx", data, key="TESTFUND", directory=tmp_path)
    d = json.loads((tmp_path / "TESTFUND.json").read_text())
    assert out[0]["as_of"] == "2026-10-31" and d["asset_class"] == "equity"
    syms = {h["symbol"]: h["weight"] for h in d["holdings"]}
    if syms:                                   # needs the NSE symbol file (ISIN -> symbol); absent in a bare checkout
        assert abs(syms.get("INFY", 0) - 0.30) < 1e-6
    assert d["mix"]["foreign_equity"] == 0.15 and d["mix"]["debt"] == 0.23
    with pytest.raises(ValueError):
        import_file("x.csv", b"a,b\n1,2\n", directory=tmp_path)


def test_fund_store_matches_by_name(tmp_path):
    from pia.research.data import FundHoldingsStore
    (tmp_path / "AMFI1.json").write_text(json.dumps({"key": "AMFI1", "name": "Sample Flexi Cap Fund",
                                                    "aliases": ["Sample Flexi Cap Fund"], "holdings": []}))
    st = FundHoldingsStore(tmp_path)
    assert st.get("SOMETHING", name="Sample Flexi Cap Fund - Regular Plan - Growth")["key"] == "AMFI1"
    assert st.get("SOMETHING", name="Another Fund") is None


def test_backtest_cash_and_proxy():
    from pia.engines.backtest import run
    b = run({"All cash": [{"kind": "cash", "value": 100}],
             "Equity proxy": [{"kind": "proxy", "asset_class": "equity", "value": 100}]})
    if not b["available"]:
        pytest.skip("no market history in this environment")
    cash = b["metrics"]["All cash"]
    assert 0.05 < cash["total_return"] < 0.08 and cash["max_drawdown"] == 0
    assert b["series"]["Equity proxy"] == b["series"]["Nifty 50 (NIFTYBEES)"]
    assert any("Look-back only" in n for n in b["notes"])


def test_explain_fundamentals_plain_words():
    from pia.research.analysts import compute_metrics
    from pia.research.data import Fundamentals
    f = Fundamentals(symbol="X", name="X", sector="IT", template="industrial", market_cap_cr=1000,
                     annual=[{"fy": f"FY{y}", "revenue": 100 * 1.15 ** i, "ebit": 20 * 1.15 ** i, "pat": 15 * 1.2 ** i,
                              "cfo": 16 * 1.2 ** i, "capex": 3, "debt": 5, "equity": 80 + 10 * i, "interest": 1, "shares": 1}
                             for i, y in enumerate(range(2022, 2027))],
                     governance={"promoter_holding_pct": 50, "promoter_holding_pct_1y_ago": 53}, valuation={},
                     sources=[], as_of=date(2026, 12, 1))
    from pia.research.explain import explain_fundamentals
    pts = {p["topic"]: p for p in explain_fundamentals(f, compute_metrics(f))}
    assert "15%" in pts["Sales growth"]["text"] and pts["Sales growth"]["tone"] == "good"
    assert "margins are improving" in pts["Profit growth"]["text"]
    assert pts["Promoter holding"]["tone"] == "weak"


def test_research_desk_agent(tmp_path, monkeypatch):
    monkeypatch.setenv("PIA_MONITOR_DIR", str(tmp_path / "mon"))
    from pia.agents import store, team
    importlib.reload(store)
    importlib.reload(team)
    from pia.market import scan
    monkeypatch.setattr(scan, "priority_queue", lambda *a, **k: ["AAA", "BBB", "CCC"])
    monkeypatch.setattr(team, "research_company", lambda sym, *a, **k: {"saved": sym != "BBB", "issues": ["bad"]})
    store.update_settings({"coverage_per_day": 2})
    out = team.run_coverage({})
    assert out["researched"] == ["AAA"] and out["failed"][0].startswith("BBB") and out["remaining"] == 2
    assert team.AGENTS["coverage"]["needs_portfolio"] is False
