"""Deterministic quantitative functions. No AI ever produces these numbers.

Conventions
- Returns are simple periodic returns as decimals (0.01 = 1%).
- Annualisation uses ``periods_per_year`` (252 for daily trading data).
- Functions raise ``ValueError`` on inputs that would give a meaningless result
  rather than returning a misleading number.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Iterable, Optional, Sequence

import numpy as np


def cagr(start_value: float, end_value: float, years: float) -> float:
    if start_value <= 0 or end_value <= 0:
        raise ValueError("CAGR needs positive start and end values")
    if years <= 0:
        raise ValueError("CAGR needs a positive number of years")
    return (end_value / start_value) ** (1.0 / years) - 1.0


def xnpv(rate: float, cashflows: Sequence[tuple[date, float]]) -> float:
    d0 = cashflows[0][0]
    return sum(cf / (1.0 + rate) ** ((d - d0).days / 365.0) for d, cf in cashflows)


def xirr(cashflows: Sequence[tuple[date, float]], guess: float = 0.1) -> float:
    """Annualised internal rate of return for dated cash flows.

    Investments are negative, withdrawals/current value positive.
    Uses Newton's method with a bisection fallback.
    """
    cfs = sorted(cashflows, key=lambda x: x[0])
    if not any(c < 0 for _, c in cfs) or not any(c > 0 for _, c in cfs):
        raise ValueError("XIRR needs at least one negative and one positive cash flow")

    def f(r: float) -> float:
        return xnpv(r, cfs)

    r = guess
    for _ in range(100):
        d0 = cfs[0][0]
        fv = f(r)
        dfv = sum(-((d - d0).days / 365.0) * cf / (1.0 + r) ** ((d - d0).days / 365.0 + 1) for d, cf in cfs)
        if dfv == 0:
            break
        nr = r - fv / dfv
        if nr <= -0.9999:
            break
        if abs(nr - r) < 1e-10:
            return nr
        r = nr
    lo, hi = -0.9999, 100.0
    flo, fhi = f(lo), f(hi)
    if flo * fhi > 0:
        raise ValueError("XIRR did not converge")
    for _ in range(300):
        mid = (lo + hi) / 2
        fm = f(mid)
        if abs(fm) < 1e-9:
            return mid
        if flo * fm < 0:
            hi, fhi = mid, fm
        else:
            lo, flo = mid, fm
    return (lo + hi) / 2


def simple_returns(prices: Sequence[float]) -> np.ndarray:
    p = np.asarray(prices, dtype=float)
    if len(p) < 2:
        raise ValueError("need at least two prices")
    if np.any(p <= 0):
        raise ValueError("prices must be positive")
    return p[1:] / p[:-1] - 1.0


def weights(values: dict[str, float]) -> dict[str, float]:
    total = sum(values.values())
    if total <= 0:
        raise ValueError("total portfolio value must be positive")
    return {k: v / total for k, v in values.items()}


def weighted_average_price(lots: Iterable[tuple[float, float]]) -> float:
    """(quantity, price) pairs -> weighted average purchase price."""
    lots = list(lots)
    q = sum(x for x, _ in lots)
    if q <= 0:
        raise ValueError("total quantity must be positive")
    return sum(x * p for x, p in lots) / q


def volatility(returns: Sequence[float], periods_per_year: int = 252) -> float:
    r = np.asarray(returns, dtype=float)
    if len(r) < 2:
        raise ValueError("need at least two returns")
    return float(np.std(r, ddof=1) * math.sqrt(periods_per_year))


def beta(asset_returns: Sequence[float], market_returns: Sequence[float]) -> float:
    a = np.asarray(asset_returns, dtype=float)
    m = np.asarray(market_returns, dtype=float)
    if len(a) != len(m) or len(a) < 2:
        raise ValueError("series must be equal length >= 2")
    vm = np.var(m, ddof=1)
    if vm == 0:
        raise ValueError("market variance is zero")
    return float(np.cov(a, m, ddof=1)[0, 1] / vm)


def sharpe(returns: Sequence[float], rf_annual: float = 0.0, periods_per_year: int = 252) -> float:
    r = np.asarray(returns, dtype=float)
    ex = r - rf_annual / periods_per_year
    sd = np.std(ex, ddof=1)
    if sd == 0:
        raise ValueError("zero volatility")
    return float(np.mean(ex) / sd * math.sqrt(periods_per_year))


def sortino(returns: Sequence[float], rf_annual: float = 0.0, periods_per_year: int = 252) -> float:
    r = np.asarray(returns, dtype=float)
    ex = r - rf_annual / periods_per_year
    downside = np.minimum(ex, 0.0)
    dd = math.sqrt(np.mean(downside ** 2))
    if dd == 0:
        raise ValueError("no downside deviation")
    return float(np.mean(ex) / dd * math.sqrt(periods_per_year))


def max_drawdown(prices: Sequence[float]) -> float:
    """Largest peak-to-trough fall as a negative decimal (e.g. -0.35)."""
    p = np.asarray(prices, dtype=float)
    if len(p) < 2:
        raise ValueError("need at least two prices")
    peaks = np.maximum.accumulate(p)
    return float(np.min(p / peaks - 1.0))


def correlation_matrix(returns: dict[str, Sequence[float]]) -> tuple[list[str], np.ndarray]:
    keys = list(returns)
    mat = np.corrcoef(np.vstack([np.asarray(returns[k], dtype=float) for k in keys]))
    return keys, mat


def covariance_matrix(returns: dict[str, Sequence[float]], periods_per_year: int = 252) -> tuple[list[str], np.ndarray]:
    keys = list(returns)
    mat = np.cov(np.vstack([np.asarray(returns[k], dtype=float) for k in keys]), ddof=1) * periods_per_year
    return keys, np.atleast_2d(mat)


def historical_var(returns: Sequence[float], confidence: float = 0.95) -> float:
    """Historical VaR as a positive loss fraction for one period."""
    r = np.sort(np.asarray(returns, dtype=float))
    if len(r) < 20:
        raise ValueError("need at least 20 observations for VaR")
    return float(-np.quantile(r, 1 - confidence, method="lower"))


def historical_cvar(returns: Sequence[float], confidence: float = 0.95) -> float:
    r = np.sort(np.asarray(returns, dtype=float))
    var = historical_var(r, confidence)
    tail = r[r <= -var]
    return float(-np.mean(tail))


def portfolio_volatility(w: Sequence[float], cov_annual: np.ndarray) -> float:
    wv = np.asarray(w, dtype=float)
    return float(math.sqrt(wv @ cov_annual @ wv))


def herfindahl(weights_: Iterable[float]) -> float:
    return float(sum(x * x for x in weights_))


def effective_number(weights_: Iterable[float]) -> float:
    h = herfindahl(weights_)
    return 0.0 if h == 0 else 1.0 / h


def monte_carlo_terminal(
    initial: float,
    monthly_contribution: float,
    years: float,
    exp_return_annual: float,
    vol_annual: float,
    n_paths: int = 5000,
    seed: int = 7,
) -> dict:
    """Lognormal monthly simulation. Returns percentile terminal values.

    Assumptions are explicit inputs; the output is a range of outcomes, not a forecast.
    """
    months = int(round(years * 12))
    if months <= 0:
        raise ValueError("years must be positive")
    rng = np.random.default_rng(seed)
    mu_m = math.log(1 + exp_return_annual) / 12
    sd_m = vol_annual / math.sqrt(12)
    shocks = rng.normal(mu_m - 0.5 * sd_m ** 2, sd_m, size=(n_paths, months))
    growth = np.exp(shocks)
    values = np.full(n_paths, float(initial))
    worst_dd = np.zeros(n_paths)
    peak = values.copy()
    for t in range(months):
        values = values * growth[:, t] + monthly_contribution
        peak = np.maximum(peak, values)
        worst_dd = np.minimum(worst_dd, values / peak - 1)
    invested = initial + monthly_contribution * months
    pct = {p: float(np.percentile(values, p)) for p in (5, 10, 25, 50, 75, 90, 95)}
    return {
        "months": months,
        "total_invested": invested,
        "percentiles": pct,
        "prob_below_invested": float(np.mean(values < invested)),
        "median_worst_drawdown": float(np.median(worst_dd)),
        "assumptions": {
            "expected_return_annual": exp_return_annual,
            "volatility_annual": vol_annual,
            "paths": n_paths,
            "seed": seed,
            "model": "lognormal monthly, contributions at month end",
        },
    }


def sip_future_value(monthly: float, annual_rate: float, years: float, initial: float = 0.0) -> float:
    n = int(round(years * 12))
    r = (1 + annual_rate) ** (1 / 12) - 1
    fv_init = initial * (1 + r) ** n
    fv_sip = monthly * n if r == 0 else monthly * (((1 + r) ** n - 1) / r)
    return fv_init + fv_sip


def required_return(target: float, monthly: float, years: float, initial: float = 0.0) -> Optional[float]:
    """Annual return needed for initial + SIP to reach target. None if > 100%/yr."""
    if sip_future_value(monthly, 0.0, years, initial) >= target:
        return 0.0
    lo, hi = 0.0, 1.0
    if sip_future_value(monthly, hi, years, initial) < target:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if sip_future_value(monthly, mid, years, initial) < target:
            lo = mid
        else:
            hi = mid
    return hi


def min_variance_weights(cov_annual: np.ndarray, max_weight: float = 1.0, iters: int = 5000) -> np.ndarray:
    """Long-only minimum-variance weights with a per-asset cap (projected gradient)."""
    n = cov_annual.shape[0]
    if max_weight * n < 1 - 1e-9:
        raise ValueError("max_weight too small for the number of assets")
    w = np.full(n, 1.0 / n)
    step = 0.5 / (np.max(np.abs(cov_annual)) + 1e-12)
    for _ in range(iters):
        w = _project_capped_simplex(w - step * (cov_annual @ w), max_weight)
    return w


def _project_capped_simplex(v: np.ndarray, cap: float) -> np.ndarray:
    lo, hi = v.min() - 1.0, v.max()
    for _ in range(100):
        tau = (lo + hi) / 2
        s = np.clip(v - tau, 0, cap).sum()
        if s > 1:
            lo = tau
        else:
            hi = tau
    return np.clip(v - (lo + hi) / 2, 0, cap)
