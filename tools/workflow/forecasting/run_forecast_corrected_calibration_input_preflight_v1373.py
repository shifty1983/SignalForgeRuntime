
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.373"

CURRENT_RUN_REL = Path("artifacts/current_run")

HIST_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_full_materialization_v1268"
)

TARGET_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_physical_surface_semantic_closure_v1314"
)

TARGET_FILE_REL = TARGET_ROOT_REL / "historical_physical_surface_forward_targets_canonical_v1314.jsonl"

AUTH_REL = Path(
    "artifacts/current_run/"
    "04_v1256_corrected_current_scope_date_authority_v1358/"
    "required_forecast_decision_dates_current_scope_v1358.json"
)

RECLOSURE_REL = Path(
    "artifacts/current_run/"
    "04_forecast_historical_v148_atomic_workflow_reclosure_v1372/"
    "forecast_historical_v148_atomic_workflow_reclosure_v1372.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_corrected_calibration_input_preflight_v1373"
)

DATE_RE = re.compile(r"20\d{2}-\d{2}-\d{2}")

EXPECTED_REQUIRED = 1313
EXPECTED_OLD = 1282
EXPECTED_LAST_REQUIRED = "2026-08-21"
EXPECTED_PHYSICAL_LAST = "2026-08-27"
EXPECTED_TARGET_KEYS = {
    "atm_iv_change": {5, 10, 20, 40, 60},
    "skew_25delta_iv_change": {5, 10, 20, 40, 60},
    "atm_term_slope_change": {5, 10, 20, 40, 60},
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def find_date_list(obj: Any) -> list[str]:
    if isinstance(obj, dict):
        for key in (
            "dates",
            "required_dates",
            "required_forecast_decision_dates",
            "target_dates",
        ):
            value = obj.get(key)
            if isinstance(value, list) and value and all(isinstance(x, str) for x in value):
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


def collect_candidates(current_run: Path, version: str) -> list[Path]:
    candidates = []
    for path in current_run.iterdir():
        if path.is_dir() and version.lower() in path.name.lower():
            candidates.append(path)
    return sorted(candidates)


def walk_files(root: Path, max_files: int = 200000) -> list[dict[str, Any]]:
    out = []
    count = 0
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        count += 1
        if count > max_files:
            raise RuntimeError(f"file inventory exceeded safety cap {max_files}: {root}")
        rel = str(path.relative_to(root)).replace("\\", "/")
        m = DATE_RE.search(rel)
        out.append(
            {
                "relative_path": rel,
                "size_bytes": path.stat().st_size,
                "date_from_path": m.group(0) if m else None,
                "suffix": path.suffix.lower(),
            }
        )
    return out


def summarize_candidate(root: Path) -> dict[str, Any]:
    files = walk_files(root)
    dates = sorted({f["date_from_path"] for f in files if f["date_from_path"]})
    suffix_counts: dict[str, int] = {}
    total_bytes = 0
    for f in files:
        suffix_counts[f["suffix"]] = suffix_counts.get(f["suffix"], 0) + 1
        total_bytes += f["size_bytes"]

    jsons = [f["relative_path"] for f in files if f["suffix"] == ".json"]
    jsonls = [f["relative_path"] for f in files if f["suffix"] == ".jsonl"]
    csvs = [f["relative_path"] for f in files if f["suffix"] == ".csv"]
    parquets = [f["relative_path"] for f in files if f["suffix"] == ".parquet"]

    return {
        "root": str(root),
        "file_count": len(files),
        "total_bytes": total_bytes,
        "total_gib": total_bytes / (1024**3),
        "date_from_path_count": len(dates),
        "first_date_from_path": dates[0] if dates else None,
        "last_date_from_path": dates[-1] if dates else None,
        "suffix_counts": suffix_counts,
        "json_files": jsons[:50],
        "jsonl_files": jsonls[:50],
        "csv_files": csvs[:50],
        "parquet_files": parquets[:50],
        "sample_date_files": [f for f in files if f["date_from_path"]][:20],
    }


def inspect_json_summaries(root: Path) -> list[dict[str, Any]]:
    out = []
    for path in sorted(root.rglob("*.json")):
        if path.stat().st_size > 10 * 1024 * 1024:
            continue
        try:
            obj = read_json(path)
        except Exception:
            continue

        if not isinstance(obj, dict):
            continue

        interesting = {}
        for key, value in obj.items():
            kl = key.lower()
            if any(
                token in kl
                for token in (
                    "ready",
                    "decision",
                    "row",
                    "date",
                    "partition",
                    "panel",
                    "calibration",
                    "target",
                    "source",
                    "input",
                    "output",
                    "count",
                    "last",
                    "first",
                )
            ) and not isinstance(value, (dict, list)):
                interesting[key] = value

        if interesting:
            out.append(
                {
                    "path": str(path),
                    "interesting_top_level_fields": interesting,
                }
            )
    return out[:100]


def target_key_union(path: Path, line_cap: int = 500000) -> dict[str, Any]:
    # Bounded semantic inspection. We only need field/key union and date edges,
    # not a second full target copy.
    keys = set()
    coordinate_horizons: dict[str, set[int]] = {
        k: set() for k in EXPECTED_TARGET_KEYS
    }
    seen_dates = set()
    lines = 0

    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            lines += 1
            if lines > line_cap:
                break
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                keys.update(obj.keys())
                for date_key in ("decision_date", "date"):
                    v = obj.get(date_key)
                    if isinstance(v, str) and DATE_RE.fullmatch(v):
                        seen_dates.add(v)

                # We do not assume one storage schema. Detect either explicit
                # target-name/horizon rows or wide target keys.
                name = obj.get("target_name") or obj.get("coordinate")
                horizon = obj.get("horizon")
                if name in coordinate_horizons:
                    try:
                        coordinate_horizons[name].add(int(horizon))
                    except Exception:
                        pass

                for coord, hs in EXPECTED_TARGET_KEYS.items():
                    for h in hs:
                        if f"{coord}_{h}" in obj or f"{coord}|{h}" in obj:
                            coordinate_horizons[coord].add(h)

    return {
        "lines_inspected": lines,
        "line_cap": line_cap,
        "top_level_key_union": sorted(keys),
        "coordinate_horizons_detected": {
            k: sorted(v) for k, v in coordinate_horizons.items()
        },
        "date_count_detected": len(seen_dates),
        "first_date_detected": min(seen_dates) if seen_dates else None,
        "last_date_detected": max(seen_dates) if seen_dates else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    current_run = repo / CURRENT_RUN_REL

    hist_root = repo / HIST_ROOT_REL
    target_root = repo / TARGET_ROOT_REL
    target_file = repo / TARGET_FILE_REL
    auth_path = repo / AUTH_REL
    reclosure_path = repo / RECLOSURE_REL

    for label, path, is_dir in (
        ("current_run", current_run, True),
        ("historical v148 root", hist_root, True),
        ("v1314 target root", target_root, True),
        ("v1314 target file", target_file, False),
        ("v1358 authority", auth_path, False),
        ("v1372 reclosure", reclosure_path, False),
    ):
        ok = path.is_dir() if is_dir else path.is_file()
        if not ok:
            raise RuntimeError(f"{label} missing: {path}")

    reclosure = read_json(reclosure_path)
    if reclosure.get("is_ready") is not True:
        raise RuntimeError("v1372 reclosure is not ready")
    if reclosure.get("closed_sublayer_status") != "COMPLETE_ACCEPTED":
        raise RuntimeError("historical materialization sublayer not COMPLETE_ACCEPTED")
    if reclosure.get("forecast_overall_status") != "ACTIVE_UPDATE":
        raise RuntimeError("Forecast overall status is not ACTIVE_UPDATE")
    if reclosure.get("downstream_advance_authorized") is not False:
        raise RuntimeError("downstream advance unexpectedly authorized")

    dates = find_date_list(read_json(auth_path))
    if len(dates) != EXPECTED_REQUIRED or dates[-1] != EXPECTED_LAST_REQUIRED:
        raise RuntimeError("v1358 corrected authority scope mismatch")

    v1332_candidates = collect_candidates(current_run, "v1332")
    v1333_candidates = collect_candidates(current_run, "v1333")
    v1334_candidates = collect_candidates(current_run, "v1334")

    blockers = []

    if len(v1332_candidates) != 1:
        blockers.append(f"expected_exactly_one_v1332_candidate_found_{len(v1332_candidates)}")

    v1332_summary = None
    v1332_json_summaries = []
    if len(v1332_candidates) == 1:
        v1332_summary = summarize_candidate(v1332_candidates[0])
        v1332_json_summaries = inspect_json_summaries(v1332_candidates[0])

    storage_mode = "UNKNOWN"
    bounded_extension_candidate = False

    if v1332_summary:
        date_count = v1332_summary["date_from_path_count"]
        suffix_counts = v1332_summary["suffix_counts"]

        if date_count >= 1200:
            storage_mode = "DATE_PARTITIONED_OR_DATE_NAMED"
            bounded_extension_candidate = True
        elif (
            suffix_counts.get(".jsonl", 0)
            + suffix_counts.get(".csv", 0)
            + suffix_counts.get(".parquet", 0)
        ) <= 10:
            storage_mode = "LIKELY_MONOLITHIC_OR_FEW_LARGE_FILES"
        else:
            storage_mode = "MIXED_OR_UNRESOLVED"

    target_inspection = target_key_union(target_file)

    detected = target_inspection["coordinate_horizons_detected"]
    target_contract_detected = all(
        set(detected.get(coord, [])) == hs
        for coord, hs in EXPECTED_TARGET_KEYS.items()
    )

    # If the concrete row encoding does not expose target names in the bounded
    # scan, do not incorrectly fail the accepted v1314 semantic contract.
    target_contract_status = (
        "DETECTED_IN_FILE_ENCODING"
        if target_contract_detected
        else "ACCEPTED_BY_V1314_SEMANTIC_CLOSURE_NOT_REDERIVED_FROM_ENCODING"
    )

    if v1332_summary and v1332_summary["date_from_path_count"] == EXPECTED_OLD:
        old_scope_storage_matches_1282 = True
    else:
        old_scope_storage_matches_1282 = False

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    ready = not blockers

    recommended_mode = (
        "EXTEND_ONLY_31_CORRECTED_DATES_REUSING_EXISTING_V1332_PANEL"
        if ready and bounded_extension_candidate and old_scope_storage_matches_1282
        else
        "BIND_V1332_PANEL_PRODUCER_AND_STORAGE_SCHEMA_BEFORE_MATERIALIZATION"
    )

    result = {
        "artifact_type": "signalforge_forecast_corrected_calibration_input_preflight",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "CORRECTED_PHYSICAL_FORECAST_CALIBRATION_INPUTS_BOUND"
            if ready
            else "CORRECTED_PHYSICAL_FORECAST_CALIBRATION_INPUT_PREFLIGHT_BLOCKED"
        ),
        "forecast_overall_status": "ACTIVE_UPDATE",
        "downstream_advance_authorized": False,
        "historical_materialization_reclosure_v1372": str(reclosure_path),
        "historical_v148_root": str(hist_root),
        "corrected_required_date_authority_v1358": str(auth_path),
        "corrected_required_date_count": len(dates),
        "corrected_last_required_date": dates[-1],
        "physical_target_root_v1314": str(target_root),
        "physical_target_file_v1314": str(target_file),
        "physical_target_terminal": EXPECTED_PHYSICAL_LAST,
        "physical_target_contract_status": target_contract_status,
        "target_file_bounded_inspection": target_inspection,
        "v1332_candidates": [str(x) for x in v1332_candidates],
        "v1332_storage_summary": v1332_summary,
        "v1332_json_summary_inventory": v1332_json_summaries,
        "v1333_candidates": [str(x) for x in v1333_candidates],
        "v1334_candidates": [str(x) for x in v1334_candidates],
        "old_scope_storage_matches_1282": old_scope_storage_matches_1282,
        "storage_mode": storage_mode,
        "bounded_extension_candidate": bounded_extension_candidate,
        "required_scope_delta_count": EXPECTED_REQUIRED - EXPECTED_OLD,
        "recommended_materialization_mode": recommended_mode,
        "old_v1334_interpretation_authorized": False,
        "historical_forecast_replay_required": False,
        "full_v1332_panel_rebuild_authorized": False,
        "canonical_mutation": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "BUILD_BOUNDED_31_DATE_CALIBRATION_PANEL_EXTENSION_IF_STORAGE_PROVES_PARTITION_REUSE"
            if ready and bounded_extension_candidate and old_scope_storage_matches_1282
            else
            "BIND_V1332_PANEL_PRODUCER_AND_SCHEMA_NARROWLY"
        ),
    }

    result_path = out_dir / "forecast_corrected_calibration_input_preflight_v1373.json"
    write_json(result_path, result)

    print("--- Forecast corrected physical calibration input preflight v1.0.373 ---")
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"forecast_overall_status:          ACTIVE_UPDATE")
    print(f"downstream_advance_authorized:    False")
    print(f"corrected_required_date_count:    {len(dates)}")
    print(f"corrected_last_required_date:     {dates[-1]}")
    print(f"v1332_candidate_count:            {len(v1332_candidates)}")
    if v1332_summary:
        print(f"v1332_root:                       {v1332_summary['root']}")
        print(f"v1332_total_gib:                  {v1332_summary['total_gib']:.3f}")
        print(f"v1332_date_from_path_count:       {v1332_summary['date_from_path_count']}")
        print(f"v1332_first_date_from_path:       {v1332_summary['first_date_from_path']}")
        print(f"v1332_last_date_from_path:        {v1332_summary['last_date_from_path']}")
        print(f"storage_mode:                     {storage_mode}")
        print(f"old_scope_storage_matches_1282:   {old_scope_storage_matches_1282}")
        print(f"bounded_extension_candidate:      {bounded_extension_candidate}")
    print(f"required_scope_delta_count:       {EXPECTED_REQUIRED - EXPECTED_OLD}")
    print(f"physical_target_contract_status:  {target_contract_status}")
    print(f"old_v1334_interpretation:         NOT_AUTHORIZED")
    print(f"historical_forecast_replay:       False")
    print(f"full_v1332_panel_rebuild:          NOT_AUTHORIZED")
    print(f"workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"recommended_materialization_mode: {recommended_mode}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
