import os
import tempfile

# Tests must not depend on whatever market data was synced on this machine.
os.environ.setdefault("PIA_MARKET_DIR", tempfile.mkdtemp(prefix="pia-market-"))
os.environ.setdefault("PIA_AUTO_SYNC", "0")

import csv
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from pia.models import Holding, InstrumentType, InvestorProfile
from pia.research.data import FundamentalsStore, FundHoldingsStore, LocalEODProvider, ManualPriceProvider

TODAY = date(2026, 12, 5)


@pytest.fixture
def today():
    return TODAY


@pytest.fixture
def profile():
    return InvestorProfile(age=35, horizon_years=10, risk_tolerance="moderate", monthly_income=200000,
                           monthly_expenses=110000, emergency_fund_months=6, monthly_investment=0,
                           available_cash=100000)


def grow(x0, g, n):
    out = [x0]
    for _ in range(n - 1):
        out.append(out[-1] * (1 + g))
    return out


def company(sym, *, revenue, margin, debt=None, equity=None, cfo_ratio=1.0, capex_ratio=0.04, shares=100,
            pat_ratio=0.75, template="industrial", sector="Test Sector", gov=None, val=None, mcap=60000,
            as_of="2026-11-15", interest=None):
    n = len(revenue)
    margin = margin if isinstance(margin, list) else [margin] * n
    debt = debt or [0] * n
    equity = equity or grow(revenue[0] * 0.8, 0.10, n)
    cfo_ratio = cfo_ratio if isinstance(cfo_ratio, list) else [cfo_ratio] * n
    annual = []
    for i in range(n):
        ebit = revenue[i] * margin[i]
        pat = ebit * pat_ratio
        annual.append({"fy": f"FY{2027 - n + i}", "revenue": revenue[i], "ebit": ebit, "pat": pat,
                       "cfo": pat * cfo_ratio[i], "capex": revenue[i] * capex_ratio, "debt": debt[i],
                       "equity": equity[i], "interest": (interest[i] if interest else (ebit * 0.05 if debt[i] else 0)),
                       "shares": shares})
    return {"symbol": sym, "name": f"{sym} Test Ltd", "sector": sector, "template": template, "market_cap_cr": mcap,
            "annual": annual, "governance": gov if gov is not None else
            {"promoter_holding_pct": 60, "promoter_pledge_pct": 0, "auditor_qualification": False},
            "valuation": val if val is not None else {"sector_median_pe": 30, "own_5y_median_pe": 32},
            "sources": [{"name": "unit-test fixture"}], "as_of": as_of, "is_demo": True}


QUALITY = dict(revenue=grow(5000, 0.12, 8), margin=0.24)  # strong, consistent business, EPS = 9.06


@pytest.fixture
def universe(tmp_path):
    """Writes company fixtures to a temp store; returns helper to add more."""
    fdir, udir = tmp_path / "fund", tmp_path / "funds"
    fdir.mkdir()
    udir.mkdir()
    eod_path = tmp_path / "eod_prices.csv"
    eod_rows = []

    class U:
        fundamentals = FundamentalsStore(fdir)
        funds = FundHoldingsStore(udir)
        prices: dict[str, float] = {}

        def add(self, doc, price, turnover=5e8):
            (fdir / f"{doc['symbol']}.json").write_text(json.dumps(doc))
            self.prices[doc["symbol"]] = price
            d = TODAY - timedelta(days=60)
            k = 0
            while d < TODAY:
                if d.weekday() < 5:
                    k += 1
                    eod_rows.append([doc["symbol"], d.isoformat(), round(price * (1 + 0.01 * ((k % 5) - 2)), 2),
                                     1000, turnover])
                d += timedelta(days=1)
            with eod_path.open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["symbol", "trade_date", "close", "volume", "turnover_inr"])
                w.writerows(eod_rows)
            from pia.research import data as _d
            _d._load_eod.cache_clear()

        def add_fund(self, key, name, holdings):
            (udir / f"{key}.json").write_text(json.dumps({
                "key": key, "name": name, "asset_class": "equity", "as_of": "2026-10-31", "source": "test",
                "holdings": [{"symbol": s, "weight": w, "sector": sec} for s, w, sec in holdings]}))
            self.prices[key] = 100.0

        def kwargs(self):
            return dict(fundamentals=self.fundamentals, funds=self.funds,
                        eod=LocalEODProvider(eod_path, today=TODAY),
                        price_providers=[ManualPriceProvider(self.prices, as_of=TODAY)], today=TODAY)

    return U()


def H(sym, qty, avg, kind=InstrumentType.EQUITY, verified=True, **kw):
    return Holding(sym, kw.pop("name", sym), qty, avg, kind, verified=verified, **kw)


def action_for(report, sym):
    return next(a for a in report["actions"] if a["symbol"] == sym)
