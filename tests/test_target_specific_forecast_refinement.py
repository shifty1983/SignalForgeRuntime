from __future__ import annotations

import pytest

from signalforge.engines.forecasting.target_specific_refinement import (
    blend,
    candidate_values,
)


def _summary(value, n):
    return {
        "probability_up": (n, value),
        "expected_return": (n, value),
        "expected_absolute_move": (n, value),
        "realized_volatility": (n, value),
        "implied_volatility_change": (n, value),
        "iv_realized_spread": (n, value),
        "skew_forecast": (n, value),
        "term_structure_forecast": (n, value),
        "drawdown_before_upside": (n, value),
    }


def test_shrinkage_moves_small_sample_toward_prior():
    n, value = blend((10, 1.0), (1000, 0.0), 30.0)
    assert n == 10
    assert value == pytest.approx(0.25)


def test_hierarchical_policy_uses_symbol_regime_only_when_sample_minimum_met():
    values = candidate_values(
        "expected_return",
        global_s=_summary(0.0, 1000),
        symbol_s=_summary(0.1, 100),
        regime_s=_summary(0.2, 200),
        state_s=_summary(0.5, 29),
    )
    assert values["hierarchical30"] == pytest.approx(0.1)

    values2 = candidate_values(
        "expected_return",
        global_s=_summary(0.0, 1000),
        symbol_s=_summary(0.1, 100),
        regime_s=_summary(0.2, 200),
        state_s=_summary(0.5, 30),
    )
    assert values2["hierarchical30"] == pytest.approx(0.5)
