"""Acceptance scenarios over HTTP, plus security and journal behaviour."""
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pia.api import app as appmod
from pia.journal.journal import Journal, monitor
from pia.security.filestore import SecureFileStore, UploadRejected

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
PROFILE = {"age": 35, "horizon_years": 10, "risk_tolerance": "moderate", "monthly_income": 200000,
           "monthly_expenses": 110000, "emergency_fund_months": 6, "monthly_investment": 30000, "tax_slab_pct": 30}


@pytest.fixture
def client(tmp_path):
    appmod._store = SecureFileStore(tmp_path / "up")
    appmod._journal = Journal(tmp_path / "j.db")
    appmod._sessions.clear()
    return TestClient(appmod.app)


def test_scenario_b_existing_investor_full_flow(client):
    sid = client.post("/api/doctor/sessions").json()["session_id"]
    files = [("files", ("demo_statement.pdf", (SAMPLES / "demo_statement.pdf").read_bytes(), "application/pdf"))]
    t = client.post(f"/api/doctor/sessions/{sid}/upload", files=files).json()          # 1. extract
    assert len(t["holdings"]) == 11 and t["questions"]                                     # 2-3. verify + ask
    # analysis is refused until critical values are confirmed? (text PDF is high-confidence -> ready)
    assert t["ready_to_confirm"]
    # 4. user corrects one value and confirms
    h = next(x for x in t["holdings"] if x["fields"]["symbol"]["value"] == "DEMOQUAL")
    t = client.post(f"/api/doctor/sessions/{sid}/edits", json={"edits": [{"id": h["id"], "field": "quantity", "value": "60"}]}).json()
    r = client.post(f"/api/doctor/sessions/{sid}/analyze",
                    json={"profile": PROFILE, "cash": 50000, "today": "2026-12-05"}).json()
    # 5-15
    assert r["summary"]["holdings_count"] == 11 and r["summary"]["prices_validated"] >= 9
    assert {p["symbol"] for p in r["positions"] if p["research"]} >= {"DEMOQUAL", "DEMODECL"}
    assert r["lookthrough"]["fund_overlap"] and r["concentration"]["sector_weights"]
    cls = {a["symbol"]: a["classification"] for a in r["actions"]}
    assert cls["DEMODECL"] == "FULL EXIT CANDIDATE" and cls["DEMOPLDG"] == "FULL EXIT CANDIDATE"
    assert cls["DEMOTHIN"] == "RESEARCH REQUIRED"
    assert any(a["quantity"] for a in r["actions"])
    assert r["action_summary"]["tax_assumptions"]["excluded"]
    assert r["restructuring"]["current"] and r["restructuring"]["proposed"]
    assert "not investment advice" in r["disclaimer"].lower() and r["report_id"]
    # proposals are journalled as "proposed", never executed
    props = client.get("/api/journal/proposals", params={"report_id": r["report_id"]}).json()
    assert len(props) == 11 and all(p["status"] == "proposed" for p in props)
    ok = client.post(f"/api/journal/proposals/{props[0]['id']}", json={"status": "approved"}).json()
    assert "No order has been placed" in ok["note"]


def test_analysis_blocked_until_critical_fields_confirmed(client):
    sid = client.post("/api/doctor/sessions").json()["session_id"]
    csv = b"Instrument,LTP,Cur. val\nTCS,3300,16500\n"
    t = client.post(f"/api/doctor/sessions/{sid}/upload", files=[("files", ("h.csv", csv, "text/csv"))]).json()
    assert not t["ready_to_confirm"]
    r = client.post(f"/api/doctor/sessions/{sid}/analyze", json={"profile": PROFILE})
    assert r.status_code == 409


def test_scenario_a_new_investor(client):
    r = client.post("/api/build", json={"profile": {**PROFILE, "target_return_pct": 18,
                                                     "goals": [{"name": "Home", "amount": 5000000, "years": 8}]},
                                         "initial": 500000, "monthly": 25000, "today": "2026-12-05"}).json()
    assert r["investor_profile"]["risk"]["governing"] in ("low", "medium", "high")      # 1-2
    assert r["ips"]["strategic_allocation"]                                              # policy
    assert r["goal_feasibility"][0]["probability_of_reaching"] is not None               # suitability
    assert r["instruments"]["direct_equity"]["skipped"]                                  # 3-4 researched & scored
    assert len(r["alternatives"]) == 3 and r["selected"]                                # 5-6
    assert r["risk_simulation"]["percentiles"]["5"] < r["risk_simulation"]["percentiles"]["95"]  # 7
    assert r["expectation_note"] and "disclaimer" in r                                   # 8, no risk-chasing


def test_new_portfolio_accounts_for_existing_holdings(client):
    sid = client.post("/api/doctor/sessions").json()["session_id"]
    client.post(f"/api/doctor/sessions/{sid}/manual", json={"name": "DEMOQUAL", "quantity": 400, "avg_price": 500})
    base = {"profile": PROFILE, "initial": 300000, "monthly": 0, "today": "2026-12-05"}
    alone = client.post("/api/build", json=base).json()
    joint = client.post("/api/build", json={**base, "session_id": sid}).json()
    assert joint["existing_holdings_considered"]["total"] > 0
    assert joint["new_money_allocation"]["equity"] < alone["new_money_allocation"]["equity"]
    assert "DEMOQUAL" not in [p["symbol"] for p in joint["instruments"]["direct_equity"]["picks"]]


def test_uploads_encrypted_scoped_and_deletable(client, tmp_path):
    sid = client.post("/api/doctor/sessions").json()["session_id"]
    raw = (SAMPLES / "demo_holdings.csv").read_bytes()
    client.post(f"/api/doctor/sessions/{sid}/upload", files=[("files", ("Client_AB1234.csv", raw, "text/csv"))])
    stored = list((tmp_path / "up" / "local").glob("*.bin"))
    assert stored and raw not in stored[0].read_bytes()                     # encrypted at rest
    meta = client.get("/api/uploads").json()
    assert "AB1234" not in str(meta)                                         # file name not kept in clear
    assert client.get("/api/uploads", headers={"X-PIA-User": "someone-else"}).json() == []
    assert client.delete(f"/api/doctor/sessions/{sid}").json()["deleted_files"] == 1
    assert client.get("/api/uploads").json() == []


def test_upload_validation_rejects_bad_files(tmp_path):
    st = SecureFileStore(tmp_path)
    with pytest.raises(UploadRejected):
        st.put("u", "x.exe", b"MZ...")
    with pytest.raises(UploadRejected):
        st.put("u", "fake.pdf", b"not a pdf")
    with pytest.raises(PermissionError):
        st.put("../etc", "a.csv", b"a,b")


def test_uploads_expire(tmp_path):
    st = SecureFileStore(tmp_path, ttl_hours=0)
    st.put("u", "a.csv", b"a,b\n1,2\n")
    time.sleep(0.01)
    assert st.purge_expired() == 1 and st.list("u") == []


def test_status_reports_honest_capabilities(client):
    s = client.get("/api/status").json()
    assert s["licensed_data_feeds"] == "none configured" and "disabled" in s["trading"]
    assert "tesseract" in s["ocr"]


def test_journal_accountability_and_monitoring(tmp_path):
    j = Journal(tmp_path / "j.db")
    report = {"summary": {}, "positions": [{"symbol": "A", "price": 100.0, "research": {"scores": {}}},
                                           {"symbol": "B", "price": 50.0, "research": {"scores": {}}}],
              "actions": [{"symbol": "A", "classification": "FULL EXIT CANDIDATE", "quantity": None},
                          {"symbol": "B", "classification": "HOLD", "quantity": None}]}
    j.record_report("u", report)
    acc = j.accountability("u", {"A": 80.0, "B": 55.0})
    assert acc["by_classification"]["FULL EXIT CANDIDATE"]["hit_rate"] == 1.0
    assert acc["by_classification"]["HOLD"]["avg_change"] == pytest.approx(0.10)
    with pytest.raises(ValueError):
        j.decide("u", j.proposals("u")[0]["id"], "executed")
    prev = {"positions": [{"symbol": "A", "research": {"thesis_health": "intact", "scores": {"fundamental": 80}}}],
            "actions": [{"symbol": "A", "classification": "HOLD"}]}
    cur = {"positions": [{"symbol": "A", "research": {"thesis_health": "broken", "scores": {"fundamental": 40}}}],
           "actions": [{"symbol": "A", "classification": "FULL EXIT CANDIDATE"}]}
    types = {a["type"] for a in monitor(prev, cur)}
    assert types == {"thesis", "fundamental_score", "action"}


def test_ui_is_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "Portfolio Doctor" in r.text
