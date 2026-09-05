
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.399"

V1398_REL = Path(
    "artifacts/current_run/"
    "04_forecast_2026_08_27_physical_output_sidecar_validation_v1398/"
    "forecast_2026_08_27_physical_output_sidecar_validation_v1398.json"
)
V1398_JOIN_REL = Path(
    "artifacts/current_run/"
    "04_forecast_2026_08_27_physical_output_sidecar_validation_v1398/"
    "forecast_2026_08_27_physical_output_join_manifest_v1398.json"
)
V1397_REL = Path(
    "artifacts/current_run/"
    "04_forecast_2026_08_27_zero_change_physical_output_derivative_v1397/"
    "forecast_2026_08_27_zero_change_physical_output_derivative_v1397.json"
)
V1395_LOCK_REL = Path(
    "artifacts/current_run/"
    "04_forecast_corrected_physical_calibration_policy_lock_v1395/"
    "corrected_physical_forecast_calibration_policy_lock_v1395.json"
)
V1394_REL = Path(
    "artifacts/current_run/"
    "04_forecast_corrected_v1333_oos_calibration_validation_v1394/"
    "forecast_corrected_v1333_oos_calibration_validation_v1394.json"
)
V1393_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1333_logical_two_file_calibration_execution_v1393/"
    "forecast_v1333_logical_two_file_calibration_execution_v1393.json"
)

WORKFLOW_DIR_REL = Path("workflow/current")

WORKFLOW_FILES = (
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
)

CLOSURE_DOC_NAME = "FORECAST_PHYSICAL_CALIBRATION_CLOSURE.md"
CLOSURE_JSON_KEY = "forecast_physical_calibration_closure_v1399"

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_physical_calibration_workflow_closure_v1399"
)

MARKER_BEGIN = "<!-- SIGNALFORGE_FORECAST_PHYSICAL_CALIBRATION_V1399_BEGIN -->"
MARKER_END = "<!-- SIGNALFORGE_FORECAST_PHYSICAL_CALIBRATION_V1399_END -->"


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


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def closure_payload(
    *,
    v1398_path: Path,
    v1398_join_path: Path,
    v1397_path: Path,
    v1395_lock_path: Path,
    v1394_path: Path,
    v1393_path: Path,
) -> dict[str, Any]:
    return {
        "status": "COMPLETE_ACCEPTED",
        "closed_sublayer": "physical_calibration",
        "forecast_overall_status": "ACTIVE_UPDATE",
        "downstream_advance_authorized": False,
        "decision":
            "FORECAST_PHYSICAL_CALIBRATION_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED",
        "decision_date": "2026-08-27",
        "calibration_policy": {
            "selector_metric": "aggregate_oos_rmse",
            "calibrated_model_cell_count": 0,
            "zero_change_fallback_cell_count": 15,
            "live_behavior": "ZERO_CHANGE_FOR_ALL_15_CELLS",
            "threshold_search": False,
            "post_hoc_tuning": False,
            "model_refit": False,
        },
        "current_date_physical_output": {
            "mode": "ADDITIVE_SEPARATE_PHYSICAL_OUTPUT_SURFACE",
            "source_forecast_mutation": False,
            "sidecar_join_key": [
                "symbol",
                "decision_date",
                "horizon_days",
            ],
            "rows": 965,
            "symbols": 193,
            "horizons": [5, 10, 20, 40, 60],
            "matched_join_keys": 965,
            "missing_join_keys": 0,
            "extra_join_keys": 0,
            "physical_fields": {
                "atm_iv_change": 0.0,
                "skew_25delta_iv_change": 0.0,
                "atm_term_slope_change": 0.0,
            },
            "preserved_descriptor_fields": [
                "forecast.implied_volatility_change",
                "forecast.skew_forecast",
                "forecast.term_structure_forecast",
            ],
        },
        "evidence": {
            "v1398_sidecar_validation": {
                "path": str(v1398_path),
                "sha256": sha256_file(v1398_path),
            },
            "v1398_join_manifest": {
                "path": str(v1398_join_path),
                "sha256": sha256_file(v1398_join_path),
            },
            "v1397_current_date_derivative": {
                "path": str(v1397_path),
                "sha256": sha256_file(v1397_path),
            },
            "v1395_policy_lock": {
                "path": str(v1395_lock_path),
                "sha256": sha256_file(v1395_lock_path),
            },
            "v1394_oos_validation": {
                "path": str(v1394_path),
                "sha256": sha256_file(v1394_path),
            },
            "v1393_calibration_execution": {
                "path": str(v1393_path),
                "sha256": sha256_file(v1393_path),
            },
        },
        "governance": {
            "physical_surface_target_sublayer_reopened": False,
            "historical_v148_materialization_reopened": False,
            "strategy_family_eligibility_used": False,
            "historical_expectancy_used_as_live_selector": False,
            "descriptor_fields_overwritten": False,
            "post_hoc_calibration_tuning": False,
        },
        "next_gate": "FINAL_FORECAST_LAYER_DOCUMENTED_CLOSURE",
    }


def closure_markdown(payload: dict[str, Any]) -> str:
    return f"""# Forecast Physical Calibration Closure

Status: **COMPLETE_ACCEPTED**

Decision:
`FORECAST_PHYSICAL_CALIBRATION_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED`

Forecast overall status remains: **ACTIVE_UPDATE**

Downstream advance authorized: **False**

## Scope

This closure records the accepted physical Forecast calibration policy and its
current-date application for decision date `2026-08-27`.

The calibration evidence selected:

- `CALIBRATED_MODEL`: **0 / 15 cells**
- `ZERO_CHANGE_FALLBACK`: **15 / 15 cells**
- selector: aggregate OOS RMSE
- threshold search: false
- post-hoc tuning: false
- model refit: false

The accepted live physical behavior for this Forecast version is therefore:

- `atm_iv_change` = `0.0`
- `skew_25delta_iv_change` = `0.0`
- `atm_term_slope_change` = `0.0`

for horizons `5 / 10 / 20 / 40 / 60`.

## Current-date application

The physical outputs are carried in a separate additive surface keyed by:

`(symbol, decision_date, horizon_days)`

Accepted current-date coverage:

- decision date: `2026-08-27`
- rows: `965`
- symbols: `193`
- horizons: `5 / 10 / 20 / 40 / 60`
- matched join keys: `965`
- missing join keys: `0`
- extra join keys: `0`

The frozen v1.4.8 Forecast authority is not mutated.

The following existing Forecast descriptor fields retain their frozen semantics
and are not overwritten:

- `forecast.implied_volatility_change`
- `forecast.skew_forecast`
- `forecast.term_structure_forecast`

## Evidence

- v1393 corrected expanding walk-forward calibration materialization:
  `{payload["evidence"]["v1393_calibration_execution"]["path"]}`
- v1394 corrected 15-cell OOS validation:
  `{payload["evidence"]["v1394_oos_validation"]["path"]}`
- v1395 corrected physical calibration policy lock:
  `{payload["evidence"]["v1395_policy_lock"]["path"]}`
- v1397 current-date zero-change physical-output derivative:
  `{payload["evidence"]["v1397_current_date_derivative"]["path"]}`
- v1398 exact sidecar join and semantics validation:
  `{payload["evidence"]["v1398_sidecar_validation"]["path"]}`
- v1398 join manifest:
  `{payload["evidence"]["v1398_join_manifest"]["path"]}`

## Governance

This closure does not reopen:

- physical surface / target semantics
- corrected historical v1.4.8 materialization
- the frozen Forecast descriptor semantics

It does not introduce Strategy Family Eligibility or use historical expectancy
as a live selector.

The 0/15 calibration outcome is accepted evidence and is not a basis for
post-hoc retuning.

## Next gate

`FINAL_FORECAST_LAYER_DOCUMENTED_CLOSURE`

Do not advance to Opportunity or Construction until Forecast overall is
explicitly documented and marked `COMPLETE_ACCEPTED`.
"""


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="strict")


def append_marked_section(
    original: str,
    heading: str,
    body: str,
) -> str:
    if MARKER_BEGIN in original or MARKER_END in original:
        raise RuntimeError(
            f"v1399 marker already present in {heading}; refusing duplicate closure"
        )

    section = (
        "\n\n"
        + MARKER_BEGIN
        + "\n"
        + body.rstrip()
        + "\n"
        + MARKER_END
        + "\n"
    )
    return original.rstrip() + section


def readme_section(payload: dict[str, Any]) -> str:
    return """## Forecast physical calibration — COMPLETE_ACCEPTED

The Forecast physical calibration sublayer is closed and accepted.

- corrected OOS calibration: 0/15 calibrated-model cells beat zero-change
- accepted cell policy: ZERO_CHANGE_FALLBACK for all 15 cells
- current-date physical output: separate additive 965-row sidecar
- decision date: 2026-08-27
- exact sidecar join coverage: 965/965
- frozen Forecast descriptor fields: preserved
- Forecast overall status: ACTIVE_UPDATE
- downstream advance authorized: false
- next gate: FINAL_FORECAST_LAYER_DOCUMENTED_CLOSURE

See `FORECAST_PHYSICAL_CALIBRATION_CLOSURE.md`.
"""


def decisions_section(payload: dict[str, Any]) -> str:
    return """## Accepted decision — Forecast physical calibration

`FORECAST_PHYSICAL_CALIBRATION_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED`

The corrected expanding walk-forward OOS evidence selected
`ZERO_CHANGE_FALLBACK` for all 15 physical coordinate × horizon cells.

This 0/15 result is accepted without post-hoc tuning.

Current-date application is a separate additive physical-output surface; the
frozen v1.4.8 Forecast and descriptor fields are not overwritten.

Forecast remains `ACTIVE_UPDATE`; downstream advancement remains unauthorized
until the overall Forecast layer is explicitly closed.
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1398_path = repo / V1398_REL
    v1398_join_path = repo / V1398_JOIN_REL
    v1397_path = repo / V1397_REL
    v1395_lock_path = repo / V1395_LOCK_REL
    v1394_path = repo / V1394_REL
    v1393_path = repo / V1393_REL

    for label, path in (
        ("v1398 validation", v1398_path),
        ("v1398 join manifest", v1398_join_path),
        ("v1397 derivative", v1397_path),
        ("v1395 policy lock", v1395_lock_path),
        ("v1394 OOS validation", v1394_path),
        ("v1393 calibration execution", v1393_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1398 = read_json(v1398_path)
    v1397 = read_json(v1397_path)
    v1395 = read_json(v1395_lock_path)
    v1394 = read_json(v1394_path)
    v1393 = read_json(v1393_path)

    blockers = []

    if v1398.get("is_ready") is not True:
        blockers.append("v1398_not_ready")
    if v1398.get("decision") != (
        "CURRENT_2026_08_27_PHYSICAL_OUTPUT_SIDECAR_JOIN_AND_SEMANTICS_VALIDATED"
    ):
        blockers.append("v1398_decision_mismatch")
    if v1398.get("blocker_count") != 0:
        blockers.append("v1398_has_blockers")
    if v1398.get("forecast_calibration_sublayer_status") != (
        "READY_FOR_DOCUMENTED_CLOSURE"
    ):
        blockers.append("v1398_not_ready_for_documented_closure")
    if v1398.get("matched_join_keys") != 965:
        blockers.append("v1398_matched_join_keys_not_965")
    if v1398.get("missing_join_keys") != 0:
        blockers.append("v1398_missing_join_keys_nonzero")
    if v1398.get("extra_join_keys") != 0:
        blockers.append("v1398_extra_join_keys_nonzero")
    if v1398.get("all_physical_values_exact_zero") is not True:
        blockers.append("v1398_physical_values_not_all_zero")

    if v1397.get("is_ready") is not True:
        blockers.append("v1397_not_ready")
    if v1397.get("source_forecast_unchanged") is not True:
        blockers.append("v1397_source_forecast_changed")
    if v1397.get("in_place_forecast_mutation") is not False:
        blockers.append("v1397_in_place_mutation_not_false")

    if v1395.get("is_ready") is not True:
        blockers.append("v1395_not_ready")
    if v1395.get("status") != "LOCKED_ACCEPTED":
        blockers.append("v1395_not_locked_accepted")
    if v1395.get("result_summary", {}).get(
        "calibrated_model_cell_count"
    ) != 0:
        blockers.append("v1395_calibrated_cell_count_not_0")
    if v1395.get("result_summary", {}).get(
        "zero_change_fallback_cell_count"
    ) != 15:
        blockers.append("v1395_zero_change_cell_count_not_15")

    if v1394.get("is_ready") is not True:
        blockers.append("v1394_not_ready")
    if v1394.get("post_hoc_tuning") is not False:
        blockers.append("v1394_post_hoc_tuning_not_false")
    if v1394.get("model_refit") is not False:
        blockers.append("v1394_model_refit_not_false")

    if v1393.get("is_ready") is not True:
        blockers.append("v1393_not_ready")
    if v1393.get("decision") != (
        "V1333_LOGICAL_TWO_FILE_EXPANDING_WALK_FORWARD_CALIBRATION_MATERIALIZED"
    ):
        blockers.append("v1393_decision_mismatch")

    if blockers:
        raise RuntimeError(
            "v1399 closure preflight blocked: " + "; ".join(blockers)
        )

    workflow_dir = repo / WORKFLOW_DIR_REL

    if not workflow_dir.is_dir():
        raise RuntimeError(
            f"workflow/current missing: {workflow_dir}"
        )

    workflow_paths = {
        name: workflow_dir / name
        for name in WORKFLOW_FILES
    }

    for name, path in workflow_paths.items():
        if not path.is_file():
            raise RuntimeError(
                f"required workflow/current authority missing: {path}"
            )

    closure_doc_path = workflow_dir / CLOSURE_DOC_NAME

    if closure_doc_path.exists():
        raise RuntimeError(
            f"closure document already exists: {closure_doc_path}"
        )

    payload = closure_payload(
        v1398_path=v1398_path,
        v1398_join_path=v1398_join_path,
        v1397_path=v1397_path,
        v1395_lock_path=v1395_lock_path,
        v1394_path=v1394_path,
        v1393_path=v1393_path,
    )

    before = {
        name: snapshot(path)
        for name, path in workflow_paths.items()
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    staging = out_dir / "workflow_current_staging"
    backups = out_dir / "workflow_current_before"

    if staging.exists():
        shutil.rmtree(staging)
    if backups.exists():
        shutil.rmtree(backups)

    staging.mkdir(parents=True)
    backups.mkdir(parents=True)

    for name, path in workflow_paths.items():
        shutil.copy2(path, backups / name)

    # Stage Markdown edits.
    readme_original = read_text(workflow_paths["README.md"])
    decisions_original = read_text(workflow_paths["DECISIONS.md"])

    readme_staged = append_marked_section(
        readme_original,
        "README.md",
        readme_section(payload),
    )
    decisions_staged = append_marked_section(
        decisions_original,
        "DECISIONS.md",
        decisions_section(payload),
    )

    (staging / "README.md").write_text(
        readme_staged,
        encoding="utf-8",
        newline="\n",
    )
    (staging / "DECISIONS.md").write_text(
        decisions_staged,
        encoding="utf-8",
        newline="\n",
    )

    # Stage JSON edits additively only. Existing content must remain exactly
    # equivalent after removing the v1399 closure key.
    json_names = (
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
        "CURRENT_WORKFLOW.lock.json",
    )

    for name in json_names:
        original_obj = read_json(workflow_paths[name])

        if not isinstance(original_obj, dict):
            raise RuntimeError(
                f"{name} root must be JSON object"
            )

        if CLOSURE_JSON_KEY in original_obj:
            raise RuntimeError(
                f"{name} already contains {CLOSURE_JSON_KEY}"
            )

        staged_obj = copy.deepcopy(original_obj)
        staged_obj[CLOSURE_JSON_KEY] = copy.deepcopy(payload)

        write_json(staging / name, staged_obj)

        check_obj = read_json(staging / name)
        extracted = check_obj.pop(CLOSURE_JSON_KEY, None)

        if extracted != payload:
            raise RuntimeError(
                f"{name} staged closure payload mismatch"
            )

        if canonical_json(check_obj) != canonical_json(original_obj):
            raise RuntimeError(
                f"{name} staged edit changed preexisting JSON content"
            )

    # Stage closure document.
    staged_closure_doc = staging / CLOSURE_DOC_NAME
    staged_closure_doc.write_text(
        closure_markdown(payload),
        encoding="utf-8",
        newline="\n",
    )

    # Validate staged Markdown is exact-prefix preservation plus marker.
    if not read_text(staging / "README.md").startswith(
        readme_original.rstrip()
    ):
        raise RuntimeError("README staged prefix preservation failed")

    if not read_text(staging / "DECISIONS.md").startswith(
        decisions_original.rstrip()
    ):
        raise RuntimeError("DECISIONS staged prefix preservation failed")

    for name in ("README.md", "DECISIONS.md"):
        text = read_text(staging / name)
        if text.count(MARKER_BEGIN) != 1 or text.count(MARKER_END) != 1:
            raise RuntimeError(
                f"{name} v1399 marker count invalid"
            )

    # Write staging manifest before promotion.
    staged_files = [
        *WORKFLOW_FILES,
        CLOSURE_DOC_NAME,
    ]

    staged_manifest = {
        "artifact_type":
            "signalforge_forecast_physical_calibration_workflow_closure_staging",
        "runtime_version":
            VERSION,
        "status":
            "VALIDATED_READY_FOR_ATOMIC_PROMOTION",
        "closed_sublayer_status":
            "COMPLETE_ACCEPTED",
        "forecast_overall_status":
            "ACTIVE_UPDATE",
        "downstream_advance_authorized":
            False,
        "staged_files": {
            name: snapshot(staging / name)
            for name in staged_files
        },
        "original_files": before,
        "json_edit_mode":
            "ADDITIVE_TOP_LEVEL_CLOSURE_BLOCK_ONLY",
        "markdown_edit_mode":
            "APPEND_IDEMPOTENT_MARKED_SECTION",
        "next_gate":
            "FINAL_FORECAST_LAYER_DOCUMENTED_CLOSURE",
    }

    staged_manifest_path = (
        out_dir
        / "forecast_physical_calibration_workflow_closure_staging_v1399.json"
    )
    write_json(staged_manifest_path, staged_manifest)

    # Atomic promotion with rollback from backups.
    promoted = []

    try:
        for name in WORKFLOW_FILES:
            src = staging / name
            dst = workflow_paths[name]
            tmp = workflow_dir / f".{name}.v1399.tmp"

            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
            promoted.append(name)

        tmp_doc = workflow_dir / f".{CLOSURE_DOC_NAME}.v1399.tmp"
        shutil.copy2(staged_closure_doc, tmp_doc)
        os.replace(tmp_doc, closure_doc_path)
        promoted.append(CLOSURE_DOC_NAME)

    except Exception:
        # Roll back every original authority. The closure document did not
        # exist before v1399, so remove it if it was promoted.
        for name in WORKFLOW_FILES:
            backup = backups / name
            if backup.is_file():
                tmp = workflow_dir / f".{name}.v1399.rollback.tmp"
                shutil.copy2(backup, tmp)
                os.replace(tmp, workflow_paths[name])

        if closure_doc_path.exists():
            closure_doc_path.unlink()

        raise

    # Post-promotion validation.
    after = {
        name: snapshot(path)
        for name, path in workflow_paths.items()
    }

    post_blockers = []

    if not closure_doc_path.is_file():
        post_blockers.append("closure_document_missing_after_promotion")

    for name in ("README.md", "DECISIONS.md"):
        text = read_text(workflow_paths[name])
        if text.count(MARKER_BEGIN) != 1:
            post_blockers.append(f"{name}_begin_marker_count_invalid")
        if text.count(MARKER_END) != 1:
            post_blockers.append(f"{name}_end_marker_count_invalid")

    for name in json_names:
        current_obj = read_json(workflow_paths[name])
        closure = current_obj.get(CLOSURE_JSON_KEY)

        if closure != payload:
            post_blockers.append(
                f"{name}_closure_payload_mismatch"
            )

        original_obj = read_json(backups / name)
        stripped = copy.deepcopy(current_obj)
        stripped.pop(CLOSURE_JSON_KEY, None)

        if canonical_json(stripped) != canonical_json(original_obj):
            post_blockers.append(
                f"{name}_preexisting_json_content_changed"
            )

    # README/DECISIONS must preserve original content before the marker.
    for name in ("README.md", "DECISIONS.md"):
        original_text = read_text(backups / name).rstrip()
        current_text = read_text(workflow_paths[name])
        if not current_text.startswith(original_text):
            post_blockers.append(
                f"{name}_preexisting_text_not_preserved"
            )

    if post_blockers:
        # Roll back on post-validation failure.
        for name in WORKFLOW_FILES:
            backup = backups / name
            tmp = workflow_dir / f".{name}.v1399.rollback.tmp"
            shutil.copy2(backup, tmp)
            os.replace(tmp, workflow_paths[name])

        if closure_doc_path.exists():
            closure_doc_path.unlink()

        raise RuntimeError(
            "v1399 post-promotion validation failed and was rolled back: "
            + "; ".join(post_blockers)
        )

    result = {
        "artifact_type":
            "signalforge_forecast_physical_calibration_workflow_closure",
        "runtime_version":
            VERSION,
        "is_ready":
            True,
        "decision":
            "FORECAST_PHYSICAL_CALIBRATION_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED",
        "closed_sublayer_status":
            "COMPLETE_ACCEPTED",
        "forecast_overall_status":
            "ACTIVE_UPDATE",
        "downstream_advance_authorized":
            False,
        "workflow_mutation":
            True,
        "workflow_mutation_mode":
            "STAGED_VALIDATED_ATOMIC_PROMOTION",
        "workflow_files_updated":
            list(WORKFLOW_FILES),
        "closure_document":
            str(closure_doc_path),
        "closure_document_sha256":
            sha256_file(closure_doc_path),
        "before":
            before,
        "after":
            after,
        "staging_manifest":
            str(staged_manifest_path),
        "blocker_count":
            0,
        "blockers":
            [],
        "next_gate":
            "FINAL_FORECAST_LAYER_DOCUMENTED_CLOSURE",
    }

    result_path = (
        out_dir
        / "forecast_physical_calibration_workflow_closure_v1399.json"
    )
    write_json(result_path, result)

    print(
        "--- Forecast physical calibration workflow closure "
        "v1.0.399 ---"
    )
    print("is_ready:                         True")
    print(
        "decision:                         "
        "FORECAST_PHYSICAL_CALIBRATION_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED"
    )
    print("closed_sublayer_status:           COMPLETE_ACCEPTED")
    print("forecast_overall_status:          ACTIVE_UPDATE")
    print("downstream_advance_authorized:    False")
    print("calibrated_model_cell_count:      0")
    print("zero_change_fallback_cell_count:  15")
    print("current_date_sidecar_rows:        965")
    print("current_date_matched_join_keys:   965")
    print("current_date_missing_join_keys:   0")
    print("current_date_extra_join_keys:     0")
    print("source_forecast_mutation:         False")
    print("workflow_mutation:                True")
    print(
        "workflow_mutation_mode:           "
        "STAGED_VALIDATED_ATOMIC_PROMOTION"
    )
    print(f"workflow_files_updated:           {len(WORKFLOW_FILES)}")
    print(f"closure_document:                 {closure_doc_path}")
    print("blocker_count:                     0")
    print(
        "next_gate:                         "
        "FINAL_FORECAST_LAYER_DOCUMENTED_CLOSURE"
    )
    print(f"evidence:                          {result_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
