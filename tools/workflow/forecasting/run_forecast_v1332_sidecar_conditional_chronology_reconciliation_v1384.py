
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.384"

V1383_RESULT_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1383/"
    "v1332_streaming_sidecar_execution_recovery_v1383.json"
)
V1383_SIDECAR_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1383/"
    "physical_forecast_calibration_panel_additive_31_dates_v1383.jsonl"
)
V1383_PRODUCER_EVIDENCE_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1383/"
    "physical_forecast_calibration_panel_binding_v1383_producer.json"
)

OLD_PANEL_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_binding_v1332/"
    "physical_forecast_calibration_panel_v1332.jsonl"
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
    "04_forecast_v1332_sidecar_conditional_chronology_reconciliation_v1384"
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


def summarize_panel(path: Path) -> dict[str, Any]:
    row_count = 0
    dates = set()
    symbols = set()
    horizons = set()
    key_union = set()

    join_missing = 0
    duplicate_join = 0
    seen_join = set()

    target_present_count = 0
    target_absent_count = 0
    target_present_realization_missing = 0
    target_present_chronology_failure = 0
    target_absent_with_realization_count = 0

    target_present_targets_missing = 0
    target_absent_targets_nonempty_count = 0

    target_realization_earliest = None
    target_realization_latest = None

    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue

            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue

            row_count += 1
            key_union.update(obj.keys())

            symbol = obj.get("symbol")
            decision = obj.get("decision_date")
            horizon = obj.get("horizon")
            realization = obj.get("target_realization_date")
            target_present = obj.get("target_row_present")
            targets = obj.get("targets")

            if isinstance(symbol, str):
                symbols.add(symbol)
            if isinstance(decision, str):
                dates.add(decision)
            if horizon is not None:
                horizons.add(horizon)

            if symbol is None or decision is None or horizon is None:
                join_missing += 1
            else:
                key = (str(symbol), str(decision), str(horizon))
                if key in seen_join:
                    duplicate_join += 1
                seen_join.add(key)

            if target_present is True:
                target_present_count += 1

                if not isinstance(realization, str):
                    target_present_realization_missing += 1
                else:
                    if target_realization_earliest is None or realization < target_realization_earliest:
                        target_realization_earliest = realization
                    if target_realization_latest is None or realization > target_realization_latest:
                        target_realization_latest = realization

                    if not isinstance(decision, str) or realization <= decision:
                        target_present_chronology_failure += 1

                if not isinstance(targets, dict):
                    target_present_targets_missing += 1

            elif target_present is False:
                target_absent_count += 1

                if realization is not None:
                    target_absent_with_realization_count += 1

                if isinstance(targets, dict):
                    nonempty_values = [
                        v for v in targets.values()
                        if v is not None
                    ]
                    if nonempty_values:
                        target_absent_targets_nonempty_count += 1

            else:
                # target_row_present is part of the exact v1332 schema and must
                # be explicit on every row.
                target_absent_count += 1
                target_absent_with_realization_count += 1

    return {
        "row_count": row_count,
        "decision_dates": sorted(dates),
        "decision_date_count": len(dates),
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "key_union": sorted(key_union),
        "join_keys_missing_row_count": join_missing,
        "duplicate_join_key_count": duplicate_join,
        "target_present_count": target_present_count,
        "target_absent_count": target_absent_count,
        "target_present_realization_missing_count":
            target_present_realization_missing,
        "target_present_chronology_failure_count":
            target_present_chronology_failure,
        "target_absent_with_realization_count":
            target_absent_with_realization_count,
        "target_present_targets_missing_count":
            target_present_targets_missing,
        "target_absent_targets_nonempty_count":
            target_absent_targets_nonempty_count,
        "target_realization_earliest":
            target_realization_earliest,
        "target_realization_latest":
            target_realization_latest,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1383_result_path = repo / V1383_RESULT_REL
    sidecar = repo / V1383_SIDECAR_REL
    producer_evidence_path = repo / V1383_PRODUCER_EVIDENCE_REL
    old_panel = repo / OLD_PANEL_REL
    old_auth = repo / ORIGINAL_AUTH_REL
    corrected_auth = repo / CORRECTED_AUTH_REL

    for label, path in (
        ("v1383 result", v1383_result_path),
        ("v1383 sidecar", sidecar),
        ("v1383 producer evidence", producer_evidence_path),
        ("old v1332 panel", old_panel),
        ("old date authority", old_auth),
        ("corrected date authority", corrected_auth),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1383 = read_json(v1383_result_path)
    producer_evidence = read_json(producer_evidence_path)

    if v1383.get("decision") != (
        "V1332_STREAMING_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_BLOCKED"
    ):
        raise RuntimeError(
            f"unexpected v1383 decision: {v1383.get('decision')!r}"
        )

    if v1383.get("blockers") != ["sidecar_chronology_fields_missing"]:
        raise RuntimeError(
            f"v1383 had unexpected blockers: {v1383.get('blockers')!r}"
        )

    if producer_evidence.get("is_ready") is not True:
        raise RuntimeError("v1383 producer evidence is not ready")
    if producer_evidence.get("blocker_count") != 0:
        raise RuntimeError("v1383 producer evidence has blockers")
    if producer_evidence.get("chronology_violation_count") != 0:
        raise RuntimeError(
            "producer itself reported chronology violations"
        )

    old_dates = find_date_list(read_json(old_auth))
    corrected_dates = find_date_list(read_json(corrected_auth))
    additions = sorted(set(corrected_dates) - set(old_dates))

    if len(old_dates) != 1282:
        raise RuntimeError("old authority count is not 1282")
    if len(corrected_dates) != 1313:
        raise RuntimeError("corrected authority count is not 1313")
    if len(additions) != 31:
        raise RuntimeError("corrected additive date count is not 31")

    summary = summarize_panel(sidecar)
    old_schema = first_jsonl_keys(old_panel)

    blockers = []

    if summary["decision_dates"] != additions:
        blockers.append("sidecar_exact_31_date_set_mismatch")
    if summary["decision_date_count"] != 31:
        blockers.append("sidecar_decision_date_count_not_31")
    if summary["row_count"] != 29915:
        blockers.append("sidecar_row_count_changed_from_v1383")
    if summary["symbol_count"] != 193:
        blockers.append("sidecar_symbol_count_not_193")
    if summary["horizons"] != [5, 10, 20, 40, 60]:
        blockers.append("sidecar_horizon_contract_mismatch")
    if summary["join_keys_missing_row_count"] != 0:
        blockers.append("sidecar_join_keys_missing")
    if summary["duplicate_join_key_count"] != 0:
        blockers.append("sidecar_duplicate_symbol_date_horizon_keys")
    if summary["key_union"] != old_schema:
        blockers.append("sidecar_schema_not_exact_old_v1332_schema")

    # Correct chronology contract:
    # - target-present row => realization date MUST exist and be after decision
    # - target-absent row => realization date may be null; this is not a
    #   chronology failure, because no physical label exists for that row.
    if summary["target_present_realization_missing_count"] != 0:
        blockers.append("target_present_rows_missing_realization_date")
    if summary["target_present_chronology_failure_count"] != 0:
        blockers.append("target_present_rows_have_chronology_failure")
    if summary["target_absent_with_realization_count"] != 0:
        blockers.append("target_absent_rows_have_unexpected_realization_date")
    if summary["target_present_targets_missing_count"] != 0:
        blockers.append("target_present_rows_missing_targets_mapping")
    if summary["target_absent_targets_nonempty_count"] != 0:
        blockers.append("target_absent_rows_have_nonempty_targets")

    producer_join_present = producer_evidence.get("target_join_present_count")
    producer_join_missing = producer_evidence.get("target_join_missing_count")

    if producer_join_present != summary["target_present_count"]:
        blockers.append("producer_target_join_present_count_mismatch")
    if producer_join_missing != summary["target_absent_count"]:
        blockers.append("producer_target_join_missing_count_mismatch")
    if (
        summary["target_present_count"] + summary["target_absent_count"]
        != summary["row_count"]
    ):
        blockers.append("target_presence_partition_does_not_cover_all_rows")

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v1332_sidecar_conditional_chronology_reconciliation",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1332_STREAMING_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_READY"
            if ready
            else "V1332_SIDECAR_CONDITIONAL_CHRONOLOGY_RECONCILIATION_BLOCKED"
        ),
        "v1383_result": str(v1383_result_path),
        "v1383_sidecar": str(sidecar),
        "v1383_sidecar_sha256": sha256_file(sidecar),
        "v1383_producer_evidence": str(producer_evidence_path),
        "reconciled_v1383_blocker":
            "sidecar_chronology_fields_missing",
        "reconciliation": {
            "v1383_validator_defect": (
                "required target_realization_date on every panel row"
            ),
            "producer_native_contract": (
                "target_row_present explicitly distinguishes rows with an "
                "available physical target from rows without one"
            ),
            "correct_chronology_rule": (
                "only target-present rows require target_realization_date "
                "and target_realization_date > decision_date"
            ),
            "semantic_change_to_v1332_producer": False,
            "sidecar_rebuild": False,
        },
        "sidecar_summary": summary,
        "producer_target_join_present_count": producer_join_present,
        "producer_target_join_missing_count": producer_join_missing,
        "producer_chronology_violation_count":
            producer_evidence.get("chronology_violation_count"),
        "schema_exact_old_v1332":
            summary["key_union"] == old_schema,
        "exact_additive_dates": additions,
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
            else "RECONCILE_ONLY_REPORTED_V1384_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = (
        out_dir
        / "forecast_v1332_sidecar_conditional_chronology_reconciliation_v1384.json"
    )
    write_json(out_path, result)

    print(
        "--- Forecast v1332 sidecar conditional chronology "
        "reconciliation v1.0.384 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(
        "reconciled_v1383_blocker:        "
        "sidecar_chronology_fields_missing"
    )
    print(
        "chronology_rule:                  "
        "REQUIRED_ONLY_WHEN_TARGET_ROW_PRESENT"
    )
    print(f"sidecar_row_count:                {summary['row_count']}")
    print(f"sidecar_decision_date_count:      {summary['decision_date_count']}")
    print(f"sidecar_symbol_count:             {summary['symbol_count']}")
    print(f"sidecar_horizons:                 {summary['horizons']}")
    print(f"target_present_count:             {summary['target_present_count']}")
    print(f"target_absent_count:              {summary['target_absent_count']}")
    print(
        f"target_present_realization_missing: "
        f"{summary['target_present_realization_missing_count']}"
    )
    print(
        f"target_present_chronology_failure:  "
        f"{summary['target_present_chronology_failure_count']}"
    )
    print(
        f"target_absent_with_realization:     "
        f"{summary['target_absent_with_realization_count']}"
    )
    print(
        f"producer_target_join_present:       "
        f"{producer_join_present}"
    )
    print(
        f"producer_target_join_missing:       "
        f"{producer_join_missing}"
    )
    print(
        f"producer_chronology_violations:     "
        f"{producer_evidence.get('chronology_violation_count')}"
    )
    print(
        f"schema_exact_old_v1332:             "
        f"{summary['key_union'] == old_schema}"
    )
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
