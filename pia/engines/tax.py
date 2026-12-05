"""Versioned Indian capital-gains tax and transaction-cost estimation.

Every rule set carries an effective date range and a source note. The rule set
used is chosen by the *sale date*. Estimates are illustrative: surcharge,
the Section 87A rebate, set-off of losses carried forward, and the
31-Jan-2018 grandfathering of pre-2018 purchases are NOT modelled and are
reported as excluded so nobody mistakes the estimate for a tax computation.

Lot matching: for securities held in a demat account, Indian rules apply
first-in-first-out (Income-tax Act s.45(2A); CBDT Circular No. 768 dated
24-Jun-1998). We apply FIFO only when the user supplies dated lots; without
them the estimate is marked incomplete instead of guessed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from ..models import InstrumentType, Lot


@dataclass(frozen=True)
class CapitalGainsRules:
    version: str
    effective_from: date
    effective_to: Optional[date]
    equity_stcg_rate: float
    equity_ltcg_rate: float
    equity_ltcg_exemption: float
    equity_lt_holding_days: int
    other_listed_ltcg_rate: float
    other_lt_holding_days: int
    cess_rate: float
    source: str


TAX_RULES: list[CapitalGainsRules] = [
    CapitalGainsRules(
        version="IN-CG-2018-02",
        effective_from=date(2018, 4, 1), effective_to=date(2024, 7, 22),
        equity_stcg_rate=0.15, equity_ltcg_rate=0.10, equity_ltcg_exemption=100_000,
        equity_lt_holding_days=365, other_listed_ltcg_rate=0.20, other_lt_holding_days=1095,
        cess_rate=0.04,
        source="Income-tax Act s.111A / s.112A as amended by Finance Act 2018",
    ),
    CapitalGainsRules(
        version="IN-CG-2024-07",
        effective_from=date(2024, 7, 23), effective_to=None,
        equity_stcg_rate=0.20, equity_ltcg_rate=0.125, equity_ltcg_exemption=125_000,
        equity_lt_holding_days=365, other_listed_ltcg_rate=0.125, other_lt_holding_days=365,
        cess_rate=0.04,
        source="Finance (No.2) Act 2024: s.111A 20%, s.112A 12.5% above Rs 1.25 lakh, effective 23-Jul-2024",
    ),
]

EXCLUDED_FROM_ESTIMATE = [
    "surcharge on high incomes",
    "Section 87A rebate",
    "set-off of brought-forward capital losses",
    "grandfathering of equity bought before 1-Feb-2018 (FMV on 31-Jan-2018)",
    "the remaining annual LTCG exemption already used by other sales this year (pass it in if known)",
]


def rules_for(sale_date: date) -> CapitalGainsRules:
    for r in TAX_RULES:
        if r.effective_from <= sale_date and (r.effective_to is None or sale_date <= r.effective_to):
            return r
    raise ValueError(f"no tax rule set covers {sale_date}")


def _is_long_term(buy: date, sell: date, days: int) -> bool:
    # "more than 12 months": held for more than `days` days
    return (sell - buy).days > days


@dataclass
class LotOutcome:
    quantity: float
    buy_price: float
    buy_date: Optional[date]
    term: str           # "short" | "long" | "unknown"
    gain: float


@dataclass
class TaxEstimate:
    complete: bool
    rule_version: str
    stcg: float = 0.0
    ltcg: float = 0.0
    unknown_term_gain: float = 0.0
    ltcg_exemption_used: float = 0.0
    tax: float = 0.0
    lots: list[LotOutcome] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    excluded: list[str] = field(default_factory=lambda: list(EXCLUDED_FROM_ESTIMATE))

    def to_dict(self) -> dict:
        return {
            "complete": self.complete, "rule_version": self.rule_version,
            "stcg": round(self.stcg, 2), "ltcg": round(self.ltcg, 2),
            "unknown_term_gain": round(self.unknown_term_gain, 2),
            "ltcg_exemption_used": round(self.ltcg_exemption_used, 2),
            "estimated_tax": round(self.tax, 2),
            "lots": [vars(l) | {"buy_date": l.buy_date.isoformat() if l.buy_date else None} for l in self.lots],
            "notes": self.notes, "excluded": self.excluded,
        }


def fifo_match(lots: list[Lot], sell_qty: float) -> list[tuple[Lot, float]]:
    """Return (lot, quantity taken) pairs, oldest first."""
    ordered = sorted(lots, key=lambda l: (l.buy_date is None, l.buy_date or date.max))
    remaining = sell_qty
    out = []
    for lot in ordered:
        if remaining <= 0:
            break
        take = min(lot.quantity, remaining)
        out.append((lot, take))
        remaining -= take
    if remaining > 1e-9:
        raise ValueError("sell quantity exceeds lots supplied")
    return out


def estimate_sale_tax(
    *,
    instrument: InstrumentType,
    sell_qty: float,
    sell_price: float,
    sale_date: date,
    avg_price: Optional[float],
    lots: Optional[list[Lot]] = None,
    slab_rate: float = 0.30,
    ltcg_exemption_remaining: Optional[float] = None,
    debt_fund: bool = False,
    sell_costs: float = 0.0,
) -> TaxEstimate:
    rules = rules_for(sale_date)
    est = TaxEstimate(complete=True, rule_version=rules.version)
    equity_like = instrument in (InstrumentType.EQUITY, InstrumentType.ETF, InstrumentType.MUTUAL_FUND) and not debt_fund

    if lots:
        pairs = fifo_match(lots, sell_qty)
        est.notes.append("Lots matched first-in-first-out (demat rule, CBDT Circular 768).")
    elif avg_price is not None:
        pairs = [(Lot(quantity=int(sell_qty), price=avg_price, buy_date=None), sell_qty)]
        est.complete = False
        est.notes.append("Purchase dates missing: cannot tell short-term from long-term. "
                         "Tax shown as a range; upload contract notes or a tax P&L to complete it.")
    else:
        est.complete = False
        est.notes.append("Average purchase price missing: no tax estimate possible.")
        return est

    total_qty = sum(q for _, q in pairs) or 1.0
    for lot, q in pairs:
        cost_share = sell_costs * q / total_qty   # transfer expenses reduce the gain
        gain = (sell_price - lot.price) * q - cost_share
        if debt_fund:
            term = "slab"
        elif lot.buy_date is None:
            term = "unknown"
        else:
            days = rules.equity_lt_holding_days if equity_like else rules.other_lt_holding_days
            term = "long" if _is_long_term(lot.buy_date, sale_date, days) else "short"
        est.lots.append(LotOutcome(q, lot.price, lot.buy_date, term, round(gain, 2)))
        if term == "short":
            est.stcg += gain
        elif term == "long":
            est.ltcg += gain
        elif term == "slab":
            est.stcg += gain
        else:
            est.unknown_term_gain += gain

    cess = 1 + rules.cess_rate
    if debt_fund:
        est.notes.append("Specified (debt) mutual fund: gains taxed at your slab rate (units bought on/after 1-Apr-2023).")
        est.tax = max(est.stcg, 0) * slab_rate * cess
        return est

    st_rate = rules.equity_stcg_rate if equity_like else slab_rate
    lt_rate = rules.equity_ltcg_rate if equity_like else rules.other_listed_ltcg_rate
    exemption = rules.equity_ltcg_exemption if ltcg_exemption_remaining is None else ltcg_exemption_remaining
    if not equity_like:
        exemption = 0.0
    taxable_lt = max(est.ltcg, 0)
    used = min(taxable_lt, exemption)
    est.ltcg_exemption_used = used
    tax = max(est.stcg, 0) * st_rate + (taxable_lt - used) * lt_rate
    if est.unknown_term_gain > 0:
        # Conservative: count unknown-term gains at the higher short-term rate,
        # and say so. The low end of the range is reported in notes.
        hi = est.unknown_term_gain * st_rate
        lo = max(est.unknown_term_gain - max(exemption - used, 0), 0) * lt_rate
        tax += hi
        est.notes.append(f"Tax on gains of unknown holding period estimated at the short-term rate "
                         f"(upper bound). If all long-term it could be about Rs {lo * cess:,.0f}.")
    if ltcg_exemption_remaining is None and equity_like and est.ltcg > 0:
        est.notes.append("Assumes the full annual LTCG exemption is still unused this financial year.")
    est.tax = tax * cess
    return est


# --------------------------------------------------------------------------- costs

@dataclass(frozen=True)
class CostSchedule:
    version: str
    effective_from: date
    stt_delivery_equity: float = 0.001        # 0.1% on buy and sell
    stt_etf_equity_sell: float = 0.00001      # 0.001% on sale of equity-oriented units
    stt_mf_equity_redeem: float = 0.00001
    exchange_txn: float = 0.0000297           # NSE cash, from 1-Oct-2024
    sebi_fee: float = 0.000001                # Rs 10 per crore
    stamp_duty_buy: float = 0.00015           # delivery buy
    gst: float = 0.18
    dp_charge_per_sell: float = 15.93         # broker-dependent, incl. GST
    brokerage_pct: float = 0.0                # delivery brokerage, broker-dependent
    brokerage_cap: Optional[float] = None
    source: str = ("NSE circular on uniform transaction charges (Oct-2024); Indian Stamp Act (2020 amendment); "
                   "Finance Act STT schedule. DP and brokerage vary by broker: set your own.")


COST_SCHEDULES = [CostSchedule(version="IN-COST-2024-10", effective_from=date(2024, 10, 1))]


def cost_schedule(on: date, **overrides) -> CostSchedule:
    base = max((c for c in COST_SCHEDULES if c.effective_from <= on), key=lambda c: c.effective_from)
    if overrides:
        base = CostSchedule(**{**base.__dict__, **overrides})
    return base


def transaction_costs(
    side: str,
    value: float,
    instrument: InstrumentType = InstrumentType.EQUITY,
    schedule: Optional[CostSchedule] = None,
    debt_fund: bool = False,
    exit_load_pct: Optional[float] = None,
) -> dict:
    """Itemised cost of one order. ``side`` is 'buy' or 'sell'."""
    if side not in ("buy", "sell"):
        raise ValueError("side must be buy or sell")
    s = schedule or COST_SCHEDULES[-1]
    items: dict[str, float] = {}
    notes: list[str] = []
    if instrument == InstrumentType.MUTUAL_FUND:
        if side == "sell" and not debt_fund:
            items["stt"] = value * s.stt_mf_equity_redeem
        if side == "buy":
            items["stamp_duty"] = value * 0.00005   # 0.005% on MF purchases
        if side == "sell":
            if exit_load_pct is None:
                notes.append("Exit load unknown: check the scheme's current exit-load terms.")
            else:
                items["exit_load"] = value * exit_load_pct / 100
    else:
        brokerage = value * s.brokerage_pct
        if s.brokerage_cap is not None:
            brokerage = min(brokerage, s.brokerage_cap)
        items["brokerage"] = brokerage
        if instrument == InstrumentType.ETF:
            if side == "sell" and not debt_fund:
                items["stt"] = value * s.stt_etf_equity_sell
        else:
            items["stt"] = value * s.stt_delivery_equity
        items["exchange_txn"] = value * s.exchange_txn
        items["sebi_fee"] = value * s.sebi_fee
        items["gst"] = (items["brokerage"] + items["exchange_txn"] + items["sebi_fee"]) * s.gst
        if side == "buy":
            items["stamp_duty"] = value * s.stamp_duty_buy
        else:
            items["dp_charge"] = s.dp_charge_per_sell
    total = sum(items.values())
    return {
        "side": side, "value": round(value, 2),
        "items": {k: round(v, 2) for k, v in items.items()},
        "total": round(total, 2), "schedule": s.version, "notes": notes,
    }


def compare_exit_strategies(
    *,
    instrument: InstrumentType,
    quantity: int,
    price: float,
    avg_price: Optional[float],
    lots: Optional[list[Lot]],
    sale_date: date,
    reduce_qty: int,
    slab_rate: float = 0.30,
    tranches: int = 3,
    months_between: int = 3,
) -> list[dict]:
    """Compare full exit, partial exit, gradual reduction and holding.

    Gradual reduction is valued at today's price (no price forecast) so the
    comparison isolates cost and tax timing, and can show when waiting moves
    lots from short-term to long-term.
    """
    def one(qty: int, when: date, lots_left: Optional[list[Lot]]) -> tuple[dict, dict]:
        value = qty * price
        costs = transaction_costs("sell", value, instrument)
        tax = estimate_sale_tax(instrument=instrument, sell_qty=qty, sell_price=price, sale_date=when,
                                avg_price=avg_price, lots=lots_left, slab_rate=slab_rate,
                                sell_costs=costs["total"])
        return costs, tax.to_dict()

    out = []
    for label, qty in (("full_exit", quantity), ("partial_exit", reduce_qty)):
        if qty <= 0:
            continue
        c, t = one(qty, sale_date, lots)
        proceeds = qty * price
        out.append({"strategy": label, "quantity": qty, "gross_proceeds": round(proceeds, 2),
                    "costs": c["total"], "estimated_tax": t["estimated_tax"], "tax_complete": t["complete"],
                    "net_proceeds": round(proceeds - c["total"] - t["estimated_tax"], 2), "tax_detail": t})
    if reduce_qty > 0 and tranches > 1:
        per = [reduce_qty // tranches] * tranches
        per[-1] += reduce_qty - sum(per)
        total_cost = total_tax = 0.0
        complete = True
        remaining_lots = [Lot(l.quantity, l.price, l.buy_date) for l in lots] if lots else None
        for i, q in enumerate(per):
            if q <= 0:
                continue
            when = sale_date + timedelta(days=30 * months_between * i)
            c, t = one(q, when, remaining_lots)
            total_cost += c["total"]
            total_tax += t["estimated_tax"]
            complete &= t["complete"]
            if remaining_lots:
                for lot, taken in fifo_match(remaining_lots, q):
                    lot.quantity -= taken
                remaining_lots = [l for l in remaining_lots if l.quantity > 0]
        proceeds = reduce_qty * price
        out.append({"strategy": f"gradual_{tranches}_tranches", "quantity": reduce_qty,
                    "gross_proceeds": round(proceeds, 2), "costs": round(total_cost, 2),
                    "estimated_tax": round(total_tax, 2), "tax_complete": complete,
                    "net_proceeds": round(proceeds - total_cost - total_tax, 2),
                    "note": f"Sold every {months_between} months at today's price (no forecast)."})
    out.append({"strategy": "hold", "quantity": 0, "gross_proceeds": 0.0, "costs": 0.0,
                "estimated_tax": 0.0, "tax_complete": True, "net_proceeds": 0.0,
                "note": "No tax or cost now; concentration and thesis risk remain."})
    return out
