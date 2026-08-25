from __future__ import annotations

"""Walk-forward Portfolio structure-policy basis v1.5.54.

These are calibration variants, NOT a selected/locked trading policy.

No numeric threshold is introduced.  Each variant is a deterministic
lexicographic projection of the complete candidate universe.

The full historical replay must evaluate every mechanically valid candidate.
Only the winning representative for each prespecified variant is retained in
the compact calibration surface.
"""

from dataclasses import dataclass
import hashlib
import json
import math
from typing import Any, Mapping

ENGINE_ID = "signalforge_walk_forward_structure_policy_basis_v1554"
ENGINE_VERSION = "1.5.54a"

POLICY_IDS = (
    "expectancy_leader",
    "first_touch_executable",
    "first_touch_bounded_exact",
    "execution_leader",
    "execution_leader_bounded_exact",
)


def _missing_last_desc(value):
    if value is None:
        return (1, 0.0)
    try:
        x = float(value)
    except Exception:
        return (1, 0.0)
    if not math.isfinite(x):
        return (1, 0.0)
    return (0, -x)


def _missing_last_asc(value):
    if value is None:
        return (1, 0.0)
    try:
        x = float(value)
    except Exception:
        return (1, 0.0)
    if not math.isfinite(x):
        return (1, 0.0)
    return (0, x)


def expectancy_key(features: Mapping[str, Any], candidate_id: str):
    """Exact v1.5.51 Expectancy lexicographic order."""
    return (
        *_missing_last_desc(features.get("hierarchical_probability_positive")),
        *_missing_last_desc(features.get("hierarchical_mean_pnl")),
        -int(features.get("fine_labeled_support") or 0),
        str(candidate_id),
    )


def execution_key(execution: Mapping[str, Any], candidate_id: str):
    """Exact v1.5.51 Execution lexicographic order."""
    return (
        -int(bool(execution.get("executable_at_quoted_touch"))),
        *_missing_last_asc(execution.get("execution_cost_fraction_gross_mid")),
        *_missing_last_asc(execution.get("worst_leg_relative_spread")),
        *_missing_last_desc(execution.get("minimum_leg_open_interest")),
        *_missing_last_desc(execution.get("minimum_leg_volume")),
        str(candidate_id),
    )


def exact_bounded_risk(portfolio_risk: Mapping[str, Any]) -> bool:
    economic = portfolio_risk.get("economic_risk", {})
    return bool(
        economic.get("risk_model_state")
        == "same_expiry_exact_expiration_payoff"
        and economic.get("economic_max_loss") is not None
        and economic.get("economic_max_loss_unbounded") is False
    )


def policy_eligible(
    policy_id: str,
    *,
    execution: Mapping[str, Any],
    portfolio_risk: Mapping[str, Any],
) -> bool:
    if policy_id in ("expectancy_leader", "execution_leader"):
        return True
    if policy_id == "first_touch_executable":
        return bool(execution.get("executable_at_quoted_touch"))
    if policy_id in (
        "first_touch_bounded_exact",
        "execution_leader_bounded_exact",
    ):
        return bool(
            execution.get("executable_at_quoted_touch")
            and exact_bounded_risk(portfolio_risk)
        )
    raise KeyError(policy_id)


def policy_key(
    policy_id: str,
    *,
    expectancy: Mapping[str, Any],
    execution: Mapping[str, Any],
    candidate_id: str,
):
    if policy_id in (
        "expectancy_leader",
        "first_touch_executable",
        "first_touch_bounded_exact",
    ):
        return expectancy_key(expectancy, candidate_id)
    if policy_id in (
        "execution_leader",
        "execution_leader_bounded_exact",
    ):
        return execution_key(execution, candidate_id)
    raise KeyError(policy_id)


POLICY_SPEC = {
    "expectancy_leader": {
        "order": "probability_positive_desc,mean_pnl_desc,fine_support_desc,candidate_id_asc",
        "eligibility": "all_candidates",
    },
    "first_touch_executable": {
        "order": "same_expectancy_order",
        "eligibility": "quoted_touch_executable",
    },
    "first_touch_bounded_exact": {
        "order": "same_expectancy_order",
        "eligibility": "quoted_touch_executable_and_same_expiry_exact_bounded_loss",
    },
    "execution_leader": {
        "order": "touch_desc,cost_asc,worst_spread_asc,min_oi_desc,min_volume_desc,candidate_id_asc",
        "eligibility": "all_candidates",
    },
    "execution_leader_bounded_exact": {
        "order": "same_execution_order",
        "eligibility": "quoted_touch_executable_and_same_expiry_exact_bounded_loss",
    },
}

POLICY_SPEC_SHA256 = hashlib.sha256(
    json.dumps(POLICY_SPEC, sort_keys=True, separators=(",", ":")).encode("utf-8")
).hexdigest()
