
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.393"

V1392_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1333_date_ordered_two_file_stream_adapter_build_v1392/"
    "forecast_v1333_date_ordered_two_file_stream_adapter_build_v1392.json"
)
V1392_EPHEMERAL_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1333_date_ordered_two_file_stream_adapter_build_v1392/"
    "run_expanding_walk_forward_physical_forecast_calibration_"
    "logical_two_file_v1392_ephemeral.py"
)
V1392_SYNTHETIC_EVIDENCE_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1333_date_ordered_two_file_stream_adapter_build_v1392/"
    "logical_combined_calibration_panel_v1392_v1332_compat_evidence.json"
)

V1388_MANIFEST_REL = Path(
    "artifacts/current_run/"
    "04_forecast_logical_combined_panel_sparse_target_reconciliation_v1388/"
    "logical_combined_calibration_panel_manifest_v1388.json"
)

FROZEN_V1333_REL = Path(
    "tools/workflow/forecasting/"
    "run_expanding_walk_forward_physical_forecast_calibration_v1333.py"
)
EXPECTED_V1333_SHA = (
    "67c320446a775b6e6edc97e3a948898ad81a95edc16df3ffbb67bc0525c719f9"
)

CALIBRATION_OUT_REL = Path(
    "artifacts/current_run/"
    "04_expanding_walk_forward_physical_forecast_calibration_logical_panel_v1393"
)
CALIBRATION_RESULT_NAME = (
    "expanding_walk_forward_physical_forecast_calibration_v1333.json"
)
DAILY_METRICS_NAME = (
    "physical_forecast_walk_forward_daily_metrics_v1333.csv"
)

CONTROL_OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1333_logical_two_file_calibration_execution_v1393"
)

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0

EXPECTED_COORDINATES = [
    "atm_iv_change",
    "skew_25delta_iv_change",
    "atm_term_slope_change",
]
EXPECTED_HORIZONS = [5, 10, 20, 40, 60]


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
        "exists": path.exists(),
        "size_bytes": path.stat().st_size if path.exists() else None,
        "sha256": sha256_file(path) if path.exists() else None,
        "mtime_ns": path.stat().st_mtime_ns if path.exists() else None,
    }


def free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024 ** 3)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1392_path = repo / V1392_REL
    ephemeral = repo / V1392_EPHEMERAL_REL
    synthetic_evidence = repo / V1392_SYNTHETIC_EVIDENCE_REL
    manifest_path = repo / V1388_MANIFEST_REL
    frozen_v1333 = repo / FROZEN_V1333_REL

    calibration_out = repo / CALIBRATION_OUT_REL
    control_out = repo / CONTROL_OUT_REL
    control_out.mkdir(parents=True, exist_ok=True)

    for label, path in (
        ("v1392 adapter evidence", v1392_path),
        ("v1392 ephemeral adapter", ephemeral),
        ("v1392 synthetic evidence", synthetic_evidence),
        ("v1388 logical manifest", manifest_path),
        ("frozen v1333 producer", frozen_v1333),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1392 = read_json(v1392_path)
    manifest = read_json(manifest_path)
    synthetic = read_json(synthetic_evidence)

    if v1392.get("is_ready") is not True:
        raise RuntimeError("v1392 adapter is not ready")

    if v1392.get("decision") != (
        "V1333_EPHEMERAL_DATE_ORDERED_TWO_FILE_STREAM_ADAPTER_READY"
    ):
        raise RuntimeError("v1392 adapter decision mismatch")

    if v1392.get("next_gate") != (
        "RUN_V1333_LOGICAL_TWO_FILE_EXPANDING_WALK_FORWARD_CALIBRATION"
    ):
        raise RuntimeError("v1392 next gate mismatch")

    if v1392.get("calibration_execution") is not False:
        raise RuntimeError("v1392 unexpectedly reports calibration execution")

    if v1392.get("adapter_contract", {}).get(
        "read_mode"
    ) != "DATE_ORDERED_TWO_FILE_MERGE":
        raise RuntimeError("v1392 read mode mismatch")

    if sha256_file(frozen_v1333) != EXPECTED_V1333_SHA:
        raise RuntimeError("frozen v1333 SHA mismatch")

    if manifest.get("status") != "READY":
        raise RuntimeError("logical panel manifest is not READY")

    if manifest.get("storage_mode") != "TWO_FILE_LOGICAL_UNION_NO_COPY":
        raise RuntimeError("logical panel storage mode mismatch")

    components = manifest.get("components_in_order") or []

    if len(components) != 2:
        raise RuntimeError("logical panel component count is not 2")

    if synthetic.get("is_ready") is not True:
        raise RuntimeError("synthetic v1332-compatible evidence not ready")

    if synthetic.get("decision") != (
        "PHYSICAL_FORECAST_CALIBRATION_PANEL_CHRONOLOGY_AND_COVERAGE_BOUND"
    ):
        raise RuntimeError("synthetic evidence decision mismatch")

    if Path(synthetic["calibration_panel"]).resolve() != manifest_path.resolve():
        raise RuntimeError("synthetic evidence does not point to logical manifest")

    if synthetic.get("calibration_panel_sha256") != sha256_file(manifest_path):
        raise RuntimeError("synthetic evidence manifest SHA mismatch")

    # Do not silently overwrite a prior calibration attempt.
    if calibration_out.exists() and any(calibration_out.iterdir()):
        raise RuntimeError(
            f"v1393 calibration output root already exists and is nonempty: "
            f"{calibration_out}"
        )

    free_before = free_gib(repo)
    post_reserve = free_before - RESERVE_GIB

    if post_reserve < HARD_FLOOR_GIB:
        raise RuntimeError(
            f"disk governance failed before calibration: "
            f"free={free_before:.3f} GiB, "
            f"post_reserve={post_reserve:.3f} GiB, "
            f"hard_floor={HARD_FLOOR_GIB:.3f} GiB"
        )

    frozen_before = snapshot(frozen_v1333)
    manifest_before = snapshot(manifest_path)
    ephemeral_before = snapshot(ephemeral)
    synthetic_before = snapshot(synthetic_evidence)

    component_before = []
    for rec in components:
        path = Path(rec["path"]).resolve()
        if not path.is_file():
            raise RuntimeError(f"logical component missing: {path}")
        snap = snapshot(path)
        if rec.get("sha256") and snap["sha256"] != rec["sha256"]:
            raise RuntimeError(f"logical component SHA mismatch: {path}")
        component_before.append((path, snap))

    invocation = [
        sys.executable,
        "-u",
        str(ephemeral),
        "--repo",
        str(repo),
    ]

    preflight = {
        "artifact_type":
            "signalforge_v1333_logical_two_file_calibration_execution_preflight",
        "runtime_version": VERSION,
        "is_ready": True,
        "decision":
            "V1333_LOGICAL_TWO_FILE_CALIBRATION_EXECUTION_READY",
        "adapter": str(ephemeral),
        "adapter_sha256": ephemeral_before["sha256"],
        "logical_manifest": str(manifest_path),
        "logical_manifest_sha256": manifest_before["sha256"],
        "component_snapshots": [
            {"path": str(path), **snap}
            for path, snap in component_before
        ],
        "frozen_v1333": str(frozen_v1333),
        "frozen_v1333_sha256": frozen_before["sha256"],
        "synthetic_evidence": str(synthetic_evidence),
        "synthetic_evidence_sha256": synthetic_before["sha256"],
        "calibration_output_root": str(calibration_out),
        "invocation": invocation,
        "disk_free_gib": free_before,
        "reserve_gib": RESERVE_GIB,
        "post_reserve_free_gib": post_reserve,
        "hard_floor_gib": HARD_FLOOR_GIB,
        "oos_acceptance_authorized": False,
        "workflow_mutation": False,
    }

    preflight_path = (
        control_out
        / "v1333_logical_two_file_calibration_execution_preflight_v1393.json"
    )
    write_json(preflight_path, preflight)

    print(
        "--- v1333 logical two-file expanding walk-forward calibration "
        "v1.0.393 preflight ---"
    )
    print("is_ready:                         True")
    print("decision:                         V1333_LOGICAL_TWO_FILE_CALIBRATION_EXECUTION_READY")
    print("logical_read_mode:                DATE_ORDERED_TWO_FILE_MERGE")
    print(f"logical_component_count:          {len(components)}")
    print(f"disk_free_gib:                    {free_before:.3f}")
    print(f"post_reserve_free_gib:            {post_reserve:.3f}")
    print(f"calibration_output_root:          {calibration_out}")
    print("oos_acceptance_authorized:        False")
    print("workflow_mutation:                False")
    print(f"preflight_evidence:               {preflight_path}")
    print()

    proc = subprocess.run(
        invocation,
        cwd=str(repo),
        text=True,
        capture_output=True,
    )

    stdout_path = control_out / "calibration_stdout_v1393.txt"
    stderr_path = control_out / "calibration_stderr_v1393.txt"

    stdout_path.write_text(proc.stdout, encoding="utf-8")
    stderr_path.write_text(proc.stderr, encoding="utf-8")

    frozen_after = snapshot(frozen_v1333)
    manifest_after = snapshot(manifest_path)
    ephemeral_after = snapshot(ephemeral)
    synthetic_after = snapshot(synthetic_evidence)

    component_after = [
        (path, snapshot(path))
        for path, _ in component_before
    ]

    immutable_blockers = []

    if frozen_before != frozen_after:
        immutable_blockers.append("frozen_v1333_changed")
    if manifest_before != manifest_after:
        immutable_blockers.append("logical_manifest_changed")
    if ephemeral_before != ephemeral_after:
        immutable_blockers.append("ephemeral_adapter_changed")
    if synthetic_before != synthetic_after:
        immutable_blockers.append("synthetic_evidence_changed")

    for (
        (before_path, before_snap),
        (after_path, after_snap),
    ) in zip(component_before, component_after):
        if before_path != after_path or before_snap != after_snap:
            immutable_blockers.append(
                f"logical_component_changed:{before_path}"
            )

    if proc.returncode != 0:
        result = {
            "artifact_type":
                "signalforge_v1333_logical_two_file_calibration_execution",
            "runtime_version": VERSION,
            "is_ready": False,
            "decision":
                "V1333_LOGICAL_TWO_FILE_CALIBRATION_EXECUTION_BLOCKED",
            "returncode": proc.returncode,
            "stdout": str(stdout_path),
            "stderr": str(stderr_path),
            "immutable_input_blockers": immutable_blockers,
            "blocker_count": 1 + len(immutable_blockers),
            "blockers": [
                "ephemeral_calibrator_nonzero_exit",
                *immutable_blockers,
            ],
            "oos_acceptance_authorized": False,
            "workflow_mutation": False,
            "next_gate":
                "RECONCILE_ONLY_REPORTED_V1393_EXECUTION_BLOCKER",
        }

        result_path = (
            control_out
            / "forecast_v1333_logical_two_file_calibration_execution_v1393.json"
        )
        write_json(result_path, result)

        print(
            "--- v1333 logical two-file expanding walk-forward calibration "
            "v1.0.393 result ---"
        )
        print("is_ready:                         False")
        print("decision:                         V1333_LOGICAL_TWO_FILE_CALIBRATION_EXECUTION_BLOCKED")
        print(f"returncode:                       {proc.returncode}")
        print(f"immutable_input_blockers:         {immutable_blockers}")
        print(f"stdout:                           {stdout_path}")
        print(f"stderr:                           {stderr_path}")
        print(f"evidence:                          {result_path}")
        return 1

    result_path_from_calibrator = calibration_out / CALIBRATION_RESULT_NAME
    daily_metrics_path = calibration_out / DAILY_METRICS_NAME

    blockers = list(immutable_blockers)

    if not result_path_from_calibrator.is_file():
        blockers.append("calibration_result_json_missing")

    if not daily_metrics_path.is_file():
        blockers.append("daily_oos_metrics_csv_missing")

    calibration_result = (
        read_json(result_path_from_calibrator)
        if result_path_from_calibrator.is_file()
        else {}
    )

    if calibration_result.get("is_ready") is not True:
        blockers.append("calibrator_result_not_ready")

    if calibration_result.get("decision") != (
        "EXPANDING_WALK_FORWARD_PHYSICAL_FORECAST_CALIBRATION_MATERIALIZED"
    ):
        blockers.append("calibrator_decision_not_materialized")

    if calibration_result.get("blocker_count") != 0:
        blockers.append("calibrator_result_has_blockers")

    source_evidence = calibration_result.get("source_evidence")
    if source_evidence:
        if Path(source_evidence).resolve() != synthetic_evidence.resolve():
            blockers.append("calibrator_source_evidence_mismatch")

    source_panel = calibration_result.get("source_panel")
    if source_panel:
        if Path(source_panel).resolve() != manifest_path.resolve():
            blockers.append("calibrator_source_panel_mismatch")

    source_panel_sha = calibration_result.get("source_panel_sha256")
    if source_panel_sha and source_panel_sha != manifest_after["sha256"]:
        blockers.append("calibrator_source_panel_sha_mismatch")

    model_contract = calibration_result.get("model_contract") or {}

    if model_contract.get("coordinates") != EXPECTED_COORDINATES:
        blockers.append("calibrator_coordinate_contract_mismatch")

    if model_contract.get("horizons") != EXPECTED_HORIZONS:
        blockers.append("calibrator_horizon_contract_mismatch")

    free_after = free_gib(repo)

    if free_after < HARD_FLOOR_GIB:
        blockers.append(
            f"disk_below_hard_floor_after_calibration:{free_after:.3f}"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v1333_logical_two_file_calibration_execution",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1333_LOGICAL_TWO_FILE_EXPANDING_WALK_FORWARD_CALIBRATION_MATERIALIZED"
            if ready
            else "V1333_LOGICAL_TWO_FILE_CALIBRATION_POSTVALIDATION_BLOCKED"
        ),
        "adapter": str(ephemeral),
        "adapter_sha256": ephemeral_after["sha256"],
        "logical_manifest": str(manifest_path),
        "logical_manifest_sha256": manifest_after["sha256"],
        "calibration_output_root": str(calibration_out),
        "calibrator_result": str(result_path_from_calibrator),
        "calibrator_result_sha256": (
            sha256_file(result_path_from_calibrator)
            if result_path_from_calibrator.is_file()
            else None
        ),
        "daily_oos_metrics": str(daily_metrics_path),
        "daily_oos_metrics_sha256": (
            sha256_file(daily_metrics_path)
            if daily_metrics_path.is_file()
            else None
        ),
        "daily_oos_metrics_bytes": (
            daily_metrics_path.stat().st_size
            if daily_metrics_path.is_file()
            else None
        ),
        "calibrator_result_is_ready":
            calibration_result.get("is_ready"),
        "calibrator_result_decision":
            calibration_result.get("decision"),
        "calibrator_result_blocker_count":
            calibration_result.get("blocker_count"),
        "model_contract":
            model_contract,
        "oos_summary":
            calibration_result.get("oos_summary"),
        "disk_free_before_gib": free_before,
        "disk_free_after_gib": free_after,
        "frozen_v1333_unchanged": frozen_before == frozen_after,
        "logical_manifest_unchanged": manifest_before == manifest_after,
        "ephemeral_adapter_unchanged": ephemeral_before == ephemeral_after,
        "synthetic_evidence_unchanged": synthetic_before == synthetic_after,
        "logical_components_unchanged": all(
            before_snap == after_snap
            for (_, before_snap), (_, after_snap)
            in zip(component_before, component_after)
        ),
        "calibration_execution": True,
        "model_fitting": True,
        "oos_acceptance_authorized": False,
        "oos_interpretation_status":
            "MATERIALIZED_PREVIEW_ONLY_NOT_YET_ACCEPTED",
        "historical_forecast_replay": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "VALIDATE_AND_INTERPRET_CORRECTED_V1333_OOS_CALIBRATION_EVIDENCE"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1393_POSTVALIDATION_BLOCKERS"
        ),
        "stdout": str(stdout_path),
        "stderr": str(stderr_path),
    }

    result_path = (
        control_out
        / "forecast_v1333_logical_two_file_calibration_execution_v1393.json"
    )
    write_json(result_path, result)

    print()
    print(
        "--- v1333 logical two-file expanding walk-forward calibration "
        "v1.0.393 result ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"calibrator_result_is_ready:       {result['calibrator_result_is_ready']}")
    print(f"calibrator_result_decision:       {result['calibrator_result_decision']}")
    print(f"calibrator_result_blocker_count:  {result['calibrator_result_blocker_count']}")
    print(f"daily_oos_metrics_bytes:          {result['daily_oos_metrics_bytes']}")
    print(f"frozen_v1333_unchanged:           {result['frozen_v1333_unchanged']}")
    print(f"logical_manifest_unchanged:       {result['logical_manifest_unchanged']}")
    print(f"ephemeral_adapter_unchanged:      {result['ephemeral_adapter_unchanged']}")
    print(f"synthetic_evidence_unchanged:     {result['synthetic_evidence_unchanged']}")
    print(f"logical_components_unchanged:     {result['logical_components_unchanged']}")
    print(f"disk_free_after_gib:              {free_after:.3f}")
    print("calibration_execution:            True")
    print("model_fitting:                    True")
    print("oos_acceptance_authorized:        False")
    print("oos_interpretation_status:        MATERIALIZED_PREVIEW_ONLY_NOT_YET_ACCEPTED")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                         {result['next_gate']}")
    print(f"calibrator_result:                {result_path_from_calibrator}")
    print(f"daily_oos_metrics:                {daily_metrics_path}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
