"""Portfolio Doctor orchestration: confirmed holdings -> full audit report.

Steps: prices (with failover) -> research each stock -> portfolio context ->
look-through & concentration -> health scores -> per-holding actions ->
tax comparison for sells -> independent audit -> restructuring -> report.
"""
from __future__ import annotations

import copy
from dataclasses import asdict
from datetime import date
from typing import Optional

from ..builder.expectations import reality_check
from ..builder.profile import risk_capacity, target_allocation
from ..engines import sizing
from ..engines.tax import EXCLUDED_FROM_ESTIMATE, compare_exit_strategies, cost_schedule
from ..market.events import events_for
from ..market.nav import AMFINavProvider
from ..models import Holding, InstrumentType, InvestorProfile
from ..research.analysts import research_stock
from ..research.data import (FundamentalsStore, corporate_actions, FundHoldingsStore, LocalEODProvider, PriceChain,
                             UploadPriceProvider, sector_for)
from .actions import ACCUMULATE, AVERAGING, EXIT, TRIM, classify
from .audit import (PortfolioContext, build_positions, concentration, correlation_report, health_scores,
                    lookthrough)
from .auditor import audit_action, check_constraints
from .restructure import restructure

DISCLAIMER = ("Decision support only, not investment advice. Portfolio Intelligence AI is not a SEBI-registered "
              "investment adviser or research analyst. Every action is a proposal for you to review; nothing has "
              "been bought or sold. Check prices, tax and suitability before acting, ideally with a registered adviser.")


def run_doctor(
    holdings: list[Holding],
    profile: InvestorProfile,
    *,
    cash: float = 0.0,
    other_assets: Optional[dict[str, float]] = None,
    today: Optional[date] = None,
    price_providers: Optional[list] = None,
    fundamentals: Optional[FundamentalsStore] = None,
    funds: Optional[FundHoldingsStore] = None,
    eod: Optional[LocalEODProvider] = None,
    upload_dates: Optional[dict[str, date]] = None,
) -> dict:
    today = today or date.today()
    profile = copy.deepcopy(profile)
    profile.available_cash = cash if cash else profile.available_cash
    other_assets = other_assets or {}
    fundamentals = fundamentals or FundamentalsStore()
    funds = funds or FundHoldingsStore()
    eod = eod or LocalEODProvider(today=today)
    upload_prices = UploadPriceProvider({h.symbol: (h.ltp, (upload_dates or {}).get(h.symbol) or h.price_date) for h in holdings
                                         if h.ltp}, today=today)
    nav = AMFINavProvider({h.symbol: (h.name, h.isin or "") for h in holdings
                           if h.instrument_type == InstrumentType.MUTUAL_FUND}, today=today)
    chain = PriceChain(price_providers if price_providers is not None else [eod, nav, upload_prices])

    prices, research, sectors = {}, {}, {}
    for h in holdings:
        prices[h.symbol] = chain.resolve(h.symbol)
        if h.instrument_type == InstrumentType.EQUITY:
            f = fundamentals.get(h.symbol)
            sectors[h.symbol] = h.sector or sector_for(h.symbol, f)
            research[h.symbol] = research_stock(h.symbol, h.name, f, prices[h.symbol].quote, eod, today,
                                                sectors[h.symbol])

    positions = build_positions(holdings, research, prices, sectors, funds)
    total = sum(p.value for p in positions) + profile.available_cash + sum(other_assets.values())
    if total <= 0:
        raise ValueError("portfolio has no value")
    for p in positions:
        p.weight = p.value / total
    risk = risk_capacity(profile)
    n_eq = sum(1 for p in positions if p.holding.instrument_type == InstrumentType.EQUITY)
    max_pos = profile.max_position_pct / 100 if profile.max_position_pct else sizing.default_max_position(risk["governing"], n_eq)
    max_sec = profile.max_sector_pct / 100 if profile.max_sector_pct else {"low": 0.25, "medium": 0.30, "high": 0.35}[risk["governing"]]
    ctx = PortfolioContext(positions, profile.available_cash, other_assets, total, profile, risk, max_pos, max_sec,
                           target_allocation(risk["governing"], profile.horizon_years), today)
    for p in positions:
        ctx.sector_weights[p.sector] = ctx.sector_weights.get(p.sector, 0) + p.weight
        ctx.asset_weights[p.asset_class] = ctx.asset_weights.get(p.asset_class, 0) + p.weight
    for k, v in other_assets.items():
        ctx.asset_weights[k] = ctx.asset_weights.get(k, 0) + v / total
    ctx.asset_weights["cash"] = ctx.asset_weights.get("cash", 0) + profile.available_cash / total
    ctx.lookthrough = lookthrough(ctx)
    conc = concentration(ctx)
    corr = correlation_report(ctx, eod)
    health = health_scores(ctx, conc)

    # --- actions; additions are processed best-first so cash is not double-counted
    actions = {}
    order = sorted(positions, key=lambda p: -((p.research.score("business_quality") or 0) if p.research else 0))
    cash_left = profile.available_cash
    for p in order:
        profile.available_cash = cash_left
        a = classify(p, ctx, positions)
        if a.classification in (TRIM, EXIT) and a.quantity:
            a.tax = compare_exit_strategies(
                instrument=p.holding.instrument_type, quantity=int(p.holding.quantity), price=p.price,
                avg_price=p.holding.avg_price, lots=p.holding.lots or None, sale_date=today,
                reduce_qty=int(a.quantity["suggested_qty"]), slab_rate=profile.tax_slab_pct / 100)
        a = audit_action(a, p, ctx)
        if a.quantity and a.quantity["direction"] == "buy":
            cash_left -= a.quantity["amount"]
        actions[p.holding.symbol] = a
    profile.available_cash = ctx.cash
    ordered = [actions[p.holding.symbol] for p in positions]
    plan_issues = check_constraints(ordered, ctx)
    restructured = restructure(ctx, ordered)

    inv = sum(p.holding.invested or 0 for p in positions)
    inv_known = all(p.holding.invested is not None for p in positions)
    mv = sum(p.value for p in positions)
    summary = {
        "total_invested": round(inv, 2) if inv_known else None,
        "current_market_value": round(mv, 2),
        "unrealised_pnl": round(mv - inv, 2) if inv_known else None,
        "unrealised_pnl_pct": round((mv - inv) / inv, 4) if inv_known and inv else None,
        "holdings_count": len(positions), "cash": round(ctx.cash, 2),
        "other_assets": other_assets, "total_portfolio_value": round(total, 2),
        "health": health, "risk_score": health["risk_management"]["score"],
        "diversification_score": health["diversification"]["score"],
        "data_confidence": health["data_confidence"]["score"],
        "sector_concentration": conc["largest_sector"], "asset_allocation": ctx.asset_weights,
        "prices_validated": sum(p.price_validated for p in positions),
    }
    groups = {}
    for a in ordered:
        groups.setdefault(a.classification, []).append(a.symbol)
    action_summary = {
        "by_classification": groups,
        "cash_required_for_additions": round(sum(a.quantity["amount"] for a in ordered
                                                 if a.quantity and a.quantity["direction"] == "buy"), 2),
        "estimated_sale_proceeds": round(sum(a.quantity["amount"] for a in ordered
                                             if a.quantity and a.quantity["direction"] == "sell"), 2),
        "estimated_transaction_costs": restructured["cash"]["estimated_costs"],
        "estimated_tax": restructured["cash"]["estimated_tax"],
        "tax_assumptions": {"rules": "versioned Indian capital-gains rules selected by sale date",
                            "excluded": EXCLUDED_FROM_ESTIMATE, "cost_schedule": cost_schedule(today).version,
                            "slab_rate_used": profile.tax_slab_pct},
        "plan_issues": plan_issues,
    }
    cur_alloc = {k: v for k, v in ctx.asset_weights.items()}
    expectation_check = reality_check(profile.target_return_pct, risk["governing"], profile.horizon_years,
                                      {"equity": cur_alloc.get("equity", 0), "debt": cur_alloc.get("debt", 0),
                                       "gold": cur_alloc.get("gold", 0), "cash": cur_alloc.get("cash", 0)},
                                      total, profile.monthly_investment)
    rep = {
        "generated_on": today.isoformat(),
        "expectation_check": expectation_check,
        "disclaimer": DISCLAIMER,
        "summary": summary,
        "risk_profile": risk,
        "limits": {"max_position": max_pos, "max_sector": max_sec, "target_allocation": ctx.target_allocation},
        "concentration": conc,
        "lookthrough": ctx.lookthrough,
        "correlation": corr,
        "positions": [{
            "symbol": p.holding.symbol, "name": p.holding.name, "instrument": p.holding.instrument_type.value,
            "quantity": p.holding.quantity, "avg_price": p.holding.avg_price, "invested": p.holding.invested,
            "price": p.price, "price_source": p.price_source, "price_validated": p.price_validated,
            "price_notes": p.price_notes, "value": p.value, "weight": round(p.weight, 6), "pnl": p.pnl,
            "sector": p.sector, "asset_class": p.asset_class, "verified": p.holding.verified,
            "research": p.research.to_dict() if p.research else None,
            "events": events_for(p.holding.symbol, eod.history(p.holding.symbol), corporate_actions(p.holding.symbol),
                                 today) if p.holding.instrument_type in (InstrumentType.EQUITY, InstrumentType.ETF) else [],
        } for p in positions],
        "actions": [a.to_dict() for a in ordered],
        "action_summary": action_summary,
        "restructuring": restructured,
        "data_sources": {
            "prices": [getattr(x, "name", "?") for x in chain.providers],
            "market_data": "NSE Bhavcopy + AMFI NAV (end of day, synced locally)",
            "fundamentals": "local files in data/fundamentals (no licensed feed configured)",
            "fund_holdings": "local files in data/funds",
        },
    }
    try:
        from ..engines.backtest import doctor_backtest
        rep["backtest"] = doctor_backtest(rep, today)
    except Exception as exc:  # noqa: BLE001 - a look-back chart must never block the analysis
        rep["backtest"] = {"available": False, "reason": f"backtest failed: {exc}"}
    return rep
