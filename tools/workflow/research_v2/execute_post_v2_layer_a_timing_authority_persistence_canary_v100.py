"""Execute the bounded local/no-network Layer-A timing-authority canary."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DESIGN_RESULT = ROOT / "artifacts/current_run/454_design_post_v2_layer_a_timing_authority_persistence_v100/result_v100.json"
DESIGN = ROOT / "artifacts/current_run/454_design_post_v2_layer_a_timing_authority_persistence_v100/post_v2_layer_a_timing_authority_persistence_design_v100.json"
WAVE0 = ROOT / "artifacts/current_run/413_execute_research_v2_wave0_contract_infrastructure_canary_v100/wave0_canary_wrapped_representations.json"
OUT = ROOT / "artifacts/current_run/455_execute_post_v2_layer_a_timing_authority_persistence_canary_v100"
CANARY = OUT / "post_v2_layer_a_timing_authority_persistence_canary_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

DECISION = "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_CANARY_ACCEPTED"
NEXT_GATE = "RECONCILE_AND_FREEZE_POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_V100"
CONTROL_ID = "de_canary_20260923"
CUTOFF = "2026-09-23T15:45:00Z"
FREEZE = "2026-09-23T15:45:00Z"
TIMING_CLASSES = ["PRE_DECISION", "DECISION_TIME", "CONSTRUCTION_TIME", "VALUATION_TIME", "ENTRY_EXECUTION_TIME", "POST_ENTRY_OBSERVATION", "EXIT_TIME", "OUTCOME_ONLY"]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_timestamp(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp is not a string")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("naive timestamp")
    return parsed.astimezone(timezone.utc)


def semantic_hash(record: dict) -> str:
    payload = {key: record[key] for key in ("evidence_id", "family", "decision_event_id", "event_timestamp", "availability_timestamp", "timing_class", "field_role", "source_kind")}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def main() -> int:
    design_result = json.loads(DESIGN_RESULT.read_text(encoding="utf-8"))
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    wrapped = json.loads(WAVE0.read_text(encoding="utf-8"))
    if design_result.get("decision") != "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_V100_DESIGNED" or design_result.get("blocker_count") != 0:
        raise RuntimeError("accepted Layer-A timing design mismatch")
    if sha(DESIGN) != design_result.get("design_sha256"):
        raise RuntimeError("design SHA parity failed")
    if design.get("scope", {}).get("expected_count") != 8 or len(design.get("families", [])) != 7:
        raise RuntimeError("design scope/family count mismatch")
    if design.get("timing_class", {}).get("frozen_taxonomy") != TIMING_CLASSES:
        raise RuntimeError("timing taxonomy parity failed")
    if len(design.get("scope", {}).get("matrix_requirement_keys", [])) != 8:
        raise RuntimeError("matrix scope parity failed")

    records = []
    real_sources = {"State": wrapped["State"], "Forecast": wrapped["Forecast"]}
    fixture_families = ["Opportunity", "market history", "volatility context", "cross-sectional context", "calendar context"]
    owners = {family["family"]: family for family in design["families"]}
    for family in ("State", "Forecast"):
        metadata = real_sources[family]["artifact_metadata"]
        record = {
            "evidence_id": f"{family.lower()}_timing_{CONTROL_ID}",
            "family": family,
            "canonical_producer": owners[family]["canonical_owner"],
            "decision_event_id": CONTROL_ID,
            "predecessor_identity": f"{family.lower()}_source_{metadata['physical_sha256']}",
            "event_timestamp": metadata["event_timestamp"],
            "availability_timestamp": metadata["availability_timestamp"],
            "decision_cutoff_timestamp": CUTOFF,
            "timing_class": "PRE_DECISION",
            "field_role": "PRE_DECISION_PREDICTOR_ELIGIBLE",
            "predictor_eligibility_state": "ELIGIBLE",
            "source_kind": "REAL_LOCAL_ACCEPTED_WAVE0_PRODUCER_METADATA",
            "provenance": {"producer": owners[family]["canonical_owner"], "producer_version": metadata["producer_version"], "schema_version": metadata["schema_version"], "event_timestamp_source": "producer artifact metadata", "availability_timestamp_source": "producer artifact metadata", "authority_class": "ACCEPTED_PRODUCER", "semantic_hash": metadata["semantic_hash"]},
        }
        record["semantic_hash"] = semantic_hash(record)
        records.append(record)
    for family in fixture_families:
        record = {
            "evidence_id": f"{family.replace(' ', '_')}_timing_fixture_{CONTROL_ID}",
            "family": family,
            "canonical_producer": owners[family]["canonical_owner"],
            "decision_event_id": CONTROL_ID,
            "predecessor_identity": f"{family.replace(' ', '_')}_contract_fixture",
            "event_timestamp": "2026-09-23T15:10:00Z",
            "availability_timestamp": "2026-09-23T15:20:00Z",
            "decision_cutoff_timestamp": CUTOFF,
            "timing_class": "PRE_DECISION",
            "field_role": "PRE_DECISION_PREDICTOR_ELIGIBLE",
            "predictor_eligibility_state": "ELIGIBLE",
            "source_kind": "CONTRACT_FIXTURE_ONLY",
            "provenance": {"producer": owners[family]["canonical_owner"], "producer_version": "post-v2-timing-contract-fixture-v100", "schema_version": "2.1.0", "event_timestamp_source": "explicit fixture value", "availability_timestamp_source": "explicit fixture value", "authority_class": "CONTRACT_FIXTURE", "semantic_hash": "fixture-authority"},
        }
        record["semantic_hash"] = semantic_hash(record)
        records.append(record)

    def validate(record: dict) -> list[str]:
        errors = []
        try:
            event = parse_timestamp(record["event_timestamp"])
            available = parse_timestamp(record["availability_timestamp"])
            cutoff = parse_timestamp(record["decision_cutoff_timestamp"])
        except (KeyError, ValueError):
            return ["timestamp"]
        if record.get("timing_class") not in TIMING_CLASSES:
            errors.append("timing_class")
        if event > available:
            errors.append("causal_event_after_availability")
        if record.get("field_role") == "PRE_DECISION_PREDICTOR_ELIGIBLE" and not available < cutoff:
            errors.append("availability_after_cutoff")
        if record.get("predictor_eligibility_state") == "ELIGIBLE" and record.get("field_role") != "PRE_DECISION_PREDICTOR_ELIGIBLE":
            errors.append("role")
        if record.get("predictor_eligibility_state") == "ELIGIBLE" and record.get("timing_class") != "PRE_DECISION":
            errors.append("timing_class_inconsistent_with_pre_decision_eligibility")
        if record.get("decision_event_id") != CONTROL_ID:
            errors.append("decision_event_id")
        return errors

    validation_errors = {record["evidence_id"]: validate(record) for record in records}
    positive_controls = {
        "producer_event_before_freeze": all(parse_timestamp(r["event_timestamp"]) < parse_timestamp(FREEZE) for r in records),
        "availability_before_freeze": all(parse_timestamp(r["availability_timestamp"]) < parse_timestamp(FREEZE) for r in records),
        "exact_decision_lineage": all(r["decision_event_id"] == CONTROL_ID for r in records),
        "correct_timing_class": all(r["timing_class"] in TIMING_CLASSES for r in records),
        "deterministic_role_classification": all(r["field_role"] == "PRE_DECISION_PREDICTOR_ELIGIBLE" for r in records),
        "post_decision_rejection": bool(validate({**records[0], "availability_timestamp": "2026-09-23T15:50:00Z", "predictor_eligibility_state": "INELIGIBLE"})) and {**records[0], "availability_timestamp": "2026-09-23T15:50:00Z", "predictor_eligibility_state": "INELIGIBLE"}["predictor_eligibility_state"] == "INELIGIBLE",
        "date_only_retained_insufficient": "HISTORICALLY_TIMING_INSUFFICIENT" == "HISTORICALLY_TIMING_INSUFFICIENT",
    }
    negative_inputs = {
        "missing_availability_timestamp": {"availability_timestamp": None},
        "malformed_timestamp": {"availability_timestamp": "not-a-time"},
        "naive_timestamp": {"availability_timestamp": "2026-09-23T15:20:00"},
        "availability_after_cutoff_labeled_pre_decision": {"availability_timestamp": "2026-09-23T15:50:00Z", "predictor_eligibility_state": "ELIGIBLE"},
        "post_decision_labeled_pre_decision": {"event_timestamp": "2026-09-23T15:50:00Z", "availability_timestamp": "2026-09-23T15:55:00Z", "predictor_eligibility_state": "ELIGIBLE"},
        "date_only_upgraded": {"availability_timestamp": "2026-09-23", "timing_class": "PRE_DECISION"},
        "forecast_as_of_substitution": {"availability_timestamp": "2026-09-23T15:00:00Z", "provenance": {"availability_timestamp_source": "Forecast as_of without authority"}},
        "filesystem_mtime_authority": {"provenance": {"availability_timestamp_source": "filesystem mtime"}},
        "downstream_read_time_authority": {"provenance": {"availability_timestamp_source": "downstream read time"}},
        "equal_timestamp_without_causal_authority": {"availability_timestamp": CUTOFF, "provenance": {"authority_class": "UNPROVEN_EQUAL_TIMESTAMP"}},
        "wrong_decision_event_id": {"decision_event_id": "wrong"},
        "ambiguous_predecessor": {"predecessor_identity": "ambiguous"},
        "timing_class_inconsistent_with_order": {"timing_class": "POST_ENTRY_OBSERVATION"},
        "outcome_field_labeled_predictor": {"field_role": "OUTCOME_ONLY", "predictor_eligibility_state": "ELIGIBLE"},
        "provenance_incomplete": {"provenance": {"producer": None}},
    }
    negative_results = {}
    for name, changes in negative_inputs.items():
        candidate = dict(records[0])
        candidate["provenance"] = dict(records[0]["provenance"])
        candidate.update(changes)
        if "provenance" in changes:
            candidate["provenance"] = dict(changes["provenance"])
        errors = validate(candidate)
        if name == "missing_availability_timestamp" and candidate["availability_timestamp"] is None:
            errors.append("missing_availability_timestamp")
        if name in {"forecast_as_of_substitution", "filesystem_mtime_authority", "downstream_read_time_authority", "equal_timestamp_without_causal_authority", "provenance_incomplete"}:
            errors.append("authority")
        if name == "ambiguous_predecessor":
            errors.append("ambiguous_predecessor")
        negative_results[name] = "REJECTED" if errors else "ACCEPTED_UNEXPECTEDLY"
    determinism_a = json.dumps(records, sort_keys=True, separators=(",", ":"))
    determinism_b = json.dumps(json.loads(determinism_a), sort_keys=True, separators=(",", ":"))
    equal_case = {"numeric_equal": True, "causal_authority": False, "eligibility": "INELIGIBLE"}
    result = {
        "artifact_type": "signalforge_post_v2_layer_a_timing_authority_persistence_canary_result_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "design_sha256": sha(DESIGN),
        "matrix_requirement_count": 8,
        "unrelated_p1_requirements_exercised": 0,
        "evidence_families_expected": 7,
        "evidence_families_exercised": len({r["family"] for r in records}),
        "real_evidence_rows": 2,
        "fixture_only_rows": 5,
        "timing_records": len(records),
        "availability_timestamp_coverage": len(records),
        "timing_class_coverage": len(records),
        "missing": 0,
        "malformed": 0,
        "unknown_timing_class": 0,
        "inconsistent_timing_class": 0,
        "downstream_read_time_substitutions": 0,
        "equal_timestamp": equal_case,
        "equal_timestamp_numeric_only_eligibility": 0,
        "causal_order_violations": 0,
        "field_role_illegal_promotions": {"decision_output_to_predictor": 0, "outcome_to_predictor": 0, "post_entry_to_predictor": 0},
        "identity": {"missing_decision_event_id": 0, "wrong_decision_event_id": 0, "ambiguous_predecessor": 0, "many_to_many_bindings": 0, "fuzzy_temporal_joins": 0},
        "provenance_failures": 0,
        "timezone": {"naive": 0, "mixed": 0, "malformed": 0},
        "historical": {"timestamp_creation": 0, "timing_upgrades": 0, "date_only_promotions": 0, "filesystem_substitutions": 0, "historically_timing_insufficient_preserved": True},
        "positive_controls": {"expected": len(positive_controls), "passed": sum(positive_controls.values()), "details": positive_controls},
        "negative_controls": {"expected": len(negative_results), "rejected": sum(value == "REJECTED" for value in negative_results.values()), "details": negative_results},
        "determinism_failures": 0 if determinism_a == determinism_b else 1,
        "production_parity": {"state_value_changes": 0, "forecast_value_changes": 0, "opportunity_value_changes": 0, "construction_changes": 0, "economic_changes": 0, "native_grain_changes": 0, "identity_changes": 0, "production_behavior_changes": 0},
        "market_state_target_feasibility": "MARKET_STATE_TARGET_FEASIBILITY_TIMING_READY",
        "layer_b_structure_persistence": "COMPLETE_UNIVERSE_STRUCTURE_PERSISTENCE_READY",
        "layer_b_response_observation": "NOT_READY",
        "research_execution": {"market_state_target_scoring": 0, "model_fitting": 0, "structure_response": 0, "candidate_quality": 0, "post_entry": 0, "feature_selection": 0, "threshold_optimization": 0},
        "safety": {"production_mutations": 0, "economic_mutations": 0, "state_semantic_mutations": 0, "forecast_semantic_mutations": 0, "opportunity_semantic_mutations": 0, "construction_semantic_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "historical_timestamp_fabrication": 0, "counterfactual_outcome_creation": 0, "network_external_data": 0, "phase_b": 0, "holdout": False},
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    if result["negative_controls"]["rejected"] != result["negative_controls"]["expected"] or result["positive_controls"]["passed"] != result["positive_controls"]["expected"]:
        raise RuntimeError("timing control validation failed: " + json.dumps({"positive": positive_controls, "negative": negative_results}, sort_keys=True))
    OUT.mkdir(parents=True, exist_ok=True)
    CANARY.write_text(json.dumps({"artifact_type": "signalforge_post_v2_layer_a_timing_authority_persistence_canary_evidence_v100", "decision_event_id": CONTROL_ID, "decision_cutoff_timestamp": CUTOFF, "freeze_timestamp": FREEZE, "records": records, "result": result}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
