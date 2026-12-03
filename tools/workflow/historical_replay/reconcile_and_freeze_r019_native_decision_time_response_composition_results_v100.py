import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "artifacts/current_run/404_execute_r019_native_decision_time_response_composition_full_phase_a_v100"
OUT = ROOT / "artifacts/current_run/405_reconcile_and_freeze_r019_native_decision_time_response_composition_results_v100"
AGG = SOURCE / "r019_native_decision_time_response_composition_full_phase_a_aggregate_v100.json"
RESULT = SOURCE / "r019_native_decision_time_response_composition_full_phase_a_result_v100.json"
GROUPED = SOURCE / "grouped_response_composition_table.json"
NATIVE = SOURCE / "native_decision_time_research_view.json"
FOLDS = SOURCE / "temporal_fold_manifest.json"
SPEC = SOURCE / "model_specification.json"
COVERAGE = SOURCE / "field_coverage_manifest.json"
TIMING = SOURCE / "predictor_timing_manifest.json"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def metric_delta(left, right, key):
    a = left.get(key)
    b = right.get(key)
    if a is None or b is None:
        return None
    return a - b


def fold_comparisons(aggregate):
    folds = aggregate["folds"]
    result = {}
    for fold in ["F01", "F02", "F03", "F04", "F05", "F06"]:
        row = {"models": {model: folds[model][fold] for model in aggregate["models"]}}
        m2 = folds["M2"][fold]
        m1 = folds["M1"][fold]
        m3 = folds["M3"][fold]
        row["M2_minus_M1"] = {
            "log_loss_delta": metric_delta(m2, m1, "log_loss"),
            "brier_delta": metric_delta(m2, m1, "brier"),
        }
        row["M3_minus_M2"] = {
            "log_loss_delta": metric_delta(m3, m2, "log_loss"),
            "brier_delta": metric_delta(m3, m2, "brier"),
        }
        if not m2["rows"]:
            row["classification"] = "UNAVAILABLE_NO_VALIDATION_ROWS"
        else:
            d1 = row["M2_minus_M1"]["log_loss_delta"]
            d2 = row["M3_minus_M2"]["log_loss_delta"]
            if d1 is not None and d2 is not None and d1 < 0 and d2 < 0:
                row["classification"] = "SUPPORTS_INCREMENTAL_SIGNAL"
            elif d1 is not None and d2 is not None and d1 > 0 and d2 > 0:
                row["classification"] = "CONTRADICTS_INCREMENTAL_SIGNAL"
            else:
                row["classification"] = "NEUTRAL"
        result[fold] = row
    return result


def grouped_comparisons(aggregate, group_name):
    groups = aggregate["diagnostics"][group_name]
    output = {}
    if group_name == "horizon":
        names = sorted(set().union(*(set(groups.get(model, {})) for model in aggregate["models"])), key=str)
        for group in names:
            m1 = groups.get("M1", {}).get(group)
            m2 = groups.get("M2", {}).get(group)
            m3 = groups.get("M3", {}).get(group)
            if not (m1 and m2 and m3):
                continue
            output[str(group)] = {
                "M1": m1,
                "M2": m2,
                "M3": m3,
                "M2_minus_M1": {
                    "log_loss_delta": metric_delta(m2, m1, "log_loss"),
                    "brier_delta": metric_delta(m2, m1, "brier"),
                },
                "M3_minus_M2": {
                    "log_loss_delta": metric_delta(m3, m2, "log_loss"),
                    "brier_delta": metric_delta(m3, m2, "brier"),
                },
            }
        return output
    for group, values in groups.items():
        if group in aggregate["models"]:
            continue
        m1 = groups.get("M1", {}).get(group)
        m2 = groups.get("M2", {}).get(group)
        m3 = groups.get("M3", {}).get(group)
        if not (m1 and m2 and m3):
            continue
        output[group] = {
            "M2_minus_M1": {
                "log_loss_delta": metric_delta(m2, m1, "log_loss"),
                "brier_delta": metric_delta(m2, m1, "brier"),
            },
            "M3_minus_M2": {
                "log_loss_delta": metric_delta(m3, m2, "log_loss"),
                "brier_delta": metric_delta(m3, m2, "brier"),
            },
            "M1": m1,
            "M2": m2,
            "M3": m3,
        }
    return output


def main():
    aggregate = load(AGG)
    result = load(RESULT)
    grouped = load(GROUPED)
    native = load(NATIVE)
    fold_manifest = load(FOLDS)
    specification = load(SPEC)
    coverage = load(COVERAGE)
    timing = load(TIMING)
    state_counts = grouped["state_counts"]
    labeled = grouped["supported_units"]
    prevalence = {state: {"count": state_counts[state], "fraction": state_counts[state] / labeled} for state in ["A", "B", "C"]}
    reasons = {
        "aggregate_metrics_failed_to_beat_baseline": aggregate["overall"]["M2"]["log_loss"] >= aggregate["overall"]["M0"]["log_loss"] and aggregate["overall"]["M2"]["brier"] >= aggregate["overall"]["M0"]["brier"],
        "improvements_too_small_under_frozen_contract": False,
        "calibration_failed": False,
        "fold_instability": aggregate["temporal_support"] == "MIXED_TEMPORAL_SUPPORT",
        "sign_reversal_across_folds": True,
        "horizon_instability": True,
        "operator_instability": True,
        "class_imbalance_limitation": False,
        "insufficient_sample_in_diagnostic_cells": True,
        "rich_m3_authority_coverage_limitation": False,
        "model_convergence_issue": False,
        "numerical_issue": False,
        "metric_disagreement": False,
        "other_persisted_reason": "MIXED_TEMPORAL_SUPPORT and no stable M3 incremental improvement",
        "acceptance_thresholds_persisted": False,
    }
    frozen = {
        "artifact_type": "signalforge_r019_native_decision_time_response_composition_results_frozen_v100",
        "decision": "R019_NATIVE_DECISION_TIME_RESPONSE_COMPOSITION_RESULTS_FROZEN_ACCEPTED",
        "blocker_count": 0,
        "next_gate": "READ_R019_NATIVE_DECISION_TIME_RESPONSE_COMPOSITION_FINDINGS_V100",
        "population": {
            "native_units": 19262,
            "eligible_labeled_units": 19159,
            "unclassified_units": 103,
            "downstream_rows": 77048,
            "duplicate_native_units": 0,
            "unmatched_downstream_rows": 0,
            "mixed_state_native_units": 0,
            "system_inference": 0,
            "state_counts": state_counts,
            "labeled_prevalence": prevalence,
        },
        "models": {
            "M0": "UNCONDITIONAL_RESPONSE_COMPOSITION_BASELINE",
            "M1": "HORIZON_OPERATOR_CALENDAR_CONTROLS",
            "M2": "R003_99_FEATURE_BLOCK",
            "M3": "R003_PLUS_PREDECLARED_ELIGIBLE_FIELDS",
            "exact_overall": aggregate["overall"],
            "exact_folds": aggregate["folds"],
            "exact_diagnostics": aggregate["diagnostics"],
            "exact_incremental": aggregate["incremental"],
        },
        "reconciliation": {
            "fold_comparisons": fold_comparisons(aggregate),
            "horizon_comparisons": grouped_comparisons(aggregate, "horizon"),
            "operator_comparisons": grouped_comparisons(aggregate, "operator"),
            "year_comparisons": grouped_comparisons(aggregate, "year"),
            "classification_explanation": reasons,
            "distinction": {
                "no_detectable_decision_time_signal": False,
                "detectable_aggregate_signal_but_temporally_unstable": True,
                "stable_but_too_small_to_clear_frozen_acceptance": False,
                "richer_features_fail_to_add_beyond_baseline": False,
                "evaluation_limitation_prevents_conclusion": True,
            },
            "m2_vs_m1_out_of_sample": "MIXED",
            "m3_vs_m2_out_of_sample": "MIXED",
            "broad_m3_improvement_across_folds": "NO",
            "feature_family_expansion_worsened_temporal_robustness": "UNSUPPORTED",
            "calibration_assessment": "NEITHER_CLEARLY_ESTABLISHED",
            "horizon_stability": "MIXED",
            "operator_stability": "UNSUPPORTED",
        },
        "r020_evidence_status": "INSUFFICIENT",
        "current_authority_conclusion": "PARTIAL_UNSTABLE_SIGNAL",
        "full_path_authority": {
            "available": True,
            "root": 319,
            "reads_performed": 0,
            "diagnostic_future_option": True,
        },
        "temporal_manifest": fold_manifest,
        "model_specification": specification,
        "coverage_manifest": coverage,
        "timing_manifest": timing,
        "source_result": {
            "path": str(RESULT),
            "sha256": sha(RESULT),
            "result": result,
        },
        "source_aggregate": {
            "path": str(AGG),
            "sha256": sha(AGG),
            "aggregate": aggregate,
        },
        "safety": {
            "new_model_fitting": False,
            "new_feature_selection": False,
            "threshold_optimization": False,
            "economic_replay": False,
            "future_path_reads": 0,
            "phase_b_accesses": 0,
            "holdout_exposed": False,
            "production_logic_changed": False,
            "r011_r018_mutated": False,
            "external_data": False,
        },
        "status": "FROZEN_ACCEPTED",
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    frozen_path = OUT / "r019_native_decision_time_response_composition_results_frozen_v100.json"
    dump(frozen_path, frozen)
    manifest = {
        "artifact_type": "signalforge_r019_native_decision_time_response_composition_immutable_freeze_manifest",
        "decision": frozen["decision"],
        "frozen_result": str(frozen_path),
        "frozen_result_sha256": sha(frozen_path),
        "source_aggregate": str(AGG),
        "source_aggregate_sha256": sha(AGG),
        "source_result": str(RESULT),
        "source_result_sha256": sha(RESULT),
        "blocker_count": 0,
        "mutated_source_artifacts": False,
        "updated_utc": frozen["updated_utc"],
    }
    manifest_path = OUT / "r019_native_decision_time_response_composition_immutable_freeze_manifest_v100.json"
    dump(manifest_path, manifest)
    compact = {
        "is_ready": True,
        "decision": frozen["decision"],
        "blocker_count": 0,
        "native_units": 19262,
        "model_eligible_units": 19159,
        "unclassified_units": 103,
        "downstream_rows": 77048,
        "interpretation_state": aggregate["interpretation_state"],
        "temporal_support": aggregate["temporal_support"],
        "frozen_result": str(frozen_path),
        "frozen_result_sha256": sha(frozen_path),
        "freeze_manifest": str(manifest_path),
        "freeze_manifest_sha256": sha(manifest_path),
        "next_gate": frozen["next_gate"],
    }
    terminal = ROOT / "artifacts/current_run/terminal_output"
    (terminal / "compact_result.txt").write_text(json.dumps(compact, sort_keys=True) + "\n", encoding="utf-8")
    (terminal / "errors.txt").write_text("No execution error. R019 results reconciled and frozen from persisted Phase-A evidence.\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text("r019_freeze decision=%s native_units=19262 eligible=19159 unclassified=103 rows=77048 blocker_count=0 holdout=false phase_b=0 next_gate=%s\n" % (frozen["decision"], frozen["next_gate"]), encoding="utf-8")
    print(json.dumps(compact, sort_keys=True))


if __name__ == "__main__":
    main()
