"""Generate the FICTIONAL demo universe used by tests and the demo flow.

Every company and fund here is invented ("DEMO..." symbols, names end in
"(fictional)"). Each file carries is_demo: true and the UI labels it. The
numbers are designed to exercise specific engine paths, not to resemble any
real company.

Run: .venv/bin/python scripts/make_demo_data.py
"""
from __future__ import annotations

import csv
import json
import math
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FUND_DIR = ROOT / "data" / "fundamentals"
FUNDS_DIR = ROOT / "data" / "funds"
REF = ROOT / "data" / "reference"
END = date(2026, 12, 4)
SRC = [{"name": "Demo dataset (fictional)", "url": None}]


def years(fy0, n):
    return [f"FY{fy0 + i}" for i in range(n)]


def industrial(fys, rev, margin, pat_ratio, cfo_ratio, capex_ratio, debt, equity, shares, interest_ratio=0.02):
    rows = []
    for i, fy in enumerate(fys):
        r = rev[i]
        ebit = r * margin[i]
        pat = ebit * pat_ratio
        rows.append({"fy": fy, "revenue": round(r, 1), "ebit": round(ebit, 1), "pat": round(pat, 1),
                     "cfo": round(pat * cfo_ratio[i], 1), "capex": round(r * capex_ratio, 1),
                     "debt": round(debt[i], 1), "equity": round(equity[i], 1),
                     "interest": round(max(ebit * interest_ratio, 0.1) if debt[i] > 0 else 0, 1), "shares": shares})
    return rows


def grow(x0, rates):
    out = [x0]
    for g in rates:
        out.append(out[-1] * (1 + g))
    return out


COMPANIES = {}

fys8 = years(2019, 8)  # FY2019..FY2026
COMPANIES["DEMOQUAL"] = dict(
    name="Demo Quality Consumer Ltd (fictional)", sector="Fast Moving Consumer Goods", template="industrial",
    market_cap_cr=69000, price=690.0, vol=0.18, adt=4e9,
    annual=industrial(fys8, grow(5000, [0.12] * 7), [0.24] * 8, 0.76, [1.05] * 8, 0.04,
                      [0] * 8, grow(4000, [0.10] * 7), 100),
    governance={"promoter_holding_pct": 62.0, "promoter_holding_pct_1y_ago": 62.1, "promoter_pledge_pct": 0.0,
                "auditor_qualification": False, "related_party_concern": False, "regulatory_action": False},
    valuation={"sector_median_pe": 45, "own_5y_median_pe": 50},
)
COMPANIES["DEMOBANK"] = dict(
    name="Demo Private Bank Ltd (fictional)", sector="Financial Services", template="bank",
    market_cap_cr=48000, price=480.0, vol=0.22, adt=3e9,
    annual=[{"fy": fy, "revenue": round(r, 1), "pat": round(r * 0.32, 1), "equity": round(e, 1),
             "total_assets": round(e * 9, 1), "gnpa_pct": g, "car_pct": 17.5, "nim_pct": 4.1, "shares": 100}
            for fy, r, e, g in zip(fys8, grow(8000, [0.15] * 7), grow(16000, [0.15] * 7),
                                   [3.1, 2.9, 2.6, 2.4, 2.2, 2.0, 1.9, 1.8])],
    governance={"promoter_holding_pct": 30.0, "promoter_pledge_pct": 0.0, "auditor_qualification": False,
                "regulatory_action": False},
    valuation={"sector_median_pb": 2.2},
)
COMPANIES["DEMOBNK2"] = dict(
    name="Demo Second Bank Ltd (fictional)", sector="Financial Services", template="bank",
    market_cap_cr=30000, price=300.0, vol=0.24, adt=2e9,
    annual=[{"fy": fy, "revenue": round(r, 1), "pat": round(r * 0.20, 1), "equity": round(e, 1),
             "total_assets": round(e * 10, 1), "gnpa_pct": 3.0, "car_pct": 15.5, "nim_pct": 3.6, "shares": 100}
            for fy, r, e in zip(fys8, grow(6000, [0.11] * 7), grow(14000, [0.10] * 7))],
    governance={"promoter_holding_pct": 0.0, "promoter_pledge_pct": 0.0, "auditor_qualification": False},
    valuation={},
)
COMPANIES["DEMODECL"] = dict(
    name="Demo Declining Telecom Ltd (fictional)", sector="Telecommunication", template="industrial",
    market_cap_cr=9000, price=45.0, vol=0.45, adt=6e8,
    annual=industrial(fys8, [9000, 9500, 9900, 10100, 10000, 9200, 8300, 7400],
                      [0.18, 0.18, 0.17, 0.16, 0.15, 0.11, 0.08, 0.05], 0.6,
                      [1.2, 1.1, 1.0, 1.0, 0.9, 0.7, 0.4, -0.3], 0.10,
                      [6000, 6200, 6500, 7000, 7600, 8800, 10500, 12500], [9000, 9300, 9500, 9600, 9600, 9300, 8800, 8000],
                      200, interest_ratio=0.35),
    governance={"promoter_holding_pct": 48.0, "promoter_holding_pct_1y_ago": 50.0, "promoter_pledge_pct": 3.0,
                "auditor_qualification": False},
    valuation={"sector_median_pe": 18, "own_5y_median_pe": 15},
)
COMPANIES["DEMOPLDG"] = dict(
    name="Demo Pledged Infra Ltd (fictional)", sector="Construction", template="industrial",
    market_cap_cr=7000, price=140.0, vol=0.40, adt=4e8,
    annual=industrial(fys8, grow(3000, [0.15] * 7), [0.16] * 8, 0.6, [0.6] * 8, 0.08,
                      grow(2500, [0.12] * 7), grow(3000, [0.10] * 7), 50, interest_ratio=0.25),
    governance={"promoter_holding_pct": 55.0, "promoter_holding_pct_1y_ago": 63.0, "promoter_pledge_pct": 42.0,
                "auditor_qualification": True, "related_party_concern": True},
    valuation={"sector_median_pe": 22, "own_5y_median_pe": 20},
)
COMPANIES["DEMOCYCL"] = dict(
    name="Demo Cyclical Metals Ltd (fictional)", sector="Metals & Mining", template="industrial",
    market_cap_cr=40000, price=410.0, vol=0.30, adt=2e9,
    annual=industrial(fys8, [10000, 11000, 12300, 13500, 14800, 16300, 17900, 17000],
                      [0.20, 0.21, 0.20, 0.21, 0.22, 0.21, 0.22, 0.175], 0.7, [1.1] * 8, 0.05,
                      [1000] * 8, grow(12000, [0.11] * 7), 100),
    governance={"promoter_holding_pct": 58.0, "promoter_holding_pct_1y_ago": 58.0, "promoter_pledge_pct": 0.0,
                "auditor_qualification": False},
    valuation={"sector_median_pe": 14, "own_5y_median_pe": 16},
)
COMPANIES["DEMOPRCY"] = dict(
    name="Demo Pricey Tech Ltd (fictional)", sector="Information Technology", template="industrial",
    market_cap_cr=30000, price=1500.0, vol=0.35, adt=1.5e9,
    annual=industrial(fys8, grow(1500, [0.14] * 7), [0.15, 0.14, 0.16, 0.13, 0.15, 0.12, 0.16, 0.15], 0.75,
                      [0.95] * 8, 0.03, [100] * 8, grow(1800, [0.12] * 7), 20),
    governance={"promoter_holding_pct": 45.0, "promoter_pledge_pct": 0.0, "auditor_qualification": False},
    valuation={"sector_median_pe": 30, "own_5y_median_pe": 35},
)
COMPANIES["DEMOTHIN"] = dict(
    name="Demo Thin Data Ltd (fictional)", sector="Chemicals", template="industrial",
    market_cap_cr=2500, price=250.0, vol=0.38, adt=1e8,
    annual=[{"fy": "FY2026", "revenue": 900, "pat": 60, "equity": 700, "shares": 10}],
    governance={}, valuation={},
)
COMPANIES["DEMOILLQ"] = dict(
    name="Demo Illiquid Engineering Ltd (fictional)", sector="Capital Goods", template="industrial",
    market_cap_cr=900, price=95.0, vol=0.50, adt=2.5e6,
    annual=industrial(fys8, grow(500, [0.10] * 7), [0.13] * 8, 0.7, [0.9] * 8, 0.05,
                      [100] * 8, grow(400, [0.09] * 7), 10),
    governance={"promoter_holding_pct": 70.0, "promoter_pledge_pct": 0.0, "auditor_qualification": False},
    valuation={"sector_median_pe": 25, "own_5y_median_pe": 22},
)

FUNDS = {
    "DEMOFLEXI": {"name": "Demo Flexi Cap Fund - Direct Growth (fictional)", "asset_class": "equity",
                  "holdings": [("DEMOBANK", 0.16, "Financial Services"), ("DEMOQUAL", 0.14, "Fast Moving Consumer Goods"),
                               ("DEMOBNK2", 0.12, "Financial Services"), ("DEMOCYCL", 0.10, "Metals & Mining"),
                               ("DEMOPRCY", 0.08, "Information Technology")]},
    "DEMOLARGE": {"name": "Demo Large Cap Fund - Direct Growth (fictional)", "asset_class": "equity",
                  "holdings": [("DEMOBANK", 0.15, "Financial Services"), ("DEMOQUAL", 0.13, "Fast Moving Consumer Goods"),
                               ("DEMOBNK2", 0.12, "Financial Services"), ("DEMOCYCL", 0.09, "Metals & Mining"),
                               ("DEMOPRCY", 0.07, "Information Technology")]},
    "DEMONIFTYETF": {"name": "Demo Nifty Index ETF (fictional)", "asset_class": "equity",
                     "holdings": [("DEMOBANK", 0.08, "Financial Services"), ("DEMOQUAL", 0.05, "Fast Moving Consumer Goods")]},
}


def sessions(end: date, n: int):
    d, out = end, []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def main():
    FUND_DIR.mkdir(parents=True, exist_ok=True)
    FUNDS_DIR.mkdir(parents=True, exist_ok=True)
    for sym, c in COMPANIES.items():
        doc = {"symbol": sym, "name": c["name"], "sector": c["sector"], "template": c["template"],
               "market_cap_cr": c["market_cap_cr"], "annual": c["annual"], "governance": c["governance"],
               "valuation": c["valuation"], "sources": SRC, "as_of": "2026-11-15", "is_demo": True}
        (FUND_DIR / f"{sym}.json").write_text(json.dumps(doc, indent=1))
    for key, f in FUNDS.items():
        doc = {"key": key, "name": f["name"], "asset_class": f["asset_class"], "as_of": "2026-10-31",
               "source": "Demo monthly portfolio disclosure (fictional)", "is_demo": True,
               "holdings": [{"symbol": s, "weight": w, "sector": sec} for s, w, sec in f["holdings"]]}
        (FUNDS_DIR / f"{key}.json").write_text(json.dumps(doc, indent=1))
    with (REF / "demo_symbols.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["symbol", "name", "isin", "exchange", "series", "industry"])
        for sym, c in COMPANIES.items():
            w.writerow([sym, c["name"], "", "NSE", "EQ", c["sector"]])
    rng = random.Random(42)
    days = sessions(END, 130)
    with (REF / "demo_eod_prices.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["symbol", "trade_date", "close", "volume", "turnover_inr"])
        market = [rng.gauss(0, 0.009) for _ in days]
        for sym, c in COMPANIES.items():
            sd = c["vol"] / math.sqrt(252)
            beta = 1.4 if c["template"] == "bank" else 0.9
            rets = [beta * m + rng.gauss(0, sd * 0.7) for m in market]
            px = [c["price"]]
            for r in reversed(rets[1:]):
                px.append(px[-1] / (1 + r))
            px = px[::-1]
            for d, p in zip(days, px):
                w.writerow([sym, d.isoformat(), round(p, 2), round(c["adt"] / p), round(c["adt"] * rng.uniform(0.7, 1.3), 2)])
    print(f"wrote {len(COMPANIES)} demo companies, {len(FUNDS)} demo funds, {len(days)} sessions")


if __name__ == "__main__":
    main()
