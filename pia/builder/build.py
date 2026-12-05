"""Mode A: Build My Portfolio.

profile -> risk capacity -> Investment Policy Statement -> goal feasibility ->
asset allocation (net of existing holdings) -> instrument selection ->
alternative portfolios -> risk simulation -> report.

Existing holdings are always part of the picture: new money fills gaps
rather than stacking more of what the investor already owns.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Optional

from ..engines import quant
from ..models import Holding, InstrumentType, InvestorProfile
from ..research.analysts import research_stock
from ..research.data import FundamentalsStore, LocalEODProvider, PriceChain, sector_for
from .expectations import reality_check
from .profile import EXPECTED_RETURN_ASSUMPTIONS, risk_capacity, target_allocation

CATEGORY_VEHICLES = {
    "equity_core": "Broad low-cost index fund or ETF (Nifty 50 / Nifty 500)",
    "debt": "High-quality short-duration debt fund, target-maturity fund or government securities",
    "gold": "Gold ETF / gold fund (or Sovereign Gold Bonds if available)",
    "cash": "Liquid fund or high-yield savings for the emergency buffer",
}


def investment_policy_statement(p: InvestorProfile, risk: dict, alloc: dict) -> dict:
    return {
        "objective": "; ".join(g.get("name", "goal") for g in p.goals) or "long-term wealth creation",
        "time_horizon_years": p.horizon_years,
        "risk_capacity": risk["capacity"], "risk_tolerance": risk["tolerance"], "governing_risk": risk["governing"],
        "return_expectation": p.target_return_pct,
        "liquidity": f"keep Rs {p.liquidity_need_12m:,.0f} available for needs within 12 months",
        "strategic_allocation": alloc,
        "rebalancing": "review every 6 months; rebalance when any asset class drifts more than 5 points, "
                       "using new contributions first",
        "constraints": {"tax_residency": p.tax_residency, "tax_slab_pct": p.tax_slab_pct,
                        "preferences": p.preferences},
        "notes": risk["reasons"],
    }


def goal_feasibility(p: InvestorProfile, initial: float, monthly: float, exp_return: float, vol: float) -> list[dict]:
    out = []
    for g in p.goals or []:
        yrs = g.get("years") or p.horizon_years or 10
        infl = g.get("inflation", 0.06)
        target_today = g["amount"]
        target = target_today * (1 + infl) ** yrs
        req = quant.required_return(target, monthly, yrs, initial)
        mc = quant.monte_carlo_terminal(initial, monthly, yrs, exp_return, vol, n_paths=4000)
        prob = _prob_reach(initial, monthly, yrs, exp_return, vol, target)
        status = ("on track" if prob >= 0.75 else "stretch" if prob >= 0.5 else "unlikely without changes")
        sugg = []
        if status != "on track":
            need_m = _monthly_needed(target, initial, yrs, exp_return)
            sugg.append(f"Increase the monthly investment to about Rs {need_m:,.0f}, or extend the goal date, "
                        "or reduce the target. Taking more risk than your capacity allows is not suggested.")
        out.append({"goal": g.get("name", "goal"), "target_today": target_today, "target_future": round(target, 0),
                    "years": yrs, "inflation_assumed": infl,
                    "required_return": None if req is None else round(req, 4),
                    "assumed_return": exp_return, "probability_of_reaching": round(prob, 3), "status": status,
                    "median_outcome": round(mc["percentiles"][50], 0), "bad_case_10pct": round(mc["percentiles"][10], 0),
                    "suggestions": sugg})
    return out


def _prob_reach(initial, monthly, yrs, r, vol, target, n=4000):
    import numpy as np
    months = int(round(yrs * 12))
    rng = np.random.default_rng(11)
    mu = math.log(1 + r) / 12
    sd = vol / math.sqrt(12)
    v = np.full(n, float(initial))
    for _ in range(months):
        v = v * np.exp(rng.normal(mu - 0.5 * sd * sd, sd, n)) + monthly
    return float(np.mean(v >= target))


def _monthly_needed(target, initial, yrs, r):
    fv1 = quant.sip_future_value(1.0, r, yrs, 0)
    rest = target - initial * (1 + r) ** yrs
    return max(0.0, rest / fv1) if fv1 else float("inf")


def _blend(alloc: dict) -> tuple[float, float]:
    r = sum(alloc.get(k, 0) * v["return"] for k, v in EXPECTED_RETURN_ASSUMPTIONS.items())
    vol = math.sqrt(sum((alloc.get(k, 0) * v["vol"]) ** 2 for k, v in EXPECTED_RETURN_ASSUMPTIONS.items()))
    return r, vol


def select_stocks(budget: float, existing_sector_values: dict[str, float], total_after: float, max_sector: float,
                  max_position: float, today: date, n_max: int = 8, exclude: Optional[set] = None,
                  include_demo: bool = False) -> dict:
    """Pick quality stocks from the researched universe, skipping sectors already at the cap."""
    store = FundamentalsStore()
    eod = LocalEODProvider(today=today)
    chain = PriceChain([eod])
    cands, skipped = [], []
    for fp in sorted(store.dir.glob("*.json")):
        sym = fp.stem
        if exclude and sym in exclude:
            continue
        f = store.get(sym)
        if f.is_demo and not include_demo:
            skipped.append({"symbol": sym, "reason": "fictional demo company: never suggested for real money"})
            continue
        res = research_stock(sym, f.name, f, chain.resolve(sym).quote, eod, today, sector_for(sym, f))
        fq, fu, va = res.score("business_quality"), res.score("fundamental"), res.score("valuation")
        if None in (fq, fu, va) or res.thesis_health != "intact" or res.illiquid:
            skipped.append({"symbol": sym, "reason": "insufficient data, weakening thesis or illiquid"})
            continue
        gv = res.opinions.get("governance")
        if gv and gv.score is not None and gv.score < 60:
            skipped.append({"symbol": sym, "reason": "governance concerns"})
            continue
        if fq < 65 or fu < 60 or va < 45:
            skipped.append({"symbol": sym, "reason": f"scores below bar (quality {fq:.0f}, fundamentals {fu:.0f}, "
                                                     f"valuation {va:.0f})"})
            continue
        cands.append((0.4 * fq + 0.3 * fu + 0.3 * va, res))
    cands.sort(key=lambda x: -x[0])
    picks, sector_vals = [], dict(existing_sector_values)
    per = min(budget / max(1, min(n_max, len(cands))) if cands else 0, max_position * total_after)
    spent = 0.0
    for score, r in cands:
        if len(picks) >= n_max or spent + per > budget + 1e-6:
            break
        if (sector_vals.get(r.sector, 0) + per) / total_after > max_sector:
            skipped.append({"symbol": r.symbol, "reason": f"{r.sector} would exceed the sector cap given existing holdings"})
            continue
        qty = math.floor(per / r.price)
        if qty <= 0:
            continue
        amt = qty * r.price
        spent += amt
        sector_vals[r.sector] = sector_vals.get(r.sector, 0) + amt
        picks.append({"symbol": r.symbol, "name": r.name, "sector": r.sector, "price": r.price, "quantity": qty,
                      "amount": round(amt, 2), "score": round(score, 1), "is_demo": r.is_demo,
                      "why": f"quality {r.score('business_quality'):.0f}, fundamentals {r.score('fundamental'):.0f}, "
                             f"valuation {r.score('valuation'):.0f}; thesis intact"})
    return {"picks": picks, "spent": round(spent, 2), "unallocated": round(budget - spent, 2), "skipped": skipped}


def plan_sections(profile: InvestorProfile, new_alloc: dict, monthly_plan: dict, stocks: dict,
                  core_equity: float) -> list[dict]:
    """Turn the allocation into sections with real, currently traded instruments."""
    from ..market import universe as u
    short = (profile.horizon_years or 10) < 3
    index_share, active_share = 0.7, 0.3
    eq_m = monthly_plan.get("equity", 0)
    secs = []
    if profile.monthly_expenses:
        secs.append({"key": "emergency", "title": "Emergency fund (first)", "amount_now": round(6 * profile.monthly_expenses),
                     "monthly": 0, "kind": "set_aside",
                     "why": "Six months of expenses kept in a liquid fund before investing. Skip if you already have it.",
                     "candidates": u.etfs(("liquid",), limit=3) + u.mutual_funds("Liquid Fund", limit=6),
                     "shortlist_bucket": "liquid fund for an emergency reserve"})
    secs.append({"key": "index", "title": "Index funds / ETFs (core equity)", "amount_now": round(core_equity * index_share),
                 "monthly": round(eq_m * index_share), "kind": "invest",
                 "why": "Low-cost, diversified core that tracks the market. Most of your equity belongs here.",
                 "candidates": u.etfs(("nifty50",), limit=5) +
                 u.mutual_funds("Index Fund", r"nifty 50 index", r"ELSS|Tax|Next|Equal|Value|Alpha|Momentum|Quality", 12),
                 "shortlist_bucket": "Nifty 50 index fund or ETF (core equity)"})
    secs.append({"key": "active", "title": "Diversified mutual funds", "amount_now": round(core_equity * active_share),
                 "monthly": round(eq_m * active_share), "kind": "invest",
                 "why": "One or two flexi-cap funds for exposure beyond the 50 largest companies.",
                 "candidates": u.mutual_funds("Flexi Cap", limit=40),
                 "shortlist_bucket": "flexi cap mutual fund"})
    secs.append({"key": "stocks", "title": "Direct stocks", "amount_now": round(stocks["spent"]), "monthly": 0,
                 "kind": "invest", "picks": stocks["picks"], "pending": stocks.get("pending", []),
                 "not_passed": stocks.get("not_passed", []), "strategy": stocks.get("strategy"),
                 "risk_rules": stocks.get("risk_rules"), "coverage": stocks.get("coverage"),
                 "why": ("Companies that pass the quality, fundamentals, governance and valuation checks. Only stocks "
                         "with researched fundamentals can appear; research more with the AI research agent."),
                 "candidates": [], "shortlist_bucket": None})
    debt_c = (u.etfs(("liquid",), limit=3) + u.mutual_funds("Money Market", limit=10) if short else
              u.etfs(("gilt_bond",), min_value_cr=0.2, limit=5) +
              u.mutual_funds("Corporate Bond", limit=10) + u.mutual_funds("Banking and PSU", limit=10))
    secs.append({"key": "debt", "title": "Debt (stability)", "amount_now": round(new_alloc.get("debt", 0)),
                 "monthly": round(monthly_plan.get("debt", 0)), "kind": "invest",
                 "why": "Cushions equity falls. Money-market funds for short horizons, high-quality bond funds/ETFs otherwise."
                 if not short else "Short horizon: money-market / liquid instruments only.",
                 "candidates": debt_c, "shortlist_bucket": "high quality debt fund or bond ETF"})
    secs.append({"key": "gold", "title": "Gold", "amount_now": round(new_alloc.get("gold", 0)),
                 "monthly": round(monthly_plan.get("gold", 0)), "kind": "invest",
                 "why": "Diversifier that tends to hold up when equities fall. ETFs are the most liquid; SGBs trade thinly.",
                 "candidates": u.etfs(("gold",), limit=5) + u.etfs(("gold",), min_value_cr=0.01, limit=3, types=("SGB",)),
                 "shortlist_bucket": "gold ETF"})
    if new_alloc.get("cash", 0) or monthly_plan.get("cash", 0):
        secs.append({"key": "cash", "title": "Cash buffer", "amount_now": round(new_alloc.get("cash", 0)),
                     "monthly": round(monthly_plan.get("cash", 0)), "kind": "invest",
                     "why": "Small buffer for rebalancing and opportunities.",
                     "candidates": u.etfs(("liquid",), limit=3), "shortlist_bucket": "liquid ETF"})
    return secs


def build_portfolio(profile: InvestorProfile, initial: float, monthly: float,
                    existing: Optional[list[Holding]] = None, existing_values: Optional[dict[str, float]] = None,
                    today: Optional[date] = None, direct_equity_share: float = 0.4) -> dict:
    today = today or date.today()
    existing = existing or []
    risk = risk_capacity(profile)
    alloc = target_allocation(risk["governing"], profile.horizon_years)
    ips = investment_policy_statement(profile, risk, alloc)

    # Existing exposure by asset class and sector
    ex_vals = existing_values or {}
    ex_asset: dict[str, float] = {}
    ex_sector: dict[str, float] = {}
    for h in existing:
        v = ex_vals.get(h.symbol) or (h.quantity * (h.ltp or h.avg_price or 0))
        ac = {"EQUITY": "equity", "ETF": "equity", "MUTUAL_FUND": "equity", "DEBT": "debt", "GOLD": "gold",
              "CASH": "cash"}.get(h.instrument_type.value, "equity")
        ex_asset[ac] = ex_asset.get(ac, 0) + v
        if h.instrument_type == InstrumentType.EQUITY:
            sec = h.sector or sector_for(h.symbol, FundamentalsStore().get(h.symbol))
            ex_sector[sec] = ex_sector.get(sec, 0) + v
    ex_total = sum(ex_asset.values())
    total_after = ex_total + initial
    # New money goes to gaps first
    need = {k: max(0.0, alloc[k] * total_after - ex_asset.get(k, 0)) for k in alloc}
    need_total = sum(need.values()) or 1
    new_alloc = {k: initial * v / need_total for k, v in need.items()}
    eq_new = new_alloc.get("equity", 0)
    direct_budget = eq_new * direct_equity_share
    max_pos = profile.max_position_pct / 100 if profile.max_position_pct else \
        {"low": 0.05, "medium": 0.07, "high": 0.10}[risk["governing"]]
    max_sec = profile.max_sector_pct / 100 if profile.max_sector_pct else {"low": 0.25, "medium": 0.30, "high": 0.35}[risk["governing"]]
    from .stocks import select as select_suitable
    stocks = select_suitable(direct_budget, risk["governing"], (profile.preferences or {}).get("strategy", "quality"),
                             ex_sector, total_after, max_sec, max_pos, today, exclude={h.symbol for h in existing})
    core_equity = eq_new - stocks["spent"]

    exp_r, vol = _blend(alloc)
    alternatives = []
    for label, lvl in (("Conservative", "low"), ("Balanced", "medium"), ("Growth", "high")):
        al = target_allocation(lvl, profile.horizon_years)
        r, v = _blend(al)
        mc = quant.monte_carlo_terminal(initial + ex_total, monthly, profile.horizon_years or 10, r, v, n_paths=3000)
        allowed = ["low", "medium", "high"].index(lvl) <= ["low", "medium", "high"].index(risk["governing"])
        alternatives.append({"name": label, "allocation": al, "expected_return_assumption": round(r, 4),
                             "volatility_estimate": round(v, 4), "median": round(mc["percentiles"][50], 0),
                             "bad_case_10pct": round(mc["percentiles"][10], 0),
                             "median_worst_drawdown": round(mc["median_worst_drawdown"], 3),
                             "within_risk_capacity": allowed})
    chosen = next(a["name"] for a in alternatives if a["allocation"] == alloc)
    expectation_check = reality_check(profile.target_return_pct, risk["governing"], profile.horizon_years, alloc,
                                      initial + ex_total, monthly)
    expectation_note = None
    if expectation_check and expectation_check["verdict"] not in ("realistic",):
        expectation_note = expectation_check["headline"] + ". " + " ".join(expectation_check["detail"])
    sim = quant.monte_carlo_terminal(initial + ex_total, monthly, profile.horizon_years or 10, exp_r, vol)
    rep = {
        "generated_on": today.isoformat(),
        "investor_profile": {"risk": risk, "horizon_years": profile.horizon_years, "monthly": monthly,
                             "initial": initial},
        "ips": ips,
        "goal_feasibility": goal_feasibility(profile, initial + ex_total, monthly, exp_r, vol),
        "existing_holdings_considered": {"total": round(ex_total, 2), "by_asset": ex_asset, "by_sector": ex_sector},
        "allocation_target": alloc,
        "new_money_allocation": {k: round(v, 2) for k, v in new_alloc.items()},
        "instruments": {
            "equity_core": {"amount": round(core_equity, 2), "vehicle": CATEGORY_VEHICLES["equity_core"]},
            "direct_equity": stocks,
            **{k: {"amount": round(new_alloc.get(k, 0), 2), "vehicle": CATEGORY_VEHICLES[k]}
               for k in ("debt", "gold", "cash")},
            "note": "Fund and ETF suggestions are categories: no scheme-level performance or cost data source "
                    "is configured, so specific schemes are not ranked.",
        },
        "monthly_plan": {k: round(monthly * v, 0) for k, v in alloc.items()},
        "plan_sections": plan_sections(profile, new_alloc, {k: monthly * v for k, v in alloc.items()}, stocks,
                                       core_equity),
        "alternatives": alternatives, "selected": chosen, "expectation_note": expectation_note,
        "expectation_check": expectation_check,
        "risk_simulation": sim,
        "assumptions": EXPECTED_RETURN_ASSUMPTIONS,
    }
    try:
        from ..engines.backtest import build_backtest
        rep["backtest"] = build_backtest(new_alloc, stocks, alternatives, initial or total_after, today)
    except Exception as exc:  # noqa: BLE001
        rep["backtest"] = {"available": False, "reason": f"backtest failed: {exc}"}
    return rep
