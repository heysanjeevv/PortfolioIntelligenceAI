"""Plain-language explanation of a company's numbers. Every figure here is computed in Python from the
fundamentals file and NSE prices; the wording only describes them."""
from __future__ import annotations

from datetime import date
from typing import Optional


def _pct(x: Optional[float], d: int = 0) -> str:
    return "n/a" if x is None else f"{x * 100:.{d}f}%"


def _item(topic: str, tone: str, text: str) -> dict:
    return {"topic": topic, "tone": tone, "text": text}        # tone: good | ok | weak | info


def explain_fundamentals(f, m: dict) -> list[dict]:
    out = []
    yrs = m.get("cagr_years")
    rc, pc = m.get("revenue_cagr"), m.get("pat_cagr")
    if rc is not None:
        tone = "good" if rc >= 0.12 else "ok" if rc >= 0.06 else "weak"
        out.append(_item("Sales growth", tone, f"Sales grew {_pct(rc)} a year over the last {yrs} years."
                         + (" That is faster than the economy." if rc >= 0.10 else " That is slow." if rc < 0.06 else "")))
    if pc is not None:
        tone = "good" if pc >= 0.12 else "ok" if pc >= 0.05 else "weak"
        out.append(_item("Profit growth", tone, f"Net profit grew {_pct(pc)} a year over {yrs} years."
                         + (" Profit is growing faster than sales: margins are improving." if rc is not None and pc > rc + 0.02 else
                            " Profit is growing slower than sales: margins are shrinking." if rc is not None and pc < rc - 0.02 else "")))
    if f.template in ("bank", "nbfc"):
        if m.get("roa") is not None:
            out.append(_item("Profitability", "good" if m["roa"] >= 0.015 else "ok" if m["roa"] >= 0.009 else "weak",
                             f"Earns {_pct(m['roa'], 1)} on its total assets a year (1.5%+ is strong for a lender)."))
        if m.get("gnpa_pct") is not None:
            g = m["gnpa_pct"]
            out.append(_item("Bad loans", "good" if g <= 2 else "ok" if g <= 4 else "weak",
                             f"{g:.1f}% of its loans are not being repaid (gross NPA). Under 2% is healthy."))
        if m.get("car_pct") is not None:
            c = m["car_pct"]
            out.append(_item("Safety buffer", "good" if c >= 15 else "ok" if c >= 12 else "weak",
                             f"Capital adequacy is {c:.1f}% (the regulator's minimum is about 11.5%)."))
    else:
        if m.get("roce") is not None:
            r = m["roce"]
            out.append(_item("Return on capital", "good" if r >= 0.18 else "ok" if r >= 0.12 else "weak",
                             f"For every Rs 100 invested in the business it earns about Rs {r * 100:.0f} a year "
                             f"before interest and tax (ROCE {_pct(r)}). Above 15% is good."))
        if m.get("op_margin") is not None:
            out.append(_item("Margin", "info", f"Out of every Rs 100 of sales, about Rs {m['op_margin'] * 100:.0f} is "
                                               "operating profit."))
        de = m.get("debt_equity")
        if de is not None:
            out.append(_item("Debt", "good" if de <= 0.3 else "ok" if de <= 1 else "weak",
                             "Almost no debt." if de < 0.05 else f"Debt is {de:.1f} times its own capital (equity)."
                             + (" Comfortable." if de <= 0.5 else " High: watch interest costs." if de > 1 else "")))
        cp = m.get("cfo_to_pat_3y")
        if cp is not None:
            out.append(_item("Cash vs profit", "good" if cp >= 0.9 else "ok" if cp >= 0.7 else "weak",
                             f"Over 3 years it turned {cp * 100:.0f}% of reported profit into actual cash."
                             + (" Profits look real." if cp >= 0.9 else " Some profit is not coming in as cash." if cp < 0.7 else "")))
        if m.get("fcf_years_known"):
            out.append(_item("Free cash", "good" if m["fcf_positive_years"] == m["fcf_years_known"] else
                             "ok" if m["fcf_positive_years"] >= m["fcf_years_known"] / 2 else "weak",
                             f"Had cash left after investing in {m['fcf_positive_years']} of {m['fcf_years_known']} years."))
    gov = f.governance or {}
    ph, ph0 = gov.get("promoter_holding_pct"), gov.get("promoter_holding_pct_1y_ago")
    if ph is not None:
        chg = None if ph0 is None else ph - ph0
        out.append(_item("Promoter holding", "weak" if chg is not None and chg <= -2 else "info",
                         f"Promoters own {ph:.1f}% of the company"
                         + ("." if chg is None else f", {abs(chg):.1f} points {'less' if chg < 0 else 'more'} than a year ago."
                            if abs(chg) >= 0.1 else ", about the same as a year ago.")))
    if gov.get("promoter_pledge_pct") is not None:
        p = gov["promoter_pledge_pct"]
        out.append(_item("Promoter pledge", "good" if p == 0 else "ok" if p < 10 else "weak",
                         "Promoters have not pledged shares." if p == 0 else f"Promoters have pledged {p:.0f}% of their shares."))
    return out


def explain_deep(d: dict, price: Optional[float]) -> list[dict]:
    """Headline points from the deeper checks (each already computed in deep.py)."""
    out = []
    fz = d.get("forensic") or {}
    if fz.get("score") is not None:
        reds = fz.get("red_flags") or []
        out.append(_item("Accounting checks", "weak" if reds else "good" if fz["score"] >= 75 else "ok",
                         (f"Red flags: {', '.join(reds).lower()}." if reds else "No accounting red flags in the checks that could be run.")
                         + f" ({fz['note']})"))
    rd = d.get("reverse_dcf") or {}
    if rd.get("text"):
        out.append(_item("What the price assumes", rd.get("tone", "info"), rd["text"]))
    sc = d.get("scenarios") or {}
    if sc.get("weighted") is not None and price:
        out.append(_item("Bear / base / bull", "good" if sc["upside"] >= 0.15 else "ok" if sc["upside"] >= -0.10 else "weak",
                         f"Cash-flow value per share: bear Rs {sc['bear']['value']:,.0f}, base Rs {sc['base']['value']:,.0f}, "
                         f"bull Rs {sc['bull']['value']:,.0f}; weighted Rs {sc['weighted']:,.0f} against Rs {price:,.0f} today "
                         f"({sc['upside']:+.0%})."))
    ss = d.get("sector") or {}
    if ss.get("score") is not None:
        out.append(_item("Against its sector", "good" if ss["score"] >= 70 else "ok" if ss["score"] >= 50 else "weak",
                         f"Scores {ss['score']:.0f}/100 against {ss['title']} norms."))
    kc = d.get("kill_criteria") or {}
    if kc.get("checked"):
        out.append(_item("Kill criteria", {"intact": "good", "weakening": "ok", "broken": "weak"}[kc["status"]],
                         f"{kc['checked'] - kc['breached']} of {kc['checked']} conditions that would break the case are "
                         f"still met." + (" Review the breached ones." if kc["breached"] else "")))
    return out


def explain_price(pf: Optional[dict]) -> list[dict]:
    if not pf:
        return []
    out = [_item("Last year", "info", f"The share price moved {_pct(pf['ret_1y'])} over the last {pf['sessions']} "
                                      f"trading days and is {_pct(-pf['from_high'])} below its 1-year high.")]
    if pf["volatility"] is not None:
        v = pf["volatility"]
        out.append(_item("Ups and downs", "good" if v < 0.25 else "ok" if v < 0.38 else "weak",
                         f"Typical yearly swing about {_pct(v)}; its worst fall in the year was {_pct(pf['max_drawdown'])}."))
    if pf["beta"] is not None:
        b = pf["beta"]
        out.append(_item("Versus the market", "info", f"When Nifty 50 moves 1%, it has tended to move about {b:.1f}%."))
    return out


def stock_profile(symbol: str, today: Optional[date] = None) -> dict:
    """Everything the Stocks page shows for one company."""
    from ..market import members, scan
    from .analysts import compute_metrics
    from .data import FundamentalsStore, LocalEODProvider, PriceChain
    today = today or date.today()
    sym = symbol.upper()
    eod = LocalEODProvider(today=today)
    pf = scan.price_facts(eod.history(sym), scan._index_closes())
    store = FundamentalsStore()
    f = store.get(sym)
    rs = scan.research_status(sym, store, eod, PriceChain([eod]), today)
    m = compute_metrics(f) if f else {}
    mem = members.members().get(sym, {})
    out = {"symbol": sym, "name": (f.name if f else None) or mem.get("name") or sym, "industry": mem.get("industry"),
           "tier": members.tier(sym), "price": pf, "research": rs, "price_points": explain_price(pf),
           "fundamental_points": explain_fundamentals(f, m) if f else [],
           "annual": [{k: r.get(k) for k in ("fy", "revenue", "pat", "cfo", "debt", "equity")} for r in (f.annual if f else [])],
           "thesis": (f.thesis if f else {}) or {}, "is_demo": bool(f and f.is_demo), "deep": {}, "peers": [],
           "contradictions": []}
    if f and not f.is_demo:
        from .analysts import research_stock
        from .deep import peers
        from .data import sector_for
        res = research_stock(sym, f.name, f, PriceChain([eod]).resolve(sym).quote, eod, today, sector_for(sym, f))
        out["deep"], out["contradictions"] = res.deep, res.contradictions
        out["peers"] = peers(sym, mem.get("industry"))
        out["deep_points"] = explain_deep(res.deep, pf["close"] if pf else None)
    else:
        out["deep_points"] = []
    good = sum(1 for x in out["fundamental_points"] if x["tone"] == "good")
    weak = sum(1 for x in out["fundamental_points"] if x["tone"] == "weak")
    if not f:
        out["summary"] = "No company data yet, so the app cannot judge the business. Research it with AI to see the full picture."
    else:
        out["summary"] = (f"{good} strong point(s) and {weak} weak point(s) in the numbers. "
                          f"Verdict: {rs.get('label', '')}." + (" Data is AI-collected; check it before relying on it."
                                                                if not rs.get("checked_by_user") else ""))
    return out
