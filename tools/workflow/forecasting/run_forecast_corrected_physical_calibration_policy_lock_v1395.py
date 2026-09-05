
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.395"

V1394_EVIDENCE_REL = Path(
    "artifacts/current_run/"
    "04_forecast_corrected_v1333_oos_calibration_validation_v1394/"
    "forecast_corrected_v1333_oos_calibration_validation_v1394.json"
)
V1394_POLICY_REL = Path(
    "artifacts/current_run/"
    "04_forecast_corrected_v1333_oos_calibration_validation_v1394/"
    "corrected_physical_forecast_calibration_cell_policy_v1394.json"
)
V1393_CONTROL_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1333_logical_two_file_calibration_execution_v1393/"
    "forecast_v1333_logical_two_file_calibration_execution_v1393.json"
)
V1393_CALIBRATOR_REL = Path(
    "artifacts/current_run/"
    "04_expanding_walk_forward_physical_forecast_calibration_logical_panel_v1393/"
    "expanding_walk_forward_physical_forecast_calibration_v1333.json"
)
V1388_MANIFEST_REL = Path(
    "artifacts/current_run/"
    "04_forecast_logical_combined_panel_sparse_target_reconciliation_v1388/"
    "logical_combined_calibration_panel_manifest_v1388.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_corrected_physical_calibration_policy_lock_v1395"
)

COORDINATES = (
    "atm_iv_change",
    "skew_25delta_iv_change",
    "atm_term_slope_change",
)
HORIZONS = (5, 10, 20, 40, 60)

EXPECTED_SELECTOR_METRIC = "aggregate_oos_rmse"
EXPECTED_SELECTED_POLICY = "ZERO_CHANGE_FALLBACK"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot(path: Path) -> dict[str, Any]:
    return {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
        "mtime_ns": path.stat().st_mtime_ns,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    evidence_path = repo / V1394_EVIDENCE_REL
    policy_path = repo / V1394_POLICY_REL
    execution_path = repo / V1393_CONTROL_REL
    calibrator_path = repo / V1393_CALIBRATOR_REL
    manifest_path = repo / V1388_MANIFEST_REL

    for label, path in (
        ("v1394 evidence", evidence_path),
        ("v1394 cell policy", policy_path),
        ("v1393 execution evidence", execution_path),
        ("v1393 calibrator result", calibrator_path),
        ("v1388 logical panel manifest", manifest_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    evidence = read_json(evidence_path)
    policy = read_json(policy_path)
    execution = read_json(execution_path)
    calibrator = read_json(calibrator_path)
    manifest = read_json(manifest_path)

    blockers = []

    if evidence.get("is_ready") is not True:
        blockers.append("v1394_evidence_not_ready")
    if evidence.get("decision") != (
        "CORRECTED_V1333_OOS_CALIBRATION_15_CELL_POLICY_VALIDATED"
    ):
        blockers.append("v1394_decision_mismatch")
    if evidence.get("blocker_count") != 0:
        blockers.append("v1394_has_blockers")
    if evidence.get("cell_count") != 15:
        blockers.append("v1394_cell_count_not_15")
    if evidence.get("calibrated_model_cell_count") != 0:
        blockers.append("v1394_calibrated_model_cell_count_not_0")
    if evidence.get("zero_change_fallback_cell_count") != 15:
        blockers.append("v1394_zero_fallback_cell_count_not_15")
    if evidence.get("threshold_search") is not False:
        blockers.append("v1394_threshold_search_not_false")
    if evidence.get("post_hoc_tuning") is not False:
        blockers.append("v1394_post_hoc_tuning_not_false")
    if evidence.get("model_refit") is not False:
        blockers.append("v1394_model_refit_not_false")

    selector = policy.get("selector") or {}

    if selector.get("metric") != EXPECTED_SELECTOR_METRIC:
        blockers.append("selector_metric_mismatch")
    if selector.get("tie_policy") != "ZERO_CHANGE_FALLBACK":
        blockers.append("selector_tie_policy_mismatch")
    if selector.get("threshold_search") is not False:
        blockers.append("selector_threshold_search_not_false")
    if selector.get("post_hoc_tuning") is not False:
        blockers.append("selector_post_hoc_tuning_not_false")

    cells = policy.get("cells") or []

    if len(cells) != 15:
        blockers.append(f"policy_cell_count_not_15:{len(cells)}")

    expected_keys = {
        (coordinate, horizon)
        for coordinate in COORDINATES
        for horizon in HORIZONS
    }

    observed_keys = set()
    locked_map = {}

    for rec in cells:
        coordinate = rec.get("coordinate")
        horizon = rec.get("horizon")
        selected = rec.get("selected_policy")
        metric = rec.get("selector_metric")

        key = (coordinate, horizon)

        if key in observed_keys:
            blockers.append(
                f"duplicate_policy_cell:{coordinate}|{horizon}"
            )

        observed_keys.add(key)

        if key not in expected_keys:
            blockers.append(
                f"unexpected_policy_cell:{coordinate}|{horizon}"
            )

        if selected != EXPECTED_SELECTED_POLICY:
            blockers.append(
                f"nonzero_fallback_policy:{coordinate}|{horizon}|{selected}"
            )

        if metric != EXPECTED_SELECTOR_METRIC:
            blockers.append(
                f"cell_selector_metric_mismatch:{coordinate}|{horizon}"
            )

        improvement = rec.get("rmse_improvement_fraction_vs_zero")
        if improvement is None:
            blockers.append(
                f"cell_rmse_improvement_missing:{coordinate}|{horizon}"
            )
        else:
            try:
                improvement_f = float(improvement)
            except (TypeError, ValueError):
                blockers.append(
                    f"cell_rmse_improvement_non_numeric:{coordinate}|{horizon}"
                )
                improvement_f = None

            if improvement_f is not None and improvement_f >= 0:
                blockers.append(
                    f"zero_fallback_cell_not_strictly_worse:"
                    f"{coordinate}|{horizon}|{improvement_f}"
                )

        locked_map.setdefault(coordinate, {})[str(horizon)] = {
            "selected_policy": selected,
            "rmse_improvement_fraction_vs_zero":
                rec.get("rmse_improvement_fraction_vs_zero"),
            "n": rec.get("n"),
            "first_oos_date": rec.get("first_oos_date"),
            "last_oos_date": rec.get("last_oos_date"),
        }

    if observed_keys != expected_keys:
        missing = sorted(expected_keys - observed_keys)
        extra = sorted(observed_keys - expected_keys)

        if missing:
            blockers.append(
                "missing_policy_cells:"
                + ",".join(f"{c}|{h}" for c, h in missing)
            )
        if extra:
            blockers.append(
                "extra_policy_cells:"
                + ",".join(f"{c}|{h}" for c, h in extra)
            )

    if execution.get("is_ready") is not True:
        blockers.append("v1393_execution_not_ready")
    if execution.get("decision") != (
        "V1333_LOGICAL_TWO_FILE_EXPANDING_WALK_FORWARD_CALIBRATION_MATERIALIZED"
    ):
        blockers.append("v1393_execution_decision_mismatch")
    if execution.get("oos_acceptance_authorized") is not False:
        blockers.append("v1393_oos_acceptance_unexpectedly_authorized")

    if calibrator.get("is_ready") is not True:
        blockers.append("v1393_calibrator_not_ready")
    if calibrator.get("blocker_count") != 0:
        blockers.append("v1393_calibrator_has_blockers")

    if manifest.get("status") != "READY":
        blockers.append("logical_panel_manifest_not_ready")

    source_snapshots = {
        "v1394_evidence": snapshot(evidence_path),
        "v1394_policy": snapshot(policy_path),
        "v1393_execution": snapshot(execution_path),
        "v1393_calibrator": snapshot(calibrator_path),
        "v1388_logical_manifest": snapshot(manifest_path),
    }

    ready = not blockers

    lock = {
        "artifact_type":
            "signalforge_corrected_physical_forecast_calibration_policy_lock",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "CORRECTED_PHYSICAL_FORECAST_CALIBRATION_15_CELL_POLICY_LOCKED"
            if ready
            else "CORRECTED_PHYSICAL_FORECAST_CALIBRATION_POLICY_LOCK_BLOCKED"
        ),
        "status":
            "LOCKED_ACCEPTED" if ready else "BLOCKED",
        "policy_basis": {
            "selector_metric":
                EXPECTED_SELECTOR_METRIC,
            "selector_rule":
                "CALIBRATED_MODEL iff aggregate OOS RMSE(calibrated) "
                "< aggregate OOS RMSE(zero-change); otherwise "
                "ZERO_CHANGE_FALLBACK",
            "tie_policy":
                "ZERO_CHANGE_FALLBACK",
            "threshold_search":
                False,
            "post_hoc_tuning":
                False,
            "model_refit":
                False,
        },
        "result_summary": {
            "cell_count":
                15,
            "calibrated_model_cell_count":
                0,
            "zero_change_fallback_cell_count":
                15,
            "live_physical_calibration_behavior":
                "ZERO_CHANGE_FOR_ALL_15_CELLS",
        },
        "locked_cell_map":
            locked_map,
        "source_snapshots":
            source_snapshots,
        "governance": {
            "reopen_or_retune_due_to_0_of_15_result":
                False,
            "cell_specific_threshold_changes":
                False,
            "post_hoc_feature_changes":
                False,
            "post_hoc_ridge_alpha_changes":
                False,
            "historical_refit_before_current_date_application":
                False,
            "policy_may_change_only_under_new_prespecified_forecast_version":
                True,
        },
        "forecast_output_application":
            False,
        "current_date_forecast_mutation":
            False,
        "workflow_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "BIND_2026_08_27_CURRENT_FORECAST_PHYSICAL_POLICY_APPLICATION"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1395_LOCK_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    lock_path = (
        out_dir
        / "corrected_physical_forecast_calibration_policy_lock_v1395.json"
    )
    write_json(lock_path, lock)

    summary = {
        "artifact_type":
            "signalforge_forecast_corrected_physical_calibration_policy_lock_summary",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            lock["decision"],
        "lock":
            str(lock_path),
        "lock_sha256":
            sha256_file(lock_path),
        "calibrated_model_cell_count":
            0,
        "zero_change_fallback_cell_count":
            15,
        "current_date_forecast_mutation":
            False,
        "workflow_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate":
            lock["next_gate"],
    }

    summary_path = (
        out_dir
        / "forecast_corrected_physical_calibration_policy_lock_v1395.json"
    )
    write_json(summary_path, summary)

    print(
        "--- Forecast corrected physical calibration policy lock "
        "v1.0.395 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {lock['decision']}")
    print("selector_metric:                  aggregate_oos_rmse")
    print("threshold_search:                 False")
    print("post_hoc_tuning:                  False")
    print("model_refit:                      False")
    print("cell_count:                       15")
    print("calibrated_model_cell_count:      0")
    print("zero_change_fallback_cell_count:  15")
    print(
        "live_physical_calibration_behavior:"
        "ZERO_CHANGE_FOR_ALL_15_CELLS"
    )
    print("reopen_due_to_0_of_15:            False")
    print("forecast_output_application:      False")
    print("current_date_forecast_mutation:   False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"lock:                              {lock_path}")
    print(f"lock_sha256:                       {sha256_file(lock_path)}")
    print(f"next_gate:                         {lock['next_gate']}")
    print(f"evidence:                          {summary_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
