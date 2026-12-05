"""Market data sync (NSE Bhavcopy, index closes, AMFI NAV) and the return-expectation reality check.

Network is never touched: a fake fetcher serves small files in the real formats.
"""
import io
import zipfile
from datetime import date

import pytest

from pia.builder.expectations import reality_check, rs
from pia.builder.profile import target_allocation
from pia.market import nav as navmod
from pia.market.nav import AMFINavProvider, match_fund
from pia.market.sync import MarketStore, MarketSync, parse_amfi, parse_bhavcopy, parse_indices

BHAV_HEAD = ("TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,"
             "OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,"
             "ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4\n")


def bhav(d: str, rows: list[tuple]) -> bytes:
    body = BHAV_HEAD + "".join(
        f"{d},{d},CM,NSE,STK,1,{isin},{sym},{ser},,,,,{sym} LTD,{c},{c},{c},{c},{c},{p},,{c},,,1000,{t},10,F1,1,,,,,\n"
        for sym, isin, ser, c, p, t in rows)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("bhav.csv", body)
    return buf.getvalue()


def indices(dmy: str, close: float) -> bytes:
    return ("Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,Points Change,"
            f"Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield\nNifty 50,{dmy},{close},{close},{close},{close},10,.5,1,1,21,3.1,1.3\n"
            f"India VIX,{dmy},15,15,15,15,-0.2,-1.3,-,-,-,-,-\n").encode()


AMFI = b"""Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Plan;Option;Net Asset Value;Date

Open Ended Schemes(Equity Scheme - Flexi Cap Fund)

Alpha Mutual Fund
1001;INF000A01AA1;-;Alpha Flexi Cap Fund;Direct Plan;Growth Option;85.4321;04-Dec-2026
1002;INF000A01AB9;-;Alpha Flexi Cap Fund;Regular Plan;Growth Option;79.1000;04-Dec-2026
1003;INF000A01AC7;INF000A01AD5;Alpha Flexi Cap Fund;Direct Plan;IDCW Option;31.0000;04-Dec-2026
1004;INF000A01AE3;-;Alpha Large Cap Fund;Direct Plan;Growth Option;N.A.;04-Dec-2026
"""


def test_parse_bhavcopy_keeps_equity_series_only():
    raw = bhav("2026-12-04", [("ABC", "INE000A01011", "EQ", 100, 98, 5e8), ("XYZ", "INE000B01011", "N1", 50, 50, 1)])
    eod, syms = parse_bhavcopy(raw)
    assert [r["symbol"] for r in eod] == ["ABC"] and eod[0]["close"] == 100 and eod[0]["prev_close"] == 98
    assert syms[0]["isin"] == "INE000A01011"


def test_parse_indices_and_amfi():
    ix = parse_indices(indices("04-12-2026", 25000))
    assert ix[0]["index"] == "Nifty 50" and ix[0]["trade_date"] == "2026-12-04" and ix[0]["pe"] == 21
    nav = parse_amfi(AMFI)
    assert len(nav) == 3                                     # N.A. NAV skipped
    assert nav[0]["amc"] == "Alpha Mutual Fund" and "Flexi Cap" in nav[0]["category"]


@pytest.fixture
def synced(tmp_path, monkeypatch):
    files = {}
    for d, c in (("2026-12-02", 90), ("2026-12-03", 95), ("2026-12-04", 100)):
        ymd, dmy = d.replace("-", ""), f"{d[8:]}{d[5:7]}{d[:4]}"
        files[f"_{ymd}_F_0000.csv.zip"] = bhav(d, [("ABC", "INE000A01011", "EQ", c, c - 5, 6e8)])
        files[f"ind_close_all_{dmy}.csv"] = indices(f"{d[8:]}-{d[5:7]}-{d[:4]}", 25000 + c)
    files["NAVAll.txt"] = AMFI
    calls = []

    def fetch(url):
        calls.append(url)
        for k, v in files.items():
            if url.endswith(k):
                return v
        return None                                          # holiday / weekend / not published

    store = MarketStore(tmp_path)
    sync = MarketSync(store, fetch=fetch, delay=0, today=date(2026, 12, 5))
    res = sync.run(sessions=3, max_lookback_days=10)
    monkeypatch.setattr(navmod, "MARKET_DIR", tmp_path)
    navmod.nav_index.cache_clear()
    return store, sync, res, calls


def test_sync_downloads_sessions_indices_and_nav(synced):
    store, sync, res, _ = synced
    assert res["fetched_sessions"] == ["2026-12-02", "2026-12-03", "2026-12-04"] and not res["errors"]
    st = sync.status()
    assert st["last_session"] == "2026-12-04" and st["fresh"] and st["nav_date"] == "2026-12-04"
    assert store.indices()[0]["close"] == 25100 and store.movers()["gainers"][0]["symbol"] == "ABC"


def test_second_sync_requests_nothing_already_stored(synced):
    store, sync, _, calls = synced
    n = len(calls)
    res = sync.run(sessions=3, max_lookback_days=10, include_nav=False)
    assert res["fetched_sessions"] == [] and len(calls) == n


def test_sync_survives_network_errors(tmp_path):
    def broken(url):
        raise OSError("network down")
    res = MarketSync(MarketStore(tmp_path), fetch=broken, delay=0, today=date(2026, 12, 5)).run(sessions=5)
    assert res["errors"] and res["last_session"] is None and not res["fresh"]


def test_fund_nav_matching_is_conservative(synced):
    m = match_fund("Alpha Flexi Cap Fund - Direct Plan - Growth")
    assert m and m["nav"] == 85.4321
    assert match_fund("Alpha Flexi Cap Fund Regular Growth")["nav"] == 79.10
    assert match_fund("", isin="INF000A01AD5")["scheme_code"] == "1003"       # reinvestment ISIN
    assert match_fund("Alpha Flexi Cap Fund") is None                         # plan/option ambiguous: no guess
    assert match_fund("Beta Small Cap Fund Direct Growth") is None
    q = AMFINavProvider({"ALPHAFLEXI": ("Alpha Flexi Cap Fund Direct Growth", "")}, today=date(2026, 12, 5)).quote("ALPHAFLEXI")
    assert q.price == 85.4321 and not q.stale and q.source.startswith("AMFI NAV")


# ---------------------------------------------------------------- expectations

ALLOC = target_allocation("medium", 10)


@pytest.mark.parametrize("target,verdict", [
    (40, "unrealistic"), (25, "unrealistic"), (13, "stretch"), (9.5, "realistic"),
    (7, "conservative"), (4, "below_inflation"), (150, "invalid"), (-5, "invalid"),
])
def test_reality_check_verdicts(target, verdict):
    assert reality_check(target, "medium", 10, ALLOC, 500000, 20000)["verdict"] == verdict


def test_reality_check_never_suggests_more_risk_and_quantifies_gap():
    r = reality_check(25, "medium", 10, ALLOC, 500000, 20000)
    text = " ".join(r["actions"]).lower()
    assert "more per month" in text and "not suggested" in text
    il = r["illustration"]
    assert il["at_your_expectation"] > il["good_case_90pct"] > il["at_plan_assumption"] > il["bad_case_10pct"]


def test_reality_check_short_horizon_and_no_target():
    assert reality_check(15, "medium", 2, target_allocation("medium", 2))["verdict"] == "unrealistic"
    assert reality_check(None, "medium", 10, ALLOC) is None and reality_check(0, "medium", 10, ALLOC) is None


def test_conservative_target_points_to_lower_risk_mix():
    r = reality_check(7, "high", 10, target_allocation("high", 10))
    assert r["verdict"] == "conservative" and any("lower-risk" in a for a in r["actions"])


def test_indian_rupee_grouping():
    assert rs(5156391) == "Rs 51,56,391" and rs(999) == "Rs 999" and rs(123456789) == "Rs 12,34,56,789"


def test_build_never_suggests_fictional_companies():
    from pia.builder.build import build_portfolio
    from pia.models import InvestorProfile
    r = build_portfolio(InvestorProfile(age=30, horizon_years=10, risk_tolerance="aggressive", monthly_income=200000,
                                        monthly_expenses=80000), 1000000, 20000, today=date(2026, 12, 5))
    assert not any(p["is_demo"] for p in r["instruments"]["direct_equity"]["picks"])
    assert any("fictional" in s["reason"] for s in r["instruments"]["direct_equity"]["skipped"])
