"""Independent exit & averaging auditor.

Runs after the action engine, recomputes everything from raw inputs, and can
approve, modify or reject each proposal. It shares no state with the action
engine other than the proposal itself and the portfolio inputs.
"""
from __future__ import annotations

import math

from ..models import InstrumentType
from .actions import (ACCUMULATE, AVERAGING, EXIT, HOLD, RESEARCH, STRONG_HOLD, TRIM, WATCHLIST, Action)
from .audit import PortfolioContext, Position

PRICE_ONLY_CODES = {"price_fell", "price_rose"}   # never sufficient on their own
TAX_DRAG_LIMIT = 0.08                             # tax+cost above 8% of proceeds triggers the alternative check


def _recompute_trim(q, price, pv, target):
    value = q * price
    excess = value - target * pv
    return 0 if excess <= 0 else min(q, math.ceil(excess / price - 1e-9))


def _recompute_add(q, price, pv, cap, cash):
    room = (cap * pv - q * price) / (price * (1 - cap)) if cap < 1 else float("inf")
    return max(0, math.floor(min(room, cash / price) + 1e-9))


def audit_action(a: Action, p: Position, ctx: PortfolioContext) -> Action:
    notes, verdict = [], "approved"
    h = p.holding

    # 1. evidence: a sell/add needs at least one non-price reason
    if a.classification in (TRIM, EXIT, ACCUMULATE, AVERAGING):
        substantive = [c for c in a.reason_codes if c not in PRICE_ONLY_CODES]
        if not substantive:
            verdict = "rejected"
            notes.append("No reason other than price movement; rejected.")
    # 2. verified inputs for precise quantities
    if a.quantity is not None and not (h.verified and p.price_validated):
        a.quantity = None
        a.provisional = True
        verdict = "modified" if verdict == "approved" else verdict
        notes.append("Precise quantity removed: holding not confirmed or price not validated.")
    # 3. independent recomputation
    q = a.quantity
    if q and q["direction"] == "sell" and a.classification == TRIM:
        exp = _recompute_trim(h.quantity, p.price, ctx.total_value, q["target_weight"])
        if exp != q["suggested_qty"]:
            verdict = "rejected"
            notes.append(f"Quantity check failed: engine {q['suggested_qty']} vs auditor {exp}.")
        elif q["remaining_qty"] != h.quantity - q["suggested_qty"]:
            verdict = "rejected"
            notes.append("Remaining quantity does not reconcile.")
    if q and q["direction"] == "sell" and a.classification == EXIT and q["suggested_qty"] != h.quantity:
        verdict = "rejected"
        notes.append("Full-exit quantity does not equal the holding.")
    if q and q["direction"] == "buy":
        exp = _recompute_add(h.quantity, p.price, ctx.total_value, q["target_weight"], ctx.profile.available_cash)
        if exp != q["suggested_qty"]:
            verdict = "rejected"
            notes.append(f"Add quantity check failed: engine {q['suggested_qty']} vs auditor {exp}.")
        if q["amount"] > ctx.profile.available_cash + 0.01:
            verdict = "rejected"
            notes.append("Purchase exceeds available cash.")
        if q["post_weight"] > min(ctx.max_position, q["target_weight"]) + 1e-9:
            verdict = "rejected"
            notes.append("Post-purchase weight would breach the position cap.")
        new_val = h.quantity * p.price + q["amount"]
        sec_after = (ctx.sector_weights.get(p.sector, 0) * ctx.total_value + q["amount"]) / (ctx.total_value + q["amount"])
        if sec_after > ctx.max_sector + 1e-9:
            verdict = "rejected"
            notes.append(f"Adding would push {p.sector} to {sec_after:.1%}, above the {ctx.max_sector:.0%} sector cap.")
        if q.get("new_avg_price") is not None:
            chk = (h.quantity * h.avg_price + q["suggested_qty"] * p.price) / (h.quantity + q["suggested_qty"])
            if abs(chk - q["new_avg_price"]) > 0.01:
                verdict = "rejected"
                notes.append("New average price does not reconcile.")
        del new_val
    # 4. averaging must have passed its own checklist
    if a.classification in (ACCUMULATE, AVERAGING):
        av = a.averaging or {}
        if av.get("verdict") not in ("Potentially suitable", "Suitable for further research"):
            verdict = "rejected"
            notes.append("Averaging checklist not passed.")
        failed = [c["question"] for c in av.get("checks", []) if c["result"] == "fail"]
        if failed:
            verdict = "rejected"
            notes.append("Checklist failures: " + "; ".join(failed))
        if p.research and p.research.contradictions:
            notes.append("Analysts disagree on this stock; the addition is kept conditional.")
    # 5. thesis check for exits
    if a.classification == EXIT and "thesis_broken" in a.reason_codes and p.research:
        sigs = p.research.opinions["trend"].signals
        if len(sigs) < 2 and "governance" not in a.reason_codes:
            verdict = "modified"
            a.urgency = "Exit only after further verification"
            notes.append("Thesis invalidation rests on limited evidence; downgraded to verification first.")
    # 6. tax drag: prefer contribution-based rebalancing for concentration-only trims
    if a.classification == TRIM and a.tax and set(a.reason_codes) <= {"concentration", "illiquid"}:
        partial = next((t for t in a.tax if t["strategy"] == "partial_exit"), None)
        if partial and partial["gross_proceeds"] > 0:
            drag = (partial["costs"] + partial["estimated_tax"]) / partial["gross_proceeds"]
            months = _months_to_rebalance(p, ctx)
            if drag > TAX_DRAG_LIMIT and months is not None and months <= 12:
                verdict = "modified"
                a.classification = HOLD
                a.reasons.append(f"Selling would cost about {drag:.0%} of proceeds in tax and charges. Directing new "
                                 f"monthly investments elsewhere brings the weight under the cap in about {months} "
                                 "months, so no sale is proposed.")
                a.reason_codes.append("rebalance_with_new_money")
                a.quantity = None
                notes.append("Sale replaced by contribution-based rebalancing (lower cost).")
    # 7. stale market data
    if not p.price_validated and a.classification in (TRIM, EXIT, ACCUMULATE, AVERAGING):
        notes.append("Market price not current: confirm today's price before acting.")
    # 8. data source
    if p.research and p.research.is_demo:
        notes.append("Based on DEMO (fictional) data.")

    if verdict == "rejected" and a.classification in (ACCUMULATE, AVERAGING):
        a.classification = WATCHLIST
        a.quantity = None
    elif verdict == "rejected" and a.classification in (TRIM, EXIT):
        a.classification = RESEARCH
        a.quantity = None
    a.audit = {"verdict": verdict, "notes": notes}
    return a


def _months_to_rebalance(p: Position, ctx: PortfolioContext):
    m = ctx.profile.monthly_investment
    if m <= 0:
        return None
    v, pv = p.value, ctx.total_value
    # v / (pv + n*m) <= cap  ->  n >= (v/cap - pv)/m
    n = (v / ctx.max_position - pv) / m
    return max(0, math.ceil(n))


def check_constraints(actions: list[Action], ctx: PortfolioContext) -> list[str]:
    """Portfolio-wide checks on the combined plan."""
    issues = []
    buys = sum(a.quantity["amount"] for a in actions if a.quantity and a.quantity["direction"] == "buy")
    sells = sum(a.quantity["amount"] for a in actions if a.quantity and a.quantity["direction"] == "sell")
    if buys > ctx.profile.available_cash + sells + 0.01:
        issues.append(f"Planned purchases Rs {buys:,.0f} exceed cash plus sale proceeds Rs "
                      f"{ctx.profile.available_cash + sells:,.0f}.")
    if buys > ctx.profile.available_cash + 0.01:
        issues.append("Purchases depend on sale proceeds: sequence sells before buys and allow for settlement (T+1).")
    return issues
