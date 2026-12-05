"""Agent team with mock Claude runners: no network, no Claude usage."""
import importlib

import pytest


@pytest.fixture()
def agents(tmp_path, monkeypatch):
    monkeypatch.setenv("PIA_MONITOR_DIR", str(tmp_path / "mon"))
    from pia.agents import store, team, scheduler
    importlib.reload(store)
    importlib.reload(team)
    importlib.reload(scheduler)
    store.save_portfolio([
        {"symbol": "RELIANCE", "name": "Reliance Industries", "quantity": 10, "avg_price": 1200, "instrument_type": "EQUITY", "lots": []},
        {"symbol": "TCS", "name": "Tata Consultancy Services", "quantity": 5, "avg_price": 3500, "instrument_type": "EQUITY", "lots": []},
        {"symbol": "PPFAS", "name": "Parag Parikh Flexi Cap Fund", "quantity": 100, "avg_price": 70, "instrument_type": "MUTUAL_FUND", "lots": []},
    ], {"age": 35, "horizon_years": 10, "risk_tolerance": "moderate"})
    return store, team, scheduler


def fake(structured):
    calls = []

    def run(prompt, **kw):
        calls.append((prompt, kw))
        return {"structured": structured, "text": "", "usage": {}}
    run.calls = calls
    return run


def test_portfolio_is_encrypted_at_rest(agents):
    store, _, _ = agents
    raw = (store.MON_DIR / "portfolio.enc").read_bytes()
    assert b"RELIANCE" not in raw
    assert store.load_portfolio()["holdings"][0]["symbol"] == "RELIANCE"


def test_news_filters_unknown_symbols_and_dedupes(agents):
    store, team, _ = agents
    item = {"symbol": "TCS", "date": "2026-12-01", "headline": "TCS wins large deal", "summary": "s",
            "source_url": "https://example.com/a", "category": "order_or_contract", "materiality": "high", "sentiment": "positive"}
    stranger = dict(item, symbol="ZOMATO", headline="not ours")
    r = fake({"items": [item, stranger]})
    out = team.run_news({}, runner=r)
    assert out["new"] == 1
    assert "WebSearch" in r.calls[0][1]["tools"] and "Bash" not in r.calls[0][1]["tools"]
    assert team.run_news({}, runner=r)["new"] == 0          # same headline again is not repeated
    ins = store.insights()
    assert len(ins) == 1 and ins[0]["severity"] == "alert" and ins[0]["symbol"] == "TCS"


def test_results_new_quarter_queues_fundamentals(agents):
    store, team, _ = agents
    it = {"symbol": "RELIANCE", "quarter": "Q2 FY2027", "result_date": "2026-10-20", "revenue_yoy_pct": 8.0,
          "pat_yoy_pct": -3.0, "operating_margin_change_bps": -40, "verdict": "weak", "highlights": "h", "source_url": "u"}
    out = team.run_results({}, runner=fake({"items": [it]}))
    assert out["new_quarters"] == ["RELIANCE"]
    assert "RELIANCE" in store.get_state("fundamentals_queue")
    assert team.run_results({}, runner=fake({"items": [it]}))["new_quarters"] == []
    assert "+8%" in store.insights(agent="results")[0]["title"]


def test_funds_and_annual_report(agents):
    store, team, _ = agents
    f = {"fund": "Parag Parikh Flexi Cap Fund", "manager_change": True, "expense_ratio_pct": 0.6, "aum_cr": 90000,
         "notable_changes": "new co-manager", "concern": "review", "source_url": "u"}
    assert team.run_funds({}, runner=fake({"items": [f]}))["new"] == 1
    a = {"symbol": "TCS", "fiscal_year": "FY2026", "audit_opinion": "qualified", "auditor_changed": False,
         "related_party_concern": False, "contingent_liabilities_note": "", "key_risks": "", "management_changes": "",
         "red_flags": ["qualified opinion on X"], "source_url": "u"}
    assert team.run_annual_report({}, runner=fake({"items": [a]}))["new"] == 1
    assert store.insights(agent="annual_report")[0]["severity"] == "watch"


def test_chief_brief_uses_language_and_no_tools(agents):
    store, team, _ = agents
    store.update_settings({"language": "Hinglish"})
    r = fake({"headline": "Quiet day", "summary": "Nothing material.", "review_now": [], "watch": []})
    team.run_chief({}, runner=r)
    prompt, kw = r.calls[0]
    assert "Hinglish" in prompt and kw["tools"] == ()
    assert store.insights(agent="chief")[0]["title"] == "Quiet day"


def test_scheduler_only_when_enabled(agents, monkeypatch):
    store, team, scheduler = agents
    monkeypatch.setattr(scheduler, "find_cli", lambda: None)
    assert scheduler.due_agents() == []                      # monitoring is off by default
    store.update_settings({"enabled": True})
    assert scheduler.due_agents() == ["market", "thesis"]    # AI agents wait for Claude Code
    monkeypatch.setattr(scheduler, "find_cli", lambda: "/bin/claude")
    assert set(scheduler.due_agents()) == set(scheduler.ORDER)


def test_failed_agent_is_recorded(agents, monkeypatch):
    store, team, scheduler = agents
    monkeypatch.setitem(scheduler.RUNNERS, "news", lambda ctx: (_ for _ in ()).throw(RuntimeError("limit reached")))
    scheduler.run_agent("news")
    st = {a["key"]: a for a in scheduler.agent_status()}["news"]
    assert st["status"] == "failed" and "limit" in st["error"]
