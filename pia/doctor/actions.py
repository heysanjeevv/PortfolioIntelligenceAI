"""Action engine: STRONG HOLD / HOLD / ACCUMULATE / CONDITIONAL AVERAGING /
PARTIAL EXIT / FULL EXIT CANDIDATE / WATCHLIST / RESEARCH REQUIRED.

Principles enforced in code (and tested):
- The purchase price never decides an action. It is read only to label an
  addition as "averaging" (price below cost) vs "accumulate", and for tax.
- A price fall alone never triggers averaging; a gain alone never triggers a sale.
- Every action lists its reasons, what would invalidate it, and evidence.
- Quantities come from the sizing engine, only for verified holdings at a
  validated price; otherwise the quantity is marked provisional.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..engines import sizing
from ..models import InstrumentType
from .audit import PortfolioContext, Position

STRONG_HOLD = "STRONG HOLD"
HOLD = "HOLD"
ACCUMULATE = "ACCUMULATE / ADD"
AVERAGING = "CONDITIONAL AVERAGING"
TRIM = "PARTIAL EXIT / TRIM"
EXIT = "FULL EXIT CANDIDATE"
WATCHLIST = "WATCHLIST"
RESEARCH = "RESEARCH REQUIRED"

MIN_DATA_CONFIDENCE = 40.0
ADD_MIN_MOS = 0.15
EXPENSIVE_MOS = -0.45
FUND_OVERLAP_PCT = 50.0


@dataclass
class Action:
    symbol: str
    name: str
    classification: str
    reasons: list[str]
    invalidators: list[str]
    urgency: Optional[str] = None          # for exits
    quantity: Optional[dict] = None        # QuantityResult.to_dict()
    provisional: bool = False
    averaging: Optional[dict] = None
    watch_conditions: list[str] = field(default_factory=list)
    evidence: list[dict] = field(default_factory=list)
    reason_codes: list[str] = field(default_factory=list)
    audit: Optional[dict] = None
    tax: Optional[list] = None

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def position_cap(p: Position, ctx: PortfolioContext) -> float:
    """Per-holding cap: the investor cap, reduced to 60% for small/micro caps."""
    b = p.research.market_cap_bucket if p.research else "unknown"
    return round(ctx.max_position * (0.6 if b in ("small", "micro") else 1.0), 4)


# ------------------------------------------------------------------ averaging checklist

def averaging_checklist(p: Position, ctx: PortfolioContext, alternatives: list[Position]) -> dict:
    r = p.research
    cap = position_cap(p, ctx)
    checks = []

    def add(q, ok: Optional[bool], detail):
        checks.append({"question": q, "result": "pass" if ok else "unknown" if ok is None else "fail",
                       "detail": detail})

    sc = (lambda k: None if r.score(k) is None else round(r.score(k))) if r else (lambda k: None)
    tr = r.opinions.get("trend") if r else None
    gv = r.opinions.get("governance") if r else None
    fq, fu, va = sc("business_quality"), sc("fundamental"), sc("valuation")
    mos = r.fair_value["mos"] if r and r.fair_value else None
    add("Is the business fundamentally healthy?", None if fu is None else fu >= 60, f"fundamental score {fu}")
    add("Is the original investment thesis still valid?",
        None if not r or r.thesis_health == "unknown" else r.thesis_health == "intact", f"thesis {r.thesis_health if r else 'unknown'}")
    earn = None if not tr or tr.score is None else not any(("profit" in s or "cash flow" in s or "loss" in s) for s in tr.signals)
    add("Have earnings and cash flows held up (not deteriorated)?", earn, "; ".join(tr.signals) if tr else "no trend data")
    add("Is management/governance unchanged (no red flags)?",
        None if not gv or gv.score is None else not any(s.startswith("red") for s in gv.signals),
        "; ".join(gv.signals) if gv and gv.signals else "no flags in data")
    debt = None if not tr or tr.score is None else not any("debt" in s for s in tr.signals)
    add("Has debt stayed under control?", debt, "")
    comp = None if not tr or tr.score is None else not any(("margin" in s or "revenue" in s or "NPA" in s) for s in tr.signals)
    add("Is competitive position intact (revenue and margins holding)?", comp, "")
    add("Is the current valuation attractive?", None if va is None else va >= 60, f"valuation score {va}")
    add("Is there a sufficient margin of safety (>= 15%)?", None if mos is None else mos >= ADD_MIN_MOS,
        "n/a" if mos is None else f"margin of safety {mos:.0%}")
    sec_w = ctx.sector_weights.get(p.sector, 0)
    add("Is the portfolio free of concentration in this stock/sector?",
        p.weight < cap and sec_w < ctx.max_sector,
        f"position {p.weight:.1%} (cap {cap:.0%}), sector {sec_w:.1%} (cap {ctx.max_sector:.0%})")
    add("Does the investor have risk capacity for more equity risk?",
        ctx.risk["governing"] != "low" or ctx.asset_weights.get("equity", 0) < ctx.target_allocation["equity"],
        f"risk capacity {ctx.risk['governing']}, equity {ctx.asset_weights.get('equity', 0):.0%} vs target "
        f"{ctx.target_allocation['equity']:.0%}")
    hz = ctx.profile.horizon_years
    add("Is the investment horizon long enough (>= 5 years)?", None if hz is None else hz >= 5, f"horizon {hz}")
    better = [a for a in alternatives if a is not p and a.research and a.research.score("business_quality") and
              a.research.fair_value and fq is not None and
              a.research.score("business_quality") > fq + 10 and a.research.fair_value["mos"] > (mos or 0) and
              a.weight < position_cap(a, ctx) - 0.02]
    add("Is there no clearly better alternative already in the portfolio?", not better,
        "better candidate(s): " + ", ".join(b.holding.symbol for b in better) if better else "none found")
    add("Is there cash available?", ctx.profile.available_cash > 0, f"cash Rs {ctx.profile.available_cash:,.0f}")
    add("Is the stock liquid enough to buy and later sell without moving the price?",
        None if not r else not r.illiquid, "illiquid (low daily turnover)" if r and r.illiquid else "adequate")

    def res(i):
        return checks[i]["result"]

    if res(1) == "fail" and r and r.thesis_health == "broken":
        verdict = "Existing thesis invalidated"
    elif "fail" in (res(0), res(2), res(3), res(4), res(5), res(9)):
        verdict = "Averaging not recommended"
    elif "fail" in (res(6), res(7), res(8), res(10), res(11), res(12), res(13)):
        verdict = "Not attractive currently"
    else:
        unknown = sum(1 for c in checks if c["result"] == "unknown")
        verdict = "Potentially suitable" if unknown <= 1 else "Suitable for further research"
    return {"verdict": verdict, "checks": checks,
            "passed": sum(c["result"] == "pass" for c in checks), "total": len(checks)}


# ------------------------------------------------------------------ classification

def _qty(fn, provisional_reason: list, **kw) -> Optional[dict]:
    try:
        return fn(**kw).to_dict()
    except sizing.UnverifiedInput as exc:
        provisional_reason.append(str(exc))
        return None


def classify(p: Position, ctx: PortfolioContext, all_positions: list[Position]) -> Action:
    h, r = p.holding, p.research
    reasons, inval, codes, watch = [], [], [], []
    prov: list[str] = []
    pv = ctx.total_value
    verified = h.verified and p.price_validated
    if not p.price_validated:
        prov.append("price not validated (stale or from the screenshot)")
    act = Action(h.symbol, h.name, HOLD, reasons, inval)

    # --- funds and ETFs: judged on role and overlap, not company fundamentals
    if h.instrument_type in (InstrumentType.MUTUAL_FUND, InstrumentType.ETF):
        overl = [o for o in ctx.lookthrough.get("fund_overlap", []) if h.name in (o["a"], o["b"]) and o["overlap_pct"] >= FUND_OVERLAP_PCT]
        if not p.fund_meta:
            act.classification = RESEARCH
            reasons.append("Fund portfolio disclosure not on file, so overlap and exposure cannot be checked.")
            codes.append("no_fund_data")
        elif overl:
            other = overl[0]["b"] if overl[0]["a"] == h.name else overl[0]["a"]
            act.classification = WATCHLIST
            reasons.append(f"{overl[0]['overlap_pct']}% portfolio overlap with {other}: the two funds largely hold the "
                           f"same stocks. Consider consolidating into one when it is tax-efficient.")
            codes.append("fund_overlap")
            watch.append("Review at next tax-free window (e.g. once units turn long-term) to consolidate.")
        else:
            act.classification = HOLD
            reasons.append("Diversified fund with no excessive overlap against other holdings.")
            codes.append("fund_ok")
        inval.append("A change in the fund's mandate, manager or a sharp rise in overlap.")
        act.watch_conditions = watch
        act.provisional = bool(prov)
        return act

    cap = position_cap(p, ctx)
    over_cap = h.instrument_type == InstrumentType.EQUITY and p.weight > cap
    hard_over = p.weight > cap * 1.5

    # --- not enough evidence
    dc = r.score("data_confidence") if r else 0
    if r is None or dc is None or dc < MIN_DATA_CONFIDENCE or r.score("fundamental") is None:
        if hard_over:
            act.classification = TRIM
            reasons.append(f"Position is {p.weight:.1%} of the portfolio, well above the {cap:.0%} cap. "
                           "This is a concentration-risk trim, not a view on the business, which could not be researched.")
            codes.append("concentration")
            act.quantity = _qty(sizing.trim_to_target, prov, current_qty=h.quantity, price=p.price or 0,
                                portfolio_value=pv, target_weight=cap, verified=verified,
                                instrument=h.instrument_type)
        else:
            act.classification = RESEARCH
            reasons.append("Not enough verified fundamental data to form a view. No buy or sell is suggested.")
            codes.append("insufficient_data")
        inval.append("Adding annual financials, shareholding and valuation data would allow a full assessment.")
        act.provisional = bool(prov) or act.quantity is None and act.classification == TRIM
        act.evidence = r.opinions["data_confidence"].to_dict()["evidence"] if r else []
        return act

    sc = r.score
    fq, fu, va, gvs = sc("business_quality"), sc("fundamental"), sc("valuation"), sc("governance")
    gv = r.opinions.get("governance")
    red = [s[4:] for s in (gv.signals if gv else []) if s.startswith("red:")]
    tr = r.opinions.get("trend")
    mos = r.fair_value["mos"] if r.fair_value else None
    act.evidence = [e for k in ("fundamental", "business_quality", "valuation", "governance", "trend")
                    if k in r.opinions for e in r.opinions[k].to_dict()["evidence"]][:25]

    # --- 1. governance red flags
    if red:
        act.classification = EXIT
        act.urgency = "Immediate review required" if len(red) >= 2 else "Exit only after further verification"
        reasons.append("Governance red flag(s): " + "; ".join(red) + ".")
        codes.append("governance")
        inval.append("Flag shown to be resolved (e.g. pledge released, qualification withdrawn, regulator closes case).")
    # --- 2. broken thesis
    elif r.thesis_health == "broken":
        act.classification = EXIT
        act.urgency = "High-priority exit candidate" if (fu or 0) < 45 else "Gradual exit consideration"
        reasons.append("Investment thesis looks broken: " + "; ".join(tr.signals) + ".")
        codes.append("thesis_broken")
        inval.append("Next two quarters show revenue and margins recovering with cash flow positive.")
    # --- 3. weakening thesis
    elif r.thesis_health == "weakening":
        if over_cap:
            act.classification = TRIM
            codes += ["thesis_weakening", "concentration"]
            reasons.append(f"Deterioration signals ({'; '.join(tr.signals) or 'governance amber flags'}) on a position "
                           f"that is above the {cap:.0%} cap.")
        elif len(tr.signals) <= 1 and (fq or 0) >= 70 and (fu or 0) >= 60 and not (gv and gv.signals):
            act.classification = HOLD
            codes.append("temporary_weakness")
            reasons.append(f"One soft patch ({'; '.join(tr.signals)}) in a business with a strong long-run record "
                           f"(quality {fq:.0f}). A single weak year is not a broken thesis; hold and watch the next results.")
        else:
            act.classification = WATCHLIST
            codes.append("thesis_weakening")
            reasons.append("Deterioration signals: " + ("; ".join(tr.signals) or "governance amber flags") +
                           ". Not enough to exit; not a time to add.")
        watch += _watch_conditions(r)
        inval.append("Signals reverse in the next results (growth and margins back to the prior trend).")
    # --- 4. overweight but healthy
    elif over_cap:
        act.classification = TRIM
        codes.append("concentration")
        reasons.append(f"Healthy business, but the position is {p.weight:.1%} of the portfolio, above the "
                       f"{cap:.0%} cap set for a {ctx.risk['governing']}-risk-capacity investor"
                       + (" (reduced for a small/micro-cap stock)." if cap < ctx.max_position else "."))
        inval.append("A larger portfolio (new money) would bring the weight under the cap without selling.")
        if mos is not None and mos < EXPENSIVE_MOS:
            codes.append("valuation_excess")
            reasons.append(f"The price is also {-mos:.0%} above the indicative value midpoint.")
    # --- 5. very expensive
    elif mos is not None and mos < EXPENSIVE_MOS and (fq or 0) < 90:
        act.classification = TRIM
        codes.append("valuation_excess")
        reasons.append(f"Price is {-mos:.0%} above the indicative value midpoint while business quality "
                       f"({fq:.0f}) does not justify that premium.")
        inval.append("Earnings growth that catches up with the price (fair value rises).")
    # --- 6. strong + attractive -> add / average
    elif (fq or 0) >= 65 and (fu or 0) >= 60 and mos is not None and mos >= ADD_MIN_MOS and (gvs is None or gvs >= 60):
        below_cost = h.avg_price is not None and p.price is not None and p.price < h.avg_price
        act.classification = AVERAGING if below_cost else ACCUMULATE
        codes.append("attractive_quality")
        reasons.append(f"Good business (quality {fq:.0f}, fundamentals {fu:.0f}) at a {mos:.0%} discount to the "
                       "indicative value midpoint.")
        if below_cost:
            reasons.append("Price is below your average cost; that is NOT the reason for adding. The averaging checklist "
                           "below must pass on its own merits.")
        inval.append("Thesis weakens, valuation discount closes, or the position reaches its cap.")
    # --- 7. hold
    else:
        strong = ((fq or 0) >= 75 and (fu or 0) >= 70 and r.thesis_health == "intact"
                  and (mos is None or mos > -0.25))
        act.classification = STRONG_HOLD if strong else HOLD
        codes.append("hold")
        val_txt = "" if mos is None else (f" Valuation: {abs(mos):.0%} {'discount' if mos >= 0 else 'premium'} to "
                                          "the indicative midpoint, so not an adding opportunity." if mos < ADD_MIN_MOS
                                          else "")
        reasons.append(f"Business quality {fq if fq is None else round(fq)}, fundamentals "
                       f"{fu if fu is None else round(fu)}, thesis {r.thesis_health}.{val_txt}")
        if p.pnl is not None and p.pnl > 0:
            reasons.append("The position is in profit; a gain alone is not a reason to sell.")
        if p.pnl is not None and p.pnl < 0:
            reasons.append("The position is in loss; a lower price alone is not a reason to sell or to average.")
        inval.append("Two consecutive quarters of falling revenue/profit, a governance flag, or valuation beyond "
                     "the indicative range.")
        if mos is not None and mos < ADD_MIN_MOS and r.fair_value:
            watch.append(f"Would become an adding candidate near Rs {r.fair_value['fair_low']:,.0f} "
                         f"(lower end of indicative value) if fundamentals hold.")

    if r.contradictions:
        reasons += ["Analyst disagreement: " + c for c in r.contradictions]
    if r.illiquid:
        reasons.append("Illiquid stock: trade in small lots with limit orders; selling a large quantity can move the price.")
        codes.append("illiquid")

    # --- quantities
    if act.classification == TRIM:
        if "valuation_excess" in codes and "concentration" not in codes:
            target = max(min(cap, p.weight * 0.7), 0.0)
        else:
            target = cap
        act.quantity = _qty(sizing.trim_to_target, prov, current_qty=h.quantity, price=p.price or 0,
                            portfolio_value=pv, target_weight=target, verified=verified, instrument=h.instrument_type)
    elif act.classification == EXIT:
        act.quantity = _qty(sizing.full_exit, prov, current_qty=h.quantity, price=p.price or 0,
                            portfolio_value=pv, verified=verified)
    elif act.classification in (ACCUMULATE, AVERAGING):
        act.averaging = averaging_checklist(p, ctx, all_positions)
        if act.averaging["verdict"] not in ("Potentially suitable", "Suitable for further research"):
            act.classification = WATCHLIST
            reasons.append(f"Adding blocked by checklist: {act.averaging['verdict']}.")
            codes.append("add_blocked")
            watch += _watch_conditions(r)
        elif h.avg_price is None:
            prov.append("average price unknown")
        else:
            act.quantity = _qty(sizing.averaging_quantity, prov, current_qty=h.quantity, current_avg=h.avg_price,
                                price=p.price or 0, portfolio_value=pv, max_weight=cap,
                                available_cash=ctx.profile.available_cash, verified=verified,
                                instrument=h.instrument_type)
            if act.quantity and act.quantity["suggested_qty"] == 0:
                reasons.append("No room to add: limited by available cash or the position cap.")
    act.watch_conditions = watch
    act.reason_codes = codes
    act.provisional = bool(prov)
    if prov:
        reasons.append("Quantity is provisional: " + "; ".join(prov) + ".")
    return act


def _watch_conditions(r) -> list[str]:
    out = []
    if r.fair_value:
        out.append(f"Price at or below Rs {r.fair_value['fair_low']:,.0f} (lower end of indicative value).")
    tr = r.opinions.get("trend")
    for s in (tr.signals if tr else []):
        if "revenue" in s:
            out.append("Revenue growth turns positive in the next two quarterly results.")
        if "margin" in s:
            out.append("Operating margin recovers to its three-year average.")
        if "debt" in s:
            out.append("Debt/equity falls back below its level two years ago.")
        if "cash flow" in s:
            out.append("Operating cash flow turns positive.")
        if "profit" in s or "loss" in s:
            out.append("Profit stops declining for two consecutive quarters.")
    gv = r.opinions.get("governance")
    for s in (gv.signals if gv else []):
        if "pledge" in s:
            out.append("Promoter pledge falls below 5%.")
    return list(dict.fromkeys(out))
