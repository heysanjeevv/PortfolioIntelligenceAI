"""Investor profile: risk capacity (what you can afford to lose) vs risk tolerance (what you say you want).

The lower of the two governs. Expected returns never override risk capacity.
"""
from __future__ import annotations

from ..models import InvestorProfile

LEVELS = ["low", "medium", "high"]
TOLERANCE_MAP = {"conservative": "low", "moderate": "medium", "aggressive": "high"}


def risk_capacity(p: InvestorProfile) -> dict:
    points, reasons = 0, []
    h = p.horizon_years
    if h is None:
        reasons.append("horizon not given: assumed short")
    elif h >= 10:
        points += 3
    elif h >= 5:
        points += 2
    elif h >= 3:
        points += 1
    else:
        reasons.append("horizon under 3 years limits equity exposure")
    ef = p.emergency_fund_months
    if ef is None:
        points += 1   # not asked in the quick form: assume 3-6 months, and say so
        need = f" (about Rs {6 * p.monthly_expenses:,.0f})" if p.monthly_expenses else ""
        reasons.append(f"emergency fund not given: assumed 3-6 months. Keep 6 months of expenses{need} in a "
                       "savings account or liquid fund before investing")
    elif ef >= 6:
        points += 2
    elif ef >= 3:
        points += 1
    else:
        reasons.append("emergency fund under 3 months")
    if p.monthly_income and p.monthly_expenses is not None:
        surplus = (p.monthly_income - p.monthly_expenses) / p.monthly_income
        if surplus >= 0.3:
            points += 2
        elif surplus >= 0.1:
            points += 1
        else:
            reasons.append("little monthly surplus")
        if p.liabilities and p.liabilities > 24 * p.monthly_income:
            points -= 1
            reasons.append("liabilities above two years of income")
    if p.dependents >= 3:
        points -= 1
        reasons.append("three or more dependents")
    if p.age is not None and p.age >= 60:
        points -= 1
        reasons.append("age 60+")
    level = "low" if points <= 2 else "medium" if points <= 5 else "high"
    tol = TOLERANCE_MAP.get(p.risk_tolerance, "medium")
    governing = LEVELS[min(LEVELS.index(level), LEVELS.index(tol))]
    if LEVELS.index(tol) > LEVELS.index(level):
        reasons.append(f"stated tolerance ({p.risk_tolerance}) exceeds capacity ({level}); capacity governs")
    return {"capacity": level, "tolerance": tol, "governing": governing, "points": points, "reasons": reasons}


def target_allocation(governing: str, horizon_years: float | None) -> dict:
    base = {"low": {"equity": 0.35, "debt": 0.50, "gold": 0.10, "cash": 0.05},
            "medium": {"equity": 0.60, "debt": 0.30, "gold": 0.07, "cash": 0.03},
            "high": {"equity": 0.80, "debt": 0.12, "gold": 0.05, "cash": 0.03}}[governing].copy()
    if horizon_years is not None and horizon_years < 3:
        shift = base["equity"] - 0.25
        if shift > 0:
            base["equity"] = 0.25
            base["debt"] += shift
    return base


EXPECTED_RETURN_ASSUMPTIONS = {
    # Long-run nominal planning assumptions, not forecasts. Shown wherever used.
    "equity": {"return": 0.11, "vol": 0.18},
    "debt": {"return": 0.07, "vol": 0.03},
    "gold": {"return": 0.07, "vol": 0.15},
    "cash": {"return": 0.035, "vol": 0.005},
}
