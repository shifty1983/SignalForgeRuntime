
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.403"

V1402_REL = Path(
    "artifacts/current_run/"
    "04_forecast_prior_sublayer_semantic_closure_binding_v1402/"
    "forecast_prior_sublayer_semantic_closure_binding_v1402.json"
)
V1399_REL = Path(
    "artifacts/current_run/"
    "04_forecast_physical_calibration_workflow_closure_v1399/"
    "forecast_physical_calibration_workflow_closure_v1399.json"
)
V1398_REL = Path(
    "artifacts/current_run/"
    "04_forecast_2026_08_27_physical_output_sidecar_validation_v1398/"
    "forecast_2026_08_27_physical_output_sidecar_validation_v1398.json"
)
V1372_REL = Path(
    "artifacts/current_run/"
    "04_forecast_historical_v148_materialization_1313_date_scope_workflow_reclosure_v1372/"
    "forecast_historical_v148_materialization_1313_date_scope_workflow_reclosure_v1372.json"
)
# v1372 path may differ by artifact directory name in the repo; if so we rely
# on the concrete evidence path already bound inside v1402 rather than this
# optional direct path.

WORKFLOW_DIR_REL = Path("workflow/current")
OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_final_layer_semantic_workflow_closure_v1403"
)

WORKFLOW_FILES = (
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
)

FINAL_DOC_NAME = "FORECAST_LAYER_CLOSURE.md"
FINAL_JSON_KEY = "forecast_layer_closure_v1403"

MARKER_BEGIN = "<!-- SIGNALFORGE_FORECAST_LAYER_V1403_BEGIN -->"
MARKER_END = "<!-- SIGNALFORGE_FORECAST_LAYER_V1403_END -->"

FINAL_STATUS = "COMPLETE_ACCEPTED"
LIVE_STAGE_PATH = ("stages", 1, "status")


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


def get_path(obj: Any, path: tuple[Any, ...]) -> Any:
    cur = obj
    for part in path:
        cur = cur[part]
    return cur


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="strict")


def append_marked(original: str, body: str) -> str:
    if MARKER_BEGIN in original or MARKER_END in original:
        raise RuntimeError("v1403 Forecast final closure marker already exists")

    return (
        original.rstrip()
        + "\n\n"
        + MARKER_BEGIN
        + "\n"
        + body.rstrip()
        + "\n"
        + MARKER_END
        + "\n"
    )


def final_payload(
    *,
    v1402_path: Path,
    v1399_path: Path,
    v1398_path: Path,
    v1402: dict[str, Any],
) -> dict[str, Any]:
    return {
        "status": FINAL_STATUS,
        "stage": "02_forecast",
        "decision":
            "FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED",
        "forecast_overall_status":
            FINAL_STATUS,
        "downstream_advance_authorized":
            True,
        "decision_date":
            "2026-08-27",
        "accepted_sublayers": {
            "physical_surface_target": {
                "status": FINAL_STATUS,
                "closure_key":
                    "forecast_physical_surface_target_closure_v1315",
                "contains_1317_date_authority_evidence":
                    v1402[
                        "physical_surface_scope_binding"
                    ][
                        "contains_1317_date_authority_evidence"
                    ],
                "contains_15_key_target_evidence":
                    v1402[
                        "physical_surface_scope_binding"
                    ][
                        "contains_15_key_target_evidence"
                    ],
                "contains_2026_08_27_terminal_evidence":
                    v1402[
                        "physical_surface_scope_binding"
                    ][
                        "contains_2026_08_27_terminal_evidence"
                    ],
            },
            "historical_v148_materialization": {
                "status": FINAL_STATUS,
                "closure_path":
                    "forecast_update_closures.historical_v148_materialization",
                "required_date_count":
                    1313,
                "last_required_date":
                    "2026-08-21",
                "physical_all_date_terminal":
                    "2026-08-27",
                "right_censored_dates": [
                    "2026-08-24",
                    "2026-08-25",
                    "2026-08-26",
                    "2026-08-27",
                ],
            },
            "physical_calibration": {
                "status": FINAL_STATUS,
                "closure_key":
                    "forecast_physical_calibration_closure_v1399",
                "calibrated_model_cell_count":
                    0,
                "zero_change_fallback_cell_count":
                    15,
                "live_behavior":
                    "ZERO_CHANGE_FOR_ALL_15_CELLS",
            },
        },
        "current_forecast_contract": {
            "authority":
                "frozen_v1.4.8",
            "decision_date":
                "2026-08-27",
            "rows":
                965,
            "symbols":
                193,
            "horizons":
                [5, 10, 20, 40, 60],
            "physical_output_mode":
                "ADDITIVE_SEPARATE_PHYSICAL_OUTPUT_SURFACE",
            "physical_sidecar_exact_join_coverage":
                "965_OF_965",
            "descriptor_fields_preserved": [
                "forecast.implied_volatility_change",
                "forecast.skew_forecast",
                "forecast.term_structure_forecast",
            ],
        },
        "live_stage_authority": {
            "path":
                "signalforge_current_stage_status.json -> stages.1.status",
            "status":
                FINAL_STATUS,
            "status_changed_by_v1403":
                False,
        },
        "governance": {
            "strategy_family_eligibility_in_live_path":
                False,
            "historical_expectancy_primary_live_ranker":
                False,
            "post_hoc_calibration_tuning":
                False,
            "frozen_v148_forecast_mutation":
                False,
            "historical_closure_status_fields_mutated":
                False,
        },
        "evidence": {
            "v1402_semantic_sublayer_binding": {
                "path": str(v1402_path.resolve()),
                "sha256": sha256_file(v1402_path),
            },
            "v1399_physical_calibration_workflow_closure": {
                "path": str(v1399_path.resolve()),
                "sha256": sha256_file(v1399_path),
            },
            "v1398_current_date_physical_sidecar_validation": {
                "path": str(v1398_path.resolve()),
                "sha256": sha256_file(v1398_path),
            },
        },
        "next_gate":
            "VERIFY_EXISTING_OPPORTUNITY_HANDOFF_FROM_CLOSED_FORECAST",
    }


def readme_section() -> str:
    return """## Forecast layer — COMPLETE_ACCEPTED

The Forecast layer is fully closed and accepted.

- physical surface / target semantics: COMPLETE_ACCEPTED
- corrected historical v1.4.8 materialization: COMPLETE_ACCEPTED
- physical calibration: COMPLETE_ACCEPTED
- live Forecast stage status: COMPLETE_ACCEPTED
- current decision date: 2026-08-27
- current Forecast rows: 965
- current Forecast symbols: 193
- physical calibration policy: ZERO_CHANGE_FALLBACK for all 15 cells
- physical sidecar exact join coverage: 965/965
- frozen v1.4.8 Forecast mutation: none
- downstream advance authorized: true

Next gate:
`VERIFY_EXISTING_OPPORTUNITY_HANDOFF_FROM_CLOSED_FORECAST`

See `FORECAST_LAYER_CLOSURE.md`.
"""


def decisions_section() -> str:
    return """## Accepted decision — Forecast layer

`FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED`

Forecast is complete and accepted.

The final closure is based on the actual semantic closure records in
`workflow/current`, not exact historical decision-string matching.

The live Forecast stage is already `COMPLETE_ACCEPTED` at
`stages.1.status`. Historical sublayer closure status fields are retained as
historical facts and are not mutated.

All three Forecast sublayers are accepted. Corrected physical calibration
selected zero-change fallback for all 15 cells. Current-date physical outputs
remain a separate additive sidecar and do not overwrite the frozen v1.4.8
Forecast descriptor fields.

Advancement out of Forecast is authorized. The next gate is to verify the
existing Opportunity handoff against the closed Forecast contract before
resuming Construction.
"""


def closure_doc(payload: dict[str, Any]) -> str:
    return """# Forecast Layer Closure

Status: **COMPLETE_ACCEPTED**

Decision:
`FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED`

Downstream advance authorized: **True**

## Accepted Forecast sublayers

### Physical surface / target semantics
Status: `COMPLETE_ACCEPTED`

Accepted evidence includes:
- 1317-date physical authority
- full 15-key physical target contract
- terminal physical date `2026-08-27`

### Corrected historical v1.4.8 materialization
Status: `COMPLETE_ACCEPTED`

Accepted scope:
- required dates: `1313`
- last required date: `2026-08-21`
- physical all-date terminal: `2026-08-27`
- right-censored dates:
  `2026-08-24 / 2026-08-25 / 2026-08-26 / 2026-08-27`

### Physical calibration
Status: `COMPLETE_ACCEPTED`

Corrected expanding walk-forward OOS result:
- calibrated model cells: `0 / 15`
- zero-change fallback cells: `15 / 15`

The 0/15 result is accepted as evidence without post-hoc tuning.

Live physical behavior for this Forecast version:
- `atm_iv_change = 0.0`
- `skew_25delta_iv_change = 0.0`
- `atm_term_slope_change = 0.0`
for horizons `5 / 10 / 20 / 40 / 60`.

## Current Forecast contract

- decision date: `2026-08-27`
- rows: `965`
- symbols: `193`
- horizons: `5 / 10 / 20 / 40 / 60`
- physical sidecar exact join coverage: `965 / 965`

Physical outputs are carried in an additive sidecar. The frozen v1.4.8
Forecast authority is not rewritten.

The following descriptor fields retain their frozen semantics:
- `forecast.implied_volatility_change`
- `forecast.skew_forecast`
- `forecast.term_structure_forecast`

## Live stage authority

Canonical live status:
`signalforge_current_stage_status.json -> stages.1.status`

Value:
`COMPLETE_ACCEPTED`

v1403 does not change this value because it is already final.

Historical closure fields such as
`forecast_update_closures.*.forecast_overall_status` remain historical facts
and are not treated as live stage status.

## Governance

- Strategy Family Eligibility is not in the live path.
- Historical expectancy is not the primary live ranking/filter mechanism.
- No post-hoc calibration tuning was used.
- The frozen v1.4.8 Forecast was not mutated.
- Historical closure status fields were not rewritten.

## Next gate

`VERIFY_EXISTING_OPPORTUNITY_HANDOFF_FROM_CLOSED_FORECAST`

Forecast is now closed. This authorizes leaving Forecast, but it does not
itself modify Opportunity or resume Construction.
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workflow_dir = repo / WORKFLOW_DIR_REL

    v1402_path = repo / V1402_REL
    v1399_path = repo / V1399_REL
    v1398_path = repo / V1398_REL

    for label, path in (
        ("v1402 semantic closure binding", v1402_path),
        ("v1399 calibration workflow closure", v1399_path),
        ("v1398 physical sidecar validation", v1398_path),
        ("workflow/current", workflow_dir),
    ):
        if not path.exists():
            raise RuntimeError(f"{label} missing: {path}")

    v1402 = read_json(v1402_path)
    v1399 = read_json(v1399_path)
    v1398 = read_json(v1398_path)

    blockers = []

    if v1402.get("is_ready") is not True:
        blockers.append("v1402_not_ready")
    if v1402.get("decision") != (
        "PRIOR_FORECAST_SUBLAYERS_SEMANTICALLY_BOUND_COMPLETE_ACCEPTED"
    ):
        blockers.append("v1402_decision_mismatch")
    if v1402.get("blocker_count") != 0:
        blockers.append("v1402_has_blockers")
    if v1402.get("workflow_mutation") is not False:
        blockers.append("v1402_unexpected_workflow_mutation")

    live = v1402.get("live_forecast_stage") or {}
    if live.get("is_bound") is not True:
        blockers.append("v1402_live_stage_not_bound")
    if live.get("status_path") != "stages.1.status":
        blockers.append(
            f"v1402_live_status_path_mismatch:{live.get('status_path')}"
        )
    if live.get("status") != FINAL_STATUS:
        blockers.append(
            f"v1402_live_status_not_complete_accepted:{live.get('status')}"
        )

    for key in (
        "physical_surface_target_closure",
        "historical_v148_materialization_closure",
        "physical_calibration_closure",
    ):
        rec = v1402.get(key) or {}
        if rec.get("status") != FINAL_STATUS:
            blockers.append(
                f"v1402_{key}_not_complete_accepted"
            )

    if v1402.get(
        "physical_surface_scope_binding",
        {},
    ).get(
        "contains_1317_date_authority_evidence"
    ) is not True:
        blockers.append("v1402_surface_1317_evidence_missing")

    if v1402.get(
        "physical_surface_scope_binding",
        {},
    ).get(
        "contains_15_key_target_evidence"
    ) is not True:
        blockers.append("v1402_surface_15_key_evidence_missing")

    hist = v1402.get("historical_scope_binding") or {}
    if not hist.get("required_date_count_paths"):
        blockers.append("v1402_historical_1313_binding_missing")
    if not hist.get("last_required_date_paths"):
        blockers.append("v1402_historical_last_required_binding_missing")
    if not hist.get("physical_all_date_terminal_paths"):
        blockers.append("v1402_historical_terminal_binding_missing")
    if set(hist.get("right_censored_dates_found") or []) != {
        "2026-08-24",
        "2026-08-25",
        "2026-08-26",
        "2026-08-27",
    }:
        blockers.append("v1402_historical_right_censored_binding_mismatch")

    cal = v1402.get("calibration_scope_binding") or {}
    if cal.get("calibrated_model_cell_count_0") is not True:
        blockers.append("v1402_calibrated_cell_count_0_missing")
    if cal.get("zero_change_fallback_cell_count_15") is not True:
        blockers.append("v1402_zero_change_cell_count_15_missing")

    if v1399.get("is_ready") is not True:
        blockers.append("v1399_not_ready")
    if v1399.get("closed_sublayer_status") != FINAL_STATUS:
        blockers.append("v1399_physical_calibration_not_complete_accepted")

    if v1398.get("is_ready") is not True:
        blockers.append("v1398_not_ready")
    if v1398.get("matched_join_keys") != 965:
        blockers.append("v1398_matched_join_keys_not_965")
    if v1398.get("missing_join_keys") != 0:
        blockers.append("v1398_missing_join_keys_nonzero")
    if v1398.get("extra_join_keys") != 0:
        blockers.append("v1398_extra_join_keys_nonzero")

    workflow_paths = {
        name: workflow_dir / name
        for name in WORKFLOW_FILES
    }

    for name, path in workflow_paths.items():
        if not path.is_file():
            blockers.append(f"workflow_authority_missing:{name}")

    final_doc_path = workflow_dir / FINAL_DOC_NAME
    if final_doc_path.exists():
        blockers.append("forecast_layer_closure_document_already_exists")

    # Verify the live stage directly from the canonical authority.
    if not blockers:
        stage_status = read_json(
            workflow_paths["signalforge_current_stage_status.json"]
        )

        try:
            live_status = get_path(stage_status, LIVE_STAGE_PATH)
        except Exception:
            live_status = None

        if live_status != FINAL_STATUS:
            blockers.append(
                f"live_stage_direct_check_failed:{live_status}"
            )

    if blockers:
        out_dir = repo / OUT_REL
        out_dir.mkdir(parents=True, exist_ok=True)

        blocked_path = (
            out_dir
            / "forecast_final_layer_semantic_workflow_closure_v1403.json"
        )
        write_json(
            blocked_path,
            {
                "artifact_type":
                    "signalforge_forecast_final_layer_semantic_workflow_closure",
                "runtime_version":
                    VERSION,
                "is_ready":
                    False,
                "decision":
                    "FORECAST_FINAL_LAYER_SEMANTIC_CLOSURE_BLOCKED",
                "workflow_mutation":
                    False,
                "blocker_count":
                    len(blockers),
                "blockers":
                    blockers,
                "next_gate":
                    "RECONCILE_ONLY_REPORTED_V1403_BLOCKERS",
            },
        )

        print(
            "--- Forecast final layer semantic workflow closure "
            "v1.0.403 ---"
        )
        print("is_ready:                         False")
        print(
            "decision:                         "
            "FORECAST_FINAL_LAYER_SEMANTIC_CLOSURE_BLOCKED"
        )
        print("workflow_mutation:                False")
        print(f"blocker_count:                     {len(blockers)}")
        for blocker in blockers:
            print(f"  BLOCKER: {blocker}")
        print(f"evidence:                          {blocked_path}")
        return 1

    payload = final_payload(
        v1402_path=v1402_path,
        v1399_path=v1399_path,
        v1398_path=v1398_path,
        v1402=v1402,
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

    # Markdown staged append.
    readme_original = read_text(workflow_paths["README.md"])
    decisions_original = read_text(workflow_paths["DECISIONS.md"])

    (staging / "README.md").write_text(
        append_marked(
            readme_original,
            readme_section(),
        ),
        encoding="utf-8",
        newline="\n",
    )

    (staging / "DECISIONS.md").write_text(
        append_marked(
            decisions_original,
            decisions_section(),
        ),
        encoding="utf-8",
        newline="\n",
    )

    # JSON staged additive final closure only.
    json_names = (
        "signalforge_current_workflow.json",
        "signalforge_current_stage_status.json",
        "signalforge_current_provenance_manifest.json",
        "CURRENT_WORKFLOW.lock.json",
    )

    for name in json_names:
        original_obj = read_json(workflow_paths[name])

        if not isinstance(original_obj, dict):
            raise RuntimeError(f"{name} root must be object")

        if FINAL_JSON_KEY in original_obj:
            raise RuntimeError(
                f"{name} already contains {FINAL_JSON_KEY}"
            )

        staged_obj = copy.deepcopy(original_obj)
        staged_obj[FINAL_JSON_KEY] = copy.deepcopy(payload)

        write_json(staging / name, staged_obj)

        check = read_json(staging / name)

        if check.get(FINAL_JSON_KEY) != payload:
            raise RuntimeError(
                f"{name} staged final closure payload mismatch"
            )

        stripped = copy.deepcopy(check)
        stripped.pop(FINAL_JSON_KEY, None)

        if canonical_json(stripped) != canonical_json(original_obj):
            raise RuntimeError(
                f"{name} staged edit changed preexisting JSON content"
            )

    staged_doc = staging / FINAL_DOC_NAME
    staged_doc.write_text(
        closure_doc(payload),
        encoding="utf-8",
        newline="\n",
    )

    # Re-verify staged stage-status live status is untouched and final.
    staged_stage = read_json(
        staging / "signalforge_current_stage_status.json"
    )
    if get_path(staged_stage, LIVE_STAGE_PATH) != FINAL_STATUS:
        raise RuntimeError(
            "staged live Forecast status changed away from COMPLETE_ACCEPTED"
        )

    staging_manifest = {
        "artifact_type":
            "signalforge_forecast_final_layer_semantic_workflow_closure_staging",
        "runtime_version":
            VERSION,
        "status":
            "VALIDATED_READY_FOR_ATOMIC_PROMOTION",
        "forecast_overall_status":
            FINAL_STATUS,
        "downstream_advance_authorized":
            True,
        "live_stage_status_path":
            "stages.1.status",
        "live_stage_status":
            FINAL_STATUS,
        "live_stage_status_mutation":
            False,
        "historical_closure_status_mutation":
            False,
        "staged_files": {
            **{
                name: snapshot(staging / name)
                for name in WORKFLOW_FILES
            },
            FINAL_DOC_NAME: snapshot(staged_doc),
        },
        "original_files":
            before,
        "next_gate":
            payload["next_gate"],
    }

    staging_manifest_path = (
        out_dir
        / "forecast_final_layer_semantic_workflow_closure_staging_v1403.json"
    )
    write_json(staging_manifest_path, staging_manifest)

    # Atomic promotion with rollback.
    try:
        for name in WORKFLOW_FILES:
            src = staging / name
            dst = workflow_paths[name]
            tmp = workflow_dir / f".{name}.v1403.tmp"
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)

        tmp_doc = workflow_dir / f".{FINAL_DOC_NAME}.v1403.tmp"
        shutil.copy2(staged_doc, tmp_doc)
        os.replace(tmp_doc, final_doc_path)

    except Exception:
        for name in WORKFLOW_FILES:
            backup = backups / name
            if backup.is_file():
                tmp = workflow_dir / f".{name}.v1403.rollback.tmp"
                shutil.copy2(backup, tmp)
                os.replace(tmp, workflow_paths[name])

        if final_doc_path.exists():
            final_doc_path.unlink()

        raise

    # Post-promotion validation.
    post_blockers = []

    if not final_doc_path.is_file():
        post_blockers.append("final_closure_document_missing")

    for name in ("README.md", "DECISIONS.md"):
        text = read_text(workflow_paths[name])

        if text.count(MARKER_BEGIN) != 1:
            post_blockers.append(
                f"{name}_marker_begin_count_invalid"
            )
        if text.count(MARKER_END) != 1:
            post_blockers.append(
                f"{name}_marker_end_count_invalid"
            )

    for name in json_names:
        current = read_json(workflow_paths[name])

        if current.get(FINAL_JSON_KEY) != payload:
            post_blockers.append(
                f"{name}_final_closure_payload_mismatch"
            )

        original = read_json(backups / name)
        stripped = copy.deepcopy(current)
        stripped.pop(FINAL_JSON_KEY, None)

        if canonical_json(stripped) != canonical_json(original):
            post_blockers.append(
                f"{name}_preexisting_json_content_changed"
            )

    final_stage_status = read_json(
        workflow_paths["signalforge_current_stage_status.json"]
    )

    try:
        final_live_status = get_path(
            final_stage_status,
            LIVE_STAGE_PATH,
        )
    except Exception:
        final_live_status = None

    if final_live_status != FINAL_STATUS:
        post_blockers.append(
            f"final_live_stage_status_not_complete_accepted:{final_live_status}"
        )

    # Historical closure records must still retain their existing status.
    surface = final_stage_status.get(
        "forecast_physical_surface_target_closure_v1315"
    )
    hist_parent = final_stage_status.get("forecast_update_closures")
    hist = (
        hist_parent.get("historical_v148_materialization")
        if isinstance(hist_parent, dict)
        else None
    )
    calibration = final_stage_status.get(
        "forecast_physical_calibration_closure_v1399"
    )

    if not isinstance(surface, dict) or surface.get("status") != FINAL_STATUS:
        post_blockers.append(
            "surface_historical_closure_status_changed"
        )

    if not isinstance(hist, dict) or hist.get("status") != FINAL_STATUS:
        post_blockers.append(
            "historical_materialization_closure_status_changed"
        )

    if not isinstance(calibration, dict) or calibration.get("status") != FINAL_STATUS:
        post_blockers.append(
            "physical_calibration_closure_status_changed"
        )

    if post_blockers:
        for name in WORKFLOW_FILES:
            backup = backups / name
            tmp = workflow_dir / f".{name}.v1403.rollback.tmp"
            shutil.copy2(backup, tmp)
            os.replace(tmp, workflow_paths[name])

        if final_doc_path.exists():
            final_doc_path.unlink()

        raise RuntimeError(
            "v1403 post-promotion validation failed and was rolled back: "
            + "; ".join(post_blockers)
        )

    after = {
        name: snapshot(path)
        for name, path in workflow_paths.items()
    }

    result = {
        "artifact_type":
            "signalforge_forecast_final_layer_semantic_workflow_closure",
        "runtime_version":
            VERSION,
        "is_ready":
            True,
        "decision":
            "FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED",
        "forecast_overall_status":
            FINAL_STATUS,
        "downstream_advance_authorized":
            True,
        "accepted_sublayer_count":
            3,
        "physical_surface_target":
            FINAL_STATUS,
        "historical_v148_materialization":
            FINAL_STATUS,
        "physical_calibration":
            FINAL_STATUS,
        "live_forecast_stage_status_path":
            "stages.1.status",
        "live_forecast_stage_status":
            FINAL_STATUS,
        "live_forecast_stage_status_mutation":
            False,
        "current_decision_date":
            "2026-08-27",
        "current_forecast_rows":
            965,
        "current_forecast_symbols":
            193,
        "calibrated_model_cell_count":
            0,
        "zero_change_fallback_cell_count":
            15,
        "physical_sidecar_matched_join_keys":
            965,
        "frozen_v148_forecast_mutation":
            False,
        "historical_closure_status_mutation":
            False,
        "workflow_mutation":
            True,
        "workflow_mutation_mode":
            "STAGED_VALIDATED_ATOMIC_PROMOTION",
        "workflow_files_updated":
            list(WORKFLOW_FILES),
        "closure_document":
            str(final_doc_path),
        "closure_document_sha256":
            sha256_file(final_doc_path),
        "before":
            before,
        "after":
            after,
        "staging_manifest":
            str(staging_manifest_path),
        "blocker_count":
            0,
        "blockers":
            [],
        "next_gate":
            "VERIFY_EXISTING_OPPORTUNITY_HANDOFF_FROM_CLOSED_FORECAST",
    }

    result_path = (
        out_dir
        / "forecast_final_layer_semantic_workflow_closure_v1403.json"
    )
    write_json(result_path, result)

    print(
        "--- Forecast final layer semantic workflow closure "
        "v1.0.403 ---"
    )
    print("is_ready:                         True")
    print(
        "decision:                         "
        "FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED"
    )
    print("forecast_overall_status:          COMPLETE_ACCEPTED")
    print("downstream_advance_authorized:    True")
    print("accepted_sublayer_count:          3")
    print("physical_surface_target:          COMPLETE_ACCEPTED")
    print("historical_v148_materialization:  COMPLETE_ACCEPTED")
    print("physical_calibration:             COMPLETE_ACCEPTED")
    print("live_forecast_stage_status_path:  stages.1.status")
    print("live_forecast_stage_status:       COMPLETE_ACCEPTED")
    print("live_stage_status_mutation:       False")
    print("current_decision_date:            2026-08-27")
    print("current_forecast_rows:            965")
    print("current_forecast_symbols:         193")
    print("calibrated_model_cell_count:      0")
    print("zero_change_fallback_cell_count:  15")
    print("physical_sidecar_join_keys:       965")
    print("frozen_v148_forecast_mutation:    False")
    print("historical_closure_status_mutation:False")
    print("workflow_mutation:                True")
    print(
        "workflow_mutation_mode:           "
        "STAGED_VALIDATED_ATOMIC_PROMOTION"
    )
    print(f"workflow_files_updated:           {len(WORKFLOW_FILES)}")
    print(f"closure_document:                 {final_doc_path}")
    print("blocker_count:                     0")
    print(
        "next_gate:                         "
        "VERIFY_EXISTING_OPPORTUNITY_HANDOFF_FROM_CLOSED_FORECAST"
    )
    print(f"evidence:                          {result_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
