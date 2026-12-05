"""Plain-language research report: built from computed data, tracks what changed, never sends demo data anywhere."""
from datetime import date

from pia.research import report
from pia.research.data import FundamentalsStore


def test_demo_report_builds_without_market_data(tmp_path):
    r = report.build_report("DEMOQUAL", today=date(2026, 12, 5), store_dir=tmp_path)
    assert r["is_demo"] and r["researched"]
    assert r["bottom_line"]["title"] and r["bottom_line"]["tone"] in ("good", "warn", "bad", "info")
    assert r["financials"]["years"], "annual figures should be charted"
    for y in r["financials"]["years"]:
        if y["revenue"] and y["pat"] is not None:
            assert abs(y["margin"] - y["pat"] / y["revenue"]) < 1e-9
    assert any(g["term"].startswith("P/E") for g in r["glossary"])
    assert not list(tmp_path.iterdir()), "demo reports are not snapshotted"


def test_unknown_company_is_insufficient_not_guessed(tmp_path):
    r = report.build_report("NOSUCHCO", today=date(2026, 12, 5), store_dir=tmp_path)
    assert r["bottom_line"]["verdict"] == "insufficient"
    assert not r["researched"] and r["scorecard"] == [] and r["valuation"].get("weighted") is None
    assert "No company figures" in r["one_minute"][0]["text"]


def test_changes_since_last_report(tmp_path):
    base = {"generated": "2026-12-01", "price": {"close": 100.0, "date": "2026-11-30"},
            "bottom_line": {"verdict": "passes"}, "scorecard": [{"key": "valuation", "score": 80}],
            "valuation": {"weighted": 120.0}, "watch": {"status": "intact"}, "sources": {"data_as_of": "2026-11-01"}}
    first = report._changes("ABC", base, tmp_path)
    assert first["since"] is None and "first report" in first["text"]
    later = {**base, "generated": "2026-12-05", "price": {"close": 90.0, "date": "2026-12-04"},
             "bottom_line": {"verdict": "expensive"}, "scorecard": [{"key": "valuation", "score": 60}],
             "valuation": {"weighted": 100.0}, "watch": {"status": "weakening"}}
    ch = report._changes("ABC", later, tmp_path)
    text = " ".join(ch["items"])
    assert ch["since"] == "2026-12-01"
    assert "price already expects a lot" in text and "fell from 80 to 60" in text
    assert "weakening" in text and "₹120" in text and "−" not in text and "-10.0%" in text
    again = report._changes("ABC", later, tmp_path)        # same day: still compared with the earlier day
    assert again["since"] == "2026-12-01"
    snaps = __import__("json").loads((tmp_path / "ABC.json").read_text())["snapshots"]
    assert [s["date"] for s in snaps] == ["2026-12-01", "2026-12-05"]


def test_no_change_message(tmp_path):
    s = {"generated": "2026-12-01", "price": {"close": 100.0, "date": "2026-11-30"}, "bottom_line": {"verdict": "passes"},
         "scorecard": [], "valuation": {}, "watch": {}, "sources": {}}
    report._changes("XYZ", s, tmp_path)
    ch = report._changes("XYZ", {**s, "generated": "2026-12-02"}, tmp_path)
    assert ch["items"] == [] and "Nothing important changed" in ch["text"]


def test_glossary_fits_the_business():
    bank = FundamentalsStore().get("DEMOBANK")
    terms = {g["term"] for g in report._glossary({"deep": {}}, bank)}
    assert "Gross NPA" in terms and "Operating margin" not in terms
    ind = FundamentalsStore().get("DEMOQUAL")
    terms = {g["term"] for g in report._glossary({"deep": {"forensic": {"score": 80}}}, ind)}
    assert "Operating margin" in terms and "Gross NPA" not in terms and "Piotroski F-score" in terms


def test_lender_skips_cash_conversion_note():
    bank = FundamentalsStore().get("DEMOBANK")
    fin = report._financials(bank)
    assert fin["lender"] and all(y["cfo"] is None for y in fin["years"])
    assert "not a useful test" in fin["notes"][0]
