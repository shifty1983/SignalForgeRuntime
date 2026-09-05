
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.388"

V1387_REL = Path(
    "artifacts/current_run/"
    "04_forecast_logical_combined_calibration_panel_validation_v1387/"
    "forecast_logical_combined_calibration_panel_validation_v1387.json"
)

OLD_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_binding_v1332"
)
OLD_PANEL_REL = OLD_ROOT_REL / "physical_forecast_calibration_panel_v1332.jsonl"
OLD_EVIDENCE_REL = OLD_ROOT_REL / "physical_forecast_calibration_panel_binding_v1332.json"

SIDECAR_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1383/"
    "physical_forecast_calibration_panel_additive_31_dates_v1383.jsonl"
)
SIDECAR_PRODUCER_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1383/"
    "physical_forecast_calibration_panel_binding_v1383_producer.json"
)
V1386_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_sidecar_producer_native_label_availability_reconciliation_v1386/"
    "forecast_v1332_sidecar_producer_native_label_availability_reconciliation_v1386.json"
)

ORIGINAL_AUTH_REL = Path(
    "artifacts/current_run/"
    "04_v148_full_history_materialization_design_wide_v1256/"
    "required_forecast_decision_dates_v1256.json"
)
CORRECTED_AUTH_REL = Path(
    "artifacts/current_run/"
    "04_v1256_corrected_current_scope_date_authority_v1358/"
    "required_forecast_decision_dates_current_scope_v1358.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_logical_combined_panel_sparse_target_reconciliation_v1388"
)

EXPECTED_TARGET_KEYS = (
    "atm_iv_change",
    "skew_25delta_iv_change",
    "atm_term_slope_change",
)
EXPECTED_HORIZONS = (5, 10, 20, 40, 60)

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0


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
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "mtime_ns": path.stat().st_mtime_ns,
    }


def free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024 ** 3)


def find_date_list(obj: Any) -> list[str]:
    if isinstance(obj, dict):
        for key in (
            "dates",
            "required_dates",
            "required_forecast_decision_dates",
            "target_dates",
        ):
            value = obj.get(key)
            if (
                isinstance(value, list)
                and value
                and all(isinstance(x, str) for x in value)
            ):
                return value
        for value in obj.values():
            found = find_date_list(value)
            if found:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = find_date_list(value)
            if found:
                return found
    return []


def scan_panel(
    path: Path,
    *,
    progress_label: str,
) -> dict[str, Any]:
    rows = 0
    dates = set()
    symbols = set()
    horizons = set()
    schema_union = set()
    target_key_union = set()

    missing_join = 0
    duplicate_join = 0
    current_date = None
    current_keys = set()
    closed_dates = set()
    date_reentry = 0

    source_present = 0
    source_absent = 0
    source_other = 0

    realization_present = 0
    realization_missing = 0
    chronology_failure = 0

    unavailable_with_nonnull_target = 0
    target_container_missing = 0
    target_key_contract_failure = 0

    nonnull_distribution_when_realized = Counter()
    coordinate_counts = {
        target: {str(h): 0 for h in EXPECTED_HORIZONS}
        for target in EXPECTED_TARGET_KEYS
    }
    coordinate_null_counts_when_realized = {
        target: {str(h): 0 for h in EXPECTED_HORIZONS}
        for target in EXPECTED_TARGET_KEYS
    }

    first_date = None
    last_date = None
    earliest_realization = None
    latest_realization = None

    for line in path.open("r", encoding="utf-8"):
        line = line.strip()
        if not line:
            continue

        row = json.loads(line)
        if not isinstance(row, dict):
            continue

        rows += 1
        if rows % 250000 == 0:
            print(f"{progress_label}: {rows:,} rows dates={len(dates)}")

        schema_union.update(row.keys())

        symbol = row.get("symbol")
        decision = row.get("decision_date")
        horizon = row.get("horizon")
        present = row.get("target_row_present")
        observed = row.get("target_realization_date")
        targets = row.get("targets")

        if isinstance(symbol, str):
            symbols.add(symbol)
        if isinstance(decision, str):
            dates.add(decision)
            if first_date is None:
                first_date = decision
            last_date = decision
        if horizon is not None:
            horizons.add(horizon)

        if not isinstance(decision, str) or symbol is None or horizon is None:
            missing_join += 1
        else:
            if current_date != decision:
                if current_date is not None:
                    closed_dates.add(current_date)
                if decision in closed_dates:
                    date_reentry += 1
                current_date = decision
                current_keys = set()

            key = (str(symbol), str(horizon))
            if key in current_keys:
                duplicate_join += 1
            current_keys.add(key)

        if present is True:
            source_present += 1
        elif present is False:
            source_absent += 1
        else:
            source_other += 1

        if not isinstance(targets, dict):
            target_container_missing += 1
            targets = {}
        else:
            target_key_union.update(targets.keys())
            if set(targets.keys()) != set(EXPECTED_TARGET_KEYS):
                target_key_contract_failure += 1

        nonnull_count = sum(
            1 for key in EXPECTED_TARGET_KEYS
            if targets.get(key) is not None
        )

        if isinstance(observed, str):
            realization_present += 1

            if not isinstance(decision, str) or observed <= decision:
                chronology_failure += 1

            if earliest_realization is None or observed < earliest_realization:
                earliest_realization = observed
            if latest_realization is None or observed > latest_realization:
                latest_realization = observed

            nonnull_distribution_when_realized[str(nonnull_count)] += 1

            # Producer-native sparse target contract:
            # coordinate availability is independent once a realization date
            # exists. Null scalars remain missing for that cell, not row defects.
            for key in EXPECTED_TARGET_KEYS:
                if targets.get(key) is not None:
                    coordinate_counts[key][str(horizon)] += 1
                else:
                    coordinate_null_counts_when_realized[key][str(horizon)] += 1

        else:
            realization_missing += 1
            if nonnull_count != 0:
                unavailable_with_nonnull_target += 1

    return {
        "row_count": rows,
        "decision_dates": sorted(dates),
        "decision_date_count": len(dates),
        "first_decision_date": first_date,
        "last_decision_date": last_date,
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "schema_union": sorted(schema_union),
        "target_key_union": sorted(target_key_union),
        "join_keys_missing_row_count": missing_join,
        "duplicate_join_key_count": duplicate_join,
        "date_reentry_count": date_reentry,
        "source_target_present_count": source_present,
        "source_target_absent_count": source_absent,
        "source_target_other_count": source_other,
        "realization_present_count": realization_present,
        "realization_missing_count": realization_missing,
        "chronology_failure_count": chronology_failure,
        "unavailable_with_nonnull_target_count":
            unavailable_with_nonnull_target,
        "target_container_missing_count": target_container_missing,
        "target_key_contract_failure_count": target_key_contract_failure,
        "nonnull_target_count_distribution_when_realized":
            dict(sorted(
                nonnull_distribution_when_realized.items(),
                key=lambda kv: int(kv[0]),
            )),
        "coordinate_nonnull_counts": coordinate_counts,
        "coordinate_null_counts_when_realized":
            coordinate_null_counts_when_realized,
        "target_realization_earliest": earliest_realization,
        "target_realization_latest": latest_realization,
    }


def combined_coordinate_counts(
    a: dict[str, Any],
    b: dict[str, Any],
) -> dict[str, dict[str, int]]:
    out = {}
    for target in EXPECTED_TARGET_KEYS:
        out[target] = {}
        for horizon in EXPECTED_HORIZONS:
            h = str(horizon)
            out[target][h] = (
                a["coordinate_nonnull_counts"][target][h]
                + b["coordinate_nonnull_counts"][target][h]
            )
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1387_path = repo / V1387_REL
    old_panel = repo / OLD_PANEL_REL
    old_evidence_path = repo / OLD_EVIDENCE_REL
    sidecar = repo / SIDECAR_REL
    sidecar_producer_path = repo / SIDECAR_PRODUCER_REL
    v1386_path = repo / V1386_REL
    original_auth = repo / ORIGINAL_AUTH_REL
    corrected_auth = repo / CORRECTED_AUTH_REL

    for label, path in (
        ("v1387 evidence", v1387_path),
        ("old v1332 panel", old_panel),
        ("old v1332 evidence", old_evidence_path),
        ("accepted sidecar", sidecar),
        ("sidecar producer evidence", sidecar_producer_path),
        ("v1386 acceptance", v1386_path),
        ("old date authority", original_auth),
        ("corrected date authority", corrected_auth),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1387 = read_json(v1387_path)
    old_evidence = read_json(old_evidence_path)
    sidecar_producer = read_json(sidecar_producer_path)
    v1386 = read_json(v1386_path)

    if v1387.get("decision") != (
        "V1332_PLUS_V1383_LOGICAL_COMBINED_CALIBRATION_PANEL_BLOCKED"
    ):
        raise RuntimeError("v1387 decision mismatch")
    if v1387.get("blockers") != [
        "old_panel_available_labels_incomplete"
    ]:
        raise RuntimeError(
            f"unexpected v1387 blockers: {v1387.get('blockers')!r}"
        )

    if old_evidence.get("is_ready") is not True:
        raise RuntimeError("old v1332 evidence is not ready")
    if old_evidence.get("blocker_count") != 0:
        raise RuntimeError("old v1332 evidence has blockers")

    correction = old_evidence.get("correction_from_v1331") or {}
    correction_text = json.dumps(correction, sort_keys=True).lower()

    if "sparse" not in correction_text:
        raise RuntimeError(
            "old v1332 evidence does not explicitly bind per-row sparse targets"
        )
    if "15" not in correction_text:
        raise RuntimeError(
            "old v1332 correction does not mention the 15-key file-wide contract"
        )
    if correction.get("semantic_change") is not False:
        raise RuntimeError(
            "old v1332 correction semantic_change is not False"
        )

    if sidecar_producer.get("is_ready") is not True:
        raise RuntimeError("sidecar producer evidence not ready")
    if sidecar_producer.get("blocker_count") != 0:
        raise RuntimeError("sidecar producer evidence has blockers")

    if v1386.get("is_ready") is not True:
        raise RuntimeError("v1386 is not ready")
    if v1386.get("sidecar_status") != "COMPLETE_ACCEPTED":
        raise RuntimeError("v1386 sidecar is not COMPLETE_ACCEPTED")

    old_dates = find_date_list(read_json(original_auth))
    corrected_dates = find_date_list(read_json(corrected_auth))
    additive_dates = sorted(set(corrected_dates) - set(old_dates))

    if len(old_dates) != 1282:
        raise RuntimeError("old date authority count is not 1282")
    if len(corrected_dates) != 1313:
        raise RuntimeError("corrected date authority count is not 1313")
    if len(additive_dates) != 31:
        raise RuntimeError("additive date authority count is not 31")

    disk_free = free_gib(repo)
    post_reserve = disk_free - RESERVE_GIB
    if post_reserve < HARD_FLOOR_GIB:
        raise RuntimeError(
            f"disk governance failed: free={disk_free:.3f} "
            f"post_reserve={post_reserve:.3f}"
        )

    old_before = snapshot(old_panel)
    sidecar_before = snapshot(sidecar)

    print("--- sparse-target logical combined panel reconciliation ---")
    print(f"disk_free_gib:                    {disk_free:.3f}")
    print(f"post_reserve_free_gib:            {post_reserve:.3f}")
    print("v1387_blocker:                    old_panel_available_labels_incomplete")
    print("producer_native_sparse_targets:   True")
    print("combined_panel_materialization:   False")
    print("old_panel_scan:                   START")

    old_summary = scan_panel(
        old_panel,
        progress_label="old v1332 panel",
    )

    print("old_panel_scan:                   COMPLETE")
    print("sidecar_scan:                     START")

    sidecar_summary = scan_panel(
        sidecar,
        progress_label="accepted v1383 sidecar",
    )

    print("sidecar_scan:                     COMPLETE")

    old_after = snapshot(old_panel)
    sidecar_after = snapshot(sidecar)

    old_panel_dates = set(old_summary["decision_dates"])
    sidecar_dates = set(sidecar_summary["decision_dates"])
    overlap_dates = sorted(old_panel_dates & sidecar_dates)
    combined_dates = sorted(old_panel_dates | sidecar_dates)

    combined_counts = combined_coordinate_counts(
        old_summary,
        sidecar_summary,
    )

    blockers = []

    if old_before != old_after:
        blockers.append("old_panel_changed_during_validation")
    if sidecar_before != sidecar_after:
        blockers.append("sidecar_changed_during_validation")

    if old_summary["schema_union"] != sidecar_summary["schema_union"]:
        blockers.append("schema_mismatch_between_base_and_sidecar")

    if old_summary["target_key_union"] != sorted(EXPECTED_TARGET_KEYS):
        blockers.append("old_panel_target_key_union_mismatch")
    if sidecar_summary["target_key_union"] != sorted(EXPECTED_TARGET_KEYS):
        blockers.append("sidecar_target_key_union_mismatch")

    if old_summary["target_container_missing_count"] != 0:
        blockers.append("old_panel_missing_targets_container")
    if sidecar_summary["target_container_missing_count"] != 0:
        blockers.append("sidecar_missing_targets_container")

    if old_summary["target_key_contract_failure_count"] != 0:
        blockers.append("old_panel_row_target_key_contract_failure")
    if sidecar_summary["target_key_contract_failure_count"] != 0:
        blockers.append("sidecar_row_target_key_contract_failure")

    if old_summary["join_keys_missing_row_count"] != 0:
        blockers.append("old_panel_missing_join_keys")
    if sidecar_summary["join_keys_missing_row_count"] != 0:
        blockers.append("sidecar_missing_join_keys")

    if old_summary["duplicate_join_key_count"] != 0:
        blockers.append("old_panel_duplicate_join_keys")
    if sidecar_summary["duplicate_join_key_count"] != 0:
        blockers.append("sidecar_duplicate_join_keys")

    if old_summary["date_reentry_count"] != 0:
        blockers.append("old_panel_date_reentry")
    if sidecar_summary["date_reentry_count"] != 0:
        blockers.append("sidecar_date_reentry")

    if overlap_dates:
        blockers.append("base_sidecar_decision_date_overlap")

    if sidecar_dates != set(additive_dates):
        blockers.append("sidecar_not_exact_additive_date_set")

    if old_summary["source_target_other_count"] != 0:
        blockers.append("old_panel_invalid_target_presence_state")
    if sidecar_summary["source_target_other_count"] != 0:
        blockers.append("sidecar_invalid_target_presence_state")

    if old_summary["chronology_failure_count"] != 0:
        blockers.append("old_panel_realization_chronology_failure")
    if sidecar_summary["chronology_failure_count"] != 0:
        blockers.append("sidecar_realization_chronology_failure")

    # Strong producer-native rule: when no realization exists, all coordinate
    # outcomes must remain null. When realization exists, each coordinate is
    # independently available/null under the accepted sparse-target contract.
    if old_summary["unavailable_with_nonnull_target_count"] != 0:
        blockers.append("old_panel_nonnull_target_without_realization")
    if sidecar_summary["unavailable_with_nonnull_target_count"] != 0:
        blockers.append("sidecar_nonnull_target_without_realization")

    # All 15 calibration cells must have at least some actual physical label
    # evidence in the logical combined panel.
    empty_cells = []
    for target in EXPECTED_TARGET_KEYS:
        for horizon in EXPECTED_HORIZONS:
            if combined_counts[target][str(horizon)] <= 0:
                empty_cells.append(f"{target}|{horizon}")

    if empty_cells:
        blockers.append(
            "logical_combined_panel_has_empty_physical_calibration_cells:"
            + ",".join(empty_cells)
        )

    # Reconcile producer row/source-presence counts.
    if old_evidence.get("forecast_row_count") != old_summary["row_count"]:
        blockers.append("old_panel_row_count_mismatch_with_producer")
    if (
        old_evidence.get("target_join_present_count")
        != old_summary["source_target_present_count"]
    ):
        blockers.append("old_source_target_present_count_mismatch")
    if (
        old_evidence.get("target_join_missing_count")
        != old_summary["source_target_absent_count"]
    ):
        blockers.append("old_source_target_absent_count_mismatch")

    if (
        sidecar_producer.get("forecast_row_count")
        != sidecar_summary["row_count"]
    ):
        blockers.append("sidecar_row_count_mismatch_with_producer")
    if (
        sidecar_producer.get("target_join_present_count")
        != sidecar_summary["source_target_present_count"]
    ):
        blockers.append("sidecar_source_target_present_count_mismatch")
    if (
        sidecar_producer.get("target_join_missing_count")
        != sidecar_summary["source_target_absent_count"]
    ):
        blockers.append("sidecar_source_target_absent_count_mismatch")

    combined_row_count = (
        old_summary["row_count"] + sidecar_summary["row_count"]
    )

    logical_manifest = {
        "contract":
            "signalforge_logical_combined_physical_forecast_calibration_panel",
        "version": VERSION,
        "status": "READY" if not blockers else "BLOCKED",
        "storage_mode": "TWO_FILE_LOGICAL_UNION_NO_COPY",
        "components_in_order": [
            {
                "role": "accepted_base_panel",
                "path": str(old_panel),
                "sha256": old_after["sha256"],
                "size_bytes": old_after["size_bytes"],
                "row_count": old_summary["row_count"],
                "decision_date_count": old_summary["decision_date_count"],
                "first_decision_date": old_summary["first_decision_date"],
                "last_decision_date": old_summary["last_decision_date"],
            },
            {
                "role": "accepted_additive_sidecar",
                "path": str(sidecar),
                "sha256": sidecar_after["sha256"],
                "size_bytes": sidecar_after["size_bytes"],
                "row_count": sidecar_summary["row_count"],
                "decision_date_count": sidecar_summary["decision_date_count"],
                "first_decision_date": sidecar_summary["first_decision_date"],
                "last_decision_date": sidecar_summary["last_decision_date"],
            },
        ],
        "logical_read_contract": (
            "stream base panel then sidecar; schema-identical logical union; "
            "do not concatenate or rewrite"
        ),
        "join_key": ["symbol", "decision_date", "horizon"],
        "physical_target_coordinates": list(EXPECTED_TARGET_KEYS),
        "horizons": list(EXPECTED_HORIZONS),
        "producer_native_sparse_target_contract": (
            "when target_realization_date exists, each physical coordinate "
            "may independently be non-null or null; null is coordinate-level "
            "missingness, not a row defect"
        ),
        "row_level_realization_rule": (
            "when target_realization_date is null, all physical target "
            "coordinates must be null"
        ),
        "cell_training_label_rule": (
            "for calibration cell (coordinate,horizon), target scalar must be "
            "non-null and target_realization_date < prediction_decision_date"
        ),
        "coordinate_nonnull_counts": combined_counts,
        "combined_row_count": combined_row_count,
        "combined_decision_date_count": len(combined_dates),
        "combined_first_decision_date":
            combined_dates[0] if combined_dates else None,
        "combined_last_decision_date":
            combined_dates[-1] if combined_dates else None,
        "cross_file_decision_date_overlap_count": len(overlap_dates),
    }

    ready = not blockers
    logical_manifest["status"] = "READY" if ready else "BLOCKED"

    result = {
        "artifact_type":
            "signalforge_forecast_logical_combined_panel_sparse_target_reconciliation",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1332_PLUS_V1383_LOGICAL_COMBINED_CALIBRATION_PANEL_READY"
            if ready
            else "V1332_PLUS_V1383_SPARSE_TARGET_RECONCILIATION_BLOCKED"
        ),
        "reconciled_v1387_blocker":
            "old_panel_available_labels_incomplete",
        "reconciliation": {
            "v1387_validator_defect": (
                "required all three physical coordinates non-null on every "
                "row with a target realization"
            ),
            "accepted_v1332_contract": (
                "per-row target keys may be sparse; file-wide contract covers "
                "all physical coordinates"
            ),
            "semantic_change": False,
            "old_panel_rebuild": False,
            "sidecar_rebuild": False,
        },
        "old_panel_summary": old_summary,
        "sidecar_summary": sidecar_summary,
        "combined_coordinate_nonnull_counts": combined_counts,
        "logical_combined_manifest": logical_manifest,
        "old_panel_unchanged": old_before == old_after,
        "sidecar_unchanged": sidecar_before == sidecar_after,
        "combined_panel_materialization": False,
        "producer_rerun": False,
        "full_v1332_rebuild": False,
        "historical_forecast_replay": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "BIND_V1333_CALIBRATION_PRODUCER_TO_LOGICAL_COMBINED_PANEL"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1388_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = (
        out_dir
        / "logical_combined_calibration_panel_manifest_v1388.json"
    )
    write_json(manifest_path, logical_manifest)

    result_path = (
        out_dir
        / "forecast_logical_combined_panel_sparse_target_reconciliation_v1388.json"
    )
    write_json(result_path, result)

    print()
    print("--- Forecast logical combined sparse-target reconciliation v1.0.388 ---")
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print("reconciled_v1387_blocker:         old_panel_available_labels_incomplete")
    print("producer_native_sparse_targets:   True")
    print(f"old_panel_rows:                   {old_summary['row_count']}")
    print(f"old_panel_decision_dates:         {old_summary['decision_date_count']}")
    print(f"sidecar_rows:                     {sidecar_summary['row_count']}")
    print(f"sidecar_decision_dates:           {sidecar_summary['decision_date_count']}")
    print(f"combined_rows:                    {combined_row_count}")
    print(f"combined_decision_dates:          {len(combined_dates)}")
    print(f"schema_exact_match:               {old_summary['schema_union'] == sidecar_summary['schema_union']}")
    print(f"cross_file_date_overlap_count:    {len(overlap_dates)}")
    print(f"old_realization_chronology_failures:{old_summary['chronology_failure_count']}")
    print(f"sidecar_realization_chronology_failures:{sidecar_summary['chronology_failure_count']}")
    print(f"old_nonnull_without_realization:  {old_summary['unavailable_with_nonnull_target_count']}")
    print(f"sidecar_nonnull_without_realization:{sidecar_summary['unavailable_with_nonnull_target_count']}")
    print(f"old_realized_nonnull_distribution:{old_summary['nonnull_target_count_distribution_when_realized']}")
    print(f"sidecar_realized_nonnull_distribution:{sidecar_summary['nonnull_target_count_distribution_when_realized']}")
    print()
    print("--- combined coordinate non-null counts ---")
    for target in EXPECTED_TARGET_KEYS:
        print(f"{target}: {combined_counts[target]}")
    print()
    print(f"old_panel_unchanged:              {old_before == old_after}")
    print(f"sidecar_unchanged:                {sidecar_before == sidecar_after}")
    print("combined_panel_materialization:   False")
    print("producer_rerun:                   False")
    print("full_v1332_rebuild:               False")
    print("historical_forecast_replay:       False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"logical_manifest:                 {manifest_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
