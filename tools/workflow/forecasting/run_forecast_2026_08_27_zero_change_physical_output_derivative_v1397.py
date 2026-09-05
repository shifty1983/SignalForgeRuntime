
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.397"

V1396_EVIDENCE_REL = Path(
    "artifacts/current_run/"
    "04_forecast_2026_08_27_physical_policy_application_binding_v1396/"
    "forecast_2026_08_27_physical_policy_application_binding_v1396.json"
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
    "04_forecast_2026_08_27_zero_change_physical_output_derivative_v1397"
)

DECISION_DATE = "2026-08-27"
EXPECTED_ROW_COUNT = 965
EXPECTED_SYMBOL_COUNT = 193
EXPECTED_HORIZONS = [5, 10, 20, 40, 60]

PRESERVE_DESCRIPTOR_FIELDS = (
    "implied_volatility_change",
    "skew_forecast",
    "term_structure_forecast",
)

PHYSICAL_FIELDS = (
    "atm_iv_change",
    "skew_25delta_iv_change",
    "atm_term_slope_change",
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    evidence_path = repo / V1396_EVIDENCE_REL
    contract_path = repo / V1396_CONTRACT_REL
    lock_path = repo / V1395_LOCK_REL

    for label, path in (
        ("v1396 evidence", evidence_path),
        ("v1396 application contract", contract_path),
        ("v1395 calibration policy lock", lock_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    evidence = read_json(evidence_path)
    contract = read_json(contract_path)
    lock = read_json(lock_path)

    blockers = []

    if evidence.get("is_ready") is not True:
        blockers.append("v1396_evidence_not_ready")
    if evidence.get("decision") != (
        "CURRENT_2026_08_27_FORECAST_PHYSICAL_POLICY_APPLICATION_BOUND"
    ):
        blockers.append("v1396_decision_mismatch")
    if evidence.get("blocker_count") != 0:
        blockers.append("v1396_has_blockers")

    if contract.get("status") != "BOUND_READY":
        blockers.append("v1396_contract_not_bound_ready")
    if contract.get("decision_date") != DECISION_DATE:
        blockers.append("v1396_contract_decision_date_mismatch")
    if contract.get("application_mode_required") != (
        "ADDITIVE_SEPARATE_PHYSICAL_OUTPUT_SURFACE"
    ):
        blockers.append("v1396_application_mode_mismatch")
    if contract.get("in_place_overwrite_authorized") is not False:
        blockers.append("v1396_in_place_overwrite_not_false")
    if contract.get("source_forecast_mutation_authorized") is not False:
        blockers.append("v1396_source_mutation_not_false")

    if lock.get("is_ready") is not True:
        blockers.append("v1395_lock_not_ready")
    if lock.get("status") != "LOCKED_ACCEPTED":
        blockers.append("v1395_lock_not_accepted")
    if lock.get("result_summary", {}).get(
        "live_physical_calibration_behavior"
    ) != "ZERO_CHANGE_FOR_ALL_15_CELLS":
        blockers.append("v1395_locked_behavior_mismatch")

    authority = contract.get("current_forecast_authority") or {}

    source_path_value = authority.get("path")
    if not source_path_value:
        blockers.append("current_forecast_authority_path_missing")
        source_path = None
    else:
        source_path = Path(source_path_value).resolve()
        if not source_path.is_file():
            blockers.append("current_forecast_authority_missing")

    binding = authority.get("binding") or {}
    date_path = binding.get("decision_date_path")
    symbol_path = binding.get("symbol_path")
    horizon_path = binding.get("horizon_path")

    if not date_path:
        blockers.append("decision_date_path_missing")
    if not symbol_path:
        blockers.append("symbol_path_missing")
    if not horizon_path:
        blockers.append("horizon_path_missing")

    descriptor_paths = authority.get("descriptor_paths") or {}
    for field in PRESERVE_DESCRIPTOR_FIELDS:
        paths = descriptor_paths.get(field) or []
        if len(paths) != 1:
            blockers.append(
                f"descriptor_path_not_unique:{field}:{paths}"
            )

    existing_physical = authority.get("existing_physical_coordinate_paths") or {}
    for field in PHYSICAL_FIELDS:
        if existing_physical.get(field):
            blockers.append(
                f"physical_field_already_exists_in_source:{field}:"
                f"{existing_physical.get(field)}"
            )

    if blockers:
        raise RuntimeError(
            "v1397 preflight blocked: " + "; ".join(blockers)
        )

    assert source_path is not None

    source_before = snapshot(source_path)

    if authority.get("sha256") and authority["sha256"] != source_before["sha256"]:
        raise RuntimeError("current Forecast authority SHA changed since v1396")

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    sidecar_path = (
        out_dir
        / "forecast_2026_08_27_zero_change_physical_outputs_v1397.jsonl"
    )

    if sidecar_path.exists():
        raise RuntimeError(
            f"v1397 output already exists: {sidecar_path}"
        )

    rows_written = 0
    symbols = set()
    horizons = set()
    join_keys = set()
    duplicate_join_keys = 0
    preserved_descriptor_presence_counts = {
        field: 0 for field in PRESERVE_DESCRIPTOR_FIELDS
    }
    unexpected_source_physical_field_counts = {
        field: 0 for field in PHYSICAL_FIELDS
    }

    with source_path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as src, sidecar_path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as out:
        for source_line_number, line in enumerate(src, 1):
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

            symbol = get_by_dotted(row, symbol_path)
            horizon = get_by_dotted(row, horizon_path)

            if not isinstance(symbol, str) or not symbol:
                raise RuntimeError(
                    f"invalid symbol at source line {source_line_number}"
                )

            try:
                horizon = int(horizon)
            except Exception as exc:
                raise RuntimeError(
                    f"invalid horizon at source line {source_line_number}: "
                    f"{horizon}"
                ) from exc

            if horizon not in EXPECTED_HORIZONS:
                raise RuntimeError(
                    f"unexpected horizon at source line "
                    f"{source_line_number}: {horizon}"
                )

            key = (symbol, decision_date, horizon)

            if key in join_keys:
                duplicate_join_keys += 1
                raise RuntimeError(
                    f"duplicate current Forecast join key: {key}"
                )

            join_keys.add(key)
            symbols.add(symbol)
            horizons.add(horizon)

            for field in PRESERVE_DESCRIPTOR_FIELDS:
                path = descriptor_paths[field][0]
                if get_by_dotted(row, path) is not None:
                    preserved_descriptor_presence_counts[field] += 1

            # Ensure the selected source row still does not contain the
            # physical coordinate names anywhere in its root/forecast map.
            root = row
            forecast = row.get("forecast")
            for field in PHYSICAL_FIELDS:
                present = (
                    field in root
                    or (
                        isinstance(forecast, dict)
                        and field in forecast
                    )
                )
                if present:
                    unexpected_source_physical_field_counts[field] += 1

            output_row = {
                "symbol": symbol,
                "decision_date": decision_date,
                "horizon_days": horizon,
                "physical_forecast": {
                    "atm_iv_change": 0.0,
                    "skew_25delta_iv_change": 0.0,
                    "atm_term_slope_change": 0.0,
                },
                "physical_forecast_policy": {
                    "mode": "ZERO_CHANGE_FALLBACK",
                    "selector_metric": "aggregate_oos_rmse",
                    "policy_lock_sha256": sha256_file(lock_path),
                    "application_contract_sha256": sha256_file(contract_path),
                },
                "source_forecast": {
                    "path": str(source_path),
                    "sha256": source_before["sha256"],
                    "source_line_number": source_line_number,
                },
            }

            out.write(
                json.dumps(
                    output_row,
                    sort_keys=True,
                    separators=(",", ":"),
                )
                + "\n"
            )

            rows_written += 1

    source_after = snapshot(source_path)

    blockers = []

    if source_before != source_after:
        blockers.append("current_forecast_authority_changed")

    if rows_written != EXPECTED_ROW_COUNT:
        blockers.append(
            f"sidecar_row_count_mismatch:{rows_written}"
        )

    if len(symbols) != EXPECTED_SYMBOL_COUNT:
        blockers.append(
            f"sidecar_symbol_count_mismatch:{len(symbols)}"
        )

    if sorted(horizons) != EXPECTED_HORIZONS:
        blockers.append(
            f"sidecar_horizons_mismatch:{sorted(horizons)}"
        )

    if len(join_keys) != EXPECTED_ROW_COUNT:
        blockers.append(
            f"unique_join_key_count_mismatch:{len(join_keys)}"
        )

    if duplicate_join_keys != 0:
        blockers.append(
            f"duplicate_join_keys:{duplicate_join_keys}"
        )

    for field, count in unexpected_source_physical_field_counts.items():
        if count != 0:
            blockers.append(
                f"source_physical_field_presence:{field}:{count}"
            )

    ready = not blockers

    sidecar_sha = sha256_file(sidecar_path)

    contract_out = {
        "artifact_type":
            "signalforge_current_forecast_zero_change_physical_output_derivative",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "CURRENT_2026_08_27_ZERO_CHANGE_PHYSICAL_OUTPUT_DERIVATIVE_MATERIALIZED"
            if ready
            else "CURRENT_2026_08_27_ZERO_CHANGE_PHYSICAL_OUTPUT_DERIVATIVE_BLOCKED"
        ),
        "decision_date":
            DECISION_DATE,
        "source_forecast_authority":
            source_before,
        "source_forecast_unchanged":
            source_before == source_after,
        "sidecar":
            {
                "path": str(sidecar_path),
                "sha256": sidecar_sha,
                "size_bytes": sidecar_path.stat().st_size,
                "row_count": rows_written,
                "symbol_count": len(symbols),
                "horizons": sorted(horizons),
                "unique_join_key_count": len(join_keys),
                "join_key":
                    ["symbol", "decision_date", "horizon_days"],
            },
        "physical_output_contract": {
            "container":
                "physical_forecast",
            "fields": {
                "atm_iv_change":
                    0.0,
                "skew_25delta_iv_change":
                    0.0,
                "atm_term_slope_change":
                    0.0,
            },
            "policy":
                "ZERO_CHANGE_FALLBACK",
            "cell_count":
                15,
        },
        "descriptor_preservation": {
            "source_fields": list(PRESERVE_DESCRIPTOR_FIELDS),
            "source_field_paths": descriptor_paths,
            "source_nonnull_presence_counts":
                preserved_descriptor_presence_counts,
            "overwritten":
                False,
        },
        "source_existing_physical_field_counts":
            unexpected_source_physical_field_counts,
        "in_place_forecast_mutation":
            False,
        "workflow_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "VALIDATE_2026_08_27_PHYSICAL_OUTPUT_SIDECAR_JOIN_AND_SEMANTICS"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1397_BLOCKERS"
        ),
    }

    contract_out_path = (
        out_dir
        / "forecast_2026_08_27_zero_change_physical_output_derivative_v1397.json"
    )
    write_json(contract_out_path, contract_out)

    print(
        "--- Forecast 2026-08-27 zero-change physical output derivative "
        "v1.0.397 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {contract_out['decision']}")
    print(f"source_forecast:                  {source_path}")
    print(f"source_forecast_unchanged:        {source_before == source_after}")
    print(f"sidecar_rows:                     {rows_written}")
    print(f"sidecar_symbols:                  {len(symbols)}")
    print(f"sidecar_horizons:                 {sorted(horizons)}")
    print(f"sidecar_unique_join_keys:         {len(join_keys)}")
    print(f"duplicate_join_keys:              {duplicate_join_keys}")
    print("physical_output_container:        physical_forecast")
    print("atm_iv_change:                    0.0")
    print("skew_25delta_iv_change:           0.0")
    print("atm_term_slope_change:            0.0")
    print("in_place_forecast_mutation:       False")
    print("descriptor_overwrite:             False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"sidecar:                           {sidecar_path}")
    print(f"sidecar_sha256:                    {sidecar_sha}")
    print(f"next_gate:                         {contract_out['next_gate']}")
    print(f"evidence:                          {contract_out_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
