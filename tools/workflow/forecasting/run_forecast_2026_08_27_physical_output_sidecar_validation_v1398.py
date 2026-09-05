
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any

VERSION = "1.0.398"

V1397_EVIDENCE_REL = Path(
    "artifacts/current_run/"
    "04_forecast_2026_08_27_zero_change_physical_output_derivative_v1397/"
    "forecast_2026_08_27_zero_change_physical_output_derivative_v1397.json"
)
V1396_CONTRACT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_2026_08_27_physical_policy_application_binding_v1396/"
    "forecast_2026_08_27_physical_policy_application_contract_v1396.json"
)
V1395_LOCK_REL = Path(
    "artifacts/current_run/"
    "04_forecast_corrected_physical_calibration_policy_lock_v1395/"
    "corrected_physical_forecast_calibration_policy_lock_v1395.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_2026_08_27_physical_output_sidecar_validation_v1398"
)

DECISION_DATE = "2026-08-27"
EXPECTED_ROW_COUNT = 965
EXPECTED_SYMBOL_COUNT = 193
EXPECTED_HORIZONS = [5, 10, 20, 40, 60]

PHYSICAL_FIELDS = (
    "atm_iv_change",
    "skew_25delta_iv_change",
    "atm_term_slope_change",
)

PRESERVED_DESCRIPTOR_FIELDS = (
    "implied_volatility_change",
    "skew_forecast",
    "term_structure_forecast",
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


def snapshot(path: Path) -> dict[str, Any]:
    return {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
        "mtime_ns": path.stat().st_mtime_ns,
    }


def get_by_dotted(row: dict[str, Any], dotted: str) -> Any:
    cur: Any = row
    for part in dotted.split("."):
        if part == "$":
            continue
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def is_exact_zero(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    try:
        x = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(x) and x == 0.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1397_path = repo / V1397_EVIDENCE_REL
    contract_path = repo / V1396_CONTRACT_REL
    lock_path = repo / V1395_LOCK_REL

    for label, path in (
        ("v1397 derivative evidence", v1397_path),
        ("v1396 application contract", contract_path),
        ("v1395 calibration policy lock", lock_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1397 = read_json(v1397_path)
    contract = read_json(contract_path)
    lock = read_json(lock_path)

    blockers = []

    if v1397.get("is_ready") is not True:
        blockers.append("v1397_not_ready")
    if v1397.get("decision") != (
        "CURRENT_2026_08_27_ZERO_CHANGE_PHYSICAL_OUTPUT_DERIVATIVE_MATERIALIZED"
    ):
        blockers.append("v1397_decision_mismatch")
    if v1397.get("blocker_count") != 0:
        blockers.append("v1397_has_blockers")
    if v1397.get("source_forecast_unchanged") is not True:
        blockers.append("v1397_source_forecast_not_unchanged")
    if v1397.get("in_place_forecast_mutation") is not False:
        blockers.append("v1397_in_place_mutation_not_false")
    if v1397.get("workflow_mutation") is not False:
        blockers.append("v1397_workflow_mutation_not_false")

    if contract.get("status") != "BOUND_READY":
        blockers.append("v1396_contract_not_ready")
    if contract.get("decision_date") != DECISION_DATE:
        blockers.append("v1396_decision_date_mismatch")
    if contract.get("application_mode_required") != (
        "ADDITIVE_SEPARATE_PHYSICAL_OUTPUT_SURFACE"
    ):
        blockers.append("v1396_application_mode_mismatch")

    if lock.get("is_ready") is not True:
        blockers.append("v1395_lock_not_ready")
    if lock.get("status") != "LOCKED_ACCEPTED":
        blockers.append("v1395_lock_not_accepted")
    if lock.get("result_summary", {}).get(
        "live_physical_calibration_behavior"
    ) != "ZERO_CHANGE_FOR_ALL_15_CELLS":
        blockers.append("v1395_live_behavior_mismatch")

    source_rec = v1397.get("source_forecast_authority") or {}
    sidecar_rec = v1397.get("sidecar") or {}

    source_path_value = source_rec.get("path")
    sidecar_path_value = sidecar_rec.get("path")

    if not source_path_value:
        blockers.append("v1397_source_path_missing")
        source_path = None
    else:
        source_path = Path(source_path_value).resolve()
        if not source_path.is_file():
            blockers.append("v1397_source_file_missing")

    if not sidecar_path_value:
        blockers.append("v1397_sidecar_path_missing")
        sidecar_path = None
    else:
        sidecar_path = Path(sidecar_path_value).resolve()
        if not sidecar_path.is_file():
            blockers.append("v1397_sidecar_file_missing")

    if blockers:
        raise RuntimeError(
            "v1398 preflight blocked: " + "; ".join(blockers)
        )

    assert source_path is not None
    assert sidecar_path is not None

    source_before = snapshot(source_path)
    sidecar_before = snapshot(sidecar_path)
    contract_before = snapshot(contract_path)
    lock_before = snapshot(lock_path)

    if source_rec.get("sha256") != source_before["sha256"]:
        blockers.append("source_sha_mismatch_vs_v1397")

    if sidecar_rec.get("sha256") != sidecar_before["sha256"]:
        blockers.append("sidecar_sha_mismatch_vs_v1397")

    authority = contract.get("current_forecast_authority") or {}
    binding = authority.get("binding") or {}

    date_path = binding.get("decision_date_path")
    symbol_path = binding.get("symbol_path")
    horizon_path = binding.get("horizon_path")

    if not date_path or not symbol_path or not horizon_path:
        blockers.append("v1396_join_binding_incomplete")

    descriptor_paths = authority.get("descriptor_paths") or {}
    for field in PRESERVED_DESCRIPTOR_FIELDS:
        if len(descriptor_paths.get(field) or []) != 1:
            blockers.append(f"descriptor_path_invalid:{field}")

    expected_lock_sha = sha256_file(lock_path)
    expected_contract_sha = sha256_file(contract_path)

    source_keys: dict[tuple[str, str, int], dict[str, Any]] = {}
    source_symbols = set()
    source_horizons = set()
    source_current_rows = 0
    source_duplicate_keys = 0
    source_descriptor_presence = {
        field: 0 for field in PRESERVED_DESCRIPTOR_FIELDS
    }
    source_physical_name_presence = {
        field: 0 for field in PHYSICAL_FIELDS
    }

    with source_path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue

            row = json.loads(raw)
            if not isinstance(row, dict):
                continue

            decision_date = get_by_dotted(row, date_path)
            if not isinstance(decision_date, str):
                continue
            decision_date = decision_date[:10]

            if decision_date != DECISION_DATE:
                continue

            source_current_rows += 1

            symbol = get_by_dotted(row, symbol_path)
            horizon = get_by_dotted(row, horizon_path)

            if not isinstance(symbol, str) or not symbol:
                blockers.append(
                    f"invalid_source_symbol_line:{line_number}"
                )
                continue

            try:
                horizon = int(horizon)
            except Exception:
                blockers.append(
                    f"invalid_source_horizon_line:{line_number}"
                )
                continue

            key = (symbol, decision_date, horizon)

            if key in source_keys:
                source_duplicate_keys += 1
                blockers.append(
                    f"duplicate_source_join_key:{key}"
                )
                continue

            source_symbols.add(symbol)
            source_horizons.add(horizon)

            for field in PRESERVED_DESCRIPTOR_FIELDS:
                path = descriptor_paths[field][0]
                if get_by_dotted(row, path) is not None:
                    source_descriptor_presence[field] += 1

            forecast = row.get("forecast")
            for field in PHYSICAL_FIELDS:
                if (
                    field in row
                    or (
                        isinstance(forecast, dict)
                        and field in forecast
                    )
                ):
                    source_physical_name_presence[field] += 1

            source_keys[key] = {
                "line_number": line_number,
                "row_sha256": hashlib.sha256(
                    raw.encode("utf-8")
                ).hexdigest(),
            }

    sidecar_keys: dict[tuple[str, str, int], dict[str, Any]] = {}
    sidecar_symbols = set()
    sidecar_horizons = set()
    sidecar_rows = 0
    sidecar_duplicate_keys = 0
    zero_field_counts = {
        field: 0 for field in PHYSICAL_FIELDS
    }
    bad_zero_values = []
    bad_policy_modes = []
    bad_selector_metrics = []
    bad_lock_hashes = []
    bad_contract_hashes = []
    bad_source_paths = []
    bad_source_hashes = []
    bad_source_line_numbers = []
    bad_source_line_key_matches = []

    with sidecar_path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue

            row = json.loads(raw)
            if not isinstance(row, dict):
                blockers.append(
                    f"sidecar_nonobject_row:{line_number}"
                )
                continue

            sidecar_rows += 1

            symbol = row.get("symbol")
            decision_date = str(row.get("decision_date", ""))[:10]

            try:
                horizon = int(row.get("horizon_days"))
            except Exception:
                blockers.append(
                    f"sidecar_invalid_horizon_line:{line_number}"
                )
                continue

            key = (symbol, decision_date, horizon)

            if key in sidecar_keys:
                sidecar_duplicate_keys += 1
                blockers.append(
                    f"duplicate_sidecar_join_key:{key}"
                )
                continue

            sidecar_keys[key] = {
                "line_number": line_number,
            }

            if isinstance(symbol, str):
                sidecar_symbols.add(symbol)
            sidecar_horizons.add(horizon)

            physical = row.get("physical_forecast")
            if not isinstance(physical, dict):
                blockers.append(
                    f"missing_physical_forecast_container_line:{line_number}"
                )
                continue

            if set(physical.keys()) != set(PHYSICAL_FIELDS):
                blockers.append(
                    f"physical_field_set_mismatch_line:{line_number}:"
                    f"{sorted(physical.keys())}"
                )

            for field in PHYSICAL_FIELDS:
                value = physical.get(field)

                if is_exact_zero(value):
                    zero_field_counts[field] += 1
                else:
                    bad_zero_values.append(
                        {
                            "line": line_number,
                            "field": field,
                            "value": value,
                        }
                    )

            policy = row.get("physical_forecast_policy")
            if not isinstance(policy, dict):
                blockers.append(
                    f"missing_policy_container_line:{line_number}"
                )
                continue

            if policy.get("mode") != "ZERO_CHANGE_FALLBACK":
                bad_policy_modes.append(line_number)

            if policy.get("selector_metric") != "aggregate_oos_rmse":
                bad_selector_metrics.append(line_number)

            if policy.get("policy_lock_sha256") != expected_lock_sha:
                bad_lock_hashes.append(line_number)

            if policy.get("application_contract_sha256") != expected_contract_sha:
                bad_contract_hashes.append(line_number)

            provenance = row.get("source_forecast")
            if not isinstance(provenance, dict):
                blockers.append(
                    f"missing_source_provenance_line:{line_number}"
                )
                continue

            prov_path = provenance.get("path")
            prov_sha = provenance.get("sha256")
            prov_line = provenance.get("source_line_number")

            try:
                prov_path_resolved = str(Path(prov_path).resolve())
            except Exception:
                prov_path_resolved = None

            if prov_path_resolved != str(source_path):
                bad_source_paths.append(line_number)

            if prov_sha != source_before["sha256"]:
                bad_source_hashes.append(line_number)

            try:
                prov_line = int(prov_line)
            except Exception:
                bad_source_line_numbers.append(line_number)
                continue

            source_key_rec = source_keys.get(key)
            if source_key_rec is None:
                bad_source_line_key_matches.append(line_number)
            elif source_key_rec["line_number"] != prov_line:
                bad_source_line_key_matches.append(line_number)

    source_key_set = set(source_keys)
    sidecar_key_set = set(sidecar_keys)

    missing_sidecar_keys = sorted(source_key_set - sidecar_key_set)
    extra_sidecar_keys = sorted(sidecar_key_set - source_key_set)

    if source_current_rows != EXPECTED_ROW_COUNT:
        blockers.append(
            f"source_current_row_count_mismatch:{source_current_rows}"
        )
    if len(source_symbols) != EXPECTED_SYMBOL_COUNT:
        blockers.append(
            f"source_symbol_count_mismatch:{len(source_symbols)}"
        )
    if sorted(source_horizons) != EXPECTED_HORIZONS:
        blockers.append(
            f"source_horizon_mismatch:{sorted(source_horizons)}"
        )
    if source_duplicate_keys != 0:
        blockers.append(
            f"source_duplicate_join_keys:{source_duplicate_keys}"
        )

    if sidecar_rows != EXPECTED_ROW_COUNT:
        blockers.append(
            f"sidecar_row_count_mismatch:{sidecar_rows}"
        )
    if len(sidecar_symbols) != EXPECTED_SYMBOL_COUNT:
        blockers.append(
            f"sidecar_symbol_count_mismatch:{len(sidecar_symbols)}"
        )
    if sorted(sidecar_horizons) != EXPECTED_HORIZONS:
        blockers.append(
            f"sidecar_horizon_mismatch:{sorted(sidecar_horizons)}"
        )
    if sidecar_duplicate_keys != 0:
        blockers.append(
            f"sidecar_duplicate_join_keys:{sidecar_duplicate_keys}"
        )

    if missing_sidecar_keys:
        blockers.append(
            f"missing_sidecar_keys:{len(missing_sidecar_keys)}"
        )
    if extra_sidecar_keys:
        blockers.append(
            f"extra_sidecar_keys:{len(extra_sidecar_keys)}"
        )

    for field, count in zero_field_counts.items():
        if count != EXPECTED_ROW_COUNT:
            blockers.append(
                f"zero_field_count_mismatch:{field}:{count}"
            )

    if bad_zero_values:
        blockers.append(
            f"nonzero_or_nonfinite_physical_values:{len(bad_zero_values)}"
        )
    if bad_policy_modes:
        blockers.append(
            f"bad_policy_modes:{len(bad_policy_modes)}"
        )
    if bad_selector_metrics:
        blockers.append(
            f"bad_selector_metrics:{len(bad_selector_metrics)}"
        )
    if bad_lock_hashes:
        blockers.append(
            f"bad_policy_lock_hashes:{len(bad_lock_hashes)}"
        )
    if bad_contract_hashes:
        blockers.append(
            f"bad_application_contract_hashes:{len(bad_contract_hashes)}"
        )
    if bad_source_paths:
        blockers.append(
            f"bad_source_paths:{len(bad_source_paths)}"
        )
    if bad_source_hashes:
        blockers.append(
            f"bad_source_hashes:{len(bad_source_hashes)}"
        )
    if bad_source_line_numbers:
        blockers.append(
            f"bad_source_line_numbers:{len(bad_source_line_numbers)}"
        )
    if bad_source_line_key_matches:
        blockers.append(
            f"source_line_key_mismatches:{len(bad_source_line_key_matches)}"
        )

    for field, count in source_physical_name_presence.items():
        if count != 0:
            blockers.append(
                f"source_contains_physical_field:{field}:{count}"
            )

    source_after = snapshot(source_path)
    sidecar_after = snapshot(sidecar_path)
    contract_after = snapshot(contract_path)
    lock_after = snapshot(lock_path)

    if source_before != source_after:
        blockers.append("source_forecast_changed_during_validation")
    if sidecar_before != sidecar_after:
        blockers.append("sidecar_changed_during_validation")
    if contract_before != contract_after:
        blockers.append("application_contract_changed_during_validation")
    if lock_before != lock_after:
        blockers.append("policy_lock_changed_during_validation")

    ready = not blockers

    join_manifest = {
        "artifact_type":
            "signalforge_2026_08_27_physical_output_join_manifest",
        "runtime_version":
            VERSION,
        "status":
            "VALIDATED_READY" if ready else "BLOCKED",
        "decision_date":
            DECISION_DATE,
        "join_key":
            ["symbol", "decision_date", "horizon_days"],
        "source_forecast":
            source_after,
        "physical_sidecar":
            sidecar_after,
        "source_key_count":
            len(source_key_set),
        "sidecar_key_count":
            len(sidecar_key_set),
        "matched_key_count":
            len(source_key_set & sidecar_key_set),
        "missing_sidecar_key_count":
            len(missing_sidecar_keys),
        "extra_sidecar_key_count":
            len(extra_sidecar_keys),
        "source_duplicate_join_key_count":
            source_duplicate_keys,
        "sidecar_duplicate_join_key_count":
            sidecar_duplicate_keys,
        "physical_semantics": {
            "policy":
                "ZERO_CHANGE_FALLBACK",
            "selector_metric":
                "aggregate_oos_rmse",
            "fields":
                {
                    field: 0.0
                    for field in PHYSICAL_FIELDS
                },
            "all_values_exact_zero":
                not bad_zero_values,
            "field_exact_zero_counts":
                zero_field_counts,
        },
        "provenance_validation": {
            "policy_lock_sha256":
                expected_lock_sha,
            "application_contract_sha256":
                expected_contract_sha,
            "bad_policy_lock_hash_count":
                len(bad_lock_hashes),
            "bad_application_contract_hash_count":
                len(bad_contract_hashes),
            "bad_source_path_count":
                len(bad_source_paths),
            "bad_source_hash_count":
                len(bad_source_hashes),
            "bad_source_line_number_count":
                len(bad_source_line_numbers),
            "source_line_key_mismatch_count":
                len(bad_source_line_key_matches),
        },
        "descriptor_preservation": {
            "fields":
                list(PRESERVED_DESCRIPTOR_FIELDS),
            "source_nonnull_presence_counts":
                source_descriptor_presence,
            "source_physical_name_presence_counts":
                source_physical_name_presence,
            "descriptor_overwrite":
                False,
        },
        "source_forecast_unchanged":
            source_before == source_after,
        "sidecar_unchanged":
            sidecar_before == sidecar_after,
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    join_manifest_path = (
        out_dir
        / "forecast_2026_08_27_physical_output_join_manifest_v1398.json"
    )
    write_json(join_manifest_path, join_manifest)

    result = {
        "artifact_type":
            "signalforge_forecast_2026_08_27_physical_output_sidecar_validation",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "CURRENT_2026_08_27_PHYSICAL_OUTPUT_SIDECAR_JOIN_AND_SEMANTICS_VALIDATED"
            if ready
            else "CURRENT_2026_08_27_PHYSICAL_OUTPUT_SIDECAR_VALIDATION_BLOCKED"
        ),
        "source_forecast":
            str(source_path),
        "source_forecast_sha256":
            source_after["sha256"],
        "physical_sidecar":
            str(sidecar_path),
        "physical_sidecar_sha256":
            sidecar_after["sha256"],
        "source_current_rows":
            source_current_rows,
        "source_symbols":
            len(source_symbols),
        "source_horizons":
            sorted(source_horizons),
        "sidecar_rows":
            sidecar_rows,
        "sidecar_symbols":
            len(sidecar_symbols),
        "sidecar_horizons":
            sorted(sidecar_horizons),
        "matched_join_keys":
            len(source_key_set & sidecar_key_set),
        "missing_join_keys":
            len(missing_sidecar_keys),
        "extra_join_keys":
            len(extra_sidecar_keys),
        "source_duplicate_join_keys":
            source_duplicate_keys,
        "sidecar_duplicate_join_keys":
            sidecar_duplicate_keys,
        "all_physical_values_exact_zero":
            not bad_zero_values,
        "physical_zero_counts":
            zero_field_counts,
        "policy_mode_mismatch_count":
            len(bad_policy_modes),
        "selector_metric_mismatch_count":
            len(bad_selector_metrics),
        "policy_lock_hash_mismatch_count":
            len(bad_lock_hashes),
        "application_contract_hash_mismatch_count":
            len(bad_contract_hashes),
        "source_path_mismatch_count":
            len(bad_source_paths),
        "source_hash_mismatch_count":
            len(bad_source_hashes),
        "source_line_number_invalid_count":
            len(bad_source_line_numbers),
        "source_line_key_mismatch_count":
            len(bad_source_line_key_matches),
        "source_physical_name_presence":
            source_physical_name_presence,
        "source_forecast_unchanged":
            source_before == source_after,
        "sidecar_unchanged":
            sidecar_before == sidecar_after,
        "join_manifest":
            str(join_manifest_path),
        "join_manifest_sha256":
            sha256_file(join_manifest_path),
        "forecast_calibration_sublayer_status":
            "READY_FOR_DOCUMENTED_CLOSURE" if ready else "BLOCKED",
        "workflow_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "diagnostic_samples": {
            "missing_sidecar_keys":
                missing_sidecar_keys[:20],
            "extra_sidecar_keys":
                extra_sidecar_keys[:20],
            "bad_zero_values":
                bad_zero_values[:20],
            "bad_policy_mode_lines":
                bad_policy_modes[:20],
            "bad_source_line_key_match_lines":
                bad_source_line_key_matches[:20],
        },
        "next_gate": (
            "DOCUMENT_AND_CLOSE_FORECAST_PHYSICAL_CALIBRATION_SUBLAYER"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1398_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "forecast_2026_08_27_physical_output_sidecar_validation_v1398.json"
    )
    write_json(result_path, result)

    print(
        "--- Forecast 2026-08-27 physical output sidecar validation "
        "v1.0.398 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"source_current_rows:              {source_current_rows}")
    print(f"source_symbols:                   {len(source_symbols)}")
    print(f"source_horizons:                  {sorted(source_horizons)}")
    print(f"sidecar_rows:                     {sidecar_rows}")
    print(f"sidecar_symbols:                  {len(sidecar_symbols)}")
    print(f"sidecar_horizons:                 {sorted(sidecar_horizons)}")
    print(f"matched_join_keys:                {len(source_key_set & sidecar_key_set)}")
    print(f"missing_join_keys:                {len(missing_sidecar_keys)}")
    print(f"extra_join_keys:                  {len(extra_sidecar_keys)}")
    print(f"source_duplicate_join_keys:       {source_duplicate_keys}")
    print(f"sidecar_duplicate_join_keys:      {sidecar_duplicate_keys}")
    print(f"all_physical_values_exact_zero:   {not bad_zero_values}")
    print(f"physical_zero_counts:             {zero_field_counts}")
    print(f"policy_mode_mismatch_count:       {len(bad_policy_modes)}")
    print(f"selector_metric_mismatch_count:   {len(bad_selector_metrics)}")
    print(f"policy_lock_hash_mismatch_count:  {len(bad_lock_hashes)}")
    print(f"contract_hash_mismatch_count:     {len(bad_contract_hashes)}")
    print(f"source_path_mismatch_count:       {len(bad_source_paths)}")
    print(f"source_hash_mismatch_count:       {len(bad_source_hashes)}")
    print(f"source_line_key_mismatch_count:   {len(bad_source_line_key_matches)}")
    print(f"source_physical_name_presence:    {source_physical_name_presence}")
    print(f"source_forecast_unchanged:        {source_before == source_after}")
    print(f"sidecar_unchanged:                {sidecar_before == sidecar_after}")
    print(
        "forecast_calibration_sublayer_status:"
        + ("READY_FOR_DOCUMENTED_CLOSURE" if ready else "BLOCKED")
    )
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"join_manifest:                     {join_manifest_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
