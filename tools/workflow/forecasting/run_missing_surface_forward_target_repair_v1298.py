
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import inspect
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.298"
HORIZONS = (5, 10, 20, 40, 60)
MISSING_COORDINATES = ("skew_25delta", "atm_term_slope")
ALL_COORDINATES = ("atm_iv_30d", "skew_25delta", "atm_term_slope")

PANEL_REL = Path(
    "artifacts/current_run/"
    "04_Greek_only_quarter_native_full_surface_targets_v1291/"
    "historical_physical_surface_panel_v1291.jsonl"
)
TARGETS_REL = Path(
    "artifacts/current_run/"
    "04_Greek_only_quarter_native_full_surface_targets_v1291/"
    "historical_physical_surface_forward_targets_v1291.jsonl"
)
V220_TARGETS_REL = Path(
    "artifacts/current_run/"
    "04_full_physical_surface_targets_v1220/"
    "historical_physical_surface_forward_targets_v1220.jsonl"
)
V1220_REL = Path(
    "tools/workflow/forecasting/"
    "run_full_physical_surface_targets_v1220.py"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "04_missing_surface_forward_target_repair_v1298"
)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    out = []
    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)
            if isinstance(row, dict):
                out.append(row)
    return out


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True, default=str))
            fh.write("\n")
    os.replace(tmp, path)


def load_module(path: Path):
    spec = importlib.util.spec_from_file_location("sf_v1220_target_owner", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load accepted v1220 source: {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["sf_v1220_target_owner"] = mod
    spec.loader.exec_module(mod)
    return mod


def row_identity(row: dict[str, Any]) -> tuple[str, str]:
    symbol = str(
        row.get("symbol")
        or row.get("underlying_symbol")
        or ""
    ).strip().upper()

    day = str(
        row.get("quote_date")
        or row.get("decision_date")
        or row.get("observation_date")
        or ""
    )[:10]

    if not symbol or len(day) != 10:
        raise RuntimeError(
            "could not bind unique surface row identity "
            f"from symbol/date: symbol={symbol!r}, date={day!r}"
        )
    return symbol, day


def index_unique(rows: list[dict[str, Any]], label: str) -> dict[tuple[str, str], dict[str, Any]]:
    out = {}
    for row in rows:
        key = row_identity(row)
        if key in out:
            raise RuntimeError(f"{label} duplicate symbol/date identity: {key}")
        out[key] = row
    return out


def canonical_hash(value: Any) -> str:
    payload = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def atm_payload_hash(rows: list[dict[str, Any]]) -> str:
    expected = [f"atm_iv_30d|{h}" for h in HORIZONS]
    payload = []

    for row in rows:
        ft = row.get("forward_targets")
        if not isinstance(ft, dict):
            raise RuntimeError("forward_targets container missing or non-dict")
        payload.append(
            {
                "id": row_identity(row),
                "atm": {key: ft.get(key) for key in expected},
            }
        )

    return canonical_hash(payload)


def leaf_paths(obj: Any, prefix: tuple[str, ...] = ()) -> set[str]:
    out: set[str] = set()

    def walk(value: Any, pfx: tuple[str, ...]) -> None:
        if isinstance(value, dict):
            if not value:
                out.add(".".join(pfx))
            else:
                for key, child in value.items():
                    walk(child, pfx + (str(key),))
        elif isinstance(value, list):
            if not value:
                out.add(".".join(pfx + ("[]",)))
            else:
                for child in value[:8]:
                    walk(child, pfx + ("[]",))
        else:
            out.add(".".join(pfx))

    walk(obj, prefix)
    return out


def accepted_leaf_contract(rows: list[dict[str, Any]]) -> dict[str, set[str]]:
    contract: dict[str, set[str]] = {}

    for coord in MISSING_COORDINATES:
        union: set[str] = set()

        for row in rows:
            ft = row.get("forward_targets")
            if not isinstance(ft, dict):
                continue

            for h in HORIZONS:
                payload = ft.get(f"{coord}|{h}")
                if isinstance(payload, dict):
                    union |= leaf_paths(payload)

            if len(union) >= 10:
                break

        contract[coord] = union

    return contract


def normalize_result(result: Any, original_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if result is None:
        return original_rows

    if isinstance(result, list) and all(isinstance(x, dict) for x in result):
        return result

    if isinstance(result, tuple):
        for item in result:
            if isinstance(item, list) and all(isinstance(x, dict) for x in item):
                return item
            if isinstance(item, dict):
                for key in ("rows", "forward_targets", "target_rows", "output_rows"):
                    value = item.get(key)
                    if isinstance(value, list) and all(isinstance(x, dict) for x in value):
                        return value

    if isinstance(result, dict):
        for key in ("rows", "forward_targets", "target_rows", "output_rows", "result"):
            value = result.get(key)
            if isinstance(value, list) and all(isinstance(x, dict) for x in value):
                return value

    if hasattr(result, "__iter__") and not isinstance(result, (str, bytes, dict)):
        materialized = list(result)
        if all(isinstance(x, dict) for x in materialized):
            return materialized

    raise RuntimeError(
        "could not normalize accepted build_forward_targets result; "
        f"type={type(result).__name__}"
    )


def call_exact_build(fn, panel_rows: list[dict[str, Any]], coordinate: str):
    sig = inspect.signature(fn)
    kwargs: dict[str, Any] = {}
    required_unmapped = []

    for name, param in sig.parameters.items():
        low = name.lower()
        mapped = True

        if low in (
            "rows",
            "surface_rows",
            "panel_rows",
            "surface_panel",
            "panel",
            "observations",
        ):
            value = panel_rows
        elif low in (
            "change_field",
            "coordinate",
            "field",
            "target_field",
            "surface_field",
        ):
            value = coordinate
        elif low in (
            "horizons",
            "horizon_days",
            "requested_horizons",
            "target_horizons",
        ):
            value = list(HORIZONS)
        elif low in (
            "max_lag_days",
            "tolerance_days",
            "target_tolerance_days",
            "forward_tolerance_days",
        ):
            value = 4
        elif param.default is not inspect._empty:
            mapped = False
        else:
            required_unmapped.append(name)
            continue

        if mapped:
            kwargs[name] = value

    if required_unmapped:
        raise RuntimeError(
            "accepted build_forward_targets has unmapped required args: "
            f"{required_unmapped}; signature={sig}"
        )

    result = fn(**kwargs)
    rows = normalize_result(result, panel_rows)

    return rows, {
        "signature": str(sig),
        "coordinate": coordinate,
        "result_type": type(result).__name__,
        "row_count": len(rows),
        "kwargs": {
            key: ("<surface_rows>" if value is panel_rows else value)
            for key, value in kwargs.items()
        },
    }


def finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except Exception:
        return False


def target_coverage(rows: list[dict[str, Any]]) -> dict[str, Any]:
    coverage = {}

    for coord in ALL_COORDINATES:
        for h in HORIZONS:
            key = f"{coord}|{h}"
            present = 0
            found_true = 0
            finite_change = 0

            for row in rows:
                ft = row.get("forward_targets")
                if not isinstance(ft, dict) or key not in ft:
                    continue

                present += 1
                payload = ft.get(key)

                if isinstance(payload, dict):
                    if payload.get("target_found") is True:
                        found_true += 1
                    if finite(payload.get("change")):
                        finite_change += 1

            coverage[key] = {
                "present": present,
                "target_found_true": found_true,
                "finite_change": finite_change,
                "coverage_fraction": (
                    finite_change / len(rows) if rows else 0.0
                ),
            }

    return coverage


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    panel_path = repo / PANEL_REL
    targets_path = repo / TARGETS_REL
    old_targets_path = repo / V220_TARGETS_REL
    source_path = repo / V1220_REL
    out_dir = repo / OUT_REL

    for label, path in (
        ("accepted v1291 surface panel", panel_path),
        ("existing v1291 targets", targets_path),
        ("accepted v220 target reference", old_targets_path),
        ("accepted v1220 target producer", source_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    print("--- missing physical-surface forward-target repair v1.0.298 ---")
    print(f"repository root:              {repo}")
    print(f"accepted surface panel:       {panel_path}")
    print(f"existing target rows:         {targets_path}")
    print("surface regeneration:         NO")
    print("Forecast replay:              NO")
    print("target scope:                 skew_25delta + atm_term_slope only")
    print()

    panel_rows = load_jsonl(panel_path)
    existing_rows = load_jsonl(targets_path)
    old_rows = load_jsonl(old_targets_path)

    if len(panel_rows) != 250239:
        raise RuntimeError(
            f"v1291 panel row count changed: {len(panel_rows)} != 250239"
        )

    if len(existing_rows) != len(panel_rows):
        raise RuntimeError(
            "v1291 existing target rows no longer align with panel: "
            f"{len(existing_rows)} != {len(panel_rows)}"
        )

    panel_index = index_unique(panel_rows, "v1291 panel")
    existing_index = index_unique(existing_rows, "v1291 targets")

    if set(panel_index) != set(existing_index):
        raise RuntimeError("v1291 panel/target identity sets differ")

    atm_before = atm_payload_hash(existing_rows)
    old_contract = accepted_leaf_contract(old_rows)

    module = load_module(source_path)
    fn = getattr(module, "build_forward_targets", None)

    if fn is None or not callable(fn):
        raise RuntimeError(
            "accepted v1220 source lacks callable build_forward_targets"
        )

    generated_by_coord = {}
    call_evidence = []

    for coordinate in MISSING_COORDINATES:
        generated_rows, call_info = call_exact_build(
            fn,
            panel_rows,
            coordinate,
        )
        call_evidence.append(call_info)

        if len(generated_rows) != len(panel_rows):
            raise RuntimeError(
                f"{coordinate} row count mismatch: "
                f"{len(generated_rows)} != {len(panel_rows)}"
            )

        generated_index = index_unique(
            generated_rows,
            f"{coordinate} generated targets",
        )

        if set(generated_index) != set(panel_index):
            raise RuntimeError(
                f"{coordinate} generated identity set differs from panel"
            )

        generated_by_coord[coordinate] = generated_index

    repaired_index = {}

    for key in panel_index:
        base = dict(existing_index[key])
        ft = base.get("forward_targets")

        if not isinstance(ft, dict):
            raise RuntimeError(f"existing forward_targets missing for {key}")

        merged_ft = dict(ft)

        for coordinate in MISSING_COORDINATES:
            source_row = generated_by_coord[coordinate][key]
            source_ft = source_row.get("forward_targets")

            if not isinstance(source_ft, dict):
                raise RuntimeError(
                    f"{coordinate} generated forward_targets missing for {key}"
                )

            for h in HORIZONS:
                target_key = f"{coordinate}|{h}"

                if target_key not in source_ft:
                    raise RuntimeError(
                        f"v1220 did not produce {target_key} for {key}"
                    )

                merged_ft[target_key] = source_ft[target_key]

        base["forward_targets"] = merged_ft
        repaired_index[key] = base

    repaired_rows = [
        repaired_index[row_identity(row)]
        for row in existing_rows
    ]

    expected_keys = {
        f"{coord}|{h}"
        for coord in ALL_COORDINATES
        for h in HORIZONS
    }

    bad_root_rows = []
    structural_mismatches = []

    core = {
        "actual_lag_days",
        "change",
        "change_field",
        "current_value",
        "future_value",
        "requested_horizon_days",
        "target_date_actual",
        "target_date_requested",
        "target_found",
    }

    for row in repaired_rows:
        rid = row_identity(row)
        ft = row.get("forward_targets")

        if not isinstance(ft, dict) or set(ft) != expected_keys:
            bad_root_rows.append(rid)
            if len(bad_root_rows) >= 10:
                break

        for coord in MISSING_COORDINATES:
            accepted_paths = old_contract[coord]

            for h in HORIZONS:
                payload = ft.get(f"{coord}|{h}")

                if not isinstance(payload, dict):
                    structural_mismatches.append(
                        {"identity": rid, "target_key": f"{coord}|{h}", "error": "non_dict"}
                    )
                    continue

                actual_paths = leaf_paths(payload)

                if not core.issubset(actual_paths):
                    structural_mismatches.append(
                        {
                            "identity": rid,
                            "target_key": f"{coord}|{h}",
                            "missing_core": sorted(core - actual_paths),
                        }
                    )

                unknown = actual_paths - accepted_paths
                if accepted_paths and unknown:
                    structural_mismatches.append(
                        {
                            "identity": rid,
                            "target_key": f"{coord}|{h}",
                            "unknown_paths": sorted(unknown),
                        }
                    )

                if len(structural_mismatches) >= 10:
                    break

            if len(structural_mismatches) >= 10:
                break

        if len(structural_mismatches) >= 10:
            break

    atm_after = atm_payload_hash(repaired_rows)
    coverage = target_coverage(repaired_rows)
    blockers = []

    if bad_root_rows:
        blockers.append("repaired_rows_do_not_have_exact_15_target_keys")

    if structural_mismatches:
        blockers.append("generated_nested_payload_shape_differs_from_v220_contract")

    if atm_before != atm_after:
        blockers.append("existing_v1291_atm_payload_changed")

    for coord in MISSING_COORDINATES:
        for h in HORIZONS:
            key = f"{coord}|{h}"
            rec = coverage[key]

            if rec["present"] != len(repaired_rows):
                blockers.append(f"{key}:not_present_on_all_rows")
            if rec["target_found_true"] <= 0:
                blockers.append(f"{key}:zero_target_found_true")
            if rec["finite_change"] <= 0:
                blockers.append(f"{key}:zero_finite_change")

    ready = not blockers
    out_dir.mkdir(parents=True, exist_ok=True)

    repaired_path = (
        out_dir
        / "historical_physical_surface_forward_targets_v1298.jsonl"
    )
    summary_path = (
        out_dir
        / "missing_surface_forward_target_repair_summary_v1298.json"
    )
    evidence_path = (
        out_dir
        / "missing_surface_forward_target_repair_evidence_v1298.json"
    )

    if ready:
        write_jsonl(repaired_path, repaired_rows)

    summary = {
        "artifact_type": (
            "signalforge_missing_surface_forward_target_repair_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "FULL_15_KEY_PHYSICAL_SURFACE_FORWARD_TARGET_CONTRACT_PROVEN"
            if ready
            else "MISSING_SURFACE_FORWARD_TARGET_REPAIR_BLOCKED"
        ),
        "surface_panel_reused": True,
        "surface_regeneration_required": False,
        "forecast_replay_used": False,
        "input_panel_rows": len(panel_rows),
        "existing_target_rows": len(existing_rows),
        "repaired_target_rows": len(repaired_rows),
        "repaired_coordinates": list(MISSING_COORDINATES),
        "preserved_coordinates": ["atm_iv_30d"],
        "atm_payload_sha256_before": atm_before,
        "atm_payload_sha256_after": atm_after,
        "atm_payload_unchanged": atm_before == atm_after,
        "coverage": coverage,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "DOCUMENT_AND_CLOSE_PHYSICAL_SURFACE_TARGET_SUBLAYER"
            if ready
            else "RECONCILE_ONLY_REPORTED_TARGET_REPAIR_BLOCKER"
        ),
        "repaired_targets": str(repaired_path) if ready else None,
    }

    evidence = {
        **summary,
        "v1220_call_evidence": call_evidence,
        "accepted_v220_leaf_contract": {
            key: sorted(value)
            for key, value in old_contract.items()
        },
        "bad_root_rows_sample": bad_root_rows,
        "structural_mismatches_sample": structural_mismatches,
    }

    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {summary['decision']}")
    print("surface_regeneration_required:False")
    print("forecast_replay_used:         False")
    print(f"panel_rows:                   {len(panel_rows)}")
    print(f"repaired_target_rows:         {len(repaired_rows)}")
    print("repaired_coordinates:         skew_25delta, atm_term_slope")
    print(f"atm_payload_unchanged:        {atm_before == atm_after}")
    print(f"target_key_count:             {15 if ready else 'BLOCKED'}")
    print("target coverage:")
    for coord in ALL_COORDINATES:
        for h in HORIZONS:
            key = f"{coord}|{h}"
            rec = coverage[key]
            print(
                f"  {key}: found={rec['target_found_true']} "
                f"finite_change={rec['finite_change']} "
                f"fraction={rec['coverage_fraction']:.6f}"
            )
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {summary['next_gate']}")
    if ready:
        print(f"repaired_targets:             {repaired_path}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
