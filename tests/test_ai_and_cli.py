"""AI research saving, plan sections, monitor API and CLI, all without network or Claude usage."""
import json

import pytest

GOOD = {"found": True, "name": "Test Co", "sector": "Industrial machinery: pumps, valves (export-led)", "template": "industrial",
        "market_cap_cr": 5000,
        "annual": [{"fy": f"FY{y}", "revenue": 1000 + 100 * i, "ebit": 150 + 10 * i, "pat": 100 + 8 * i, "cfo": 110,
                    "capex": 40, "debt": 200, "equity": 800 + 60 * i, "interest": 15, "shares": 10}
                   for i, y in enumerate(range(2022, 2027))],
        "governance": {}, "valuation": {}, "thesis": {}, "sources": ["https://example.com/ar"], "notes": ""}


def test_save_fundamentals_validates_and_marks_unverified(tmp_path):
    from pia.ai.research import save_fundamentals, research_company
    r = save_fundamentals(GOOD, "TESTCO", store_dir=tmp_path)
    assert r["saved"] and r["years"] == 5
    d = json.loads((tmp_path / "TESTCO.json").read_text())
    assert d["provenance"]["user_verified"] is False and d["is_demo"] is False
    assert len(d["sector"]) <= 40 and ":" not in d["sector"]
    bad = dict(GOOD, annual=GOOD["annual"][:1])
    assert not save_fundamentals(bad, "BADCO", store_dir=tmp_path)["saved"]
    # research_company only passes web tools to Claude
    seen = {}
    def runner(prompt, **kw):
        seen.update(kw)
        return {"structured": GOOD, "usage": {}}
    assert research_company("TESTCO", runner=runner, store_dir=tmp_path)["saved"]
    assert set(seen["tools"]) == {"WebSearch", "WebFetch"}


def test_shortlist_discards_picks_outside_candidates():
    from pia.ai.research import shortlist_funds
    cands = [{"id": "AMFI:1", "name": "Fund A"}, {"id": "AMFI:2", "name": "Fund B"}]
    out = {"picks": [{"id": "AMFI:9", "rank": 1, "why": "x", "expense_ratio_pct": 0.1, "aum_cr": 1, "tracking_error_pct": None, "source_url": "u"},
                     {"id": "AMFI:2", "rank": 2, "why": "y", "expense_ratio_pct": 0.2, "aum_cr": 2, "tracking_error_pct": None, "source_url": "u"}],
           "notes": ""}
    r = shortlist_funds("index", cands, runner=lambda p, **k: {"structured": out})
    assert [p["id"] for p in r["picks"]] == ["AMFI:2"] and "discarded" in r["notes"]


def test_build_has_plan_sections():
    from pia.builder.build import build_portfolio
    from pia.models import InvestorProfile
    p = InvestorProfile(age=32, horizon_years=10, monthly_income=120000, monthly_expenses=60000, monthly_investment=20000)
    r = build_portfolio(p, 500000, 20000)
    keys = [s["key"] for s in r["plan_sections"]]
    assert keys[:4] == ["emergency", "index", "active", "stocks"] and "debt" in keys and "gold" in keys
    invest = sum(s["amount_now"] for s in r["plan_sections"] if s["kind"] == "invest")
    assert abs(invest - 500000) <= 500000 * 0.02
    assert abs(sum(s["monthly"] for s in r["plan_sections"]) - 20000) <= 50


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PIA_MONITOR_DIR", str(tmp_path / "mon"))
    import importlib
    from pia.agents import store
    importlib.reload(store)
    from fastapi.testclient import TestClient
    from pia.api.app import app
    return TestClient(app)


def test_monitor_api_save_settings_and_guards(client):
    c = client
    assert c.post("/api/monitor/agents/news/run").status_code == 409          # nothing saved yet
    sid = c.post("/api/doctor/sessions").json()["session_id"]
    c.post(f"/api/doctor/sessions/{sid}/upload", files={"files": ("h.csv", c.get("/api/sample/demo_holdings.csv").content, "text/csv")})
    r = c.post("/api/monitor/portfolio", json={"session_id": sid, "profile": {"age": 35, "horizon_years": 10}})
    assert r.status_code == 200 and r.json()["portfolio"]["holdings"] == 11
    m = c.get("/api/monitor").json()
    assert m["settings"]["enabled"] is False and len(m["agents"]) == 9
    assert c.post("/api/monitor/settings", json={"enabled": True, "language": "Hindi"}).json()["language"] == "Hindi"
    assert c.post("/api/monitor/agents/bogus/run").status_code == 404
    assert c.delete("/api/monitor/portfolio").json()["deleted"] is True


def test_ai_endpoints_refuse_cleanly_without_claude(client, monkeypatch):
    from pia.ai import claude_code
    monkeypatch.setattr(claude_code, "find_cli", lambda: None)
    assert client.post("/api/ai/ask", json={"question": "hi", "context": {}}).status_code == 503
    assert client.post("/api/ai/research", json={"symbols": ["INFY"]}).status_code == 503
    assert isinstance(client.get("/api/ai/fundamentals").json(), list)


def test_cli_doctor_and_build(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PIA_MONITOR_DIR", str(tmp_path / "mon"))
    from pia import cli
    monkeypatch.setattr(cli, "REPORTS", tmp_path / "reports")
    cli.main(["doctor", "samples/demo_holdings.csv", "--age", "35", "--horizon", "10", "--confirm-all"])
    out = capsys.readouterr().out
    assert "Proposals only" in out and "DEMODECL" in out
    cli.main(["--json", "build", "--initial", "300000", "--monthly", "10000", "--age", "30", "--horizon", "8"])
    rep = json.loads(capsys.readouterr().out)
    assert rep["plan_sections"]
    assert len(list((tmp_path / "reports").glob("*.json"))) == 2
