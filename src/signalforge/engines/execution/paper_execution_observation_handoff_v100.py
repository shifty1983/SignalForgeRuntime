from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Mapping, Sequence

MODEL_ID = "signalforge_paper_execution_observation_handoff_v100"
MODEL_VERSION = "1.0.0"
RUNTIME_CLASS = "PAPER_OBSERVATION_ONLY"

REQUIRED_ATTEMPT_FIELDS = (
    "paper_execution_attempt_id",
    "decision_timestamp",
    "candidate_key",
    "forecast_horizon",
    "current_operator",
    "symbol",
    "environment",
    "paper_broker_or_simulator",
    "allocation_id",
    "allocated_structure_quantity",
    "order_type",
    "time_in_force",
    "candidate_leg_count",
    "legs",
)

REQUIRED_OUTCOME_FIELDS = (
    "paper_execution_attempt_id",
    "paper_order_id",
    "order_status",
    "filled_quantity",
    "remaining_quantity",
    "average_fill_price",
    "partial_fill_observed",
    "legging_observed",
    "environment",
    "legs",
)


def _finite_positive(value: Any, field: str) -> float:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{field}_missing_or_nonfinite")
    try:
        x = float(value)
    except Exception as exc:
        raise ValueError(f"{field}_missing_or_nonfinite") from exc
    if not math.isfinite(x) or x <= 0:
        raise ValueError(f"{field}_must_be_positive_finite")
    return x


def _require_nonempty(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{field}_required")
    return text


def normalize_environment(value: Any) -> str:
    text = str(value or "").strip().upper()
    if text not in {"PAPER", "SIMULATED"}:
        raise ValueError("paper_handoff_requires_PAPER_or_SIMULATED_environment")
    return text


def deterministic_envelope_id(
    candidate_key: Any,
    forecast_horizon: Any,
) -> str:
    payload = f"{candidate_key}|{int(forecast_horizon)}".encode("utf-8")
    return "paper_exec_envelope_" + hashlib.sha256(payload).hexdigest()[:24]


def build_preallocation_execution_envelope(
    *,
    candidate_key: Any,
    forecast_horizon: Any,
    current_operator: Any,
    symbol: Any,
    marketable_quote_cost: Any,
    adjusted_expected_pnl: Any,
    adjusted_p05_pnl: Any,
    theoretical_probability_profit: Any,
    legs: Sequence[Mapping[str, Any]],
    marketable_quote_cost_unit: str = "OPTION_PREMIUM_POINTS_TIMES_CONTRACTS",
    economic_value_status: str = "UNVALUED_MULTIPLIER_AUTHORITY",
) -> dict[str, Any]:
    candidate = _require_nonempty(candidate_key, "candidate_key")
    operator = _require_nonempty(current_operator, "current_operator")
    sym = _require_nonempty(symbol, "symbol")
    horizon = int(forecast_horizon)

    if not legs:
        raise ValueError("legs_required")

    return {
        "envelope_id": deterministic_envelope_id(candidate, horizon),
        "runtime_class": RUNTIME_CLASS,
        "candidate_key": candidate,
        "forecast_horizon": horizon,
        "current_operator": operator,
        "symbol": sym,
        "marketable_quote_cost": float(marketable_quote_cost),
        "marketable_quote_cost_adjusted_expected_pnl": (
            None if adjusted_expected_pnl is None else float(adjusted_expected_pnl)
        ),
        "marketable_quote_cost_adjusted_p05_pnl": (
            None if adjusted_p05_pnl is None else float(adjusted_p05_pnl)
        ),
        "marketable_quote_cost_unit": str(marketable_quote_cost_unit),
        "economic_value_status": str(economic_value_status),
        "theoretical_probability_profit": (
            None
            if theoretical_probability_profit is None
            else float(theoretical_probability_profit)
        ),
        "probability_profit_adjustment_status": (
            "NOT_RECOMPUTED_FROM_AGGREGATE_METRICS"
        ),
        "fill_probability_status": "UNMODELED",
        "realized_slippage_status": (
            "UNMODELED_BEYOND_MARKETABLE_QUOTE_BOUND"
        ),
        "capacity_status": "UNMODELED",
        "partial_fill_status": "UNMODELED",
        "legging_risk_status": "UNMODELED",
        "portfolio_allocation_required_before_order_emission": True,
        "submit_ready": False,
        "legs": [dict(x) for x in legs],
    }


def build_paper_order_intent(
    envelope: Mapping[str, Any],
    *,
    paper_execution_attempt_id: Any,
    decision_timestamp: Any,
    environment: Any,
    paper_broker_or_simulator: Any,
    allocation_id: Any,
    allocated_structure_quantity: Any,
    order_type: Any,
    time_in_force: Any,
    limit_or_reference_price: Any = None,
) -> dict[str, Any]:
    env = normalize_environment(environment)
    attempt_id = _require_nonempty(
        paper_execution_attempt_id, "paper_execution_attempt_id"
    )
    decision_ts = _require_nonempty(decision_timestamp, "decision_timestamp")
    broker = _require_nonempty(
        paper_broker_or_simulator, "paper_broker_or_simulator"
    )
    allocation = _require_nonempty(allocation_id, "allocation_id")
    structure_qty = _finite_positive(
        allocated_structure_quantity, "allocated_structure_quantity"
    )
    order_type_value = _require_nonempty(order_type, "order_type")
    tif = _require_nonempty(time_in_force, "time_in_force")

    if envelope.get("runtime_class") != RUNTIME_CLASS:
        raise ValueError("envelope_runtime_class_invalid")
    if envelope.get(
        "portfolio_allocation_required_before_order_emission"
    ) is not True:
        raise ValueError("allocation_guard_missing")

    legs = []
    for leg in envelope.get("legs") or []:
        ratio_qty = _finite_positive(
            leg.get("structure_leg_quantity"),
            "structure_leg_quantity",
        )
        legs.append(
            {
                **dict(leg),
                "allocated_leg_quantity": ratio_qty * structure_qty,
            }
        )

    if not legs:
        raise ValueError("order_intent_legs_required")

    return {
        "model_id": MODEL_ID,
        "model_version": MODEL_VERSION,
        "runtime_class": RUNTIME_CLASS,
        "paper_execution_attempt_id": attempt_id,
        "decision_timestamp": decision_ts,
        "candidate_key": envelope["candidate_key"],
        "forecast_horizon": envelope["forecast_horizon"],
        "current_operator": envelope["current_operator"],
        "symbol": envelope["symbol"],
        "environment": env,
        "paper_broker_or_simulator": broker,
        "allocation_id": allocation,
        "allocated_structure_quantity": structure_qty,
        "order_type": order_type_value,
        "time_in_force": tif,
        "limit_or_reference_price": limit_or_reference_price,
        "candidate_leg_count": len(legs),
        "legs": legs,
        "live_capital_authorized": False,
        "live_order_routing_authorized": False,
        "paper_order_submission_authorized": True,
    }


def validate_attempt_record(record: Mapping[str, Any]) -> None:
    missing = [
        field for field in REQUIRED_ATTEMPT_FIELDS
        if field not in record
    ]
    if missing:
        raise ValueError(f"attempt_record_missing_fields:{missing}")
    normalize_environment(record["environment"])
    _finite_positive(
        record["allocated_structure_quantity"],
        "allocated_structure_quantity",
    )
    if not isinstance(record.get("legs"), list) or not record["legs"]:
        raise ValueError("attempt_record_legs_required")


def validate_outcome_record(record: Mapping[str, Any]) -> None:
    missing = [
        field for field in REQUIRED_OUTCOME_FIELDS
        if field not in record
    ]
    if missing:
        raise ValueError(f"outcome_record_missing_fields:{missing}")
    normalize_environment(record["environment"])
    if not isinstance(record.get("legs"), list):
        raise ValueError("outcome_record_legs_must_be_list")


def canonical_json_sha256(record: Mapping[str, Any]) -> str:
    payload = json.dumps(
        record, sort_keys=True, separators=(",", ":"), default=str
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()
