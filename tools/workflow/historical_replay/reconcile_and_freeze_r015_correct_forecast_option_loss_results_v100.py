from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "artifacts/current_run/380_materialize_r015_final_aggregate_from_complete_checkpoints_v100"
OUT = ROOT / "artifacts/current_run/381_reconcile_and_freeze_r015_correct_forecast_option_loss_results_v100"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def file_sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    result_path = SOURCE / "r015_correct_forecast_option_loss_decomposition_full_phase_a_result_v100.json"
    result = read(result_path)
    if result["decision"] != "R015_CORRECT_FORECAST_OPTION_LOSS_DECOMPOSITION_FULL_PHASE_A_COMPLETE_ACCEPTED" or result["blocker_count"] != 0:
        raise RuntimeError("R015 materialized result is not accepted and clean")
    if result["execution_preservation"]["complete_after"] != 3144:
        raise RuntimeError("R015 completion count is not 3144")
    if result["execution_preservation"]["q1"] != 16656 or result["execution_preservation"]["q2"] != 60392 or result["execution_preservation"]["q3"] != 12396:
        raise RuntimeError("R015 reference populations do not reconcile")

    OUT.mkdir(parents=True, exist_ok=True)
    report_names = [
        "r015_q2_failure_category_report_v100.json",
        "r015_construction_alignment_report_v100.json",
        "r015_favorable_move_report_v100.json",
        "r015_mfe_mae_excursion_report_v100.json",
        "r015_terminal_giveback_report_v100.json",
        "r015_dte_report_v100.json",
        "r015_structural_geometry_report_v100.json",
        "r015_operator_report_v100.json",
        "r015_horizon_report_v100.json",
        "r015_q1_q2_comparison_v100.json",
        "r015_q3_reference_comparison_v100.json",
        "r015_loss_contribution_report_v100.json",
        "r015_temporal_stability_report_v100.json",
        "r015_optional_authority_coverage_v100.json",
    ]
    copied = {}
    for name in report_names:
        source = SOURCE / name
        target = OUT / name
        shutil.copyfile(source, target)
        copied[name] = {"path": str(target), "sha256": file_sha(target)}

    findings = {
        "decision": "R015_CORRECT_FORECAST_OPTION_LOSS_RESULTS_FROZEN_ACCEPTED",
        "classification": "MIXED_Q2_FAILURE_MECHANISMS",
        "classification_evidence": {
            "construction_not_aligned": {"count": 54288, "share_of_q2": 0.8989270102000265, "gross_option_pnl": -5812348.0},
            "alignment_unsupported": {"count": 6104, "share_of_q2": 0.1010729897999735, "gross_option_pnl": -404452.0},
            "q2_no_positive_excursion": {"count": 41992, "share_of_q2": 0.6952576493575275, "gross_option_pnl": -4809624.0},
            "q2_positive_excursion_final_loss": {"count": 17988, "share_of_q2": 0.2977874552914293, "gross_option_pnl": -1407176.0},
            "larger_move_bands": ["2_TO_4_PCT", "GT_4_PCT"],
            "dte": "UNSUPPORTED",
            "temporal_support": "MIXED_TEMPORAL_SUPPORT",
        },
        "descriptive_conclusion": "Q2 losses are supported by more than one persisted mechanism: construction alignment is unavailable as a directional match for all Q2 rows, most Q2 rows never show positive option excursion, and a substantial minority shows positive excursion before terminal loss.",
        "causal_inference": "NONE",
        "execution": result["execution_preservation"],
        "determinism": result["determinism"],
        "authority": result["authority"],
        "safety": result["safety"],
        "report_artifacts": copied,
    }
    findings_path = OUT / "r015_correct_forecast_option_loss_results_frozen_v100.json"
    findings_path.write_text(json.dumps(findings, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")

    combined = {
        "r011": "relative calibration improvements but negative absolute economics",
        "r012": "no stable positive score/expectancy/depth bucket",
        "r013": "no supported positive structural cohort",
        "r014": "mixed upstream signal and option monetization failure",
        "r015": "mixed correct-Forecast option-loss mechanisms: construction alignment limitation, no positive excursion, and positive excursion followed by terminal loss",
        "ruled_out": ["single-mechanism explanation for all Q2 losses", "a supported positive structural cohort", "a stable positive score/expectancy/depth bucket"],
        "untested_or_unsupported": ["DTE attribution", "exact legs/strikes/expirations", "Greeks", "causal exit-failure attribution", "Phase B"],
        "interpretation_only": True,
    }
    combined_path = OUT / "r015_combined_r011_r015_evidence_summary_v100.json"
    combined_path.write_text(json.dumps(combined, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    limitations = {
        "classification": "MIXED_Q2_FAILURE_MECHANISMS",
        "limitations": ["construction descriptors are partial", "DTE is unsupported", "exact legs/strikes/expirations are unsupported", "MFE/MAE are partial authority from R013", "no causal inference", "no final holdout economics", "no Phase B access"],
        "no_new_modeling": True,
        "no_new_threshold": True,
        "no_production_change": True,
    }
    limitations_path = OUT / "r015_limitations_v100.json"
    limitations_path.write_text(json.dumps(limitations, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    freeze_files = {
        "findings": {"path": str(findings_path), "sha256": file_sha(findings_path)},
        "combined_summary": {"path": str(combined_path), "sha256": file_sha(combined_path)},
        "limitations": {"path": str(limitations_path), "sha256": file_sha(limitations_path)},
        "materialized_result": {"path": str(result_path), "sha256": file_sha(result_path)},
        "complete_checkpoint_inventory_sha256": result["provenance"]["complete_checkpoint_inventory_sha256"],
    }
    manifest = {
        "decision": "R015_CORRECT_FORECAST_OPTION_LOSS_RESULTS_FROZEN_ACCEPTED",
        "classification": "MIXED_Q2_FAILURE_MECHANISMS",
        "source_materialization_sha256": file_sha(result_path),
        "freeze_files": freeze_files,
        "complete_units": 3144,
        "q1_rows": 16656,
        "q2_rows": 60392,
        "q3_rows": 12396,
        "economic_reruns": 0,
        "phase_b_accessed": False,
        "holdout_exposed": False,
        "production_logic_changed": False,
        "blocker_count": 0,
    }
    manifest_path = OUT / "r015_correct_forecast_option_loss_results_immutable_freeze_manifest_v100.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"decision": manifest["decision"], "classification": manifest["classification"], "blocker_count": 0, "freeze_manifest": str(manifest_path), "freeze_manifest_sha256": file_sha(manifest_path)}, sort_keys=True))


if __name__ == "__main__":
    main()
