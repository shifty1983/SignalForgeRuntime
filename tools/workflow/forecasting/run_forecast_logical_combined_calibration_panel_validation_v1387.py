
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.387"

OLD_PANEL_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_binding_v1332"
)
OLD_PANEL_REL = (
    OLD_PANEL_ROOT_REL /
    "physical_forecast_calibration_panel_v1332.jsonl"
)
OLD_EVIDENCE_REL = (
    OLD_PANEL_ROOT_REL /
    "physical_forecast_calibration_panel_binding_v1332.json"
)

SIDECAR_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1383/"
    "physical_forecast_calibration_panel_additive_31_dates_v1383.jsonl"
)
SIDECAR_PRODUCER_EVIDENCE_REL = Path(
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
    "04_forecast_logical_combined_calibration_panel_validation_v1387"
)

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


def free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024 ** 3)


def scan_panel(
    path: Path,
    *,
    allowed_authority_dates: set[str],
    progress_label: str,
) -> dict[str, Any]:
    """
    Streaming scan only. No combined panel materialization and no row copying.
    Keeps only compact date/horizon/schema/count state.
    """
    row_count = 0
    dates = set()
    symbols = set()
    horizons = set()
    key_union = set()

    missing_join = 0
    duplicate_join_same_date = 0

    # We only need within-date uniqueness, so reset the key set whenever the
    # decision date changes. The producer is partition/date ordered.
    current_date = None
    current_date_keys = set()

    date_reentry_count = 0
    closed_dates = set()

    authority_outside_count = 0
    authority_outside_samples = []

    source_target_present = 0
    source_target_absent = 0
    source_target_other = 0

    label_available = 0
    realization_unavailable = 0
    source_target_absent_label = 0
    unexpected_presence_state = 0

    available_missing_targets = 0
    available_chronology_failures = 0
    unavailable_nonnull_targets = 0

    label_by_horizon = defaultdict(Counter)

    earliest_realization = None
    latest_realization = None

    first_date = None
    last_date = None

    with path.open("r", encoding="utf-8") as fh:
        for line_number, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue

            row = json.loads(line)
            if not isinstance(row, dict):
                continue

            row_count += 1

            if row_count % 250000 == 0:
                print(
                    f"{progress_label}: {row_count:,} rows "
                    f"dates={len(dates)}"
                )

            key_union.update(row.keys())

            symbol = row.get("symbol")
            decision = row.get("decision_date")
            horizon = row.get("horizon")
            present = row.get("target_row_present")
            realization = row.get("target_realization_date")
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

            if not isinstance(decision, str):
                missing_join += 1
                continue

            if decision not in allowed_authority_dates:
                authority_outside_count += 1
                if len(authority_outside_samples) < 10:
                    authority_outside_samples.append(decision)

            if current_date != decision:
                if current_date is not None:
                    closed_dates.add(current_date)
                if decision in closed_dates:
                    date_reentry_count += 1
                current_date = decision
                current_date_keys = set()

            if symbol is None or horizon is None:
                missing_join += 1
            else:
                key = (str(symbol), str(horizon))
                if key in current_date_keys:
                    duplicate_join_same_date += 1
                current_date_keys.add(key)

            nonnull_target_count = 0
            if isinstance(targets, dict):
                nonnull_target_count = sum(
                    1 for value in targets.values()
                    if value is not None
                )

            if present is True:
                source_target_present += 1

                if isinstance(realization, str):
                    label_available += 1
                    label_by_horizon[str(horizon)]["label_available"] += 1

                    if nonnull_target_count != 3:
                        available_missing_targets += 1

                    if realization <= decision:
                        available_chronology_failures += 1

                    if earliest_realization is None or realization < earliest_realization:
                        earliest_realization = realization
                    if latest_realization is None or realization > latest_realization:
                        latest_realization = realization

                elif realization is None:
                    realization_unavailable += 1
                    label_by_horizon[str(horizon)][
                        "realization_unavailable"
                    ] += 1

                    if nonnull_target_count != 0:
                        unavailable_nonnull_targets += 1

                else:
                    unexpected_presence_state += 1

            elif present is False:
                source_target_absent += 1
                source_target_absent_label += 1
                label_by_horizon[str(horizon)][
                    "source_target_absent"
                ] += 1

                if nonnull_target_count != 0:
                    unavailable_nonnull_targets += 1

            else:
                source_target_other += 1
                unexpected_presence_state += 1

    return {
        "row_count": row_count,
        "decision_dates": sorted(dates),
        "decision_date_count": len(dates),
        "first_decision_date": first_date,
        "last_decision_date": last_date,
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "key_union": sorted(key_union),
        "join_keys_missing_row_count": missing_join,
        "duplicate_join_key_count": duplicate_join_same_date,
        "date_reentry_count": date_reentry_count,
        "authority_outside_date_row_count": authority_outside_count,
        "authority_outside_date_samples": authority_outside_samples,
        "source_target_present_count": source_target_present,
        "source_target_absent_count": source_target_absent,
        "source_target_other_count": source_target_other,
        "label_available_count": label_available,
        "realization_unavailable_count": realization_unavailable,
        "source_target_absent_label_count": source_target_absent_label,
        "unexpected_presence_state_count": unexpected_presence_state,
        "available_missing_target_value_rows": available_missing_targets,
        "available_chronology_failure_count": available_chronology_failures,
        "unavailable_nonnull_target_value_rows": unavailable_nonnull_targets,
        "label_availability_partition_count": (
            label_available
            + realization_unavailable
            + source_target_absent_label
        ),
        "label_availability_by_horizon": {
            h: dict(label_by_horizon[h])
            for h in sorted(label_by_horizon, key=int)
        },
        "target_realization_earliest": earliest_realization,
        "target_realization_latest": latest_realization,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    old_panel = repo / OLD_PANEL_REL
    old_evidence_path = repo / OLD_EVIDENCE_REL
    sidecar = repo / SIDECAR_REL
    sidecar_producer_path = repo / SIDECAR_PRODUCER_EVIDENCE_REL
    v1386_path = repo / V1386_REL
    original_auth = repo / ORIGINAL_AUTH_REL
    corrected_auth = repo / CORRECTED_AUTH_REL

    for label, path in (
        ("old v1332 panel", old_panel),
        ("old v1332 evidence", old_evidence_path),
        ("v1383 sidecar", sidecar),
        ("v1383 producer evidence", sidecar_producer_path),
        ("v1386 sidecar acceptance", v1386_path),
        ("original date authority", original_auth),
        ("corrected date authority", corrected_auth),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    disk_free = free_gib(repo)
    post_reserve = disk_free - RESERVE_GIB

    if post_reserve < HARD_FLOOR_GIB:
        raise RuntimeError(
            f"disk governance failed: free={disk_free:.3f} GiB "
            f"reserve={RESERVE_GIB:.3f} GiB "
            f"post_reserve={post_reserve:.3f} GiB "
            f"hard_floor={HARD_FLOOR_GIB:.3f} GiB"
        )

    v1386 = read_json(v1386_path)
    old_evidence = read_json(old_evidence_path)
    sidecar_producer = read_json(sidecar_producer_path)

    if v1386.get("is_ready") is not True:
        raise RuntimeError("v1386 is not ready")
    if v1386.get("decision") != (
        "V1332_STREAMING_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_READY"
    ):
        raise RuntimeError("v1386 decision mismatch")
    if v1386.get("sidecar_status") != "COMPLETE_ACCEPTED":
        raise RuntimeError("v1386 sidecar not COMPLETE_ACCEPTED")

    if old_evidence.get("is_ready") is not True:
        raise RuntimeError("old v1332 producer evidence is not ready")
    if old_evidence.get("blocker_count") != 0:
        raise RuntimeError("old v1332 producer evidence has blockers")

    if sidecar_producer.get("is_ready") is not True:
        raise RuntimeError("v1383 producer evidence is not ready")
    if sidecar_producer.get("blocker_count") != 0:
        raise RuntimeError("v1383 producer evidence has blockers")

    old_dates_authority = find_date_list(read_json(original_auth))
    corrected_dates_authority = find_date_list(read_json(corrected_auth))

    if len(old_dates_authority) != 1282:
        raise RuntimeError("old authority count is not 1282")
    if len(corrected_dates_authority) != 1313:
        raise RuntimeError("corrected authority count is not 1313")

    old_auth_set = set(old_dates_authority)
    corrected_auth_set = set(corrected_dates_authority)
    additive_dates = sorted(corrected_auth_set - old_auth_set)

    if len(additive_dates) != 31:
        raise RuntimeError("additive authority delta is not 31")

    old_before = snapshot(old_panel)
    sidecar_before = snapshot(sidecar)

    print("--- logical combined calibration panel streaming validation ---")
    print(f"disk_free_gib:                    {disk_free:.3f}")
    print(f"post_reserve_free_gib:            {post_reserve:.3f}")
    print("combined_panel_materialization:   False")
    print("old_panel_scan:                   START")

    old_summary = scan_panel(
        old_panel,
        allowed_authority_dates=old_auth_set,
        progress_label="old v1332 panel",
    )

    print("old_panel_scan:                   COMPLETE")
    print("sidecar_scan:                     START")

    sidecar_summary = scan_panel(
        sidecar,
        allowed_authority_dates=set(additive_dates),
        progress_label="v1383 sidecar",
    )

    print("sidecar_scan:                     COMPLETE")

    old_after = snapshot(old_panel)
    sidecar_after = snapshot(sidecar)

    old_panel_dates = set(old_summary["decision_dates"])
    sidecar_dates = set(sidecar_summary["decision_dates"])

    overlap_dates = sorted(old_panel_dates & sidecar_dates)
    combined_dates = sorted(old_panel_dates | sidecar_dates)

    blockers = []

    if old_before != old_after:
        blockers.append("old_v1332_panel_changed_during_validation")
    if sidecar_before != sidecar_after:
        blockers.append("v1383_sidecar_changed_during_validation")

    if old_summary["key_union"] != sidecar_summary["key_union"]:
        blockers.append("old_and_sidecar_schema_mismatch")

    if old_summary["authority_outside_date_row_count"] != 0:
        blockers.append("old_panel_contains_dates_outside_old_authority")
    if sidecar_summary["authority_outside_date_row_count"] != 0:
        blockers.append("sidecar_contains_dates_outside_additive_authority")

    if sidecar_dates != set(additive_dates):
        blockers.append("sidecar_date_set_not_exact_31_additive_dates")

    if overlap_dates:
        blockers.append("old_and_sidecar_decision_dates_overlap")

    if old_summary["join_keys_missing_row_count"] != 0:
        blockers.append("old_panel_missing_join_keys")
    if sidecar_summary["join_keys_missing_row_count"] != 0:
        blockers.append("sidecar_missing_join_keys")

    if old_summary["duplicate_join_key_count"] != 0:
        blockers.append("old_panel_duplicate_symbol_date_horizon_keys")
    if sidecar_summary["duplicate_join_key_count"] != 0:
        blockers.append("sidecar_duplicate_symbol_date_horizon_keys")

    if old_summary["date_reentry_count"] != 0:
        blockers.append("old_panel_date_partition_reentry")
    if sidecar_summary["date_reentry_count"] != 0:
        blockers.append("sidecar_date_partition_reentry")

    for prefix, summary in (
        ("old", old_summary),
        ("sidecar", sidecar_summary),
    ):
        if summary["source_target_other_count"] != 0:
            blockers.append(f"{prefix}_panel_invalid_target_presence_state")
        if summary["unexpected_presence_state_count"] != 0:
            blockers.append(f"{prefix}_panel_unexpected_presence_realization_state")
        if summary["available_missing_target_value_rows"] != 0:
            blockers.append(f"{prefix}_panel_available_labels_incomplete")
        if summary["available_chronology_failure_count"] != 0:
            blockers.append(f"{prefix}_panel_available_label_chronology_failure")
        if summary["unavailable_nonnull_target_value_rows"] != 0:
            blockers.append(f"{prefix}_panel_unavailable_labels_nonnull")
        if (
            summary["label_availability_partition_count"]
            != summary["row_count"]
        ):
            blockers.append(f"{prefix}_panel_label_partition_not_exhaustive")

    if old_evidence.get("forecast_row_count") != old_summary["row_count"]:
        blockers.append("old_panel_row_count_mismatch_with_v1332_evidence")
    if (
        sidecar_producer.get("forecast_row_count")
        != sidecar_summary["row_count"]
    ):
        blockers.append("sidecar_row_count_mismatch_with_v1383_producer")

    if (
        old_evidence.get("target_join_present_count")
        != old_summary["source_target_present_count"]
    ):
        blockers.append("old_target_join_present_count_mismatch")
    if (
        old_evidence.get("target_join_missing_count")
        != old_summary["source_target_absent_count"]
    ):
        blockers.append("old_target_join_missing_count_mismatch")

    if (
        sidecar_producer.get("target_join_present_count")
        != sidecar_summary["source_target_present_count"]
    ):
        blockers.append("sidecar_target_join_present_count_mismatch")
    if (
        sidecar_producer.get("target_join_missing_count")
        != sidecar_summary["source_target_absent_count"]
    ):
        blockers.append("sidecar_target_join_missing_count_mismatch")

    combined_row_count = (
        old_summary["row_count"] + sidecar_summary["row_count"]
    )
    combined_label_available = (
        old_summary["label_available_count"]
        + sidecar_summary["label_available_count"]
    )
    combined_realization_unavailable = (
        old_summary["realization_unavailable_count"]
        + sidecar_summary["realization_unavailable_count"]
    )
    combined_source_target_absent = (
        old_summary["source_target_absent_label_count"]
        + sidecar_summary["source_target_absent_label_count"]
    )

    logical_manifest = {
        "contract":
            "signalforge_logical_combined_physical_forecast_calibration_panel",
        "version": VERSION,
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
            "stream base panel then sidecar; treat as one schema-identical "
            "row stream; do not materialize a concatenated file"
        ),
        "join_key": ["symbol", "decision_date", "horizon"],
        "schema_keys": old_summary["key_union"],
        "decision_date_overlap_count": len(overlap_dates),
        "combined_row_count": combined_row_count,
        "combined_decision_date_count": len(combined_dates),
        "combined_first_decision_date": (
            combined_dates[0] if combined_dates else None
        ),
        "combined_last_decision_date": (
            combined_dates[-1] if combined_dates else None
        ),
        "label_available_rule": (
            "target_row_present == True AND "
            "target_realization_date is not null"
        ),
        "calibration_training_availability_rule": (
            "target_realization_date < prediction_decision_date"
        ),
        "combined_label_available_count": combined_label_available,
        "combined_realization_unavailable_count":
            combined_realization_unavailable,
        "combined_source_target_absent_label_count":
            combined_source_target_absent,
    }

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_forecast_logical_combined_calibration_panel_validation",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1332_PLUS_V1383_LOGICAL_COMBINED_CALIBRATION_PANEL_READY"
            if ready
            else "V1332_PLUS_V1383_LOGICAL_COMBINED_CALIBRATION_PANEL_BLOCKED"
        ),
        "disk_governance": {
            "free_gib": disk_free,
            "reserve_gib": RESERVE_GIB,
            "post_reserve_free_gib": post_reserve,
            "hard_floor_gib": HARD_FLOOR_GIB,
        },
        "old_v1332_evidence": str(old_evidence_path),
        "v1386_sidecar_acceptance": str(v1386_path),
        "v1383_producer_evidence": str(sidecar_producer_path),
        "old_panel_summary": old_summary,
        "sidecar_summary": sidecar_summary,
        "exact_additive_dates": additive_dates,
        "cross_file_decision_date_overlap_count": len(overlap_dates),
        "cross_file_decision_date_overlap": overlap_dates,
        "logical_combined_manifest": logical_manifest,
        "old_panel_unchanged": old_before == old_after,
        "sidecar_unchanged": sidecar_before == sidecar_after,
        "combined_panel_materialization": False,
        "full_v1332_rebuild": False,
        "producer_rerun": False,
        "historical_forecast_replay": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "BIND_V1333_CALIBRATION_PRODUCER_TO_LOGICAL_COMBINED_PANEL"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1387_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = (
        out_dir
        / "logical_combined_calibration_panel_manifest_v1387.json"
    )
    write_json(manifest_path, logical_manifest)

    result_path = (
        out_dir
        / "forecast_logical_combined_calibration_panel_validation_v1387.json"
    )
    write_json(result_path, result)

    print()
    print("--- Forecast logical combined calibration panel v1.0.387 ---")
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"old_panel_rows:                   {old_summary['row_count']}")
    print(f"old_panel_decision_dates:         {old_summary['decision_date_count']}")
    print(f"old_panel_first_date:             {old_summary['first_decision_date']}")
    print(f"old_panel_last_date:              {old_summary['last_decision_date']}")
    print(f"sidecar_rows:                     {sidecar_summary['row_count']}")
    print(f"sidecar_decision_dates:           {sidecar_summary['decision_date_count']}")
    print(f"sidecar_first_date:               {sidecar_summary['first_decision_date']}")
    print(f"sidecar_last_date:                {sidecar_summary['last_decision_date']}")
    print(f"schema_exact_match:               {old_summary['key_union'] == sidecar_summary['key_union']}")
    print(f"cross_file_date_overlap_count:    {len(overlap_dates)}")
    print(f"combined_rows:                    {combined_row_count}")
    print(f"combined_decision_dates:          {len(combined_dates)}")
    print(f"combined_first_date:              {combined_dates[0] if combined_dates else None}")
    print(f"combined_last_date:               {combined_dates[-1] if combined_dates else None}")
    print(f"combined_label_available:         {combined_label_available}")
    print(f"combined_realization_unavailable: {combined_realization_unavailable}")
    print(f"combined_source_target_absent:    {combined_source_target_absent}")
    print(f"old_panel_duplicate_join_keys:    {old_summary['duplicate_join_key_count']}")
    print(f"sidecar_duplicate_join_keys:      {sidecar_summary['duplicate_join_key_count']}")
    print(f"old_available_chronology_failures:{old_summary['available_chronology_failure_count']}")
    print(f"sidecar_available_chronology_failures:{sidecar_summary['available_chronology_failure_count']}")
    print(f"old_panel_unchanged:              {old_before == old_after}")
    print(f"sidecar_unchanged:                {sidecar_before == sidecar_after}")
    print("combined_panel_materialization:   False")
    print("full_v1332_rebuild:               False")
    print("producer_rerun:                   False")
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
