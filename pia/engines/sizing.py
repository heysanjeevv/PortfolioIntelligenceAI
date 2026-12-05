"""Exact quantity calculations: target quantity, trim, averaging.

All results are integers of shares (fractional units allowed only for mutual
funds) and carry the arithmetic used, so the UI can show the working.
A calculation refuses to give a precise answer when an input is unverified.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from ..models import InstrumentType


class UnverifiedInput(ValueError):
    """Raised when a precise quantity is requested from unverified inputs."""


@dataclass
class QuantityResult:
    action: str
    current_qty: float
    suggested_qty: float            # shares to buy (+) or sell (-) as a positive number
    direction: str                  # "buy" | "sell" | "none"
    remaining_qty: float
    price: float
    amount: float                   # proceeds or investment, before costs and tax
    current_weight: float
    post_weight: float
    target_weight: Optional[float]
    provisional: bool = False
    steps: list[str] = field(default_factory=list)
    new_avg_price: Optional[float] = None
    new_invested: Optional[float] = None

    def to_dict(self) -> dict:
        d = dict(self.__dict__)
        for k in ("amount", "price", "new_avg_price", "new_invested"):
            if d.get(k) is not None:
                d[k] = round(d[k], 2)
        for k in ("current_weight", "post_weight", "target_weight"):
            if d.get(k) is not None:
                d[k] = round(d[k], 6)
        return d


def _units(x: float, fractional: bool, mode: str) -> float:
    if fractional:
        return math.floor(x * 1000) / 1000 if mode == "floor" else math.ceil(x * 1000) / 1000
    return float(math.floor(x + 1e-9) if mode == "floor" else math.ceil(x - 1e-9))


def _check(verified: bool, price: Optional[float], qty: Optional[float]) -> None:
    if price is None or price <= 0:
        raise UnverifiedInput("no validated current price")
    if qty is None:
        raise UnverifiedInput("quantity unknown")
    if not verified:
        raise UnverifiedInput("holding not confirmed by the user")


def trim_to_target(
    *, current_qty: float, price: float, portfolio_value: float, target_weight: float,
    verified: bool, instrument: InstrumentType = InstrumentType.EQUITY,
) -> QuantityResult:
    """Smallest sale that brings the position to or below the target weight.

    Selling a position reduces the portfolio total only if proceeds leave the
    portfolio; we assume proceeds stay invested/in cash inside the portfolio,
    so the portfolio total is unchanged and the target value is simply
    target_weight x portfolio_value.
    """
    _check(verified, price, current_qty)
    frac = instrument == InstrumentType.MUTUAL_FUND
    value = current_qty * price
    cw = value / portfolio_value
    target_value = target_weight * portfolio_value
    steps = [
        f"Current value = {current_qty:g} x Rs {price:,.2f} = Rs {value:,.2f}",
        f"Current weight = Rs {value:,.2f} / Rs {portfolio_value:,.2f} = {cw:.2%}",
        f"Target value = {target_weight:.2%} x Rs {portfolio_value:,.2f} = Rs {target_value:,.2f}",
    ]
    if value <= target_value:
        steps.append("Already at or below target: no sale needed.")
        return QuantityResult("trim", current_qty, 0, "none", current_qty, price, 0.0, cw, cw, target_weight, steps=steps)
    excess = value - target_value
    sell = _units(excess / price, frac, "ceil")
    sell = min(sell, current_qty)
    remaining = current_qty - sell
    steps += [
        f"Excess = Rs {value:,.2f} - Rs {target_value:,.2f} = Rs {excess:,.2f}",
        f"Shares to sell = ceil(Rs {excess:,.2f} / Rs {price:,.2f}) = {sell:g}",
        f"Remaining = {current_qty:g} - {sell:g} = {remaining:g}",
    ]
    pw = remaining * price / portfolio_value
    return QuantityResult("trim", current_qty, sell, "sell", remaining, price, sell * price, cw, pw, target_weight, steps=steps)


def full_exit(*, current_qty: float, price: float, portfolio_value: float, verified: bool) -> QuantityResult:
    _check(verified, price, current_qty)
    v = current_qty * price
    return QuantityResult("exit", current_qty, current_qty, "sell", 0, price, v, v / portfolio_value, 0.0, 0.0,
                          steps=[f"Full position = {current_qty:g} x Rs {price:,.2f} = Rs {v:,.2f}"])


def averaging_quantity(
    *, current_qty: float, current_avg: float, price: float, portfolio_value: float,
    max_weight: float, available_cash: float, verified: bool,
    target_weight: Optional[float] = None, instrument: InstrumentType = InstrumentType.EQUITY,
) -> QuantityResult:
    """Largest addition that respects the target/max weight and available cash.

    New average = (Q0 x A0 + q x P) / (Q0 + q). New money enters the portfolio,
    so the post-trade portfolio value is portfolio_value + q x P.
    """
    _check(verified, price, current_qty)
    if current_avg is None:
        raise UnverifiedInput("average price unknown")
    frac = instrument == InstrumentType.MUTUAL_FUND
    cap = min(max_weight, target_weight) if target_weight is not None else max_weight
    value = current_qty * price
    cw = value / portfolio_value
    steps = [f"Current weight = Rs {value:,.2f} / Rs {portfolio_value:,.2f} = {cw:.2%}",
             f"Weight cap for this position = {cap:.2%}"]
    # (value + qP) / (PV + qP) <= cap  ->  q <= (cap*PV - value) / (P (1 - cap))
    if cap >= 1:
        q_cap = float("inf")
    else:
        q_cap = (cap * portfolio_value - value) / (price * (1 - cap))
    q_cash = available_cash / price
    q = _units(max(min(q_cap, q_cash), 0), frac, "floor")
    steps.append(f"Max shares by weight cap = (cap x PV - value) / (P x (1 - cap)) = {max(q_cap, 0):.2f}")
    steps.append(f"Max shares by available cash = Rs {available_cash:,.2f} / Rs {price:,.2f} = {q_cash:.2f}")
    steps.append(f"Suggested additional shares = floor(min of the two) = {q:g}")
    if q <= 0:
        steps.append("No room to add within the weight cap and available cash.")
        return QuantityResult("average", current_qty, 0, "none", current_qty, price, 0.0, cw, cw, cap, steps=steps)
    new_qty = current_qty + q
    new_avg = (current_qty * current_avg + q * price) / new_qty
    steps.append(f"New average = ({current_qty:g} x Rs {current_avg:,.2f} + {q:g} x Rs {price:,.2f}) / {new_qty:g} "
                 f"= Rs {new_avg:,.2f}")
    new_pv = portfolio_value + q * price
    pw = new_qty * price / new_pv
    return QuantityResult("average", current_qty, q, "buy", new_qty, price, q * price, cw, pw, cap, steps=steps,
                          new_avg_price=new_avg, new_invested=current_qty * current_avg + q * price)


def new_average_price(q0: float, a0: float, q1: float, p1: float) -> float:
    if q0 + q1 <= 0:
        raise ValueError("total quantity must be positive")
    return (q0 * a0 + q1 * p1) / (q0 + q1)


def target_quantity(*, portfolio_value: float, target_weight: float, price: float,
                    instrument: InstrumentType = InstrumentType.EQUITY) -> float:
    return _units(portfolio_value * target_weight / price, instrument == InstrumentType.MUTUAL_FUND, "floor")


def default_max_position(risk_capacity: str, n_holdings: int, small_cap: bool = False) -> float:
    """Per-investor position cap. Not one universal number."""
    base = {"low": 0.08, "medium": 0.10, "high": 0.15}.get(risk_capacity or "medium", 0.10)
    if small_cap:
        base *= 0.6
    if n_holdings and n_holdings < 8:
        base = max(base, min(0.20, 1.5 / n_holdings))  # very small books need room
    return round(base, 4)
