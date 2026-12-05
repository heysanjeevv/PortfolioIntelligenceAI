"""Portfolio restructuring: apply audited proposals, compare before vs after.

Minimises turnover: only audited actions with verified quantities change the
book; good holdings are not sold for cosmetic diversification, and gaps are
filled first with new money (cash and monthly investments).
"""
from __future__ import annotations

import math

from ..builder.profile import EXPECTED_RETURN_ASSUMPTIONS
from ..engines import quant
from .actions import Action
from .audit import PortfolioContext

CATEGORY_SUGGESTIONS = {
    "debt": "high-quality short-duration debt fund, target-maturity fund or government securities",
    "gold": "gold ETF or gold fund (or Sovereign Gold Bonds if available)",
    "cash": "liquid fund or savings for the emergency buffer",
    "equity": "broad, low-cost index fund (e.g. a Nifty 50 or Nifty 500 index fund) before adding single stocks",
}


def _alloc(values: dict[str, float]) -> dict[str, float]:
    t = sum(values.values()) or 1
    return {k: v / t for k, v in values.items()}


def _risk_proxy(asset_w: dict[str, float]) -> dict:
    exp_ret = sum(asset_w.get(k, 0) * v["return"] for k, v in EXPECTED_RETURN_ASSUMPTIONS.items())
    # simple uncorrelated-ish proxy: equity dominates; corr assumptions stated
    vol = math.sqrt(sum((asset_w.get(k, 0) * v["vol"]) ** 2 for k, v in EXPECTED_RETURN_ASSUMPTIONS.items())
                    + 2 * 0.1 * asset_w.get("equity", 0) * asset_w.get("debt", 0) * 0.18 * 0.03)
    return {"expected_return_assumption": round(exp_ret, 4), "volatility_estimate": round(vol, 4),
            "basis": "asset-class planning assumptions (not forecasts); equity-debt correlation 0.1, others 0"}


def restructure(ctx: PortfolioContext, actions: list[Action]) -> dict:
    by_sym = {a.symbol: a for a in actions}
    cur_vals, new_vals = {}, {}
    cur_sector, new_sector = {}, {}
    cur_asset, new_asset = {}, {}
    proceeds = spend = costs = taxes = 0.0
    rows = []
    for p in ctx.positions:
        sym = p.holding.symbol
        a = by_sym.get(sym)
        q0 = p.holding.quantity
        q1 = q0
        px = p.price or (p.value / q0 if q0 else 0)
        if a and a.quantity and a.audit and a.audit["verdict"] != "rejected":
            qd = a.quantity
            if qd["direction"] == "sell":
                q1 = q0 - qd["suggested_qty"]
                proceeds += qd["amount"]
                strat = next((t for t in (a.tax or []) if t["strategy"] == ("full_exit" if q1 == 0 else "partial_exit")), None)
                if strat:
                    costs += strat["costs"]
                    taxes += strat["estimated_tax"]
            elif qd["direction"] == "buy":
                q1 = q0 + qd["suggested_qty"]
                spend += qd["amount"]
                from ..engines.tax import transaction_costs
                costs += transaction_costs("buy", qd["amount"], p.holding.instrument_type)["total"]
        v0, v1 = p.value, q1 * px
        cur_vals[sym], new_vals[sym] = v0, v1
        cur_sector[p.sector] = cur_sector.get(p.sector, 0) + v0
        new_sector[p.sector] = new_sector.get(p.sector, 0) + v1
        cur_asset[p.asset_class] = cur_asset.get(p.asset_class, 0) + v0
        new_asset[p.asset_class] = new_asset.get(p.asset_class, 0) + v1
        rows.append({"symbol": sym, "name": p.holding.name, "current_qty": q0, "proposed_qty": q1,
                     "current_value": round(v0, 2), "proposed_value": round(v1, 2),
                     "action": a.classification if a else "HOLD"})
    cash0 = ctx.cash
    cash1 = cash0 + proceeds - spend - costs - taxes
    for k, v in ctx.other_assets.items():
        cur_asset[k] = cur_asset.get(k, 0) + v
        new_asset[k] = new_asset.get(k, 0) + v
    cur_asset["cash"] = cur_asset.get("cash", 0) + cash0
    new_asset["cash"] = new_asset.get("cash", 0) + cash1
    total0 = sum(cur_asset.values())
    total1 = sum(new_asset.values())
    cw = [v / total0 for v in cur_vals.values()] if total0 else []
    nw = [v / total1 for v in new_vals.values() if v > 0] if total1 else []
    a0, a1 = _alloc(cur_asset), _alloc(new_asset)

    gaps = []
    for k, tgt in ctx.target_allocation.items():
        gap = tgt - a1.get(k, 0)
        if gap > 0.03:
            gaps.append({"asset_class": k, "current": round(a1.get(k, 0), 4), "target": tgt,
                         "amount_to_add": round(gap * total1, 0), "suggestion": CATEGORY_SUGGESTIONS.get(k, k)})
    over = [{"asset_class": k, "current": round(a1.get(k, 0), 4), "target": ctx.target_allocation.get(k, 0)}
            for k in a1 if a1[k] - ctx.target_allocation.get(k, 0) > 0.05]
    m = ctx.profile.monthly_investment
    contrib = []
    if m > 0 and gaps:
        tot_gap = sum(g["amount_to_add"] for g in gaps)
        for g in gaps:
            share = g["amount_to_add"] / tot_gap
            contrib.append({"asset_class": g["asset_class"], "monthly": round(m * share, 0),
                            "months_to_close": math.ceil(g["amount_to_add"] / (m * share)) if share else None})
    return {
        "positions": rows,
        "current": {"asset_allocation": {k: round(v, 4) for k, v in a0.items()},
                    "sector": {k: round(v / total0, 4) for k, v in cur_sector.items()} if total0 else {},
                    "hhi": round(quant.herfindahl(cw), 4), "effective_holdings": round(quant.effective_number(cw), 1),
                    "largest_weight": round(max(cw), 4) if cw else 0, **_risk_proxy(a0)},
        "proposed": {"asset_allocation": {k: round(v, 4) for k, v in a1.items()},
                     "sector": {k: round(v / total1, 4) for k, v in new_sector.items()} if total1 else {},
                     "hhi": round(quant.herfindahl(nw), 4), "effective_holdings": round(quant.effective_number(nw), 1),
                     "largest_weight": round(max(nw), 4) if nw else 0, **_risk_proxy(a1)},
        "cash": {"before": round(cash0, 2), "after": round(cash1, 2), "sale_proceeds": round(proceeds, 2),
                 "purchases": round(spend, 2), "estimated_costs": round(costs, 2), "estimated_tax": round(taxes, 2)},
        "turnover": round(proceeds / total0, 4) if total0 else 0,
        "missing_or_underweight_assets": gaps,
        "overweight_assets": over,
        "contribution_plan": contrib,
        "notes": ["Proposals only. Nothing has been bought or sold.",
                  "Holdings with provisional quantities are left unchanged in the proposed portfolio.",
                  "Underweight asset classes are filled with new money first, to avoid unnecessary sales."],
    }
