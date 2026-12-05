"""Return-expectation reality check.

Compares what the investor says they expect with what an allocation inside
their risk capacity can plausibly deliver over their horizon, in percent and
in rupees. It never responds to a high expectation by adding risk: it explains
the gap and what would actually close it (more money, more time, a lower
target). A very low expectation is also flagged, because under-estimating
returns can mean taking more risk than needed or saving for the wrong amount.

All numbers are planning assumptions (``EXPECTED_RETURN_ASSUMPTIONS``), not forecasts.
"""
from __future__ import annotations

import math
from typing import Optional

from ..engines import quant
from .profile import EXPECTED_RETURN_ASSUMPTIONS, target_allocation

INFLATION = 0.06
Z80 = 1.2816   # 10th / 90th percentile


def blend(alloc: dict) -> tuple[float, float]:
    r = sum(alloc.get(k, 0) * v["return"] for k, v in EXPECTED_RETURN_ASSUMPTIONS.items())
    vol = math.sqrt(sum((alloc.get(k, 0) * v["vol"]) ** 2 for k, v in EXPECTED_RETURN_ASSUMPTIONS.items()))
    return r, vol


def annualised_band(r: float, vol: float, years: float) -> tuple[float, float]:
    """10th-90th percentile of the annualised return over `years` (lognormal)."""
    years = max(years, 0.5)
    mu = math.log(1 + r) - 0.5 * vol * vol
    sd = vol / math.sqrt(years)
    return math.exp(mu - Z80 * sd) - 1, math.exp(mu + Z80 * sd) - 1


def rs(v: float) -> str:
    """Indian digit grouping: 5156391 -> Rs 51,56,391."""
    n = f"{abs(round(v)):d}"
    head, tail = n[:-3], n[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ("-" if v < 0 else "") + "Rs " + ",".join(groups + [tail]) if groups else ("-" if v < 0 else "") + "Rs " + tail


def _fv(initial: float, monthly: float, r: float, years: float) -> float:
    return initial * (1 + r) ** years + quant.sip_future_value(monthly, r, years, 0)


def reality_check(target_pct: Optional[float], governing: str, horizon: Optional[float], alloc: dict,
                  initial: float = 0.0, monthly: float = 0.0) -> Optional[dict]:
    if target_pct is None or target_pct == 0:
        return None
    years = horizon or 10
    t = target_pct / 100
    if t < 0 or t > 1.0:
        return {"verdict": "invalid", "headline": "That return expectation is not a usable number",
                "detail": [f"{target_pct}% a year is outside any sensible range. Enter an annual percentage, "
                           "for example 10 for 10% a year."], "target": t}
    exp_r, vol = blend(alloc)
    lo, hi = annualised_band(exp_r, vol, years)
    max_alloc = target_allocation("high", years)
    max_r, max_vol = blend(max_alloc)
    max_lo, max_hi = annualised_band(max_r, max_vol, years)
    lowest_meeting = None
    for lvl in ("low", "medium", "high"):
        a = target_allocation(lvl, years)
        if blend(a)[0] >= t - 1e-9:
            lowest_meeting = lvl
            break

    detail, actions = [], []
    if years < 3 and t > 0.08:
        verdict, headline = "unrealistic", "Over less than 3 years, this return cannot be planned for"
        detail.append(f"Over {years:g} years, equity can easily be down when you need the money. Plan with about "
                      f"{exp_r:.1%} a year from a mostly debt allocation, and treat anything more as a bonus.")
    elif t > max(0.18, max_hi):
        verdict, headline = "unrealistic", f"{target_pct:g}% a year is not a realistic planning number"
        detail.append(f"Even a fully growth-oriented portfolio is assumed to return about {max_r:.1%} a year, and "
                      f"9 out of 10 outcomes over {years:g} years fall roughly between {max_lo:.1%} and {max_hi:.1%}.")
        detail.append("Returns like this usually mean concentrated, leveraged or speculative bets, where losing a "
                      "large part of the money is a real possibility. Products or tips promising this much are a "
                      "common warning sign.")
    elif t > hi:
        verdict, headline = "unlikely", f"{target_pct:g}% a year is above the likely range for your risk level"
        detail.append(f"Your plan is assumed to return about {exp_r:.1%} a year, with most outcomes between "
                      f"{lo:.1%} and {hi:.1%} over {years:g} years.")
    elif t > exp_r + 0.015:
        verdict, headline = "stretch", f"{target_pct:g}% a year is possible but optimistic"
        detail.append(f"It is inside the likely range ({lo:.1%} to {hi:.1%}) but above the central assumption of "
                      f"{exp_r:.1%}. Plan with {exp_r:.1%} and treat the extra as upside.")
    elif t >= exp_r - 0.015:
        verdict, headline = "realistic", f"{target_pct:g}% a year is a realistic expectation"
        detail.append(f"It matches what your allocation is assumed to deliver ({exp_r:.1%} a year). Expect some "
                      "years to be negative along the way.")
    elif t >= INFLATION:
        verdict, headline = "conservative", f"{target_pct:g}% a year is a conservative expectation"
        detail.append(f"Your allocation is assumed to deliver about {exp_r:.1%}. If {target_pct:g}% is truly enough "
                      "for your goals, you may not need this much risk.")
        if lowest_meeting and lowest_meeting != governing:
            actions.append(f"A lower-risk mix ({lowest_meeting} risk) is assumed to reach {target_pct:g}% with smaller "
                           "drawdowns: consider it if your goals are still met.")
    else:
        verdict, headline = "below_inflation", f"{target_pct:g}% a year is below inflation"
        detail.append(f"With inflation around {INFLATION:.0%}, money growing at {target_pct:g}% loses purchasing "
                      f"power. Even high-quality debt is assumed to return about "
                      f"{EXPECTED_RETURN_ASSUMPTIONS['debt']['return']:.0%}. Planning with too low a number can "
                      "mean saving for the wrong amount.")

    illus = None
    if initial or monthly:
        illus = {"years": years, "at_your_expectation": round(_fv(initial, monthly, t, years), 0),
                 "at_plan_assumption": round(_fv(initial, monthly, exp_r, years), 0),
                 "bad_case_10pct": round(_fv(initial, monthly, lo, years), 0),
                 "good_case_90pct": round(_fv(initial, monthly, hi, years), 0),
                 "invested": round(initial + monthly * 12 * years, 0)}
        if verdict in ("unrealistic", "unlikely", "stretch"):
            gap = illus["at_your_expectation"] - illus["at_plan_assumption"]
            fv1 = quant.sip_future_value(1.0, exp_r, years, 0)
            extra = gap / fv1 if fv1 else None
            actions.append(f"To reach the amount your expectation implies ({rs(illus['at_your_expectation'])}) "
                           f"at a realistic {exp_r:.1%}, invest about {rs(extra)} more per month, or extend the "
                           "horizon. Taking more risk than your capacity allows is not suggested.")
    if verdict in ("unrealistic", "unlikely"):
        actions.append(f"Use about {exp_r:.1%} a year for planning.")
    return {"verdict": verdict, "headline": headline, "detail": detail, "actions": actions,
            "target": t, "plan_assumption": round(exp_r, 4), "likely_range": [round(lo, 4), round(hi, 4)],
            "max_within_any_risk": round(max_r, 4), "horizon_years": years, "illustration": illus,
            "basis": "Long-run planning assumptions, not forecasts: equity 11%, debt 7%, gold 7%, cash 3.5% a year."}
