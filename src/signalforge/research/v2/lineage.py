"""Additive Wave 1 lineage binding for accepted producer records.

This module returns derived identity/lineage overlays and never mutates the
producer records supplied to it.
"""

from __future__ import annotations

from typing import Any, Mapping

from .evidence import canonical_semantic_hash, structure_hash


SYSTEM_ID = "signalforge_bounded_construction_search_v1"


def bind_real_chain(state: Mapping[str, Any], forecast: Mapping[str, Any], opportunity: Mapping[str, Any], construction: Mapping[str, Any]) -> dict[str, Any]:
    decision_date = str(forecast["decision_date"])
    symbol = str(construction["symbol"])
    horizon = int(forecast["horizon_days"])
    decision_event_id = "decision_event_id:" + canonical_semantic_hash({"decision_date": decision_date, "symbol": symbol, "horizon_days": horizon})
    state_payload = {"decision_event_id": decision_event_id, "source": state}
    state_snapshot_id = "state_snapshot_id:" + canonical_semantic_hash(state_payload)
    forecast_request_id = "forecast_request_id:" + canonical_semantic_hash({"decision_event_id": decision_event_id, "symbol": symbol, "horizon_days": horizon})
    forecast_output_id = "forecast_output_id:" + canonical_semantic_hash({"forecast_request_id": forecast_request_id, "source": forecast})
    opportunity_request_id = "opportunity_request_id:" + canonical_semantic_hash({"forecast_output_id": forecast_output_id, "horizon_days": horizon})
    opportunity_output_id = "opportunity_output_id:" + canonical_semantic_hash({"opportunity_request_id": opportunity_request_id, "source": opportunity})
    construction_request_id = "construction_request_id:" + canonical_semantic_hash({"opportunity_output_id": opportunity_output_id, "symbol": symbol, "horizon_days": horizon})
    legs = construction.get("legs") or []
    canonical_structure_hash = structure_hash(legs, symbol)
    candidate_key = str(construction["candidate_key"])
    operator_id = str(construction["operator_id"])
    candidate_identity = {
        "decision_event_id": decision_event_id,
        "construction_request_id": construction_request_id,
        "candidate_key": candidate_key,
        "system_id": SYSTEM_ID,
        "operator_id": operator_id,
        "horizon_days": horizon,
        "structure_hash": canonical_structure_hash,
    }
    valuation_request_id = "valuation_request_id:" + canonical_semantic_hash(candidate_identity)
    execution_attempt_id = "execution_attempt_id:" + canonical_semantic_hash({"valuation_request_id": valuation_request_id, "candidate_identity": candidate_identity})
    return {
        "decision_event_id": decision_event_id,
        "state_snapshot_id": state_snapshot_id,
        "forecast_request_id": forecast_request_id,
        "forecast_output_id": forecast_output_id,
        "opportunity_request_id": opportunity_request_id,
        "opportunity_output_id": opportunity_output_id,
        "construction_request_id": construction_request_id,
        "candidate_identity": candidate_identity,
        "valuation_request_id": valuation_request_id,
        "execution_attempt_id": execution_attempt_id,
        "realized_path_id": None,
        "trade_instance_id": None,
        "lineage_contract": {
            "state": {"decision_event_id": decision_event_id, "state_snapshot_id": state_snapshot_id},
            "forecast": {"decision_event_id": decision_event_id, "state_snapshot_id": state_snapshot_id, "forecast_request_id": forecast_request_id, "forecast_output_id": forecast_output_id},
            "opportunity": {"decision_event_id": decision_event_id, "state_snapshot_id": state_snapshot_id, "forecast_output_id": forecast_output_id, "opportunity_request_id": opportunity_request_id, "opportunity_output_id": opportunity_output_id},
            "construction": {"decision_event_id": decision_event_id, "forecast_output_id": forecast_output_id, "opportunity_output_id": opportunity_output_id, "construction_request_id": construction_request_id},
            "candidate": candidate_identity,
            "valuation": {"valuation_request_id": valuation_request_id, "candidate_identity": candidate_identity},
            "execution": {"execution_attempt_id": execution_attempt_id, "valuation_request_id": valuation_request_id, "candidate_identity": candidate_identity},
            "risk": {"valuation_request_id": valuation_request_id, "candidate_identity": candidate_identity},
            "path": {"realized_path_id": None, "prospective_contract": True},
            "outcome": {"realized_path_id": None, "trade_instance_id": None, "prospective_contract": True},
        },
    }
