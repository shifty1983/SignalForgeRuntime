
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.386"

V1385_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_target_presence_realization_semantic_binding_v1385/"
    "forecast_v1332_target_presence_realization_semantic_binding_v1385.json"
)
V1384_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_sidecar_conditional_chronology_reconciliation_v1384/"
    "forecast_v1332_sidecar_conditional_chronology_reconciliation_v1384.json"
)
V1383_RESULT_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1383/"
    "v1332_streaming_sidecar_execution_recovery_v1383.json"
)
SIDECAR_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1383/"
    "physical_forecast_calibration_panel_additive_31_dates_v1383.jsonl"
)
PRODUCER_EVIDENCE_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1383/"
    "physical_forecast_calibration_panel_binding_v1383_producer.json"
)

OLD_PANEL_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_binding_v1332/"
    "physical_forecast_calibration_panel_v1332.jsonl"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_sidecar_producer_native_label_availability_reconciliation_v1386"
)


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


def first_jsonl_keys(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                return sorted(obj.keys())
    return []


def validate_sidecar(path: Path) -> dict[str, Any]:
    row_count = 0
    dates = set()
    symbols = set()
    horizons = set()
    key_union = set()
    seen_join = set()

    duplicate_join = 0
    missing_join = 0

    source_target_present = 0
    source_target_absent = 0

    label_available = 0
    label_unavailable_right_censored = 0
    label_unavailable_source_target_absent = 0

    available_missing_target_value_rows = 0
    available_chronology_failures = 0
    unavailable_nonnull_target_value_rows = 0
    unavailable_with_realization_but_no_targets = 0

    by_horizon = {}

    def hrec(h):
        key = str(h)
        if key not in by_horizon:
            by_horizon[key] = {
                "label_available": 0,
                "right_censored_or_unavailable_realization": 0,
                "source_target_row_absent": 0,
            }
        return by_horizon[key]

    realization_dates = []

    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue

            row = json.loads(line)
            if not isinstance(row, dict):
                continue

            row_count += 1
            key_union.update(row.keys())

            symbol = row.get("symbol")
            decision = row.get("decision_date")
            horizon = row.get("horizon")
            target_row_present = row.get("target_row_present")
            observed_date = row.get("target_realization_date")
            targets = row.get("targets")

            if isinstance(symbol, str):
                symbols.add(symbol)
            if isinstance(decision, str):
                dates.add(decision)
            if horizon is not None:
                horizons.add(horizon)

            if symbol is None or decision is None or horizon is None:
                missing_join += 1
            else:
                key = (str(symbol), str(decision), str(horizon))
                if key in seen_join:
                    duplicate_join += 1
                seen_join.add(key)

            if target_row_present is True:
                source_target_present += 1
            elif target_row_present is False:
                source_target_absent += 1

            nonnull_target_count = 0
            if isinstance(targets, dict):
                nonnull_target_count = sum(
                    1 for value in targets.values()
                    if value is not None
                )

            # Producer-native label availability:
            # target_values_for_row != None AND observed_date != None.
            if target_row_present is True and isinstance(observed_date, str):
                label_available += 1
                hrec(horizon)["label_available"] += 1
                realization_dates.append(observed_date)

                if nonnull_target_count != 3:
                    available_missing_target_value_rows += 1

                if not isinstance(decision, str) or observed_date <= decision:
                    available_chronology_failures += 1

            elif target_row_present is True and observed_date is None:
                label_unavailable_right_censored += 1
                hrec(horizon)[
                    "right_censored_or_unavailable_realization"
                ] += 1

                if nonnull_target_count != 0:
                    unavailable_nonnull_target_value_rows += 1

            elif target_row_present is False:
                label_unavailable_source_target_absent += 1
                hrec(horizon)["source_target_row_absent"] += 1

                if nonnull_target_count != 0:
                    unavailable_nonnull_target_value_rows += 1

                if observed_date is not None and nonnull_target_count == 0:
                    unavailable_with_realization_but_no_targets += 1

            else:
                unavailable_nonnull_target_value_rows += 1

    return {
        "row_count": row_count,
        "decision_dates": sorted(dates),
        "decision_date_count": len(dates),
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "key_union": sorted(key_union),
        "join_keys_missing_row_count": missing_join,
        "duplicate_join_key_count": duplicate_join,
        "source_target_present_count": source_target_present,
        "source_target_absent_count": source_target_absent,
        "label_available_count": label_available,
        "label_unavailable_right_censored_count":
            label_unavailable_right_censored,
        "label_unavailable_source_target_absent_count":
            label_unavailable_source_target_absent,
        "available_missing_target_value_rows":
            available_missing_target_value_rows,
        "available_chronology_failure_count":
            available_chronology_failures,
        "unavailable_nonnull_target_value_rows":
            unavailable_nonnull_target_value_rows,
        "unavailable_with_realization_but_no_targets_count":
            unavailable_with_realization_but_no_targets,
        "label_availability_partition_count":
            (
                label_available
                + label_unavailable_right_censored
                + label_unavailable_source_target_absent
            ),
        "label_availability_by_horizon": {
            k: by_horizon[k]
            for k in sorted(by_horizon, key=int)
        },
        "realization_earliest":
            min(realization_dates) if realization_dates else None,
        "realization_latest":
            max(realization_dates) if realization_dates else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1385_path = repo / V1385_REL
    v1384_path = repo / V1384_REL
    v1383_result_path = repo / V1383_RESULT_REL
    sidecar = repo / SIDECAR_REL
    producer_evidence_path = repo / PRODUCER_EVIDENCE_REL
    old_panel = repo / OLD_PANEL_REL

    for label, path in (
        ("v1385 evidence", v1385_path),
        ("v1384 evidence", v1384_path),
        ("v1383 result", v1383_result_path),
        ("v1383 sidecar", sidecar),
        ("v1383 producer evidence", producer_evidence_path),
        ("old v1332 panel", old_panel),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1385 = read_json(v1385_path)
    v1384 = read_json(v1384_path)
    v1383 = read_json(v1383_result_path)
    producer = read_json(producer_evidence_path)

    if v1385.get("is_ready") is not True:
        raise RuntimeError("v1385 is not ready")
    if v1385.get("decision") != (
        "V1332_TARGET_PRESENCE_REALIZATION_SEMANTICS_BOUND"
    ):
        raise RuntimeError("v1385 decision mismatch")

    if v1384.get("blockers") != [
        "target_present_rows_missing_realization_date"
    ]:
        raise RuntimeError(
            f"unexpected v1384 blockers: {v1384.get('blockers')!r}"
        )

    if v1383.get("blockers") != [
        "sidecar_chronology_fields_missing"
    ]:
        raise RuntimeError(
            f"unexpected v1383 blockers: {v1383.get('blockers')!r}"
        )

    if producer.get("is_ready") is not True:
        raise RuntimeError("producer evidence not ready")
    if producer.get("blocker_count") != 0:
        raise RuntimeError("producer evidence has blockers")
    if producer.get("chronology_violation_count") != 0:
        raise RuntimeError("producer chronology violations are nonzero")

    semantic_inventory = (
        v1385.get("producer_semantic_source_inventory") or {}
    )

    assignments = semantic_inventory.get("assignments") or []
    conditions = semantic_inventory.get("conditions") or []

    # Bind the exact producer-native rules observed in v1385.
    assignment_text = "\n".join(
        str(rec.get("source") or "")
        for rec in assignments
    )
    condition_text = "\n".join(
        str(rec.get("source") or "")
        for rec in conditions
    )

    required_source_fragments = [
        "target_values_for_row = target_rows.get",
        "observed_date, lag_days = realization_date",
        '"target_row_present"',
        "target_values_for_row is not None",
        '"target_realization_date": observed_date',
        '"targets": targets',
    ]

    blockers = []

    combined_source_text = assignment_text + "\n" + condition_text

    for fragment in required_source_fragments:
        if fragment not in combined_source_text:
            blockers.append(
                "producer_semantic_fragment_missing:"
                + fragment
            )

    if (
        "target_values_for_row is None"
        not in condition_text
        or "observed_date is None"
        not in condition_text
        or "targets[output_name] = None"
        not in condition_text
    ):
        blockers.append(
            "producer_missing_explicit_unavailable_label_branch"
        )

    summary = validate_sidecar(sidecar)
    old_schema = first_jsonl_keys(old_panel)

    if summary["row_count"] != 29915:
        blockers.append("sidecar_row_count_not_29915")
    if summary["decision_date_count"] != 31:
        blockers.append("sidecar_decision_date_count_not_31")
    if summary["symbol_count"] != 193:
        blockers.append("sidecar_symbol_count_not_193")
    if summary["horizons"] != [5, 10, 20, 40, 60]:
        blockers.append("sidecar_horizon_contract_mismatch")
    if summary["join_keys_missing_row_count"] != 0:
        blockers.append("sidecar_join_keys_missing")
    if summary["duplicate_join_key_count"] != 0:
        blockers.append("sidecar_duplicate_join_keys")
    if summary["key_union"] != old_schema:
        blockers.append("sidecar_schema_not_exact_old_v1332")

    # Exact observed semantic partition from v1385.
    if summary["source_target_present_count"] != 29895:
        blockers.append("source_target_present_count_not_29895")
    if summary["source_target_absent_count"] != 20:
        blockers.append("source_target_absent_count_not_20")
    if summary["label_available_count"] != 16578:
        blockers.append("label_available_count_not_16578")
    if summary["label_unavailable_right_censored_count"] != 13317:
        blockers.append(
            "right_censored_unavailable_realization_count_not_13317"
        )
    if summary["label_unavailable_source_target_absent_count"] != 20:
        blockers.append("source_target_absent_label_count_not_20")

    if summary["label_availability_partition_count"] != summary["row_count"]:
        blockers.append("label_availability_partition_not_exhaustive")

    # Available labels must be complete and chronologically valid.
    if summary["available_missing_target_value_rows"] != 0:
        blockers.append("available_labels_missing_one_or_more_physical_targets")
    if summary["available_chronology_failure_count"] != 0:
        blockers.append("available_label_chronology_failure")

    # Unavailable labels must carry no populated physical outcomes.
    if summary["unavailable_nonnull_target_value_rows"] != 0:
        blockers.append("unavailable_labels_have_nonnull_physical_targets")

    # Reconcile exactly to producer counts.
    if producer.get("target_join_present_count") != 29895:
        blockers.append("producer_target_join_present_count_mismatch")
    if producer.get("target_join_missing_count") != 20:
        blockers.append("producer_target_join_missing_count_mismatch")
    if producer.get("chronology_violation_count") != 0:
        blockers.append("producer_chronology_violation_nonzero")

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v1332_sidecar_producer_native_label_availability_reconciliation",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1332_STREAMING_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_READY"
            if ready
            else
            "V1332_PRODUCER_NATIVE_LABEL_AVAILABILITY_RECONCILIATION_BLOCKED"
        ),
        "v1385_semantic_binding": str(v1385_path),
        "v1384_prior_blocker": str(v1384_path),
        "v1383_result": str(v1383_result_path),
        "v1383_sidecar": str(sidecar),
        "v1383_sidecar_sha256": sha256_file(sidecar),
        "producer_evidence": str(producer_evidence_path),
        "producer_native_semantics": {
            "target_row_present_meaning": (
                "decision-date physical target source row exists for symbol; "
                "it does not itself assert future horizon realization availability"
            ),
            "label_available_rule": (
                "target_values_for_row is not None AND observed_date is not None"
            ),
            "label_unavailable_rule": (
                "target_values_for_row is None OR observed_date is None"
            ),
            "unavailable_label_output": (
                "all three physical target values are null"
            ),
            "chronology_rule": (
                "when observed_date exists, observed_date must be > decision_date"
            ),
            "calibration_training_availability_rule": (
                "later calibration must additionally require "
                "target_realization_date < prediction_decision_date"
            ),
        },
        "sidecar_summary": summary,
        "schema_exact_old_v1332":
            summary["key_union"] == old_schema,
        "producer_target_join_present_count":
            producer.get("target_join_present_count"),
        "producer_target_join_missing_count":
            producer.get("target_join_missing_count"),
        "producer_chronology_violation_count":
            producer.get("chronology_violation_count"),
        "reconciled_prior_blockers": [
            "sidecar_chronology_fields_missing",
            "target_present_rows_missing_realization_date",
        ],
        "sidecar_status": (
            "COMPLETE_ACCEPTED"
            if ready
            else "BLOCKED"
        ),
        "sidecar_execution": False,
        "sidecar_mutation": False,
        "producer_rerun": False,
        "full_v1332_rebuild": False,
        "historical_forecast_replay": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "VALIDATE_LOGICAL_COMBINED_V1332_PLUS_V1383_CALIBRATION_PANEL"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1386_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = (
        out_dir
        / "forecast_v1332_sidecar_producer_native_label_availability_reconciliation_v1386.json"
    )
    write_json(out_path, result)

    print(
        "--- Forecast v1332 sidecar producer-native label "
        "availability reconciliation v1.0.386 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(
        "target_row_present_meaning:       "
        "DECISION_DATE_SOURCE_TARGET_ROW_EXISTS"
    )
    print(
        "label_available_rule:             "
        "SOURCE_TARGET_ROW_PRESENT_AND_OBSERVED_DATE_PRESENT"
    )
    print(
        "chronology_rule:                  "
        "OBSERVED_DATE_GT_DECISION_DATE_WHEN_PRESENT"
    )
    print(f"sidecar_row_count:                {summary['row_count']}")
    print(f"sidecar_decision_date_count:      {summary['decision_date_count']}")
    print(f"sidecar_symbol_count:             {summary['symbol_count']}")
    print(f"sidecar_horizons:                 {summary['horizons']}")
    print(f"source_target_present_count:      {summary['source_target_present_count']}")
    print(f"source_target_absent_count:       {summary['source_target_absent_count']}")
    print(f"label_available_count:            {summary['label_available_count']}")
    print(
        f"right_censored_unavailable_count: "
        f"{summary['label_unavailable_right_censored_count']}"
    )
    print(
        f"source_target_absent_label_count: "
        f"{summary['label_unavailable_source_target_absent_count']}"
    )
    print(
        f"available_missing_target_rows:    "
        f"{summary['available_missing_target_value_rows']}"
    )
    print(
        f"available_chronology_failures:    "
        f"{summary['available_chronology_failure_count']}"
    )
    print(
        f"unavailable_nonnull_target_rows:  "
        f"{summary['unavailable_nonnull_target_value_rows']}"
    )
    print(
        f"schema_exact_old_v1332:           "
        f"{result['schema_exact_old_v1332']}"
    )
    print(f"sidecar_status:                   {result['sidecar_status']}")
    print("sidecar_execution:                False")
    print("sidecar_mutation:                 False")
    print("producer_rerun:                   False")
    print("full_v1332_rebuild:               False")
    print("historical_forecast_replay:       False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {out_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
