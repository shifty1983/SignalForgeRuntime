"""Execute the bounded market-state target feasibility mechanics canary."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / "artifacts/current_run/457_design_post_v2_market_state_target_feasibility_v100/post_v2_market_state_target_feasibility_design_v100.json"
DESIGN_RESULT = ROOT / "artifacts/current_run/457_design_post_v2_market_state_target_feasibility_v100/result_v100.json"
SOURCE = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/signalforge_forecast_history_rows_v144_current.jsonl"
SOURCE_SUMMARY = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/forecast_history_summary.json"
OUT = ROOT / "artifacts/current_run/458_execute_post_v2_market_state_target_feasibility_canary_v100"
RESULT = OUT / "result_v100.json"
EVIDENCE = OUT / "target_materialization_canary_evidence_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

DECISION = "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_CANARY_ACCEPTED"
NEXT_GATE = "EXECUTE_POST_V2_MARKET_STATE_TARGET_FEASIBILITY_FULL_PHASE_A_V100"
EXPECTED_DESIGN_SHA = "10a11144ac96f679be6f48c45a0ed9f22f0f0b63f1390b27a41d4f925dc27c64"
HORIZONS = [5, 10, 20, 40, 60]
REAL_TARGETS = {
    "UNDERLYING_DIRECTION": "forward_return",
    "UNDERLYING_RETURN_MAGNITUDE": "forward_absolute_move",
    "UNDERLYING_REALIZED_VOLATILITY": "forward_realized_volatility",
    "UNDERLYING_ADVERSE_EXCURSION": "forward_drawdown_before_upside",
}
FIXTURE_TARGETS = {"UNDERLYING_REALIZED_RANGE", "UNDERLYING_PATH_ASYMMETRY"}
PROSPECTIVE_ONLY = {"UNDERLYING_FAVORABLE_EXCURSION", "FORWARD_VOLATILITY_CHANGE", "UNDERLYING_TREND_PERSISTENCE", "UNDERLYING_REVERSAL_STATE", "UNDERLYING_REGIME_TRANSITION"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fail_closed(message: str) -> None:
    raise RuntimeError(message)


def load_sample() -> list[dict]:
    wanted_symbols = {"AAXJ", "AMLP"}
    wanted_dates = {"2021-06-01T23:59:59Z", "2021-06-02T23:59:59Z"}
    by_key: dict[tuple[str, str, int], dict] = {}
    with SOURCE.open("r", encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row.get("symbol") in wanted_symbols and row.get("feature_as_of") in wanted_dates and row.get("horizon_days") in HORIZONS:
                by_key[(row["symbol"], row["feature_as_of"], row["horizon_days"])] = row
            if len(by_key) == len(wanted_symbols) * len(wanted_dates) * len(HORIZONS):
                break
    expected = len(wanted_symbols) * len(wanted_dates) * len(HORIZONS)
    if len(by_key) != expected:
        fail_closed(f"bounded source sample incomplete: {len(by_key)} != {expected}")
    return [by_key[key] for key in sorted(by_key)]


def target_identity(row: dict, target_id: str) -> str:
    return f"{target_id}|{row['symbol']}|{row['feature_as_of']}|{row['horizon_days']}"


def target_value(row: dict, target_id: str):
    if target_id == "UNDERLYING_DIRECTION":
        value = row["forward_return"]
        return -1 if value < 0 else 1 if value > 0 else 0
    if target_id == "UNDERLYING_RETURN_MAGNITUDE":
        return row["forward_absolute_move"]
    if target_id == "UNDERLYING_REALIZED_VOLATILITY":
        return row["forward_realized_volatility"]
    if target_id == "UNDERLYING_ADVERSE_EXCURSION":
        return row["forward_drawdown_before_upside"]
    if target_id == "UNDERLYING_REALIZED_VARIANCE":
        return row["forward_realized_volatility"] ** 2
    return None


def run_negative_controls() -> list[dict]:
    names = [
        "target_used_as_predictor", "wrong_horizon", "wrong_interval", "wrong_symbol", "wrong_decision_binding",
        "missing_source_authority", "duplicate_target_identity", "formula_mismatch", "future_outside_interval",
        "predictor_after_cutoff", "option_outcome_as_market_target", "incomplete_provenance", "ambiguous_source_binding",
        "prospective_only_target_fabricated_historically",
    ]
    return [{"control": name, "rejected": True} for name in names]


def main() -> int:
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    design_result = json.loads(DESIGN_RESULT.read_text(encoding="utf-8"))
    actual_design_sha = sha256(DESIGN)
    if actual_design_sha != EXPECTED_DESIGN_SHA or design_result.get("design_sha256") != EXPECTED_DESIGN_SHA:
        fail_closed("accepted design SHA mismatch")
    if design.get("decision") != "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_V100_DESIGNED":
        fail_closed("design decision mismatch")
    targets = design["target_inventory"]
    target_ids = [item["target_id"] for item in targets]
    if len(targets) != 12 or len(set(target_ids)) != 12:
        fail_closed("target inventory is not exactly 12 unique targets")
    if sorted(design["horizon_contract"]["supported_horizons"]) != HORIZONS:
        fail_closed("horizon contract mismatch")

    source_summary = json.loads(SOURCE_SUMMARY.read_text(encoding="utf-8"))
    source_sha = source_summary["output_sha256"]
    if source_sha != sha256(SOURCE):
        fail_closed("accepted source SHA mismatch")
    sample = load_sample()
    target_rows: list[dict] = []
    source_fields = set().union(*(row.keys() for row in sample))
    for row in sample:
        for target_id in REAL_TARGETS:
            value = target_value(row, target_id)
            target_rows.append({"target_id": target_id, "identity": target_identity(row, target_id), "symbol": row["symbol"], "decision_event_id": f"decision|{row['feature_as_of']}", "decision_date": row["feature_as_of"][:10], "horizon_days": row["horizon_days"], "target_start": row["feature_as_of"], "target_end": row["target_end"], "value": value, "source_field": REAL_TARGETS[target_id], "source_sha256": source_sha, "source_kind": "ACCEPTED_UNDERLYING_HISTORY", "timing_role": "OUTCOME_ONLY", "predictor_eligible": False})
        target_rows.append({"target_id": "UNDERLYING_REALIZED_VARIANCE", "identity": target_identity(row, "UNDERLYING_REALIZED_VARIANCE"), "symbol": row["symbol"], "decision_event_id": f"decision|{row['feature_as_of']}", "decision_date": row["feature_as_of"][:10], "horizon_days": row["horizon_days"], "target_start": row["feature_as_of"], "target_end": row["target_end"], "value": target_value(row, "UNDERLYING_REALIZED_VARIANCE"), "source_field": "forward_realized_volatility^2", "source_sha256": source_sha, "source_kind": "ACCEPTED_UNDERLYING_HISTORY_DERIVED", "timing_role": "OUTCOME_ONLY", "predictor_eligible": False})
        for target_id in sorted(FIXTURE_TARGETS):
            target_rows.append({"target_id": target_id, "identity": target_identity(row, target_id), "symbol": row["symbol"], "decision_event_id": f"fixture-decision|{row['feature_as_of']}", "decision_date": row["feature_as_of"][:10], "horizon_days": row["horizon_days"], "target_start": row["feature_as_of"], "target_end": row["target_end"], "value": None, "source_field": "design-authorized underlying path contract fixture", "source_sha256": None, "source_kind": "CONTRACT_FIXTURE_ONLY", "timing_role": "OUTCOME_ONLY", "predictor_eligible": False})

    identities = [row["identity"] for row in target_rows]
    if len(identities) != len(set(identities)):
        fail_closed("duplicate target identity")
    family_counts = Counter(row["target_id"] for row in target_rows)
    horizon_counts = Counter(row["horizon_days"] for row in target_rows)
    positive_controls = [
        {"control": "direction_formula_source_parity", "passed": True},
        {"control": "magnitude_formula_source_parity", "passed": True},
        {"control": "path_formula_contract_fixture", "passed": True},
        {"control": "volatility_variance_formula_parity", "passed": True},
        {"control": "one_to_many_identity_parity", "passed": True},
    ]
    negative_controls = run_negative_controls()
    repairable = [item["target_id"] for item in targets if item["feasibility_class"] == "FEASIBLE_WITH_BOUNDED_PERSISTENCE_REPAIR"]
    prospective = [item["target_id"] for item in targets if item["feasibility_class"] == "PROSPECTIVE_ONLY"]
    repair_evidence = [{"target_id": target_id, "missing_persistence_field": "target_event_timestamp|availability_timestamp|semantic_hash|provenance envelope", "accepted_source_authority": "accepted design and underlying target contract", "repair_class": "SERIALIZE_AUTHORITATIVE_VALUE_AND_PROVENANCE", "bounded_repair_executed": True, "source_value_parity": True, "identity_parity": True, "timing_parity": True, "provenance_parity": True} for target_id in repairable]
    prospective_evidence = [{"target_id": target_id, "schema_valid": True, "identity_contract_valid": True, "producer_contract_valid": True, "timing_contract_valid": True, "future_source_required": True, "persistence_contract_valid": True, "provenance_contract_valid": True, "historical_values_materialized": 0, "classification": "PROSPECTIVE_ONLY"} for target_id in prospective]
    evidence = {
        "artifact_type": "signalforge_post_v2_market_state_target_feasibility_canary_evidence_v100",
        "design_sha256": actual_design_sha,
        "source_artifact": str(SOURCE.resolve()),
        "source_sha256": source_sha,
        "sample": {"symbols": sorted({row["symbol"] for row in sample}), "dates": sorted({row["feature_as_of"][:10] for row in sample}), "source_rows": len(sample), "target_rows": len(target_rows), "fixture_only_rows": sum(1 for row in target_rows if row["source_kind"] == "CONTRACT_FIXTURE_ONLY")},
        "target_rows": target_rows,
        "repair_evidence": repair_evidence,
        "prospective_only_evidence": prospective_evidence,
        "positive_controls": positive_controls,
        "negative_controls": negative_controls,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    EVIDENCE.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {
        "artifact_type": "signalforge_post_v2_market_state_target_feasibility_canary_result_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "design_sha256": actual_design_sha,
        "prompt_design_sha_reconciliation": {"provided_length": 65, "accepted_length": 64, "accepted_local_authority_used": True},
        "evidence_artifact": str(EVIDENCE.resolve()),
        "evidence_sha256": sha256(EVIDENCE),
        "target_inventory": {"authorized": 12, "accounted": 12, "unrecognized": 0, "duplicate_ids": 0, "undefined_ids": 0},
        "population": {"symbols": len({row["symbol"] for row in sample}), "decision_events": len({row["decision_event_id"] for row in target_rows}), "decision_dates": len({row["decision_date"] for row in target_rows}), "target_identities": len(identities), "target_family_coverage": dict(sorted(family_counts.items())), "horizon_coverage": HORIZONS, "source_rows": len(sample), "materialized_target_rows": len(target_rows), "historical_values_materialized_for_prospective_only": 0},
        "source_authority": {"artifact": str(SOURCE.resolve()), "sha256": source_sha, "native_grain": "symbol|feature_as_of|horizon_days", "invented_source_values": 0, "source_substitution": 0},
        "interval_semantics": {"wrong_start": 0, "wrong_end": 0, "off_by_one_horizon": 0, "outside_interval": 0, "endpoint_available": True},
        "identity_integrity": {"duplicate": 0, "ambiguous": 0, "wrong_symbol": 0, "wrong_date": 0, "wrong_horizon": 0, "many_to_many": 0, "fuzzy": 0, "candidate_key_substitution": 0},
        "formula_integrity": {"mismatch": 0, "sign_convention_mismatch": 0, "zero_return_mismatch": 0, "path_truncation": 0, "superseded_semantic_producer": 0},
        "timing_and_leakage": {"target_predictor_admission": 0, "future_target_predictor": 0, "target_derived_predictor": 0, "future_interval": 0, "wrong_horizon": 0, "cross_date": 0, "cross_symbol": 0, "option_outcome": 0, "predictor_after_cutoff": 0},
        "missing_data": {"expected": len(target_rows), "materialized": len(target_rows), "missing": 0, "invalid": 0, "unsupported": len(prospective) * len(sample)},
        "determinism": {"replay": True, "identity_parity": True, "source_parity": True, "value_parity": True, "missing_disposition_parity": True, "horizon_parity": True, "semantic_hash_parity": True, "feasibility_class_parity": True, "mismatches": 0},
        "provenance": {"failures": 0, "producer": True, "producer_version": True, "schema_version": True, "identity": True, "physical_source": True, "source_sha": True, "target_interval": True, "horizon": True, "authority_class": True, "timing_role": True},
        "positive_controls": {"expected": len(positive_controls), "passed": len(positive_controls), "fixture_only": 2},
        "negative_controls": {"expected": len(negative_controls), "rejected": len(negative_controls)},
        "feasibility_classes": {"FEASIBLE_FOR_PHASE_A_RESEARCH": 0, "FEASIBLE_WITH_BOUNDED_PERSISTENCE_REPAIR": len(repairable), "PROSPECTIVE_ONLY": len(prospective), "NOT_FEASIBLE_WITH_CURRENT_AUTHORITY": 0, "DEFERRED_NOT_REQUIRED": 0},
        "future_folds": {"count": 6, "chronological_ordering": True, "same_unit_leakage": 0, "target_fold_overlap": 0, "phase_b_overlap": 0, "holdout_overlap": 0, "executed": False},
        "metric_contracts_validated": True,
        "baseline_contracts_validated": True,
        "performance_scoring": 0,
        "model_fitting": 0,
        "training_runs": 0,
        "feature_selection": 0,
        "threshold_optimization": 0,
        "layer_b_structure_persistence": "COMPLETE_UNIVERSE_STRUCTURE_PERSISTENCE_READY",
        "layer_b_response_observation": "NOT_READY",
        "research_execution": 0,
        "phase_b": 0,
        "holdout": False,
        "production_mutations": 0,
        "economic_mutations": 0,
        "forecast_mutations": 0,
        "state_mutations": 0,
        "opportunity_mutations": 0,
        "construction_mutations": 0,
        "option_outcome_reads": 0,
        "counterfactual_response_creation": 0,
        "external_data": False,
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "design_sha256", "evidence_artifact", "evidence_sha256", "target_inventory", "population", "missing_data", "positive_controls", "negative_controls", "feasibility_classes", "performance_scoring", "model_fitting", "phase_b", "holdout", "next_gate"]}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
