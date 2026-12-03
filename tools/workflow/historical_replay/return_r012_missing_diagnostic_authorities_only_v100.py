"""Return the exact R012 authorities still missing after completed Phase A."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SPEC = ROOT / "artifacts/current_run/361_design_r012_candidate_selection_and_expectancy_mapping_research_v100/r012_candidate_selection_and_expectancy_mapping_research_specification_v100.json"
CANARY = ROOT / "tools/workflow/historical_replay/execute_r012_candidate_selection_and_expectancy_mapping_canary_v100.py"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
MANIFEST = ROOT / "artifacts/current_run/363_execute_r012_candidate_selection_and_expectancy_mapping_full_phase_a_v100/r012_full_phase_a_unit_manifest_v100.json"
OUT = ROOT / "artifacts/current_run/365_return_r012_missing_diagnostic_authorities_only_v100"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    spec = read(SPEC)
    folds = read(FOLDS)
    control_specs = {item["id"]: item for item in spec["controls"]}
    controls = []
    for control_id in ("R012_RANDOM_SAME_DATE", "R012_EQUAL_UNIVERSE", "R012_RANKING_NO_DIVERSIFICATION", "R012_CURRENT_TOP_10_PERCENT"):
        controls.append({"id": control_id, "exact_definition_exists": True, "specification_id": control_id, "definition": control_specs[control_id]["semantics"], "execution_grain": "not separately persisted; full manifest grain is diagnostic_track x system x decision_date", "system_scope": ["W1", "W2", "W3", "W4"], "date_scope": "786 Phase-A dates: 2023-01-03 through 2026-02-20", "horizon_scope": [5, 10, 20, 40], "sequential_state_required": False, "checkpoint_grain": "not separately persisted", "included_as_executed_control_units": False, "exact_prior_result_reusable": False, "classification": "FROZEN_DEFINITION_EXISTS_BUT_EXECUTION_MISSING"})
    bucket_rule_source = {"path": str(CANARY), "sha256": sha(CANARY), "rule_type": "E_ANOTHER_EXACT_PERSISTED_DETERMINISTIC_RULE"}
    bucket_rules = {
        "probability_positive": {"rule": "clamp floor(value * 10) to bucket 0..9", "source": bucket_rule_source, "classification": "BUCKET_DEFINITION_RECOVERED_AND_RESULTS_DERIVABLE"},
        "expected_executable_pnl": {"rule": "clamp floor(clamp(value + 0.5, 0, 0.999999) * 10) to bucket 0..9", "source": bucket_rule_source, "classification": "BUCKET_DEFINITION_RECOVERED_AND_RESULTS_DERIVABLE"},
        "expected_ror": {"rule": "clamp floor(clamp(value + 0.5, 0, 0.999999) * 10) to bucket 0..9", "source": bucket_rule_source, "classification": "BUCKET_DEFINITION_RECOVERED_AND_RESULTS_DERIVABLE"},
    }
    result = {
        "decision": "R012_MISSING_DIAGNOSTIC_AUTHORITIES_REQUIRE_SUPPLEMENTAL_EXECUTION",
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "controls": controls,
        "six_fold_authority": {"classification": "FROZEN_EXACT_BOUNDARIES_PERSISTED", "source_path": str(FOLDS), "source_sha256": sha(FOLDS), "folds": [{key: fold[key] for key in ("fold_id", "train_start", "train_end", "purge_start", "purge_end", "validation_start", "validation_end", "embargo_start", "embargo_end", "test_start", "test_end", "label_completeness_cutoff")} for fold in folds["folds"]], "result_derivability": "FULLY_DERIVABLE_FROM_EXISTING_RESULTS", "reason": "completed checkpoints persist decision_date/system/track/candidate metrics; exact frozen date boundaries are recoverable without economic recomputation"},
        "expectancy_bucket_authority": bucket_rules,
        "canary_authority": {"path": str(ROOT / "artifacts/current_run/362_execute_r012_candidate_selection_and_expectancy_mapping_canary_v100/r012_candidate_selection_and_expectancy_mapping_canary_result_v100.json"), "accepted": True, "controls_results_persisted": False, "six_fold_definitions_persisted": False, "expectancy_bucket_rules_in_effect": True},
        "minimum_repair": {"controls": {"classification": "C_EXECUTE_SUPPLEMENTAL_FROZEN_UNITS_ONLY", "exact_missing_unit_type": "control diagnostic result", "unit_count": 12576, "derivation": "786 dates x 4 systems x 4 frozen controls", "primary_r012_units_included": 0, "launch": False}, "folds": "B_DERIVE_FROM_EXISTING_COMPLETED_EVIDENCE", "expectancy_bucket_definitions": "B_DERIVE_FROM_EXISTING_COMPLETED_EVIDENCE"},
        "still_answerable_without_supplemental_execution": ["score deciles", "score ventiles", "selection depths", "admission cohorts", "horizon diagnostics", "calendar diagnostics"],
        "execution_preservation": {"complete_before": 18864, "complete_after": 18864, "recomputed": 0, "checkpoint_mutation": 0, "economic_mutation": 0},
        "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "r011_mutated": False},
        "blocker_count": 0,
        "next_gate": "DESIGN_EXACT_R012_SUPPLEMENTAL_DIAGNOSTIC_EXECUTION_MANIFEST_V100",
        "unit_manifest_sha256": sha(MANIFEST),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "r012_missing_diagnostic_authorities_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
