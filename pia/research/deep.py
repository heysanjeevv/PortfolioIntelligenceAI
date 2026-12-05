"""Deeper research checks, all computed in Python from the fundamentals file and NSE prices.

- forensic():       accounting-quality checks (accruals, cash conversion, receivable and inventory build-up,
                    other-income dependence, contingent liabilities, cash-and-debt together), Altman Z'' (emerging
                    markets), Piotroski F-score and Beneish M-score (5-variable). A model is reported only when every
                    input it needs is on file; missing inputs are listed, never guessed.
- reverse_dcf():    what growth the current price already assumes, compared with what the company delivered.
                    Value-driver model: growth costs reinvestment of growth / return-on-capital, so growth adds
                    value only when return on capital beats the cost of capital.
- scenarios():      bear / base / bull value per share with the assumptions written out.
- sector_scorecard(): the company judged against norms for its own sector (an FMCG company is expected to earn a
                    far higher ROCE than a utility), plus sector KPIs where they are on file.
- kill_criteria() / evaluate_kill(): measurable conditions that would break the investment case, fixed when a
                    stock is picked and re-checked every time its data is refreshed.

Stated assumptions (shown in the UI): tax 25%, cost of capital 12% for the business (13% cost of equity for lenders),
long-run growth after year 10 of 5%, a 25/50/25 weighting of bear/base/bull.
"""
from __future__ import annotations

import statistics
from typing import Optional

LENDERS = ("bank", "nbfc")
COST_OF_CAPITAL = 0.12
COST_OF_EQUITY_LENDER = 0.13
TERMINAL_GROWTH = 0.05
LENDER_TERMINAL_GROWTH = 0.06
DCF_YEARS = 10


def _div(a, b):
    if a is None or b in (None, 0):
        return None
    return a / b


def _g(row: dict, k: str):
    v = row.get(k)
    return v if isinstance(v, (int, float)) else None


def _reserves(row: dict):
    r = _g(row, "reserves")
    if r is None and _g(row, "equity") is not None and _g(row, "share_capital") is not None:
        r = row["equity"] - row["share_capital"]
    return r


def _check(name: str, tone: str, text: str, value=None) -> dict:
    return {"name": name, "tone": tone, "text": text, "value": None if value is None else round(value, 4)}


# ------------------------------------------------------------------ forensic
def altman_z(row: dict) -> Optional[float]:
    """Altman Z'' for emerging-market non-financial companies. None if any input is missing."""
    ta, ca, cl, eq, ebit = (_g(row, k) for k in ("total_assets", "current_assets", "current_liabilities", "equity", "ebit"))
    re = _reserves(row)
    if None in (ta, ca, cl, eq, ebit, re) or ta <= 0 or ta - eq <= 0:
        return None
    return 3.25 + 6.56 * (ca - cl) / ta + 3.26 * re / ta + 6.72 * ebit / ta + 1.05 * eq / (ta - eq)


def piotroski(prev: dict, cur: dict) -> Optional[dict]:
    """Piotroski F-score (0-9). Needs total assets for both years; reports how many of the 9 tests could be run."""
    ta0, ta1 = _g(prev, "total_assets"), _g(cur, "total_assets")
    if not ta0 or not ta1:
        return None
    tests = {}
    roa1, roa0 = _div(_g(cur, "pat"), ta1), _div(_g(prev, "pat"), ta0)
    cfo1 = _g(cur, "cfo")
    if roa1 is not None:
        tests["profitable"] = roa1 > 0
    if cfo1 is not None:
        tests["cash from operations positive"] = cfo1 > 0
    if roa1 is not None and roa0 is not None:
        tests["return on assets improved"] = roa1 > roa0
    if cfo1 is not None and _g(cur, "pat") is not None:
        tests["cash above profit"] = cfo1 > cur["pat"]
    l1, l0 = _div(_g(cur, "debt"), ta1), _div(_g(prev, "debt"), ta0)
    if l1 is not None and l0 is not None:
        tests["debt to assets fell"] = l1 <= l0
    cr1, cr0 = _div(_g(cur, "current_assets"), _g(cur, "current_liabilities")), \
        _div(_g(prev, "current_assets"), _g(prev, "current_liabilities"))
    if cr1 is not None and cr0 is not None:
        tests["current ratio improved"] = cr1 > cr0
    s1, s0 = _g(cur, "shares"), _g(prev, "shares")
    if s1 is not None and s0 is not None:
        tests["no new shares issued"] = s1 <= s0 * 1.005
    gm = lambda r: _div((_g(r, "revenue") or 0) - _g(r, "cogs"), _g(r, "revenue")) if _g(r, "cogs") is not None \
        else _div(_g(r, "ebit"), _g(r, "revenue"))  # noqa: E731
    g1, g0 = gm(cur), gm(prev)
    if g1 is not None and g0 is not None:
        tests["margin improved"] = g1 > g0
    at1, at0 = _div(_g(cur, "revenue"), ta1), _div(_g(prev, "revenue"), ta0)
    if at1 is not None and at0 is not None:
        tests["asset turnover improved"] = at1 > at0
    if len(tests) < 7:
        return None
    return {"score": sum(tests.values()), "tests_run": len(tests), "passed": [k for k, v in tests.items() if v],
            "failed": [k for k, v in tests.items() if not v]}


def beneish_m(prev: dict, cur: dict) -> Optional[float]:
    """Beneish M-score, 5-variable form. None unless every input exists for both years."""
    need = ("receivables", "revenue", "cogs", "current_assets", "net_fixed_assets", "total_assets", "depreciation")
    if any(_g(r, k) in (None, 0) and k != "receivables" or _g(r, k) is None for r in (prev, cur) for k in need):
        return None
    try:
        dsri = (cur["receivables"] / cur["revenue"]) / (prev["receivables"] / prev["revenue"])
        gm0 = (prev["revenue"] - prev["cogs"]) / prev["revenue"]
        gm1 = (cur["revenue"] - cur["cogs"]) / cur["revenue"]
        gmi = gm0 / gm1
        aq = lambda r: 1 - (r["current_assets"] + r["net_fixed_assets"]) / r["total_assets"]  # noqa: E731
        aqi = aq(cur) / aq(prev)
        sgi = cur["revenue"] / prev["revenue"]
        dr = lambda r: r["depreciation"] / (r["depreciation"] + r["net_fixed_assets"])  # noqa: E731
        depi = dr(prev) / dr(cur)
    except ZeroDivisionError:
        return None
    return -6.065 + 0.823 * dsri + 0.906 * gmi + 0.593 * aqi + 0.717 * sgi + 0.107 * depi


def forensic(f) -> dict:
    """Accounting-quality checks. Returns {score|None, checks, models, missing, note}."""
    a = f.annual
    if f.template in LENDERS:
        return {"score": None, "checks": [], "models": {}, "missing": [],
                "note": "Forensic accounting models are built for non-financial companies; lenders are judged on asset "
                        "quality and capital instead."}
    if len(a) < 2:
        return {"score": None, "checks": [], "models": {}, "missing": [], "note": "Need at least two years of data."}
    cur, prev = a[-1], a[-2]
    checks, missing = [], set()

    # 1. accruals: profit not backed by cash, scaled by assets
    pat, cfo = _g(cur, "pat"), _g(cur, "cfo")
    base = _g(cur, "total_assets") or ((_g(cur, "equity") or 0) + (_g(cur, "debt") or 0)) or None
    acc = _div(None if pat is None or cfo is None else pat - cfo, base)
    if acc is not None:
        tone = "weak" if acc > 0.10 else "ok" if acc > 0.05 else "good"
        checks.append(_check("Profit backed by cash", tone, f"Profit minus operating cash is {acc:.1%} of the company's "
                             "assets (accruals)." + (" High: a large part of profit is not arriving as cash."
                                                     if tone == "weak" else " Normal." if tone == "good" else ""), acc))
    # 2. long-run cash conversion
    pats = [_g(r, "pat") for r in a]
    cfos = [_g(r, "cfo") for r in a]
    if all(x is not None for x in pats + cfos) and sum(pats) > 0:
        cc = sum(cfos) / sum(pats)
        tone = "good" if cc >= 0.9 else "ok" if cc >= 0.7 else "weak"
        checks.append(_check("Cash conversion, all years", tone, f"Over {len(a)} years operating cash was {cc:.0%} of "
                             "reported profit." + (" Profits look real." if tone == "good" else
                                                   " Profits are not turning into cash." if tone == "weak" else ""), cc))
    # 3. receivables and 4. inventory, relative to sales
    for key, label in (("receivables", "Money owed by customers"), ("inventory", "Inventory")):
        if _g(cur, key) is None or _g(prev, key) is None:
            missing.add(key)
            continue
        d1 = _div(cur[key] * 365, _g(cur, "revenue"))
        d0 = _div(prev[key] * 365, _g(prev, "revenue"))
        if d1 is None or d0 is None:
            continue
        jump = d1 - d0
        tone = "weak" if jump > 20 and d1 > d0 * 1.25 else "ok" if jump > 10 else "good"
        checks.append(_check(label, tone, f"{label} equal {d1:.0f} days of sales, from {d0:.0f} a year earlier."
                             + (" Rising fast: sales may be booked before cash is collected." if tone == "weak" and key == "receivables"
                                else " Rising fast: stock may be piling up unsold." if tone == "weak" else ""), d1))
    # 5. other income dependence
    oi = _g(cur, "other_income")
    if oi is None:
        missing.add("other_income")
    elif pat and pat > 0:
        share = oi / pat
        tone = "weak" if share > 0.5 else "ok" if share > 0.25 else "good"
        checks.append(_check("Other income", tone, f"Other income (interest, one-offs) equals {share:.0%} of net profit."
                             + (" Profit depends heavily on non-business income." if tone == "weak" else ""), share))
    # 6. contingent liabilities
    cl = _g(cur, "contingent_liabilities")
    if cl is None:
        missing.add("contingent_liabilities")
    elif _g(cur, "equity"):
        share = cl / cur["equity"]
        tone = "weak" if share > 0.75 else "ok" if share > 0.3 else "good"
        checks.append(_check("Contingent liabilities", tone, f"Possible obligations not on the balance sheet (disputes, "
                             f"guarantees) equal {share:.0%} of shareholders' capital.", share))
    # 7. large cash and large debt together
    cash = _g(cur, "cash")
    if cash is None:
        missing.add("cash")
    elif base and _g(cur, "debt") is not None and _g(cur, "equity"):
        both = cash / base > 0.25 and cur["debt"] / cur["equity"] > 0.4
        checks.append(_check("Cash and debt together", "weak" if both else "good",
                             "Holds a lot of cash while also borrowing heavily: ask why the cash is not used to repay "
                             "debt." if both else "No unusual cash-and-debt combination.", None))
    # 8. borrowing growth vs sales growth (3 years)
    if len(a) >= 4 and all(_g(a[i], k) for i in (-4, -1) for k in ("debt", "revenue")):
        dg = (a[-1]["debt"] / a[-4]["debt"]) ** (1 / 3) - 1
        rg = (a[-1]["revenue"] / a[-4]["revenue"]) ** (1 / 3) - 1
        de = _div(cur["debt"], _g(cur, "equity"))
        if de is not None and de > 0.5 and dg > rg + 0.15:
            checks.append(_check("Borrowing vs sales", "weak", f"Debt grew {dg:.0%} a year over 3 years, sales only "
                                 f"{rg:.0%}.", dg))

    models: dict = {}
    z = altman_z(cur)
    if z is None:
        missing.update(k for k in ("total_assets", "current_assets", "current_liabilities") if _g(cur, k) is None)
        if _reserves(cur) is None:
            missing.add("reserves")
    else:
        zone = "safe" if z > 5.85 else "grey" if z >= 4.35 else "distress"
        models["altman_z"] = {"value": round(z, 2), "zone": zone,
                              "text": f"Altman Z'' {z:.1f}: {zone} zone (above 5.85 safe, below 4.35 distress)."}
    pf = piotroski(prev, cur)
    if pf:
        models["piotroski"] = {**pf, "text": f"Piotroski F-score {pf['score']} of {pf['tests_run']} tests passed "
                                             "(7+ strong, 3 or less weak)."}
    m = beneish_m(prev, cur)
    if m is None:
        missing.update(k for k in ("cogs", "net_fixed_assets", "depreciation") if _g(cur, k) is None)
    else:
        zone = "high" if m > -1.78 else "grey" if m > -2.22 else "low"
        models["beneish_m"] = {"value": round(m, 2), "zone": zone,
                               "text": f"Beneish M-score {m:.2f}: {zone} chance of earnings manipulation "
                                       "(above -1.78 is a warning; fast growth alone can push it up)."}

    n = len(checks) + len(models)
    if n < 3:
        return {"score": None, "checks": checks, "models": models, "missing": sorted(missing),
                "note": "Not enough balance-sheet detail for accounting checks yet."}
    s = 90.0
    for c in checks:
        s -= 25 if c["tone"] == "weak" else 8 if c["tone"] == "ok" else 0
    if "altman_z" in models:
        s -= {"distress": 25, "grey": 8}.get(models["altman_z"]["zone"], 0)
    if "piotroski" in models:
        p = models["piotroski"]["score"]
        s += 5 if p >= 7 else -15 if p <= 3 else 0
    if "beneish_m" in models:
        s -= {"high": 20, "grey": 6}.get(models["beneish_m"]["zone"], 0)
    s = max(0.0, min(100.0, s))
    red = [c["name"] for c in checks if c["tone"] == "weak"] + \
          [k for k, v in models.items() if v.get("zone") in ("distress", "high")]
    return {"score": s, "checks": checks, "models": models, "missing": sorted(missing), "red_flags": red,
            "note": f"{len(checks)} checks and {len(models)} model(s) run" +
                    (f"; {len(missing)} input(s) missing" if missing else "") + "."}


# ------------------------------------------------------------------ DCF helpers
TAX = 0.25


def _value(nopat: float, g: float, r: float, tg: float, roic: float, years: int = DCF_YEARS) -> float:
    """Value-driver DCF: profit grows at g; to grow, the business reinvests g/ROIC of after-tax operating profit,
    so growth only adds value when ROIC is above the cost of capital."""
    pv, np_ = 0.0, nopat
    for t in range(1, years + 1):
        np_ *= 1 + g
        pv += np_ * (1 - g / roic) / (1 + r) ** t
    return pv + np_ * (1 + tg) * (1 - tg / roic) / (r - tg) / (1 + r) ** years


def _driver_base(f, m: dict) -> tuple[Optional[float], Optional[float], str]:
    """(after-tax operating profit, after-tax ROIC, description)."""
    last = f.annual[-1]
    ebit, roce = _g(last, "ebit"), m.get("roce")
    cap = (_g(last, "equity") or 0) + (_g(last, "debt") or 0) - (_g(last, "cash") or 0)
    if ebit is not None and _g(last, "cash") is not None and cap > 0:
        roce = ebit / cap                       # operating capital: cash earns little and is valued separately
    if ebit is None or roce is None:
        return None, None, "operating profit or capital employed missing"
    if ebit <= 0:
        return None, None, "operating profit is not positive, so a cash-flow valuation is not meaningful"
    roic = max(roce * (1 - TAX), 0.02)
    return ebit * (1 - TAX), roic, (f"after-tax operating profit Rs {ebit * (1 - TAX):,.0f} Cr, after-tax return on "
                                    f"capital {roic:.0%}, reinvesting growth/return-on-capital of profit each year")


def _hist_growth(m: dict) -> Optional[float]:
    g = [x for x in (m.get("revenue_cagr"), m.get("pat_cagr")) if x is not None]
    return min(g) if g else None


def reverse_dcf(f, m: dict, price: Optional[float]) -> Optional[dict]:
    """What growth the current share price already assumes."""
    last = f.annual[-1] if f.annual else {}
    sh = _g(last, "shares")
    if not price or not sh:
        return None
    mcap = price * sh
    hist = _hist_growth(m)
    if f.template in LENDERS:
        bv = _g(last, "equity")
        roe = m.get("roe")
        if not bv or roe is None:
            return None
        pb = mcap / bv
        r, g = COST_OF_EQUITY_LENDER, LENDER_TERMINAL_GROWTH
        implied_roe = pb * (r - g) + g
        gap = implied_roe - roe
        tone = "good" if gap <= -0.02 else "ok" if gap <= 0.02 else "weak"
        return {"kind": "roe", "implied": implied_roe, "actual": roe, "price_to_book": pb, "tone": tone,
                "text": f"At {pb:.1f}x book value the price assumes a lasting ROE of about {implied_roe:.1%}; the "
                        f"latest ROE is {roe:.1%}. " + ("The price asks for less than it earns now." if tone == "good" else
                                                         "Roughly in line with what it earns." if tone == "ok" else
                                                         "The price needs returns above today's."),
                "assumptions": f"cost of equity {r:.0%}, long-run growth {g:.0%}"}
    nopat, roic, why = _driver_base(f, m)
    if nopat is None:
        return {"kind": "growth", "implied": None, "text": f"Reverse DCF not run: {why}.", "tone": "info"}
    ev = mcap + (_g(last, "debt") or 0) - (_g(last, "cash") or 0)
    r, tg = COST_OF_CAPITAL, TERMINAL_GROWTH
    assumptions = (f"{why}; cost of capital {r:.0%}; growth after year {DCF_YEARS} {tg:.0%}"
                   + ("" if _g(last, "cash") is not None else "; cash not on file, so not subtracted"))
    if roic <= r + 0.005:
        no_growth = _value(nopat, 0.0, r, tg, roic)
        return {"kind": "growth", "implied": None, "actual": hist, "tone": "weak", "enterprise_value_cr": round(ev),
                "unexplained": ev > no_growth * 1.25, "max_value_cr": round(no_growth),
                "text": f"After-tax return on capital ({roic:.0%}) is not above the {r:.0%} cost of capital, so growth "
                        f"adds no value. The business is worth about Rs {no_growth:,.0f} Cr as it is, against Rs "
                        f"{ev:,.0f} Cr at today's price: the price assumes returns on capital improve.",
                "assumptions": assumptions}
    # value is not always monotonic in growth (growth must be paid for), so scan a grid, then bisect the first bracket
    grid = [-0.20 + 0.005 * i for i in range(int((min(0.60, roic - 0.001) + 0.20) / 0.005) + 1)]
    vals = [_value(nopat, g, r, tg, roic) for g in grid]
    best = max(range(len(vals)), key=lambda i: vals[i])
    if ev > vals[best]:
        return {"kind": "growth", "implied": None, "actual": hist, "tone": "weak", "enterprise_value_cr": round(ev),
                "unexplained": True, "max_value_cr": round(vals[best]),
                "text": f"No growth rate explains today's price at the current return on capital ({roic:.0%} after tax): "
                        f"the most the business is worth on this model is about Rs {vals[best]:,.0f} Cr (growing "
                        f"{grid[best]:.0%} a year), against Rs {ev:,.0f} Cr at today's price. The price assumes returns on "
                        f"capital rise, or growth lasts well beyond {DCF_YEARS} years.",
                "assumptions": assumptions}
    if ev <= vals[0]:
        implied = grid[0]
    else:
        i = next(i for i in range(1, best + 1) if vals[i] >= ev)
        lo, hi = grid[i - 1], grid[i]
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if _value(nopat, mid, r, tg, roic) < ev else (lo, mid)
        implied = (lo + hi) / 2
    if hist is None:
        tone, judge = "info", "No growth history to compare with."
    else:
        gap = implied - hist
        tone = "good" if gap <= -0.03 else "ok" if gap <= 0.03 else "weak"
        judge = (f"It delivered {hist:.0%} a year over the last {m.get('cagr_years')} years, so the price "
                 + ("asks for less than its record: undemanding." if tone == "good" else
                    "is in line with its record." if tone == "ok" else
                    "needs faster growth than it has delivered: demanding." if gap <= 0.10 else
                    "needs much faster growth than it has delivered: very demanding."))
    return {"kind": "growth", "implied": implied, "actual": hist, "tone": tone, "enterprise_value_cr": round(ev),
            "text": f"Today's price assumes operating profit grows about {implied:.0%} a year for {DCF_YEARS} years. {judge}",
            "assumptions": assumptions}


def scenarios(f, m: dict, price: Optional[float]) -> Optional[dict]:
    """Bear / base / bull value per share, weighted 25/50/25. Assumptions are part of the output."""
    last = f.annual[-1] if f.annual else {}
    sh = _g(last, "shares")
    if not sh:
        return None
    out = {}
    if f.template in LENDERS:
        roe, bv = m.get("roe"), _g(last, "equity")
        if roe is None or not bv:
            return None
        r, g = COST_OF_EQUITY_LENDER, LENDER_TERMINAL_GROWTH
        for k, d, txt in (("bear", -0.04, "ROE 4 points lower (bad-loan cycle)"), ("base", 0.0, "ROE stays where it is"),
                          ("bull", 0.02, "ROE 2 points higher")):
            e = max(roe + d, 0.0)
            pb = max((e - g) / (r - g), 0.2)
            out[k] = {"value": bv * pb / sh, "assumption": f"{txt}: ROE {e:.1%}, justified {pb:.1f}x book"}
        out["basis"] = f"book value Rs {bv:,.0f} Cr, cost of equity {r:.0%}"
    else:
        nopat, roic, why = _driver_base(f, m)
        hist = _hist_growth(m)
        if nopat is None or hist is None:
            return None
        gb = max(0.0, min(hist, 0.18))
        net_debt = (_g(last, "debt") or 0) - (_g(last, "cash") or 0)
        if roic > COST_OF_CAPITAL + 0.01:
            specs = (("bear", max(gb - 0.06, -0.02), roic * 0.8, "growth 6 points below its record, return on capital 20% lower"),
                     ("base", gb, roic, "growth at its record (capped at 18%)"),
                     ("bull", min(gb + 0.04, 0.25), roic * 1.1, "growth 4 points above its record, return on capital 10% higher"))
        else:   # returns below the cost of capital: the swing factor is return on capital, not growth
            specs = (("bear", gb, roic * 0.8, "return on capital 20% lower"),
                     ("base", gb, roic, "return on capital stays where it is"),
                     ("bull", gb, COST_OF_CAPITAL + 0.03, f"return on capital rises to {COST_OF_CAPITAL + 0.03:.0%} (turnaround)"))
        for k, g, rc, txt in specs:
            rc = max(rc, 0.02)
            v = (_value(nopat * rc / roic, g, COST_OF_CAPITAL, TERMINAL_GROWTH, rc) - net_debt) / sh
            out[k] = {"value": max(v, 0.0), "assumption": f"{txt}: {g:.0%} a year for {DCF_YEARS} years, ROIC {rc:.0%}"}
        out["basis"] = why
    w = 0.25 * out["bear"]["value"] + 0.5 * out["base"]["value"] + 0.25 * out["bull"]["value"]
    res = {**out, "weighted": w, "weights": "25% bear, 50% base, 25% bull"}
    if price:
        res["upside"] = w / price - 1
        res["bear_downside"] = out["bear"]["value"] / price - 1
    return res


def scenario_score(sc: Optional[dict]) -> Optional[float]:
    if not sc or sc.get("upside") is None:
        return None
    from .analysts import _band
    s = _band(sc["upside"], [(-0.6, 5), (-0.25, 25), (0.0, 50), (0.15, 72), (0.30, 90)])
    if sc["bear_downside"] < -0.5:
        s -= 10
    return max(0.0, s)


# ------------------------------------------------------------------ sector scorecards
# norms: roce/margin "good" and "ok" levels, debt/equity tolerance, growth expectation.
_N = lambda roce, margin, de, growth: {"roce": roce, "margin": margin, "de": de, "growth": growth}  # noqa: E731
SECTORS = {
    "bank": {"title": "Bank", "match": ("bank",), "norms": None,
             "kpis": [("casa_pct", "Low-cost deposits (CASA)", [(25, 20), (35, 55), (45, 85)], "%"),
                      ("credit_cost_pct", "Credit cost", [(0.5, 90), (1.0, 70), (2.0, 35), (3.0, 10)], "%"),
                      ("pcr_pct", "Provision cover", [(50, 20), (65, 55), (75, 80)], "%"),
                      ("nnpa_pct", "Net bad loans", [(0.5, 90), (1.0, 75), (2.5, 35)], "%")]},
    "nbfc": {"title": "NBFC / lender", "match": ("nbfc", "finance", "housing finance", "lending"), "norms": None,
             "kpis": [("aum_growth_pct", "Loan book growth", [(5, 25), (15, 65), (25, 85)], "%"),
                      ("credit_cost_pct", "Credit cost", [(1.0, 85), (2.0, 60), (3.5, 25)], "%")]},
    "insurance": {"title": "Insurance", "match": ("insurance",), "norms": _N(0.12, 0.05, 1.0, 0.12),
                  "kpis": [("solvency_ratio", "Solvency ratio", [(1.5, 20), (1.8, 55), (2.2, 85)], "x"),
                           ("vnb_margin_pct", "New-business margin", [(15, 30), (22, 60), (28, 85)], "%"),
                           ("persistency_13m_pct", "13-month persistency", [(75, 30), (82, 60), (88, 85)], "%"),
                           ("combined_ratio_pct", "Combined ratio", [(95, 85), (102, 55), (110, 20)], "%")]},
    "it": {"title": "IT services", "match": ("information technology", "it services", "software", "it -"),
           "norms": _N((0.20, 0.30), (0.15, 0.22), 0.3, 0.08),
           "kpis": [("cc_revenue_growth_pct", "Constant-currency growth", [(0, 20), (5, 55), (10, 80), (15, 92)], "%"),
                    ("attrition_pct", "Staff attrition", [(10, 90), (15, 70), (20, 45), (28, 15)], "%")]},
    "fmcg": {"title": "FMCG", "match": ("fast moving consumer", "fmcg", "food", "beverage", "personal care", "tobacco"),
             "norms": _N((0.25, 0.40), (0.12, 0.20), 0.3, 0.08),
             "kpis": [("volume_growth_pct", "Volume growth", [(0, 20), (4, 55), (8, 80), (12, 92)], "%")]},
    "pharma": {"title": "Pharma & healthcare", "match": ("healthcare", "pharma", "hospital", "diagnostic"),
               "norms": _N((0.14, 0.20), (0.15, 0.22), 0.5, 0.10),
               "kpis": [("rd_pct_sales", "R&D spend", [(2, 40), (5, 65), (8, 80)], "% of sales"),
                        ("usfda_open_issues", "Open US FDA warnings/OAIs", [(0, 90), (1, 50), (3, 10)], "count")]},
    "auto": {"title": "Auto & components", "match": ("automobile", "auto"),
             "norms": _N((0.14, 0.20), (0.08, 0.13), 0.6, 0.10),
             "kpis": [("volume_growth_pct", "Volume growth", [(-5, 15), (3, 50), (10, 80)], "%")]},
    "cement": {"title": "Cement & building materials", "match": ("cement", "construction materials"),
               "norms": _N((0.09, 0.14), (0.10, 0.17), 1.0, 0.08),
               "kpis": [("ebitda_per_tonne", "EBITDA per tonne", [(600, 20), (900, 55), (1200, 85)], "Rs"),
                        ("capacity_utilisation_pct", "Capacity used", [(60, 25), (72, 60), (82, 85)], "%")]},
    "metals": {"title": "Metals & mining", "match": ("metal", "mining", "steel", "aluminium"),
               "norms": _N((0.10, 0.16), (0.10, 0.18), 1.0, 0.06),
               "kpis": [("capacity_utilisation_pct", "Capacity used", [(65, 25), (78, 60), (88, 85)], "%")]},
    "oil_gas": {"title": "Oil, gas & fuels", "match": ("oil", "gas", "consumable fuels", "petroleum", "refin"),
                "norms": _N((0.09, 0.14), (0.06, 0.12), 1.0, 0.06), "kpis": []},
    "power": {"title": "Power & utilities", "match": ("power", "utilit", "electric"),
              "norms": _N((0.08, 0.12), (0.15, 0.25), 2.0, 0.07),
              "kpis": [("plf_pct", "Plant load factor", [(55, 25), (70, 60), (82, 85)], "%")]},
    "capital_goods": {"title": "Capital goods & construction", "match": ("capital goods", "construction", "engineering", "defence"),
                      "norms": _N((0.14, 0.20), (0.09, 0.14), 0.6, 0.12),
                      "kpis": [("order_book_to_sales", "Order book / annual sales", [(1, 20), (2, 55), (3, 85)], "x")]},
    "chemicals": {"title": "Chemicals", "match": ("chemical", "fertili", "agro"),
                  "norms": _N((0.14, 0.20), (0.12, 0.18), 0.6, 0.10),
                  "kpis": [("capacity_utilisation_pct", "Capacity used", [(60, 25), (75, 60), (85, 85)], "%")]},
    "realty": {"title": "Real estate", "match": ("realty", "real estate", "property"),
               "norms": _N((0.08, 0.13), (0.15, 0.25), 0.8, 0.10),
               "kpis": [("presales_growth_pct", "Pre-sales growth", [(0, 20), (12, 60), (25, 85)], "%")]},
    "telecom": {"title": "Telecom", "match": ("telecom",), "norms": _N((0.07, 0.12), (0.15, 0.25), 2.0, 0.08),
                "kpis": [("arpu_growth_pct", "Revenue per user growth", [(0, 25), (6, 60), (12, 85)], "%")]},
    "consumer": {"title": "Consumer durables, retail & services", "match": ("consumer durable", "consumer services", "retail", "textile", "media"),
                 "norms": _N((0.15, 0.22), (0.07, 0.12), 0.5, 0.12),
                 "kpis": [("same_store_growth_pct", "Same-store sales growth", [(0, 25), (6, 60), (12, 85)], "%")]},
    "generic": {"title": "General", "match": (), "norms": _N((0.12, 0.18), (0.08, 0.15), 1.0, 0.08), "kpis": []},
}


def sector_key(f, industry: Optional[str] = None) -> str:
    if f.template == "bank":
        return "bank"
    if f.template == "nbfc":
        return "nbfc"
    text = f"{f.sector or ''} | {industry or ''}".lower()
    for k, s in SECTORS.items():
        if k in ("bank", "nbfc", "generic"):
            continue
        if any(w in text for w in s["match"]):
            return k
    if "financial" in text:
        return "nbfc"
    return "generic"


def sector_scorecard(f, m: dict, industry: Optional[str] = None) -> dict:
    from .analysts import _band
    key = sector_key(f, industry)
    sc = SECTORS[key]
    items, parts = [], []

    def add(label, value, pts, text, unit=""):
        s = _band(value, pts)
        items.append({"label": label, "value": None if value is None else round(value, 4), "unit": unit,
                      "score": None if s is None else round(s), "text": text})
        if s is not None:
            parts.append(s)

    n = sc["norms"]
    if n:
        (rok, rgood), (mok, mgood) = n["roce"] if isinstance(n["roce"], tuple) else (n["roce"] * 0.7, n["roce"]), \
            n["margin"] if isinstance(n["margin"], tuple) else (n["margin"] * 0.7, n["margin"])
        r = m.get("roce")
        add("Return on capital vs sector", r, [(0, 5), (rok * 0.6, 30), (rok, 55), (rgood, 82), (rgood * 1.4, 95)],
            f"Sector norm: {rok:.0%} is acceptable, {rgood:.0%} is good." if r is not None else "ROCE not available.", "%")
        mg = m.get("op_margin")
        add("Operating margin vs sector", mg, [(0, 10), (mok * 0.6, 30), (mok, 55), (mgood, 82), (mgood * 1.4, 95)],
            f"Sector norm: {mok:.0%} acceptable, {mgood:.0%} good.", "%")
        de = m.get("debt_equity")
        add("Debt vs sector tolerance", de, [(0, 95), (n["de"] * 0.5, 80), (n["de"], 55), (n["de"] * 2, 15)],
            f"Up to {n['de']:.1f}x debt/equity is normal in this sector.", "x")
        g = m.get("revenue_cagr")
        add("Sales growth vs sector", g, [(-0.05, 10), (0, 25), (n["growth"], 60), (n["growth"] * 1.8, 88)],
            f"Sector norm: about {n['growth']:.0%} a year.", "%")
    else:   # lenders: use the bank metrics already computed
        add("Return on assets", m.get("roa"), [(0, 5), (0.008, 40), (0.012, 60), (0.017, 85)],
            "1.5%+ is strong for a lender.", "%")
        add("Gross bad loans", m.get("gnpa_pct"), [(1, 95), (2.5, 70), (5, 35), (9, 5)], "Under 2.5% is healthy.", "%")
        add("Capital adequacy", m.get("car_pct"), [(11.5, 10), (14, 55), (17, 85)], "Regulatory minimum about 11.5%.", "%")
        add("Net interest margin", m.get("nim_pct"), [(2, 15), (3, 55), (4, 80)], "Spread between lending and borrowing.", "%")
    kp = getattr(f, "sector_kpis", None) or {}
    missing = []
    for k, label, pts, unit in sc["kpis"]:
        v = kp.get(k)
        if v is None:
            missing.append(label)
            continue
        higher = pts[-1][1] > pts[0][1]
        good = next((x for x, sc_ in (reversed(pts) if not higher else pts) if sc_ >= 75), pts[-1][0] if higher else pts[0][0])
        u = "%" if unit.startswith("%") else "" if unit in ("count",) else " " + unit
        add(label, v, pts, f"{'Good at' if higher else 'Good below'} {'Rs ' if unit == 'Rs' else ''}{good:g}"
            f"{'' if unit == 'Rs' else u}{' of sales' if unit == '% of sales' else ''} (sector data, collected).", unit)
    # computed sector KPI: net debt / EBITDA where depreciation is known
    last = f.annual[-1] if f.annual else {}
    if f.template not in LENDERS and _g(last, "ebit") is not None and _g(last, "depreciation") is not None:
        ebitda = last["ebit"] + last["depreciation"]
        nd = (_g(last, "debt") or 0) - (_g(last, "cash") or 0)
        if ebitda > 0:
            add("Net debt / EBITDA", nd / ebitda, [(-1, 95), (0.5, 85), (1.5, 65), (3, 30), (5, 5)],
                f"Net debt is {nd / ebitda:.1f} years of operating profit (computed).", "x")
    score = statistics.mean(parts) if len(parts) >= 3 else None
    return {"sector": key, "title": sc["title"], "score": score, "items": items, "kpis_missing": missing,
            "note": f"Judged against {sc['title'].lower()} norms" + (f"; sector KPIs not on file: {', '.join(missing)}"
                                                                     if missing else "") + "."}


def peers(symbol: str, industry: Optional[str]) -> list[dict]:
    """Researched companies in the same NSE industry, with the comparison numbers."""
    if not industry:
        return []
    from ..market import members
    from .analysts import compute_metrics
    from .data import FundamentalsStore
    st = FundamentalsStore()
    out = []
    for sym, mem in members.members().items():
        if mem.get("industry") != industry:
            continue
        f = st.get(sym)
        if not f or f.is_demo:
            continue
        m = compute_metrics(f)
        out.append({"symbol": sym, "name": f.name, "self": sym == symbol.upper(), "roce": m.get("roce"), "roe": m.get("roe"),
                    "revenue_cagr": m.get("revenue_cagr"), "op_margin": m.get("op_margin"),
                    "debt_equity": m.get("debt_equity")})
    return out


# ------------------------------------------------------------------ kill criteria
def kill_criteria(f, m: dict, fz: Optional[dict] = None) -> list[dict]:
    """Measurable conditions that would break the case, set from today's numbers."""
    out = []

    def add(key, op, limit, text):
        out.append({"key": key, "op": op, "limit": round(limit, 4), "text": text})

    if f.template in LENDERS:
        if m.get("gnpa_pct") is not None:
            add("gnpa_pct", "<=", m["gnpa_pct"] + 1.5, f"Gross bad loans stay below {m['gnpa_pct'] + 1.5:.1f}%")
        add("car_pct", ">=", 12.0, "Capital adequacy stays above 12%")
        if m.get("roa") is not None:
            add("roa", ">=", max(m["roa"] - 0.004, 0.005), f"Return on assets stays above {max(m['roa'] - 0.004, 0.005):.1%}")
    else:
        if m.get("roce") is not None:
            lim = max(0.10, m["roce"] - 0.05)
            add("roce", ">=", lim, f"Return on capital stays above {lim:.0%}")
        if m.get("op_margin") is not None:
            lim = max(0.0, m["op_margin"] - 0.04)
            add("op_margin", ">=", lim, f"Operating margin stays above {lim:.0%}")
        add("cfo_to_pat_3y", ">=", 0.7, "At least 70% of profit arrives as cash (3 years)")
        de = m.get("debt_equity")
        if de is not None:
            lim = max(de + 0.5, 1.0)
            add("debt_equity", "<=", lim, f"Debt stays below {lim:.1f}x equity")
    add("revenue_growth_1y", ">=", -0.05, "Sales do not fall more than 5% in a year")
    add("promoter_pledge_pct", "<=", 10.0, "Promoters pledge less than 10% of their shares")
    add("promoter_drop_1y", "<=", 5.0, "Promoter stake does not fall more than 5 points in a year")
    if fz is not None and fz.get("score") is not None:
        add("forensic_red_flags", "<=", float(len(fz.get("red_flags", []))), "No new accounting red flags")
    return out


def current_values(f, m: dict, fz: Optional[dict] = None) -> dict:
    a = f.annual
    g = f.governance or {}
    v = dict(m)
    if len(a) >= 2 and _g(a[-1], "revenue") and _g(a[-2], "revenue"):
        v["revenue_growth_1y"] = a[-1]["revenue"] / a[-2]["revenue"] - 1
    v["promoter_pledge_pct"] = g.get("promoter_pledge_pct")
    if g.get("promoter_holding_pct") is not None and g.get("promoter_holding_pct_1y_ago") is not None:
        v["promoter_drop_1y"] = g["promoter_holding_pct_1y_ago"] - g["promoter_holding_pct"]
    if fz is not None and fz.get("score") is not None:
        v["forensic_red_flags"] = float(len(fz.get("red_flags", [])))
    return v


def evaluate_kill(criteria: list[dict], values: dict) -> dict:
    res = []
    for c in criteria:
        now = values.get(c["key"])
        if now is None:
            st = "unknown"
        else:
            ok = now >= c["limit"] if c["op"] == ">=" else now <= c["limit"]
            st = "ok" if ok else "breached"
        res.append({**c, "now": None if now is None else round(now, 4), "status": st})
    br = sum(1 for r in res if r["status"] == "breached")
    status = "intact" if br == 0 else "weakening" if br == 1 else "broken"
    return {"status": status, "breached": br, "checked": sum(1 for r in res if r["status"] != "unknown"), "criteria": res}
