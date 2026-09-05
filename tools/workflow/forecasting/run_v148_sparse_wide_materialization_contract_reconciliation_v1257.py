
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.257"

V1256_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_full_history_materialization_design_wide_v1256/"
    "v148_full_history_materialization_design_wide_evidence_v1256.json"
)
V1256_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_full_history_materialization_design_wide_v1256/"
    "v148_full_history_materialization_design_wide_summary_v1256.json"
)
V1256_DATES_REL = Path(
    "artifacts/current_run/04_v148_full_history_materialization_design_wide_v1256/"
    "required_forecast_decision_dates_v1256.json"
)
V1255_SUMMARY_REL = Path(
    "artifacts/current_run/04_v220_forward_target_schema_binding_v1255/"
    "v220_wide_forward_target_schema_binding_summary_v1255.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_sparse_wide_materialization_contract_reconciliation_v1257"
)

EXPECTED_COORDINATES = {
    "atm": "atm_iv_30d",
    "skew": "skew_25delta",
    "term": "atm_term_slope",
}
EXPECTED_HORIZONS = [5, 10, 20, 40, 60]
EXPECTED_TARGET_KEY_COUNT = 15

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1256_evidence": repo / V1256_EVIDENCE_REL,
        "v1256_summary": repo / V1256_SUMMARY_REL,
        "v1256_dates": repo / V1256_DATES_REL,
        "v1255_summary": repo / V1255_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])

    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)

    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    s1256 = read_json(required["v1256_summary"])
    ev1256 = read_json(required["v1256_evidence"])
    dates_manifest = read_json(required["v1256_dates"])
    s1255 = read_json(required["v1255_summary"])

    if (
        s1256.get("decision")
        != "REQUIRED_DATE_SET_OR_WIDE_MATERIALIZATION_DESIGN_BLOCKED"
    ):
        raise RuntimeError(
            "v1.0.256 is not in expected sparse-row reconciliation state"
        )

    if (
        s1255.get("decision")
        != "V220_WIDE_FORWARD_TARGET_SCHEMA_BOUND"
    ):
        raise RuntimeError(
            "v1.0.255 wide forward-target schema is not proven"
        )

    scan = ev1256.get("v220_wide_date_scan") or {}
    hotpath = ev1256.get("expected_return_hotpath") or {}
    design = ev1256.get("materialization_design") or {}

    print(
        "--- v1.4.8 sparse-wide materialization contract reconciliation "
        "v1.0.257 ---"
    )
    print("Forecast replay:              NO")
    print("Forecast history read:        NO")
    print("v220 target rescan:           NO")
    print("model load:                   NO")
    print("source mutation:              NO")
    print()

    print("--- accepted wide-schema basis ---")
    print(
        f"date field:                   "
        f"{s1255.get('bound_date_field')}"
    )
    print(
        f"coordinates:                  "
        f"{s1255.get('bound_coordinates')}"
    )
    print(
        f"horizons:                     "
        f"{s1255.get('horizons')}"
    )
    print(
        f"global target key count:      "
        f"{s1255.get('forward_target_key_count')}"
    )
    print()

    print("--- v1.0.256 sparse-row evidence ---")
    print(
        f"v220 rows:                    "
        f"{scan.get('row_count')}"
    )
    print(
        f"all quote dates:              "
        f"{scan.get('all_date_count')}"
    )
    print(
        f"required dates:               "
        f"{scan.get('required_date_count')}"
    )
    print(
        f"rows missing >=1 target key:  "
        f"{scan.get('rows_missing_one_or_more_expected_target_keys')}"
    )
    print(
        f"unexpected target keys:       "
        f"{scan.get('unexpected_target_keys')}"
    )
    print(
        f"malformed rows:               "
        f"{scan.get('malformed_row_count')}"
    )
    print(
        f"rows missing quote_date:      "
        f"{scan.get('missing_date_count')}"
    )
    print(
        f"rows missing forward_targets: "
        f"{scan.get('missing_forward_targets_count')}"
    )
    print(
        f"usable coordinate counts:     "
        f"{scan.get('aggregate_coordinate_usable_counts')}"
    )
    print()

    blockers = []
    warnings = []

    # Global schema must still be exact.
    if s1255.get("bound_date_field") != "quote_date":
        blockers.append("accepted_date_field_not_quote_date")

    if s1255.get("bound_coordinates") != EXPECTED_COORDINATES:
        blockers.append(
            "accepted_coordinate_binding_changed:"
            f"{s1255.get('bound_coordinates')}"
        )

    if s1255.get("horizons") != EXPECTED_HORIZONS:
        blockers.append(
            "accepted_horizon_binding_changed:"
            f"{s1255.get('horizons')}"
        )

    if (
        int(s1255.get("forward_target_key_count") or 0)
        != EXPECTED_TARGET_KEY_COUNT
    ):
        blockers.append(
            "accepted_global_target_key_universe_not_15:"
            f"{s1255.get('forward_target_key_count')}"
        )

    # Physical row integrity still matters.
    for field in (
        "malformed_row_count",
        "missing_date_count",
        "missing_forward_targets_count",
    ):
        if int(scan.get(field) or 0) != 0:
            blockers.append(
                f"v220_row_integrity_failure:{field}:{scan.get(field)}"
            )

    if scan.get("unexpected_target_keys"):
        blockers.append(
            "unexpected_forward_target_keys_present:"
            + ",".join(scan.get("unexpected_target_keys") or [])
        )

    # This is the v1.0.256 correction:
    #
    # The global schema is 15 coordinate|horizon keys, but an individual row
    # is NOT required to contain every key. Surface-coordinate availability
    # is intentionally sparse and independent. Missing row-local target
    # records therefore express unavailable coordinate/horizon observations,
    # not schema corruption.
    sparse_missing_count = int(
        scan.get("rows_missing_one_or_more_expected_target_keys") or 0
    )

    if sparse_missing_count <= 0:
        warnings.append(
            "v220 sparse row-local target omission was not observed; "
            "reconciliation remains valid but expected sparsity is absent"
        )

    coord_counts = scan.get("aggregate_coordinate_usable_counts") or {}

    for coord in ("atm", "skew", "term"):
        if int(coord_counts.get(coord) or 0) <= 0:
            blockers.append(
                f"physical_coordinate_has_zero_usable_targets:{coord}"
            )

    required_dates = dates_manifest.get("dates") or []
    manifest_count = int(
        dates_manifest.get("date_count")
        if dates_manifest.get("date_count") is not None
        else len(required_dates)
    )

    if manifest_count != len(required_dates):
        blockers.append(
            f"required_date_manifest_count_mismatch:"
            f"{manifest_count}!={len(required_dates)}"
        )

    if manifest_count != int(scan.get("required_date_count") or 0):
        blockers.append(
            "required_date_manifest_disagrees_with_v1256_scan:"
            f"{manifest_count}!={scan.get('required_date_count')}"
        )

    if required_dates != sorted(required_dates):
        blockers.append(
            "required_date_manifest_not_strictly_sorted"
        )

    if len(required_dates) != len(set(required_dates)):
        blockers.append(
            "required_date_manifest_contains_duplicates"
        )

    if not required_dates:
        blockers.append("required_date_manifest_empty")

    if required_dates:
        if required_dates[0] != scan.get("first_required_date"):
            blockers.append(
                "required_date_manifest_first_date_mismatch:"
                f"{required_dates[0]}!={scan.get('first_required_date')}"
            )

        if required_dates[-1] != scan.get("last_required_date"):
            blockers.append(
                "required_date_manifest_last_date_mismatch:"
                f"{required_dates[-1]}!={scan.get('last_required_date')}"
            )

    # Hotpath binding from v1.0.256 is retained.
    hotpath_match_count = int(
        hotpath.get("match_count") or 0
    )
    hotpath_classes = hotpath.get("strategy_classes") or []
    recommended_next = hotpath.get("recommended_next_gates") or []

    if hotpath_match_count != 1:
        blockers.append(
            "expected_return_hotpath_count_not_one:"
            f"{hotpath_match_count}"
        )

    if hotpath_classes != ["general_list_consumer"]:
        blockers.append(
            "expected_return_hotpath_class_changed:"
            f"{hotpath_classes}"
        )

    if recommended_next != [
        "BUILD_EXPECTED_RETURN_PREFIX_VALUE_CACHE_PARITY_CANARY"
    ]:
        blockers.append(
            "expected_return_next_gate_not_exact_prefix_cache:"
            f"{recommended_next}"
        )

    ready = not blockers

    if ready:
        decision = (
            "REQUIRED_DATE_SET_AND_SPARSE_WIDE_MATERIALIZATION_DESIGN_PROVEN"
        )
        next_gate = (
            "BUILD_EXPECTED_RETURN_PREFIX_VALUE_CACHE_PARITY_CANARY"
        )
    else:
        decision = (
            "SPARSE_WIDE_MATERIALIZATION_CONTRACT_RECONCILIATION_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_GLOBAL_SCHEMA_MANIFEST_OR_HOTPATH_BINDING"
        )

    corrected_contract = {
        "global_forward_target_schema": {
            "date_field": "quote_date",
            "coordinates": EXPECTED_COORDINATES,
            "horizons": EXPECTED_HORIZONS,
            "target_key_count": EXPECTED_TARGET_KEY_COUNT,
        },
        "row_local_target_presence_rule": (
            "sparse_allowed: an individual v220 row may omit one or more "
            "coordinate|horizon target records; omission means that physical "
            "coordinate/horizon target is unavailable on that row"
        ),
        "required_date_membership_rule": (
            "include quote_date iff at least one PRESENT nested target record "
            "has target_found == true and finite(change)"
        ),
        "independent_coordinate_policy": True,
        "all_three_coordinates_required_same_row": False,
        "all_five_horizons_required_same_row": False,
        "rows_with_sparse_target_keys": sparse_missing_count,
        "required_date_count": manifest_count,
        "first_required_date": (
            required_dates[0]
            if required_dates
            else None
        ),
        "last_required_date": (
            required_dates[-1]
            if required_dates
            else None
        ),
        "expected_return_hotpath_class": (
            "general_list_consumer"
        ),
        "expected_return_next_optimization": (
            "prefix value cache parity canary"
        ),
        "restart_state_priming_parity_required": True,
        "full_history_materialization_authorized": False,
    }

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    corrected_contract_path = (
        out_dir
        / "sparse_wide_materialization_contract_v1257.json"
    )
    write_json(
        corrected_contract_path,
        corrected_contract,
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_sparse_wide_materialization_contract_"
            "reconciliation_evidence"
        ),
        "runtime_version": VERSION,
        "v1255_accepted_schema_summary": s1255,
        "v1256_scan_reused": scan,
        "v1256_required_date_manifest_reused": dates_manifest,
        "v1256_hotpath_reused": hotpath,
        "v1256_materialization_design_reused": design,
        "corrected_sparse_row_contract": corrected_contract,
        "forecast_replay_used": False,
        "forecast_history_read_used": False,
        "v220_target_rescan_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_sparse_wide_materialization_contract_reconciliation_"
        "evidence_v1257.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_sparse_wide_materialization_contract_"
            "reconciliation_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "global_forward_target_key_count": EXPECTED_TARGET_KEY_COUNT,
        "rows_with_sparse_target_keys": sparse_missing_count,
        "row_local_missing_target_keys_allowed": True,
        "independent_coordinate_policy": True,
        "required_decision_date_count": manifest_count,
        "first_required_date": (
            required_dates[0]
            if required_dates
            else None
        ),
        "last_required_date": (
            required_dates[-1]
            if required_dates
            else None
        ),
        "expected_return_hotpath_match_count": hotpath_match_count,
        "expected_return_hotpath_strategy_classes": hotpath_classes,
        "known_three_date_iter_row_yields": (
            s1256.get("known_three_date_iter_row_yields")
        ),
        "restart_state_priming_parity_required": True,
        "full_history_materialization_authorized": False,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "corrected_contract": str(
            corrected_contract_path
        ),
        "evidence": str(
            evidence_path
        ),
    }

    summary_path = (
        out_dir
        / "v148_sparse_wide_materialization_contract_reconciliation_"
        "summary_v1257.json"
    )
    write_json(
        summary_path,
        summary,
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        f"global_target_key_count:      "
        f"{EXPECTED_TARGET_KEY_COUNT}"
    )
    print(
        f"rows_with_sparse_target_keys: "
        f"{sparse_missing_count}"
    )
    print(
        "row_local_missing_keys_allowed: True"
    )
    print(
        "independent_coordinate_policy: True"
    )
    print(
        f"required_decision_dates:      "
        f"{manifest_count}"
    )
    print(
        f"first_required_date:          "
        f"{required_dates[0] if required_dates else None}"
    )
    print(
        f"last_required_date:           "
        f"{required_dates[-1] if required_dates else None}"
    )
    print(
        f"expected_return_hotpaths:     "
        f"{hotpath_match_count}"
    )
    print(
        f"hotpath_strategy_classes:     "
        f"{hotpath_classes}"
    )
    print(
        f"known_three_date_iter_yields: "
        f"{s1256.get('known_three_date_iter_row_yields')}"
    )
    print(
        "restart_state_priming_parity_required: True"
    )
    print("Forecast replay used:         False")
    print("Forecast history read used:   False")
    print("v220 target rescan used:      False")
    print("full_history_authorized:      False")
    print(
        f"warning_count:                "
        f"{len(warnings)}"
    )
    for warning in warnings:
        print(f"  WARNING: {warning}")
    print(
        f"blocker_count:                "
        f"{len(blockers)}"
    )
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(
        f"corrected_contract:           "
        f"{corrected_contract_path}"
    )
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
