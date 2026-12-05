"""Direct-stock selection by risk level and investment strategy.

Universe: Nifty 500 (NSE official list). Risk level sets which companies are suitable at all (index tier,
volatility, beta, liquidity) and how many stocks to hold. Strategy only changes the ORDER among companies that
already pass every check; it never lowers the bar. Nothing is ranked by recent price gains.

Three groups come out:
- picks:      researched companies that pass all checks and suit the risk level, with Python-sized quantities.
              Each says whether its data was checked by the user or is AI-collected.
- pending:    suitable companies whose fundamentals are not collected yet (no amount; research them first).
- not_passed: researched companies that failed a check, with the reason in plain words.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Optional

STRATEGIES = {
    "quality": {"title": "Quality compounders", "desc": "Strong, steady businesses with high returns on capital.",
                "w": (0.5, 0.3, 0.2)},
    "value": {"title": "Value", "desc": "Good businesses priced below their usual level.", "w": (0.25, 0.2, 0.55)},
    "growth": {"title": "Growth", "desc": "Companies growing sales and profit fastest, at a sensible price.",
               "w": (0.3, 0.5, 0.2)},
    "low_volatility": {"title": "Low volatility", "desc": "Steadier share prices: smaller falls in bad markets.",
                       "w": (0.4, 0.3, 0.3)},
}
RISK_RULES = {
    "low": {"tiers": ("Nifty 50", "Nifty 100"), "max_vol": 0.28, "max_beta": 1.0, "min_adv_cr": 50, "n": 5,
            "text": "Low risk: only Nifty 100 companies with a share-price volatility under 28% and beta under 1.0."},
    "medium": {"tiers": ("Nifty 50", "Nifty 100", "Nifty 500"), "max_vol": 0.38, "max_beta": 1.3, "min_adv_cr": 20, "n": 7,
               "text": "Medium risk: Nifty 500 companies trading at least Rs 20 Cr a day, volatility under 38%, beta under 1.3."},
    "high": {"tiers": ("Nifty 50", "Nifty 100", "Nifty 500"), "max_vol": 0.55, "max_beta": 1.8, "min_adv_cr": 5, "n": 10,
             "text": "High risk: any Nifty 500 company trading at least Rs 5 Cr a day, volatility under 55%."},
}


def suitability(price: Optional[dict], tier: Optional[str], rules: dict) -> Optional[str]:
    """None if suitable for the risk level, else the reason in plain words."""
    if not price:
        return "not enough price history"
    if tier not in rules["tiers"]:
        return f"outside {', '.join(rules['tiers'])} for this risk level"
    if price["volatility"] is not None and price["volatility"] > rules["max_vol"]:
        return f"share price too volatile for this risk level ({price['volatility']:.0%} a year)"
    if price["beta"] is not None and price["beta"] > rules["max_beta"]:
        return f"moves more than the market (beta {price['beta']:.1f})"
    if price["avg_daily_value_cr"] < rules["min_adv_cr"]:
        return f"trades only Rs {price['avg_daily_value_cr']:.0f} Cr a day"
    return None


def _score(row: dict, strategy: str, metrics: Optional[dict] = None) -> float:
    s = row["research"]["scores"]
    wq, wf, wv = STRATEGIES[strategy]["w"]
    q, v = s["business_quality"], s["valuation"]
    if s.get("forensic") is not None:          # clean accounts are part of quality
        q = 0.8 * q + 0.2 * s["forensic"]
    if s.get("sector") is not None:            # judged against its own sector, not the whole market
        q = 0.8 * q + 0.2 * s["sector"]
    if s.get("cash_flow") is not None:         # relative P/E view and absolute cash-flow view, equally
        v = (v + s["cash_flow"]) / 2
    sc = wq * q + wf * s["fundamental"] + wv * v
    if strategy == "growth" and metrics:
        g = [x for x in (metrics.get("revenue_cagr"), metrics.get("pat_cagr")) if x is not None]
        if g:
            sc += min(20.0, 100 * sum(g) / len(g) / 2)
    if strategy == "low_volatility" and row["price"] and row["price"]["volatility"] is not None:
        sc -= 60 * row["price"]["volatility"]
    return sc


def select(budget: float, risk: str, strategy: str, existing_sector_values: dict, total_after: float,
           max_sector: float, max_position: float, today: date, include_demo: bool = False,
           exclude: Optional[set] = None) -> dict:
    from ..market import scan as sc
    from ..research.analysts import compute_metrics
    from ..research.data import FundamentalsStore
    strategy = strategy if strategy in STRATEGIES else "quality"
    rules = RISK_RULES.get(risk, RISK_RULES["medium"])
    data = sc.scan(today=None)
    store = FundamentalsStore()
    passes, pending, not_passed, unsuitable = [], [], [], []
    for row in data["rows"]:
        if exclude and row["symbol"] in exclude:
            continue
        why_not = suitability(row["price"], row["tier"], rules)
        rs = row["research"]
        if rs["status"] == "researched":
            if why_not:
                unsuitable.append({"symbol": row["symbol"], "name": row["name"], "reason": why_not})
            elif rs["verdict"] != "passes":
                not_passed.append({"symbol": row["symbol"], "name": row["name"], "reason": rs["why"],
                                   "verdict": rs["verdict"]})
            else:
                f = store.get(row["symbol"])
                passes.append((_score(row, strategy, compute_metrics(f) if f else None), row))
        elif rs["status"] == "pending" and not why_not:
            pending.append(row)
    passes.sort(key=lambda x: -x[0])

    picks, sector_vals, spent = [], dict(existing_sector_values), 0.0
    n = min(rules["n"], len(passes))
    per = min(budget / n, max_position * total_after) if n else 0
    for score, row in passes:
        if len(picks) >= rules["n"] or spent + per > budget + 1e-6:
            break
        sector = row["industry"] or "Unclassified"
        if (sector_vals.get(sector, 0) + per) / total_after > max_sector:
            not_passed.append({"symbol": row["symbol"], "name": row["name"], "verdict": "sector_cap",
                               "reason": f"{sector} would go above the sector limit"})
            continue
        price = row["price"]["close"]
        qty = math.floor(per / price)
        if qty <= 0:
            continue
        amt = qty * price
        spent += amt
        sector_vals[sector] = sector_vals.get(sector, 0) + amt
        rs = row["research"]
        picks.append({"symbol": row["symbol"], "name": row["name"], "sector": sector, "tier": row["tier"],
                      "price": price, "quantity": qty, "amount": round(amt, 2), "score": round(score, 1),
                      "is_demo": False, "verified": rs["checked_by_user"],
                      "status": "Checked by you" if rs["checked_by_user"] else "AI-collected data: check it",
                      "why": f"{rs['why']}; thesis intact; volatility {row['price']['volatility']:.0%}"
                      if row["price"]["volatility"] is not None else rs["why"]})

    # pending: diversified, one or two per industry, steadier and larger first (never by recent gains)
    tier_rank = {"Nifty 50": 0, "Nifty 100": 1, "Nifty 500": 2}
    pending.sort(key=lambda r: ((r["price"]["volatility"] or 1) if strategy == "low_volatility" else 0,
                                tier_rank.get(r["tier"], 3), r["price"]["volatility"] or 1))
    per_ind, cand = {}, []
    for r in pending:
        ind = r["industry"] or "Other"
        if per_ind.get(ind, 0) >= 2:
            continue
        per_ind[ind] = per_ind.get(ind, 0) + 1
        p = r["price"]
        cand.append({"symbol": r["symbol"], "name": r["name"], "industry": ind, "tier": r["tier"], "price": p["close"],
                     "volatility": p["volatility"], "beta": p["beta"], "max_drawdown": p["max_drawdown"],
                     "avg_daily_value_cr": p["avg_daily_value_cr"]})
        if len(cand) >= 12:
            break

    skipped = [{"symbol": x["symbol"], "reason": x["reason"]} for x in not_passed]
    if include_demo is False:
        skipped += [{"symbol": fp.stem, "reason": "fictional demo company: never suggested for real money"}
                    for fp in sorted(store.dir.glob("DEMO*.json"))]
    return {"picks": picks, "spent": round(spent, 2), "unallocated": round(budget - spent, 2), "budget": round(budget, 2),
            "skipped": skipped, "not_passed": not_passed, "pending": cand, "unsuitable_researched": unsuitable,
            "strategy": {"key": strategy, **{k: v for k, v in STRATEGIES[strategy].items() if k != "w"}},
            "risk_rules": rules["text"], "coverage": data["coverage"], "universe": f"Nifty 500 ({data['count']} companies)",
            "scan_date": data["as_of"]}
