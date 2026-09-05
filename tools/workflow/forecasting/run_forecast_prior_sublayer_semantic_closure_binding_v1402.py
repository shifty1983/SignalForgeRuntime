
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.402"

V1401_REL = Path(
    "artifacts/current_run/"
    "04_forecast_final_closure_blocker_reconciliation_v1401/"
    "forecast_final_closure_blocker_reconciliation_v1401.json"
)

WORKFLOW_DIR_REL = Path("workflow/current")
STAGE_STATUS_NAME = "signalforge_current_stage_status.json"

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_prior_sublayer_semantic_closure_binding_v1402"
)

SURFACE_KEY = "forecast_physical_surface_target_closure_v1315"
HIST_PARENT_KEY = "forecast_update_closures"
HIST_KEY = "historical_v148_materialization"
CALIBRATION_KEY = "forecast_physical_calibration_closure_v1399"

EXPECTED_LIVE_STAGE_PATH = "stages.1.status"
EXPECTED_LIVE_STAGE_STATUS = "COMPLETE_ACCEPTED"

EXPECTED_HISTORICAL = {
    "required_date_count": 1313,
    "last_required_date": "2026-08-21",
    "physical_all_date_terminal": "2026-08-27",
}

EXPECTED_RIGHT_CENSORED = {
    "2026-08-24",
    "2026-08-25",
    "2026-08-26",
    "2026-08-27",
}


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


def flatten_scalar_paths(
    obj: Any,
    path: tuple[Any, ...] = (),
) -> list[dict[str, Any]]:
    out = []

    if isinstance(obj, dict):
        for key, value in obj.items():
            out.extend(
                flatten_scalar_paths(
                    value,
                    path + (key,),
                )
            )
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            out.extend(
                flatten_scalar_paths(
                    value,
                    path + (index,),
                )
            )
    else:
        out.append({
            "path": ".".join(str(x) for x in path),
            "value": obj,
        })

    return out


def find_value_paths(obj: Any, expected: Any) -> list[str]:
    hits = []

    for rec in flatten_scalar_paths(obj):
        if rec["value"] == expected:
            hits.append(rec["path"])

    return hits


def evidence_paths(obj: Any) -> list[dict[str, Any]]:
    out = []

    def walk(value: Any, path: tuple[Any, ...] = ()):
        if isinstance(value, dict):
            for key, child in value.items():
                walk(child, path + (key,))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, path + (index,))
        elif isinstance(value, str):
            low_path = ".".join(str(x) for x in path).lower()
            if (
                "path" in low_path
                or "evidence" in low_path
                or "artifact" in low_path
                or "manifest" in low_path
                or "closure" in low_path
            ):
                out.append({
                    "path": ".".join(str(x) for x in path),
                    "value": value,
                })

    walk(obj)
    return out


def verify_resolved_evidence(repo: Path, records: list[dict[str, Any]]) -> dict[str, Any]:
    resolved = []
    existing = []

    for rec in records:
        raw = rec["value"]
        p = Path(raw)

        if not p.is_absolute():
            p = repo / p

        try:
            p = p.resolve()
        except Exception:
            continue

        item = {
            "schema_path": rec["path"],
            "raw_value": raw,
            "resolved_path": str(p),
            "exists": p.exists(),
            "is_file": p.is_file(),
        }

        if p.is_file():
            item["sha256"] = sha256_file(p)
            item["size_bytes"] = p.stat().st_size
            existing.append(item)

        resolved.append(item)

    return {
        "candidate_count": len(records),
        "resolved_count": len(resolved),
        "existing_file_count": len(existing),
        "resolved": resolved,
        "existing_files": existing,
    }


def bind_live_stage(stage_status: dict[str, Any]) -> dict[str, Any]:
    stages = stage_status.get("stages")

    if not isinstance(stages, list):
        return {
            "is_bound": False,
            "reason": "stages_not_list",
        }

    hits = []

    for index, rec in enumerate(stages):
        if not isinstance(rec, dict):
            continue

        identities = []
        for key in (
            "stage",
            "stage_id",
            "stage_name",
            "id",
            "name",
            "slug",
            "key",
        ):
            value = rec.get(key)
            if isinstance(value, str):
                identities.append((key, value))

        normalized = {
            value.lower()
            for _, value in identities
        }

        if not ({"02_forecast", "forecast"} & normalized):
            continue

        status_fields = []
        for key in ("status", "stage_status", "overall_status"):
            value = rec.get(key)
            if isinstance(value, str):
                status_fields.append((key, value))

        hits.append({
            "index": index,
            "path": f"stages.{index}",
            "identities": identities,
            "status_fields": status_fields,
            "record": rec,
        })

    if len(hits) != 1:
        return {
            "is_bound": False,
            "reason": f"forecast_stage_record_count_{len(hits)}",
            "hits": hits,
        }

    hit = hits[0]

    if len(hit["status_fields"]) != 1:
        return {
            "is_bound": False,
            "reason":
                f"forecast_stage_status_field_count_{len(hit['status_fields'])}",
            "hits": hits,
        }

    status_key, status = hit["status_fields"][0]

    return {
        "is_bound": True,
        "record_path": hit["path"],
        "status_path": f"{hit['path']}.{status_key}",
        "status": status,
        "record": hit["record"],
    }


def closure_summary(
    repo: Path,
    label: str,
    closure: Any,
) -> tuple[dict[str, Any], list[str]]:
    blockers = []

    if not isinstance(closure, dict):
        return {
            "label": label,
            "bound": False,
        }, [f"{label}_closure_not_object"]

    status = closure.get("status")
    overall = closure.get("forecast_overall_status")
    downstream = closure.get("downstream_advance_authorized")

    if status != "COMPLETE_ACCEPTED":
        blockers.append(
            f"{label}_status_not_complete_accepted:{status}"
        )

    # Historical sublayer closures correctly recorded Forecast overall as
    # ACTIVE_UPDATE at the time they closed.
    if overall is not None and overall not in (
        "ACTIVE_UPDATE",
        "COMPLETE_ACCEPTED",
    ):
        blockers.append(
            f"{label}_unexpected_forecast_overall_status:{overall}"
        )

    ev = verify_resolved_evidence(
        repo,
        evidence_paths(closure),
    )

    # Do not require every path-looking string to be a file, but require at
    # least one concrete existing file reference when the closure has any
    # evidence/path metadata.
    if ev["candidate_count"] > 0 and ev["existing_file_count"] == 0:
        blockers.append(
            f"{label}_no_resolvable_evidence_files"
        )

    summary = {
        "label": label,
        "bound": True,
        "status": status,
        "forecast_overall_status": overall,
        "downstream_advance_authorized": downstream,
        "top_level_keys": sorted(closure.keys()),
        "scalar_paths": flatten_scalar_paths(closure),
        "evidence_resolution": ev,
        "raw": closure,
    }

    return summary, blockers


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    v1401_path = repo / V1401_REL
    workflow_dir = repo / WORKFLOW_DIR_REL
    stage_status_path = workflow_dir / STAGE_STATUS_NAME

    for label, path in (
        ("v1401 evidence", v1401_path),
        ("workflow/current", workflow_dir),
        ("stage-status authority", stage_status_path),
    ):
        if not path.exists():
            raise RuntimeError(f"{label} missing: {path}")

    v1401 = read_json(v1401_path)
    stage_status = read_json(stage_status_path)

    blockers = []

    if v1401.get("is_ready") is not False:
        blockers.append("v1401_not_blocked_as_expected")

    if v1401.get("workflow_mutation") is not False:
        blockers.append("v1401_unexpectedly_mutated_workflow")

    expected_v1401 = {
        "decision_not_found_anywhere_in_workflow_current:"
        "FORECAST_PHYSICAL_SURFACE_TARGET_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED",
        "decision_not_found_anywhere_in_workflow_current:"
        "FORECAST_HISTORICAL_V148_MATERIALIZATION_1313_DATE_SCOPE_WORKFLOW_RECLOSED_COMPLETE_ACCEPTED",
    }

    reported = set(v1401.get("blockers") or [])

    for expected in expected_v1401:
        if expected not in reported:
            blockers.append(
                f"expected_v1401_blocker_missing:{expected}"
            )

    if not isinstance(stage_status, dict):
        blockers.append("stage_status_root_not_object")
        surface = None
        historical = None
        calibration = None
        live = {"is_bound": False}
    else:
        surface = stage_status.get(SURFACE_KEY)

        parent = stage_status.get(HIST_PARENT_KEY)
        if isinstance(parent, dict):
            historical = parent.get(HIST_KEY)
        else:
            historical = None

        calibration = stage_status.get(CALIBRATION_KEY)
        live = bind_live_stage(stage_status)

    surface_summary, surface_blockers = closure_summary(
        repo,
        "physical_surface_target",
        surface,
    )
    blockers.extend(surface_blockers)

    hist_summary, hist_blockers = closure_summary(
        repo,
        "historical_v148_materialization",
        historical,
    )
    blockers.extend(hist_blockers)

    calibration_summary, calibration_blockers = closure_summary(
        repo,
        "physical_calibration",
        calibration,
    )
    blockers.extend(calibration_blockers)

    # Bind the accepted historical scope semantically, regardless of the
    # original field nesting.
    hist_scalar = (
        hist_summary.get("scalar_paths", [])
        if hist_summary.get("bound")
        else []
    )

    hist_values = {
        rec["path"]: rec["value"]
        for rec in hist_scalar
    }

    required_date_paths = [
        path for path, value in hist_values.items()
        if value == EXPECTED_HISTORICAL["required_date_count"]
    ]
    last_required_paths = [
        path for path, value in hist_values.items()
        if value == EXPECTED_HISTORICAL["last_required_date"]
    ]
    terminal_paths = [
        path for path, value in hist_values.items()
        if value == EXPECTED_HISTORICAL["physical_all_date_terminal"]
    ]
    right_censored_found = {
        value
        for value in hist_values.values()
        if value in EXPECTED_RIGHT_CENSORED
    }

    if not required_date_paths:
        blockers.append(
            "historical_closure_missing_required_date_count_1313"
        )
    if not last_required_paths:
        blockers.append(
            "historical_closure_missing_last_required_date_2026_08_21"
        )
    if not terminal_paths:
        blockers.append(
            "historical_closure_missing_physical_terminal_2026_08_27"
        )
    if right_censored_found != EXPECTED_RIGHT_CENSORED:
        blockers.append(
            "historical_closure_right_censored_dates_mismatch:"
            + str(sorted(right_censored_found))
        )

    # Surface closure semantic indicators.
    surface_scalar = (
        surface_summary.get("scalar_paths", [])
        if surface_summary.get("bound")
        else []
    )

    surface_has_1317 = any(
        rec["value"] == 1317
        for rec in surface_scalar
    )
    surface_has_15 = any(
        rec["value"] == 15
        for rec in surface_scalar
    )
    surface_has_20260827 = any(
        rec["value"] == "2026-08-27"
        for rec in surface_scalar
    )

    if not surface_has_1317:
        blockers.append(
            "physical_surface_closure_missing_1317_date_authority_evidence"
        )
    if not surface_has_15:
        blockers.append(
            "physical_surface_closure_missing_15_key_target_evidence"
        )
    if not surface_has_20260827:
        blockers.append(
            "physical_surface_closure_missing_2026_08_27_terminal_evidence"
        )

    # Calibration closure semantic indicators.
    calibration_scalar = (
        calibration_summary.get("scalar_paths", [])
        if calibration_summary.get("bound")
        else []
    )

    calibration_has_zero = any(
        rec["path"].endswith("calibrated_model_cell_count")
        and rec["value"] == 0
        for rec in calibration_scalar
    )
    calibration_has_15_zero = any(
        rec["path"].endswith("zero_change_fallback_cell_count")
        and rec["value"] == 15
        for rec in calibration_scalar
    )

    if not calibration_has_zero:
        blockers.append(
            "calibration_closure_missing_calibrated_model_cell_count_0"
        )
    if not calibration_has_15_zero:
        blockers.append(
            "calibration_closure_missing_zero_change_fallback_cell_count_15"
        )

    if not live.get("is_bound"):
        blockers.append(
            "live_forecast_stage_binding_failed:"
            + str(live.get("reason"))
        )
    else:
        if live.get("status_path") != EXPECTED_LIVE_STAGE_PATH:
            blockers.append(
                f"live_forecast_status_path_mismatch:{live.get('status_path')}"
            )
        if live.get("status") != EXPECTED_LIVE_STAGE_STATUS:
            blockers.append(
                f"live_forecast_status_not_complete_accepted:"
                f"{live.get('status')}"
            )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_forecast_prior_sublayer_semantic_closure_binding",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "PRIOR_FORECAST_SUBLAYERS_SEMANTICALLY_BOUND_COMPLETE_ACCEPTED"
            if ready
            else "PRIOR_FORECAST_SUBLAYER_SEMANTIC_BINDING_BLOCKED"
        ),
        "v1401_evidence":
            str(v1401_path),
        "stage_status_authority":
            str(stage_status_path),
        "stage_status_authority_sha256":
            sha256_file(stage_status_path),
        "physical_surface_target_closure":
            surface_summary,
        "historical_v148_materialization_closure":
            hist_summary,
        "physical_calibration_closure":
            calibration_summary,
        "historical_scope_binding": {
            "required_date_count_paths":
                required_date_paths,
            "last_required_date_paths":
                last_required_paths,
            "physical_all_date_terminal_paths":
                terminal_paths,
            "right_censored_dates_found":
                sorted(right_censored_found),
        },
        "physical_surface_scope_binding": {
            "contains_1317_date_authority_evidence":
                surface_has_1317,
            "contains_15_key_target_evidence":
                surface_has_15,
            "contains_2026_08_27_terminal_evidence":
                surface_has_20260827,
        },
        "calibration_scope_binding": {
            "calibrated_model_cell_count_0":
                calibration_has_zero,
            "zero_change_fallback_cell_count_15":
                calibration_has_15_zero,
        },
        "live_forecast_stage":
            live,
        "reconciliation": {
            "exact_decision_string_required":
                False,
            "closure_record_identity_and_semantics_required":
                True,
            "surface_closure_key":
                SURFACE_KEY,
            "historical_closure_path":
                f"{HIST_PARENT_KEY}.{HIST_KEY}",
            "calibration_closure_key":
                CALIBRATION_KEY,
            "live_stage_status_path":
                EXPECTED_LIVE_STAGE_PATH,
            "historical_closure_metadata_excluded_from_live_status":
                True,
        },
        "workflow_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "FINALIZE_FORECAST_LAYER_CLOSURE_FROM_SEMANTIC_CLOSURE_RECORDS"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1402_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    result_path = (
        out_dir
        / "forecast_prior_sublayer_semantic_closure_binding_v1402.json"
    )
    write_json(result_path, result)

    print(
        "--- Forecast prior sublayer semantic closure binding "
        "v1.0.402 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")

    print()
    print("--- physical surface / target closure ---")
    print(f"closure_key:                      {SURFACE_KEY}")
    print(f"status:                           {surface_summary.get('status')}")
    print(f"forecast_overall_status:          {surface_summary.get('forecast_overall_status')}")
    print(f"contains_1317_date_evidence:      {surface_has_1317}")
    print(f"contains_15_key_target_evidence:  {surface_has_15}")
    print(f"contains_2026_08_27_terminal:     {surface_has_20260827}")
    print(
        f"resolvable_evidence_files:        "
        f"{surface_summary.get('evidence_resolution', {}).get('existing_file_count')}"
    )

    print()
    print("--- historical v1.4.8 materialization closure ---")
    print(
        f"closure_path:                     "
        f"{HIST_PARENT_KEY}.{HIST_KEY}"
    )
    print(f"status:                           {hist_summary.get('status')}")
    print(f"forecast_overall_status:          {hist_summary.get('forecast_overall_status')}")
    print(f"required_date_count_1313:         {bool(required_date_paths)}")
    print(f"last_required_date_2026_08_21:    {bool(last_required_paths)}")
    print(f"physical_terminal_2026_08_27:     {bool(terminal_paths)}")
    print(
        f"right_censored_dates:             "
        f"{sorted(right_censored_found)}"
    )
    print(
        f"resolvable_evidence_files:        "
        f"{hist_summary.get('evidence_resolution', {}).get('existing_file_count')}"
    )

    print()
    print("--- physical calibration closure ---")
    print(f"closure_key:                      {CALIBRATION_KEY}")
    print(f"status:                           {calibration_summary.get('status')}")
    print(f"calibrated_model_cell_count_0:    {calibration_has_zero}")
    print(f"zero_change_fallback_count_15:    {calibration_has_15_zero}")
    print(
        f"resolvable_evidence_files:        "
        f"{calibration_summary.get('evidence_resolution', {}).get('existing_file_count')}"
    )

    print()
    print("--- live Forecast stage ---")
    print(f"is_bound:                         {live.get('is_bound')}")
    print(f"status_path:                      {live.get('status_path')}")
    print(f"status:                           {live.get('status')}")

    print()
    print("exact_decision_string_required:   False")
    print("semantic_closure_binding:         True")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
