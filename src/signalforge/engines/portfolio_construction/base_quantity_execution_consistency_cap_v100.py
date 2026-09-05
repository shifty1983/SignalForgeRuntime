from __future__ import annotations

POLICY_ID = "signalforge_base_quantity_execution_consistency_cap_v100"
POLICY_VERSION = "1.0.0"

MAX_QUANTITY_PER_SELECTED_STRUCTURE = 1

RATIONALE = (
    "CURRENT_EXECUTION_FILL_SLIPPAGE_CAPACITY_AND_EXPECTED_ATTEMPT_PNL_"
    "ARE_AUTHORIZED_ONLY_FOR_THE_BASE_CANDIDATE_STRUCTURE_QUANTITY"
)


def policy_contract() -> dict:
    return {
        "policy_id": POLICY_ID,
        "policy_version": POLICY_VERSION,
        "environment": "PAPER",
        "max_quantity_per_selected_structure": (
            MAX_QUANTITY_PER_SELECTED_STRUCTURE
        ),
        "authority_basis": RATIONALE,
        "quantity_aware_execution_empirically_calibrated": False,
        "quantity_aware_execution_structural_scaling_authorized": False,
        "base_quantity_only_until_calibrated": True,
        "current_candidate_metrics_used_to_tune_policy": False,
        "historical_expectancy_used_to_tune_policy": False,
        "risk_budget_changed": False,
        "concentration_policy_changed": False,
        "zero_risk_quantity_cap_changed": False,
    }
