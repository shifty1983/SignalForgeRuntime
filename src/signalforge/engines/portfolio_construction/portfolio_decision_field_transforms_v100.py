"""Canonical deterministic portfolio decision-field transforms.

The portfolio optimizer consumes already-dollarized, execution-adjusted fields.
This module owns only the expected-attempt transformation; it does not select,
optimize, size, fetch account state, or assign contract multipliers.
"""

from __future__ import annotations

import math
from typing import Any


ENGINE_ID = "signalforge_portfolio_decision_field_transforms_v100"
ENGINE_VERSION = "1.0.0"


def _finite(value: Any, field: str) -> float:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{field}_missing_or_nonfinite")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{field}_missing_or_nonfinite")
    return result


def expected_attempt_pnl_dollars(
    *,
    expected_pnl_dollars: Any,
    expected_entry_slippage_dollars: Any,
    full_fill_probability: Any,
    legging_proxy_dollars: Any,
) -> float:
    """Compute the frozen modeled-expected-fill objective input.

    ``expected_pnl`` is the filled-trade theoretical outcome before modeled
    entry slippage.  Slippage is fill-conditioned; the legging proxy is an
    attempt-level partial-execution penalty outside the full-fill weighting.
    """
    pnl = _finite(expected_pnl_dollars, "expected_pnl_dollars")
    slippage = _finite(expected_entry_slippage_dollars, "expected_entry_slippage_dollars")
    fill_probability = _finite(full_fill_probability, "full_fill_probability")
    legging = _finite(legging_proxy_dollars, "legging_proxy_dollars")
    if not 0.0 <= fill_probability <= 1.0:
        raise ValueError("full_fill_probability_out_of_domain")
    return fill_probability * (pnl - slippage) - legging
