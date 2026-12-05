"""Portfolio-level audit: valuation of positions, concentration, fund look-through, health scores.

Health is never judged from unrealised P&L. P&L is reported, but none of the
scores use it.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

import numpy as np

from ..engines import quant
from ..engines.corporate_actions import detect_unadjusted
from ..models import Holding, InstrumentType, InvestorProfile
from ..research.analysts import StockResearch
from ..research.data import FundHoldingsStore, LocalEODProvider, PriceResolution

ASSET_CLASS = {
    InstrumentType.EQUITY: "equity", InstrumentType.ETF: "equity", InstrumentType.MUTUAL_FUND: "equity",
    InstrumentType.DEBT: "debt", InstrumentType.GOLD: "gold", InstrumentType.CASH: "cash",
    InstrumentType.OTHER: "other", InstrumentType.UNKNOWN: "other",
}


@dataclass
class Position:
    holding: Holding
    research: Optional[StockResearch]
    price: Optional[float]
    price_source: str
    price_validated: bool
    price_notes: list[str]
    value: float
    weight: float = 0.0
    asset_class: str = "equity"
    sector: str = "Unclassified"
    fund_meta: Optional[dict] = None

    @property
    def pnl(self) -> Optional[float]:
        inv = self.holding.invested
        return None if inv is None else round(self.value - inv, 2)


@dataclass
class PortfolioContext:
    positions: list[Position]
    cash: float
    other_assets: dict[str, float]
    total_value: float
    profile: InvestorProfile
    risk: dict
    max_position: float
    max_sector: float
    target_allocation: dict
    today: date
    sector_weights: dict[str, float] = field(default_factory=dict)
    asset_weights: dict[str, float] = field(default_factory=dict)
    lookthrough: dict[str, dict] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def by_symbol(self, sym: str) -> Optional[Position]:
        return next((p for p in self.positions if p.holding.symbol == sym), None)


def build_positions(holdings: list[Holding], research: dict[str, StockResearch],
                    prices: dict[str, PriceResolution], sectors: dict[str, str],
                    funds: FundHoldingsStore) -> list[Position]:
    out = []
    for h in holdings:
        pr = prices.get(h.symbol)
        notes = []
        if pr and pr.quote:
            px, src, ok = pr.quote.price, f"{pr.quote.source} ({pr.quote.as_of})", pr.validated
            if pr.quote.stale:
                notes.append(f"latest price is from {pr.quote.as_of}: stale")
            notes += pr.conflicts
            notes += pr.errors
            ca = detect_unadjusted(h.ltp, px) if pr.quote.source != "screenshot" else None
            if ca:
                notes.append(ca)
                ok = False
        elif h.ltp:
            px, src, ok = h.ltp, "price on screenshot (unvalidated)", False
            notes.append("no market-data price; using the price on the upload")
        else:
            px, src, ok = None, "none", False
            notes.append("no price available")
        value = (h.quantity * px) if px else (h.invested or 0.0)
        if not px:
            notes.append("valued at cost because no price is available")
        fm = funds.get(h.symbol, name=h.name, isin=h.isin) if h.instrument_type in (InstrumentType.MUTUAL_FUND, InstrumentType.ETF) else None
        ac = ASSET_CLASS[h.instrument_type]
        if fm and fm.get("asset_class"):
            ac = fm["asset_class"]
        out.append(Position(h, research.get(h.symbol), px, src, ok, notes, round(value, 2), asset_class=ac,
                            sector=sectors.get(h.symbol, "Unclassified") if h.instrument_type == InstrumentType.EQUITY
                            else ("Diversified fund" if ac == "equity" else ac.title()), fund_meta=fm))
    return out


def lookthrough(ctx: PortfolioContext) -> dict:
    """Effective exposure to each company across direct stocks, funds and ETFs."""
    exp: dict[str, dict] = {}
    sector_eff: dict[str, float] = {}
    disclosures = []
    unknown_fund_value = 0.0
    for p in ctx.positions:
        h = p.holding
        if h.instrument_type == InstrumentType.EQUITY:
            e = exp.setdefault(h.symbol, {"symbol": h.symbol, "name": h.name, "direct": 0.0, "via_funds": 0.0,
                                          "sources": []})
            e["direct"] += p.value
            e["sources"].append("direct")
            sector_eff[p.sector] = sector_eff.get(p.sector, 0) + p.value
        elif p.fund_meta:
            fm = p.fund_meta
            disclosures.append({"fund": h.name, "as_of": fm.get("as_of"), "source": fm.get("source"),
                                "is_demo": fm.get("is_demo", False)})
            covered = 0.0
            for row in fm.get("holdings", []):
                v = p.value * row["weight"]
                covered += row["weight"]
                e = exp.setdefault(row["symbol"], {"symbol": row["symbol"], "name": row.get("name", row["symbol"]),
                                                   "direct": 0.0, "via_funds": 0.0, "sources": []})
                e["via_funds"] += v
                e["sources"].append(h.name)
                sec = row.get("sector", "Unclassified")
                sector_eff[sec] = sector_eff.get(sec, 0) + v
            rest = p.value * max(0.0, 1 - covered)
            sector_eff["Other fund holdings"] = sector_eff.get("Other fund holdings", 0) + rest
        elif p.asset_class == "equity" and h.instrument_type in (InstrumentType.MUTUAL_FUND, InstrumentType.ETF):
            unknown_fund_value += p.value
    total = ctx.total_value or 1
    rows = []
    for e in exp.values():
        e["total"] = e["direct"] + e["via_funds"]
        e["weight"] = e["total"] / total
        e["overlap"] = e["direct"] > 0 and e["via_funds"] > 0 or len(set(e["sources"])) > 1
        rows.append(e)
    rows.sort(key=lambda x: -x["total"])
    # fund-to-fund overlap (common weight)
    fund_pos = [p for p in ctx.positions if p.fund_meta]
    pair_overlap = []
    for i in range(len(fund_pos)):
        for j in range(i + 1, len(fund_pos)):
            a = {r["symbol"]: r["weight"] for r in fund_pos[i].fund_meta.get("holdings", [])}
            b = {r["symbol"]: r["weight"] for r in fund_pos[j].fund_meta.get("holdings", [])}
            common = sum(min(a[k], b[k]) for k in set(a) & set(b))
            pair_overlap.append({"a": fund_pos[i].holding.name, "b": fund_pos[j].holding.name,
                                 "overlap_pct": round(common * 100, 1), "common_stocks": len(set(a) & set(b))})
    return {
        "exposures": rows,
        "sector_effective": {k: v / total for k, v in sorted(sector_eff.items(), key=lambda x: -x[1])},
        "fund_overlap": pair_overlap,
        "disclosures": disclosures,
        "funds_without_holdings_data_value": unknown_fund_value,
    }


def concentration(ctx: PortfolioContext) -> dict:
    eq = [p for p in ctx.positions if p.asset_class == "equity"]
    w = [p.weight for p in ctx.positions]
    lt = ctx.lookthrough.get("exposures", [])
    lt_w = [e["weight"] for e in lt] or w
    top = sorted(ctx.positions, key=lambda p: -p.weight)
    buckets: dict[str, float] = {}
    for p in eq:
        b = p.research.market_cap_bucket if p.research else ("diversified" if p.fund_meta else "unknown")
        buckets[b] = buckets.get(b, 0) + p.weight
    illiquid = sum(p.weight for p in ctx.positions if p.research and p.research.illiquid)
    return {
        "largest_position": {"symbol": top[0].holding.symbol, "weight": top[0].weight} if top else None,
        "top5_weight": sum(p.weight for p in top[:5]),
        "hhi": quant.herfindahl(w), "effective_holdings": quant.effective_number(w),
        "effective_holdings_lookthrough": quant.effective_number(lt_w) if lt_w else None,
        "largest_sector": max(ctx.sector_weights.items(), key=lambda x: x[1]) if ctx.sector_weights else None,
        "sector_weights": ctx.sector_weights, "asset_weights": ctx.asset_weights,
        "market_cap_exposure": buckets, "illiquid_weight": illiquid,
        "geographic_exposure": {"India": 1.0},   # only Indian instruments are supported today
        "currency_exposure": {"INR": 1.0},
        "breaches": [
            *[f"{p.holding.symbol} is {p.weight:.1%} of the portfolio (cap {ctx.max_position:.0%})"
              for p in ctx.positions if p.holding.instrument_type == InstrumentType.EQUITY and p.weight > ctx.max_position],
            *[f"{s} sector is {v:.1%} (cap {ctx.max_sector:.0%})" for s, v in ctx.sector_weights.items()
              if v > ctx.max_sector and s not in ("Diversified fund", "Debt", "Gold", "Cash")],
        ],
    }


def correlation_report(ctx: PortfolioContext, eod: LocalEODProvider) -> dict:
    series = {}
    for p in ctx.positions:
        if p.holding.instrument_type != InstrumentType.EQUITY:
            continue
        h = eod.history(p.holding.symbol)
        if len(h) >= 21:
            series[p.holding.symbol] = {d: c for d, c, _ in h}
    if len(series) < 2:
        return {"available": False, "note": "need price history for at least two stocks"}
    common = sorted(set.intersection(*[set(s) for s in series.values()]))
    if len(common) < 21:
        return {"available": False, "note": "not enough overlapping trading days"}
    rets = {k: quant.simple_returns([v[d] for d in common]) for k, v in series.items()}
    keys, mat = quant.correlation_matrix(rets)
    pairs = []
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            if mat[i, j] >= 0.7:
                pairs.append({"a": keys[i], "b": keys[j], "corr": round(float(mat[i, j]), 2)})
    keys_c, cov = quant.covariance_matrix(rets)
    eq_val = sum(ctx.by_symbol(k).value for k in keys_c)
    wv = np.array([ctx.by_symbol(k).value / eq_val for k in keys_c])
    port_r = np.array(list(rets.values())).T @ wv
    out = {"available": True, "window": f"{common[0]} to {common[-1]} ({len(common)} sessions)",
           "highly_correlated_pairs": pairs, "symbols": keys,
           "matrix": [[round(float(x), 2) for x in row] for row in mat],
           "equity_sleeve_volatility": quant.portfolio_volatility(wv, cov),
           "note": "Short window: treat as indicative only." if len(common) < 120 else ""}
    if len(port_r) >= 20:
        out["equity_sleeve_var_95_1d"] = quant.historical_var(port_r, 0.95)
        out["equity_sleeve_cvar_95_1d"] = quant.historical_cvar(port_r, 0.95)
    return out


def _wavg(ctx: PortfolioContext, key: str) -> tuple[Optional[float], float]:
    num = den = 0.0
    eq_total = sum(p.value for p in ctx.positions if p.holding.instrument_type == InstrumentType.EQUITY) or 1
    for p in ctx.positions:
        if p.holding.instrument_type != InstrumentType.EQUITY or not p.research:
            continue
        s = p.research.score(key)
        if s is not None:
            num += s * p.value
            den += p.value
    return (num / den if den else None), den / eq_total


def health_scores(ctx: PortfolioContext, conc: dict) -> dict:
    out: dict[str, dict] = {}
    for label, key in (("fundamental_health", "fundamental"), ("valuation_quality", "valuation"),
                       ("data_confidence", "data_confidence")):
        s, cov = _wavg(ctx, key)
        out[label] = {"score": None if s is None else round(s, 1), "coverage": round(cov, 3)}
    eff = conc.get("effective_holdings_lookthrough") or conc["effective_holdings"]
    largest = conc["largest_position"]["weight"] if conc["largest_position"] else 1
    sec = conc["largest_sector"][1] if conc["largest_sector"] else 1
    div = statistics.mean([min(100, eff / 15 * 100), max(0, 100 - max(0, largest - 0.05) * 400),
                           max(0, 100 - max(0, sec - 0.20) * 250)])
    out["diversification"] = {"score": round(div, 1), "coverage": 1.0,
                              "inputs": {"effective_holdings": round(eff, 1), "largest_position": round(largest, 4),
                                         "largest_sector": round(sec, 4)}}
    small = sum(v for k, v in conc["market_cap_exposure"].items() if k in ("small", "micro"))
    small_cap_limit = {"low": 0.10, "medium": 0.25, "high": 0.40}[ctx.risk["governing"]]
    rm = statistics.mean([max(0, 100 - len(conc["breaches"]) * 20),
                          max(0, 100 - max(0, small - small_cap_limit) * 300),
                          max(0, 100 - conc["illiquid_weight"] * 300)])
    out["risk_management"] = {"score": round(rm, 1), "coverage": 1.0,
                              "inputs": {"small_micro_weight": round(small, 4), "small_cap_limit": small_cap_limit,
                                         "breaches": len(conc["breaches"])}}
    gap = sum(abs(ctx.asset_weights.get(k, 0) - v) for k, v in ctx.target_allocation.items()) / 2
    out["asset_allocation"] = {"score": round(max(0, 100 - gap * 200), 1), "coverage": 1.0,
                               "inputs": {"current": {k: round(v, 4) for k, v in ctx.asset_weights.items()},
                                          "target": ctx.target_allocation, "distance": round(gap, 4)}}
    liquid_need = ctx.profile.liquidity_need_12m
    cash_w = ctx.cash
    liq = 100 - conc["illiquid_weight"] * 200
    if liquid_need > 0:
        liq = min(liq, 100 * min(1, (cash_w + sum(p.value for p in ctx.positions if p.asset_class in ("debt", "cash")))
                                 / liquid_need))
    out["liquidity"] = {"score": round(max(0, liq), 1), "coverage": 1.0}
    th = {"intact": 0.0, "weakening": 0.0, "broken": 0.0, "unknown": 0.0}
    eq_total = sum(p.value for p in ctx.positions if p.holding.instrument_type == InstrumentType.EQUITY) or 1
    for p in ctx.positions:
        if p.holding.instrument_type == InstrumentType.EQUITY:
            th[p.research.thesis_health if p.research else "unknown"] += p.value / eq_total
    known = 1 - th["unknown"]
    ths = None if known < 0.25 else (th["intact"] * 90 + th["weakening"] * 50 + th["broken"] * 5) / known
    out["thesis_health"] = {"score": None if ths is None else round(ths, 1), "coverage": round(known, 3),
                            "mix": {k: round(v, 3) for k, v in th.items()}}
    parts = [v["score"] for v in out.values() if v["score"] is not None]
    out["overall"] = {"score": round(statistics.mean(parts), 1) if parts else None,
                      "note": "Average of the available component scores. Unrealised profit or loss is not an input."}
    return out
