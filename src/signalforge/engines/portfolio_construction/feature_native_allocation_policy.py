from __future__ import annotations

# _FEATURE_NATIVE_BALANCED_ALLOCATION_POLICY_LOCK_V1

import hashlib
import json
from dataclasses import asdict
from typing import Any

from signalforge.engines.portfolio_construction.overlap_constrained_allocation import (
    AllocationPolicy,
)


POLICY_LOCK_VERSION = "1.0.0"
POLICY_LOCK_ID = "feature_native_balanced_15_heat_15_positions_symbol1_v1"

LOCKED_POLICY = AllocationPolicy(
    policy_id=POLICY_LOCK_ID,
    heat_cap=0.15,
    max_open_positions=15,
    max_open_positions_per_symbol=1,
    risk_mode="dynamic",
    risk_per_trade_pct=0.01,
    max_trade_risk_dollars=1000.0,
)


def policy_lock_payload() -> dict[str, Any]:
    LOCKED_POLICY.validate()

    return {
        "policy_lock_id": POLICY_LOCK_ID,
        "policy_lock_version": POLICY_LOCK_VERSION,
        "policy": asdict(LOCKED_POLICY),
        "same_day_boundary": "entry_before_exit",
        "same_day_priority": (
            "selected_expectancy_score_then_sample_count_"
            "then_shorter_holding_period"
        ),
        "selection_basis": {
            "type": "risk_governance_lock_not_realized_return_optimization",
            "rationale": [
                "bounded portfolio heat at fifteen percent",
                "bounded concurrent positions at fifteen",
                "one simultaneous position per underlying symbol",
                "middle prespecified policy in the completed matrix",
            ],
            "policy_optimization_performed": False,
        },
        "deployment_authorized": False,
    }


def policy_lock_sha256() -> str:
    encoded = json.dumps(
        policy_lock_payload(),
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    return hashlib.sha256(encoded).hexdigest()
