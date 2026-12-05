"""Deterministic research analysts.

Each analyst looks at one dimension, scores it 0-100 (or ``None`` when the
data is not there), and returns the evidence behind the score: metric,
value, period and source. The analysts do not vote. Disagreements are kept
and reported as contradictions, because "good business, expensive price"
is information, not noise to average away.

Sector templates: lenders (bank/nbfc) are judged on ROA, asset quality and
capital, not debt/equity or ROCE, which mean little for a balance sheet that
is mostly borrowed money by design.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from ..engines import quant
from .data import Fundamentals, LocalEODProvider

LENDERS = ("bank", "nbfc")
COST_OF_EQUITY = 0.13       # stated assumption, shown in reports
TERMINAL_GROWTH = 0.06


@dataclass
class Evidence:
    metric: str
    value: Optional[float]
    period: str
    source: str
    note: str = ""

    def to_dict(self) -> dict:
        v = self.value
        return {"metric": self.metric, "value": None if v is None else round(v, 4), "period": self.period,
                "source": self.source, "note": self.note}


@dataclass
class Opinion:
    analyst: str
    score: Optional[float]
    stance: str                     # positive | neutral | negative | unknown
    summary: str
    evidence: list[Evidence] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    signals: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"analyst": self.analyst, "score": None if self.score is None else round(self.score, 1),
                "stance": self.stance, "summary": self.summary,
                "evidence": [e.to_dict() for e in self.evidence], "warnings": self.warnings,
                "signals": self.signals}


def _band(x: Optional[float], points: list[tuple[float, float]]) -> Optional[float]:
    """Piecewise-linear map from metric to 0-100 score. points sorted by x."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    if x <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return points[-1][1]


def _stance(score: Optional[float]) -> str:
    if score is None:
        return "unknown"
    return "positive" if score >= 65 else "negative" if score < 45 else "neutral"


def _div(a, b):
    if a is None or b in (None, 0):
        return None
    return a / b


def _src(f: Fundamentals) -> str:
    s = f.sources[0]["name"] if f.sources else "fundamentals file"
    return s + (" (DEMO, fictional)" if f.is_demo else "")


def _fy(f: Fundamentals, i: int = -1) -> str:
    return str(f.annual[i].get("fy", "?")) if f.annual else "?"


def _cagr_series(vals: list[Optional[float]], years: int) -> Optional[float]:
    v = [x for x in vals if x is not None]
    if len(v) < years + 1:
        return None
    a, b = v[-years - 1], v[-1]
    if a is None or b is None or a <= 0 or b <= 0:
        return None
    return quant.cagr(a, b, years)


# ---------------------------------------------------------------- metrics

def compute_metrics(f: Fundamentals) -> dict[str, Optional[float]]:
    m: dict[str, Optional[float]] = {}
    a = f.annual
    if not a:
        return m
    last = a[-1]
    prev = a[-2] if len(a) > 1 else {}
    n = len(a) - 1
    yrs = min(5, n)
    m["revenue_cagr"] = _cagr_series(f.series("revenue"), yrs) if yrs >= 3 else None
    m["pat_cagr"] = _cagr_series(f.series("pat"), yrs) if yrs >= 3 else None
    m["cagr_years"] = yrs
    avg_eq = statistics.mean([x for x in (last.get("equity"), prev.get("equity")) if x is not None]) \
        if last.get("equity") is not None else None
    m["roe"] = _div(last.get("pat"), avg_eq)
    if f.template in LENDERS:
        m["roa"] = _div(last.get("pat"), last.get("total_assets"))
        m["gnpa_pct"] = last.get("gnpa_pct")
        m["car_pct"] = last.get("car_pct")
        m["nim_pct"] = last.get("nim_pct")
    else:
        cap_emp = None if last.get("equity") is None else last["equity"] + (last.get("debt") or 0)
        m["roce"] = _div(last.get("ebit"), cap_emp)
        m["op_margin"] = _div(last.get("ebit"), last.get("revenue"))
        m["debt_equity"] = _div(last.get("debt"), last.get("equity"))
        m["interest_cover"] = _div(last.get("ebit"), last.get("interest")) if last.get("interest") else (
            None if last.get("interest") is None else 99.0)
        cfo3 = [r.get("cfo") for r in a[-3:]]
        pat3 = [r.get("pat") for r in a[-3:]]
        if all(x is not None for x in cfo3 + pat3) and sum(pat3) > 0:
            m["cfo_to_pat_3y"] = sum(cfo3) / sum(pat3)
        else:
            m["cfo_to_pat_3y"] = None
        fcf = [None if r.get("cfo") is None or r.get("capex") is None else r["cfo"] - r["capex"] for r in a]
        known = [x for x in fcf if x is not None]
        m["fcf_positive_years"] = sum(1 for x in known if x > 0) if known else None
        m["fcf_years_known"] = len(known)
        m["fcf_latest"] = fcf[-1]
        roces = [_div(r.get("ebit"), (r.get("equity") or 0) + (r.get("debt") or 0)) for r in a
                 if r.get("ebit") is not None and r.get("equity") is not None]
        m["roce_stdev"] = statistics.pstdev(roces) if len(roces) >= 4 else None
        m["roce_min"] = min(roces) if roces else None
        margins = [_div(r.get("ebit"), r.get("revenue")) for r in a if r.get("revenue")]
        m["margin_stdev"] = statistics.pstdev([x for x in margins if x is not None]) if len(margins) >= 4 else None
    m["eps"] = _div(last.get("pat"), last.get("shares"))
    m["bvps"] = _div(last.get("equity"), last.get("shares"))
    return m


# ---------------------------------------------------------------- analysts

def fundamental_analyst(f: Fundamentals, m: dict) -> Opinion:
    src, fy = _src(f), _fy(f)
    ev: list[Evidence] = []
    parts: list[Optional[float]] = []
    yrs = m.get("cagr_years") or 0

    def add(metric, val, pts, period=fy, note=""):
        ev.append(Evidence(metric, val, period, src, note))
        parts.append(_band(val, pts))

    add("revenue_cagr", m.get("revenue_cagr"), [(-0.05, 10), (0.0, 30), (0.08, 60), (0.15, 85), (0.25, 95)],
        f"{yrs}y to {fy}")
    add("pat_cagr", m.get("pat_cagr"), [(-0.10, 5), (0.0, 30), (0.10, 60), (0.18, 85), (0.30, 95)], f"{yrs}y to {fy}")
    add("roe", m.get("roe"), [(0.0, 5), (0.08, 35), (0.15, 70), (0.22, 90)])
    if f.template in LENDERS:
        add("roa", m.get("roa"), [(0.0, 5), (0.008, 40), (0.015, 75), (0.02, 90)])
        add("gnpa_pct", m.get("gnpa_pct"), [(1.0, 95), (3.0, 70), (6.0, 35), (10.0, 5)], note="lower is better")
        add("car_pct", m.get("car_pct"), [(9.0, 5), (12.0, 45), (15.0, 75), (18.0, 90)])
    else:
        add("roce", m.get("roce"), [(0.0, 5), (0.10, 40), (0.18, 75), (0.25, 92)])
        add("op_margin", m.get("op_margin"), [(0.0, 10), (0.08, 45), (0.15, 70), (0.25, 88)])
        add("debt_equity", m.get("debt_equity"), [(0.0, 95), (0.5, 75), (1.0, 50), (2.0, 15)], note="lower is better")
        add("interest_cover", m.get("interest_cover"), [(1.0, 5), (3.0, 45), (6.0, 75), (10.0, 92)])
        add("cfo_to_pat_3y", m.get("cfo_to_pat_3y"), [(0.3, 10), (0.7, 45), (0.9, 70), (1.1, 90)], f"3y to {fy}")
    known = [p for p in parts if p is not None]
    if len(known) < max(3, len(parts) // 2):
        return Opinion("fundamental", None, "unknown", "Not enough financial data for a fundamental view.", ev,
                       ["fewer than half the fundamental metrics are available"])
    s = statistics.mean(known)
    return Opinion("fundamental", s, _stance(s), f"Fundamentals score {s:.0f}/100 on {len(known)} metrics.", ev)


def quality_analyst(f: Fundamentals, m: dict) -> Opinion:
    src, fy = _src(f), _fy(f)
    ev, parts = [], []
    if f.template in LENDERS:
        roe = m.get("roe")
        ev.append(Evidence("roe", roe, fy, src))
        parts.append(_band(roe, [(0.05, 15), (0.12, 55), (0.17, 85)]))
        gn = m.get("gnpa_pct")
        ev.append(Evidence("gnpa_pct", gn, fy, src))
        parts.append(_band(gn, [(1.0, 90), (4.0, 55), (8.0, 15)]))
    else:
        ev.append(Evidence("roce_min", m.get("roce_min"), f"all years to {fy}", src, "worst year ROCE"))
        parts.append(_band(m.get("roce_min"), [(0.0, 5), (0.08, 40), (0.15, 80), (0.22, 95)]))
        ev.append(Evidence("roce_stdev", m.get("roce_stdev"), f"all years to {fy}", src, "lower = more consistent"))
        parts.append(_band(m.get("roce_stdev"), [(0.01, 95), (0.04, 70), (0.08, 40), (0.15, 10)]))
        ev.append(Evidence("margin_stdev", m.get("margin_stdev"), f"all years to {fy}", src))
        parts.append(_band(m.get("margin_stdev"), [(0.01, 95), (0.03, 70), (0.06, 40), (0.10, 15)]))
        fp, fk = m.get("fcf_positive_years"), m.get("fcf_years_known")
        ratio = None if not fk else fp / fk
        ev.append(Evidence("fcf_positive_share", ratio, f"{fk} years", src))
        parts.append(_band(ratio, [(0.0, 5), (0.5, 40), (0.8, 75), (1.0, 92)]))
    known = [p for p in parts if p is not None]
    if len(known) < 2:
        return Opinion("business_quality", None, "unknown", "Not enough history to judge consistency.", ev,
                       ["need 4+ years of data"])
    s = statistics.mean(known)
    return Opinion("business_quality", s, _stance(s), f"Business quality score {s:.0f}/100 (consistency of returns "
                                                      f"and cash generation).", ev)


def governance_analyst(f: Fundamentals) -> Opinion:
    g = f.governance or {}
    src = _src(f)
    period = str(g.get("as_of", f.as_of or "?"))
    ev, signals, warnings = [], [], []
    score = 80.0
    known = 0
    pledge = g.get("promoter_pledge_pct")
    if pledge is not None:
        known += 1
        ev.append(Evidence("promoter_pledge_pct", pledge, period, src))
        if pledge > 25:
            score -= 40
            signals.append("red:high promoter pledge")
        elif pledge > 5:
            score -= 15
            signals.append("amber:promoter pledge above 5%")
    ph, ph_prev = g.get("promoter_holding_pct"), g.get("promoter_holding_pct_1y_ago")
    if ph is not None:
        known += 1
        ev.append(Evidence("promoter_holding_pct", ph, period, src))
        if ph_prev is not None and ph_prev - ph > 5:
            score -= 15
            signals.append("amber:promoter stake fell more than 5 points in a year")
    for key, label, hit in (("auditor_qualification", "auditor qualified the accounts", 35),
                            ("auditor_resigned", "auditor resigned mid-term", 30),
                            ("regulatory_action", "regulatory action against company/promoters", 35),
                            ("related_party_concern", "material related-party transactions", 15)):
        if key in g:
            known += 1
            ev.append(Evidence(key, 1.0 if g[key] else 0.0, period, src))
            if g[key]:
                score -= hit
                signals.append(("red:" if hit >= 30 else "amber:") + label)
    if known == 0:
        return Opinion("governance", None, "unknown", "No governance data (shareholding, pledge, audit) available.",
                       ev, ["governance not assessed"])
    if known < 3:
        warnings.append("partial governance data")
    score = max(score, 0)
    return Opinion("governance", score, _stance(score),
                   "Governance red flags present." if any(s.startswith("red") for s in signals)
                   else "No major governance red flags in the data provided.", ev, warnings, signals)


def trend_analyst(f: Fundamentals, m: dict) -> Opinion:
    """Detects deterioration that could invalidate an investment thesis."""
    a = f.annual
    src, fy = _src(f), _fy(f)
    if len(a) < 3:
        return Opinion("trend", None, "unknown", "Need 3+ years to judge the trend.", [], ["insufficient history"])
    sig, ev = [], []
    rev = [r.get("revenue") for r in a]
    pat = [r.get("pat") for r in a]
    if all(x is not None for x in rev[-3:]) and rev[-1] < rev[-2] < rev[-3]:
        sig.append("revenue declined two years in a row")
        ev.append(Evidence("revenue", rev[-1], fy, src, f"from {rev[-3]} two years earlier"))
    if all(x is not None for x in pat[-3:]) and pat[-1] < pat[-2] < pat[-3]:
        sig.append("profit declined two years in a row")
        ev.append(Evidence("pat", pat[-1], fy, src, f"from {pat[-3]} two years earlier"))
    if pat[-1] is not None and pat[-1] < 0:
        sig.append("loss-making in the latest year")
    if f.template not in LENDERS:
        mg = [_div(r.get("ebit"), r.get("revenue")) for r in a]
        if mg[-1] is not None and len([x for x in mg[-4:-1] if x is not None]) >= 2:
            base = statistics.mean([x for x in mg[-4:-1] if x is not None])
            if base - mg[-1] > 0.03:
                sig.append(f"operating margin fell {100 * (base - mg[-1]):.1f} points vs prior 3-year average")
                ev.append(Evidence("op_margin", mg[-1], fy, src, f"prior avg {base:.3f}"))
        de = [_div(r.get("debt"), r.get("equity")) for r in a]
        if de[-1] is not None and de[-3] is not None and de[-1] - de[-3] > 0.3:
            sig.append(f"debt/equity rose from {de[-3]:.2f} to {de[-1]:.2f} in two years")
            ev.append(Evidence("debt_equity", de[-1], fy, src))
        cfo = [r.get("cfo") for r in a]
        if cfo[-1] is not None and cfo[-1] < 0:
            sig.append("operating cash flow negative in the latest year")
            ev.append(Evidence("cfo", cfo[-1], fy, src))
    else:
        gn = [r.get("gnpa_pct") for r in a]
        if gn[-1] is not None and gn[-3] is not None and gn[-1] - gn[-3] > 1.5:
            sig.append(f"gross NPA rose from {gn[-3]}% to {gn[-1]}%")
    s = max(0.0, 85.0 - 20.0 * len(sig))
    return Opinion("trend", s, _stance(s), "No deterioration signals." if not sig else
                   f"{len(sig)} deterioration signal(s).", ev, signals=sig)


def valuation_analyst(f: Fundamentals, m: dict, price: Optional[float], quality: Optional[float]) -> Opinion:
    v = f.valuation or {}
    src, fy = _src(f), _fy(f)
    ev, warns = [], []
    if price is None:
        return Opinion("valuation", None, "unknown", "No validated price, so no valuation.", [], ["price missing"])
    q_adj = 1.0 if quality is None else max(0.75, min(1.3, 0.75 + (quality / 100) * 0.55))
    if f.template in LENDERS:
        bv, roe = m.get("bvps"), m.get("roe")
        if bv is None or roe is None:
            return Opinion("valuation", None, "unknown", "Book value or ROE missing.", [], ["insufficient data"])
        g = TERMINAL_GROWTH
        just_pb = max((roe - g) / (COST_OF_EQUITY - g), 0.3)
        mid = bv * just_pb
        method = (f"justified P/B = (ROE {roe:.1%} - g {g:.0%}) / (CoE {COST_OF_EQUITY:.0%} - g) = {just_pb:.2f}x "
                  f"on book value/share Rs {bv:,.2f}")
        ev += [Evidence("bvps", bv, fy, src), Evidence("justified_pb", just_pb, fy, "calculated")]
    else:
        eps = m.get("eps")
        if eps is None or eps <= 0:
            return Opinion("valuation", None, "unknown", "Earnings are zero/negative or missing; earnings-based "
                                                         "valuation not meaningful.", [], ["no positive EPS"])
        refs = [x for x in (v.get("sector_median_pe"), v.get("own_5y_median_pe")) if x]
        if not refs:
            return Opinion("valuation", None, "unknown", "No reference P/E (sector or own history) available.",
                           [Evidence("eps", eps, fy, src)], ["no valuation reference"])
        base_pe = min(refs)   # conservative: the lower of sector and own history
        fair_pe = base_pe * q_adj
        mid = eps * fair_pe
        method = (f"EPS Rs {eps:,.2f} x fair P/E {fair_pe:.1f} (lower of sector/own-history P/E {base_pe:.1f}, "
                  f"x{q_adj:.2f} for business quality)")
        ev += [Evidence("eps", eps, fy, src), Evidence("reference_pe", base_pe, str(v.get("as_of", "?")), src),
               Evidence("current_pe", price / eps, "today", "calculated")]
    low, high = mid * 0.8, mid * 1.2
    mos = (mid - price) / mid
    ev.append(Evidence("fair_value_mid", mid, "today", "calculated", method))
    ev.append(Evidence("margin_of_safety", mos, "today", "calculated"))
    s = _band(mos, [(-0.6, 5), (-0.25, 25), (0.0, 50), (0.15, 72), (0.30, 90)])
    op = Opinion("valuation", s, _stance(s),
                 f"Indicative value Rs {low:,.0f}-{high:,.0f} vs price Rs {price:,.2f} "
                 f"({'discount' if mos >= 0 else 'premium'} of {abs(mos):.0%} to the midpoint).", ev, warns)
    op.signals = [f"fair_low={low:.2f}", f"fair_mid={mid:.2f}", f"fair_high={high:.2f}", f"mos={mos:.4f}"]
    return op


def risk_analyst(symbol: str, f: Optional[Fundamentals], eod: LocalEODProvider, price: Optional[float]) -> Opinion:
    ev, warns, sig = [], [], []
    hist = eod.history(symbol)
    vol = dd = None
    if len(hist) >= 21:
        closes = [c for _, c, _ in hist]
        r = quant.simple_returns(closes)
        vol = quant.volatility(r)
        dd = quant.max_drawdown(closes)
        period = f"{hist[0][0]} to {hist[-1][0]} ({len(hist)} sessions)"
        ev += [Evidence("volatility_annualised", vol, period, eod.name),
               Evidence("max_drawdown_window", dd, period, eod.name)]
        if len(hist) < 120:
            warns.append(f"only {len(hist)} sessions of price history: volatility is a rough estimate")
    else:
        warns.append("not enough price history for volatility")
    adt = eod.avg_daily_turnover(symbol)
    if adt is not None:
        ev.append(Evidence("avg_daily_turnover_inr", adt, "last 20 sessions", eod.name))
        if adt < 1e7:
            sig.append("illiquid: average daily turnover below Rs 1 crore")
    mcap = f.market_cap_cr if f else None
    bucket = market_cap_bucket(mcap)
    if mcap:
        ev.append(Evidence("market_cap_cr", mcap, str(f.as_of), _src(f), f"bucket {bucket} (approximate)"))
    parts = [_band(vol, [(0.15, 90), (0.25, 70), (0.40, 40), (0.60, 15)]),
             _band(adt, [(5e6, 15), (1e7, 35), (1e8, 75), (1e9, 95)]),
             {"large": 85, "mid": 65, "small": 45, "micro": 25}.get(bucket)]
    known = [p for p in parts if p is not None]
    s = statistics.mean(known) if known else None
    op = Opinion("risk", s, _stance(s), "Higher score = lower stock-level risk.", ev, warns, sig)
    op.signals += [f"bucket={bucket}"] + ([f"vol={vol:.4f}"] if vol is not None else [])
    return op


def market_cap_bucket(mcap_cr: Optional[float]) -> str:
    """Approximate SEBI/AMFI buckets by full market cap (the official list ranks companies semi-annually)."""
    if mcap_cr is None:
        return "unknown"
    if mcap_cr >= 100_000:
        return "large"
    if mcap_cr >= 33_000:
        return "mid"
    if mcap_cr >= 5_000:
        return "small"
    return "micro"


def data_confidence(f: Optional[Fundamentals], price_ok: bool, price_stale: bool, today: date) -> Opinion:
    ev, warns = [], []
    if f is None:
        return Opinion("data_confidence", 10.0 if price_ok else 0.0, "negative",
                       "No fundamental data on file for this company.", [],
                       ["add a fundamentals file (data/fundamentals/<SYMBOL>.json) to research this holding"])
    years = len(f.annual)
    fields = ["revenue", "pat", "equity"] + (["total_assets", "gnpa_pct"] if f.template in LENDERS
                                             else ["ebit", "cfo", "capex", "debt"])
    filled = sum(1 for r in f.annual for k in fields if r.get(k) is not None)
    completeness = filled / max(1, years * len(fields))
    age_days = (today - f.as_of).days if f.as_of else None
    parts = [_band(years, [(1, 10), (3, 45), (5, 75), (10, 100)]),
             completeness * 100,
             _band(age_days, [(90, 100), (400, 70), (700, 30), (1100, 5)]) if age_days is not None else 20,
             90 if price_ok and not price_stale else 40 if price_ok else 0,
             80 if f.governance else 30]
    s = statistics.mean(parts)
    if f.ai_unverified:
        issues = f.provenance.get("issues") or []
        s = min(s, 75 - 10 * min(len(issues), 3))
        warns.append("AI-collected from public sources and not yet verified by you: check the key numbers "
                     "against the annual report" + (f" ({len(issues)} validation note(s))" if issues else ""))
    if f.is_demo:
        warns.append("DEMO data: fictional company used for demonstration")
    if age_days is not None and age_days > 400:
        warns.append(f"fundamentals are {age_days} days old")
    ev += [Evidence("years_of_data", years, "", _src(f)), Evidence("completeness", completeness, "", "calculated"),
           Evidence("fundamentals_age_days", age_days, "", "calculated")]
    return Opinion("data_confidence", s, _stance(s), f"Data confidence {s:.0f}/100.", ev, warns)


@dataclass
class StockResearch:
    symbol: str
    name: str
    sector: str
    template: str
    price: Optional[float]
    price_source: Optional[str]
    price_date: Optional[str]
    price_validated: bool
    opinions: dict[str, Opinion]
    metrics: dict
    contradictions: list[str]
    fair_value: Optional[dict]
    thesis_health: str              # intact | weakening | broken | unknown
    market_cap_bucket: str
    illiquid: bool
    is_demo: bool
    deep: dict = field(default_factory=dict)   # forensic, reverse DCF, scenarios, sector scorecard, kill criteria

    def score(self, k: str) -> Optional[float]:
        o = self.opinions.get(k)
        return None if o is None else o.score

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol, "name": self.name, "sector": self.sector, "template": self.template,
            "price": self.price, "price_source": self.price_source, "price_date": self.price_date,
            "price_validated": self.price_validated,
            "scores": {k: (None if o.score is None else round(o.score, 1)) for k, o in self.opinions.items()},
            "opinions": {k: o.to_dict() for k, o in self.opinions.items()},
            "metrics": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in self.metrics.items()},
            "contradictions": self.contradictions, "fair_value": self.fair_value,
            "thesis_health": self.thesis_health, "market_cap_bucket": self.market_cap_bucket,
            "illiquid": self.illiquid, "is_demo": self.is_demo, "deep": self.deep,
        }


def research_stock(symbol: str, name: str, f: Optional[Fundamentals], price_quote, eod: LocalEODProvider,
                   today: date, sector: str) -> StockResearch:
    price = price_quote.price if price_quote else None
    stale = bool(price_quote and price_quote.stale)
    ops: dict[str, Opinion] = {}
    m: dict = {}
    deep: dict = {}
    if f:
        m = compute_metrics(f)
        ops["fundamental"] = fundamental_analyst(f, m)
        ops["business_quality"] = quality_analyst(f, m)
        ops["governance"] = governance_analyst(f)
        ops["trend"] = trend_analyst(f, m)
        ops["valuation"] = valuation_analyst(f, m, None if stale else price, ops["business_quality"].score)
        deep = _deep_checks(symbol, f, m, None if stale else price, sector)
        fz, ss = deep["forensic"], deep["sector"]
        ops["forensic"] = Opinion("forensic", fz["score"], _stance(fz["score"]), fz["note"],
                                  [Evidence(c["name"], c["value"], _fy(f), _src(f), c["text"]) for c in fz["checks"]],
                                  [f"inputs missing for some checks: {', '.join(fz['missing'])}"] if fz["missing"] else [],
                                  [f"red:{x}" for x in fz.get("red_flags", [])])
        ops["sector"] = Opinion("sector", ss["score"], _stance(ss["score"]), ss["note"],
                                [Evidence(i["label"], i["value"], _fy(f), _src(f), i["text"]) for i in ss["items"]])
        # The cash-flow view is an absolute cross-check on the market-relative P/E view: kept separate, not averaged.
        sscore = deep_scenario_score(deep.get("scenarios"))
        deep["cash_flow_score"] = sscore
    ops["risk"] = risk_analyst(symbol, f, eod, price)
    ops["data_confidence"] = data_confidence(f, price is not None, stale, today)

    contradictions = []
    fq = ops.get("business_quality")
    va = ops.get("valuation")
    if fq and va and fq.stance == "positive" and va.stance == "negative":
        contradictions.append("High-quality business but the price looks expensive: quality argues for holding, "
                              "valuation argues against adding.")
    if fq and va and fq.stance == "negative" and va.stance == "positive":
        contradictions.append("Looks cheap but business quality is weak: a low price may reflect real problems "
                              "(possible value trap).")
    fu, tr = ops.get("fundamental"), ops.get("trend")
    if fu and tr and fu.stance == "positive" and tr.stance == "negative":
        contradictions.append("Long-run fundamentals are good but recent results are deteriorating: check whether "
                              "the decline is temporary or structural.")
    sscore = deep.get("cash_flow_score") if f else None
    if va and va.stance == "positive" and sscore is not None and sscore < 40:
        contradictions.append("Cheap against its usual P/E, but a cash-flow valuation (bear/base/bull) says the price "
                              "is still above what the business is worth: the whole sector may be richly priced.")
    if va and va.stance == "negative" and sscore is not None and sscore >= 65:
        contradictions.append("Expensive against its usual P/E, but the cash-flow valuation says the price is below "
                              "fair value.")
    gv = ops.get("governance")
    if gv and fu and gv.stance == "negative" and fu.stance == "positive":
        contradictions.append("Strong financials alongside governance red flags: governance concerns can make "
                              "reported numbers less reliable.")

    thesis = "unknown"
    if tr and tr.score is not None:
        n = len(tr.signals)
        red_gov = gv is not None and any(s.startswith("red") for s in gv.signals)
        thesis = "broken" if n >= 3 or (red_gov and n >= 1) else "weakening" if n >= 1 or red_gov else "intact"
    fair = None
    if va and va.score is not None:
        sig = dict(s.split("=") for s in va.signals)
        fair = {k: float(sig[k]) for k in ("fair_low", "fair_mid", "fair_high", "mos")}
        fair["method"] = next(e.note for e in va.evidence if e.metric == "fair_value_mid")
    rk = ops["risk"]
    bucket = next((s.split("=")[1] for s in rk.signals if s.startswith("bucket=")), "unknown")
    return StockResearch(
        symbol=symbol, name=(f.name if f else name), sector=sector, template=(f.template if f else "unknown"),
        price=price, price_source=price_quote.source if price_quote else None,
        price_date=price_quote.as_of.isoformat() if price_quote else None,
        price_validated=price is not None and not stale, opinions=ops, metrics=m,
        contradictions=contradictions, fair_value=fair, thesis_health=thesis, market_cap_bucket=bucket,
        illiquid=any("illiquid" in s for s in rk.signals), is_demo=bool(f and f.is_demo),
        deep=deep if f else {},
    )


def _deep_checks(symbol: str, f: Fundamentals, m: dict, price: Optional[float], sector: str) -> dict:
    from . import deep as dp
    industry = None
    try:
        from ..market import members
        industry = members.industry(symbol)
    except Exception:  # noqa: BLE001 - membership list is optional
        pass
    fz = dp.forensic(f)
    kc = dp.kill_criteria(f, m, fz)
    return {"forensic": fz, "reverse_dcf": dp.reverse_dcf(f, m, price), "scenarios": dp.scenarios(f, m, price),
            "sector": dp.sector_scorecard(f, m, industry or sector),
            "kill_criteria": dp.evaluate_kill(kc, dp.current_values(f, m, fz)),
            "assumptions": {"tax": dp.TAX, "cost_of_capital": dp.COST_OF_CAPITAL, "terminal_growth": dp.TERMINAL_GROWTH,
                            "cost_of_equity_lender": dp.COST_OF_EQUITY_LENDER, "years": dp.DCF_YEARS}}


def deep_scenario_score(sc):
    from .deep import scenario_score
    return scenario_score(sc)
