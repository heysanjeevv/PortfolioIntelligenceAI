"""Unit tests for deterministic financial calculations, with hand-computed expected values."""
import math
from datetime import date

import numpy as np
import pytest

from pia.engines import quant


def test_cagr_known():
    assert quant.cagr(100, 200, 5) == pytest.approx(2 ** (1 / 5) - 1)  # 14.8698%
    assert quant.cagr(100, 200, 5) == pytest.approx(0.148698, abs=1e-6)


def test_cagr_rejects_bad_inputs():
    for args in ((0, 100, 3), (100, -1, 3), (100, 120, 0)):
        with pytest.raises(ValueError):
            quant.cagr(*args)


def test_xirr_one_year_ten_percent():
    cf = [(date(2025, 1, 1), -1000), (date(2026, 1, 1), 1100)]
    assert quant.xirr(cf) == pytest.approx(0.10, abs=1e-6)


def test_xirr_multiple_flows_matches_npv_zero():
    cf = [(date(2024, 1, 1), -10000), (date(2024, 7, 1), -5000), (date(2025, 3, 1), 2000), (date(2026, 1, 1), 16000)]
    r = quant.xirr(cf)
    assert quant.xnpv(r, cf) == pytest.approx(0, abs=1e-4)


def test_xirr_needs_both_signs():
    with pytest.raises(ValueError):
        quant.xirr([(date(2025, 1, 1), 100), (date(2026, 1, 1), 100)])


def test_weights_and_wavg():
    w = quant.weights({"a": 30, "b": 70})
    assert w == {"a": 0.3, "b": 0.7}
    assert quant.weighted_average_price([(100, 500), (50, 400)]) == pytest.approx(466.6667, abs=1e-4)


def test_returns_volatility_drawdown():
    prices = [100, 110, 99, 120]
    r = quant.simple_returns(prices)
    assert r == pytest.approx([0.10, -0.10, 120 / 99 - 1])
    assert quant.max_drawdown(prices) == pytest.approx(-0.10)
    assert quant.volatility([0.01, -0.01, 0.01, -0.01], 252) == pytest.approx(np.std([0.01, -0.01, 0.01, -0.01], ddof=1) * math.sqrt(252))


def test_beta_of_series_against_itself_is_one_and_double_is_two():
    m = [0.01, -0.02, 0.015, 0.003, -0.007]
    assert quant.beta(m, m) == pytest.approx(1.0)
    assert quant.beta([2 * x for x in m], m) == pytest.approx(2.0)


def test_sharpe_sortino_signs():
    r = [0.002, 0.001, -0.001, 0.003, 0.0, 0.002]
    assert quant.sharpe(r) > 0
    assert quant.sortino(r) > quant.sharpe(r)  # only one small negative return


def test_var_cvar_known_distribution():
    r = [-0.05, -0.04, -0.03, -0.02, -0.01] + [0.0] * 10 + [0.01] * 5
    var = quant.historical_var(r, 0.95)  # 5% of 20 obs = 1st -> -0.05 (lower)
    assert var == pytest.approx(0.05)
    assert quant.historical_cvar(r, 0.95) == pytest.approx(0.05)
    with pytest.raises(ValueError):
        quant.historical_var(r[:10])


def test_correlation_covariance_portfolio_vol():
    a = [0.01, 0.02, -0.01, 0.0]
    keys, c = quant.correlation_matrix({"a": a, "b": [2 * x for x in a]})
    assert c[0, 1] == pytest.approx(1.0)
    keys, cov = quant.covariance_matrix({"a": a, "b": a}, 1)
    assert quant.portfolio_volatility([0.5, 0.5], cov) == pytest.approx(np.std(a, ddof=1))


def test_hhi_and_effective_n():
    assert quant.herfindahl([0.25] * 4) == pytest.approx(0.25)
    assert quant.effective_number([0.25] * 4) == pytest.approx(4)


def test_sip_and_required_return():
    assert quant.sip_future_value(1000, 0.0, 1) == 12000
    fv = quant.sip_future_value(10000, 0.12, 10, 100000)
    r = quant.required_return(fv, 10000, 10, 100000)
    assert r == pytest.approx(0.12, abs=1e-6)
    assert quant.required_return(1e12, 1000, 1) is None


def test_monte_carlo_is_reproducible_and_ordered():
    a = quant.monte_carlo_terminal(100000, 10000, 10, 0.10, 0.18, n_paths=2000, seed=3)
    b = quant.monte_carlo_terminal(100000, 10000, 10, 0.10, 0.18, n_paths=2000, seed=3)
    assert a == b
    p = a["percentiles"]
    assert p[5] < p[50] < p[95]
    assert a["total_invested"] == 100000 + 10000 * 120


def test_min_variance_respects_cap():
    cov = np.array([[0.04, 0.0, 0.0], [0.0, 0.01, 0.0], [0.0, 0.0, 0.09]])
    w = quant.min_variance_weights(cov, max_weight=0.5)
    assert w.sum() == pytest.approx(1, abs=1e-6)
    assert w.max() <= 0.5 + 1e-6
    assert w[1] == pytest.approx(0.5, abs=1e-3)
