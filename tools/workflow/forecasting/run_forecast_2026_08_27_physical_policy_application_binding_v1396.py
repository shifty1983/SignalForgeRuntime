
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.396"

LOCK_REL = Path(
    "artifacts/current_run/"
    "04_forecast_corrected_physical_calibration_policy_lock_v1395/"
    "corrected_physical_forecast_calibration_policy_lock_v1395.json"
)

CURRENT_FORECAST_ROOT_REL = Path(
    "artifacts/current_run/02_forecast"
)

WORKFLOW_CURRENT_REL = Path("workflow/current")

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_2026_08_27_physical_policy_application_binding_v1396"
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

PHYSICAL_COORDINATE_NAMES = (
    "atm_iv_change",
    "skew_25delta_iv_change",
    "atm_term_slope_change",
)

MAX_SCAN_BYTES = 256 * 1024 * 1024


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


def flatten_strings(obj: Any) -> list[str]:
    out: list[str] = []

    if isinstance(obj, str):
        out.append(obj)
    elif isinstance(obj, dict):
        for key, value in obj.items():
            out.extend(flatten_strings(key))
            out.extend(flatten_strings(value))
    elif isinstance(obj, list):
        for value in obj:
            out.extend(flatten_strings(value))

    return out


def extract_existing_path_candidates(
    repo: Path,
    workflow_root: Path,
) -> list[dict[str, Any]]:
    candidates: dict[str, dict[str, Any]] = {}

    if not workflow_root.is_dir():
        return []

    path_pattern = re.compile(
        r"""(?:
            [A-Za-z]:\\[^\s"'<>]+
            |
            (?:artifacts|data|workflow|tools)[/\\][^\s"'<>]+
        )""",
        re.VERBOSE,
    )

    for path in sorted(workflow_root.iterdir()):
        if not path.is_file():
            continue

        try:
            text = path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except Exception:
            continue

        raw_strings = []

        if path.suffix.lower() == ".json":
            try:
                raw_strings.extend(flatten_strings(json.loads(text)))
            except Exception:
                pass

        raw_strings.extend(match.group(0) for match in path_pattern.finditer(text))

        for raw in raw_strings:
            if not isinstance(raw, str):
                continue

            cleaned = raw.strip().rstrip(".,;:)]}")
            if "forecast" not in cleaned.lower():
                continue

            p = Path(cleaned)
            if not p.is_absolute():
                p = repo / p

            try:
                resolved = p.resolve()
            except Exception:
                continue

            if not resolved.exists() or not resolved.is_file():
                continue

            key = str(resolved).lower()

            rec = candidates.setdefault(
                key,
                {
                    "path": str(resolved),
                    "referenced_by": [],
                },
            )
            rec["referenced_by"].append(str(path))

    return list(candidates.values())


def candidate_data_files(
    repo: Path,
    workflow_refs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}

    def add(path: Path, source: str):
        if not path.is_file():
            return
        if path.suffix.lower() not in (".jsonl", ".json"):
            return
        if "forecast" not in path.name.lower() and "forecast" not in str(path.parent).lower():
            return

        key = str(path.resolve()).lower()
        rec = records.setdefault(
            key,
            {
                "path": str(path.resolve()),
                "sources": [],
                "size_bytes": path.stat().st_size,
            },
        )
        if source not in rec["sources"]:
            rec["sources"].append(source)

    preferred_root = repo / CURRENT_FORECAST_ROOT_REL
    if preferred_root.is_dir():
        for path in preferred_root.rglob("*"):
            if path.is_file():
                add(path, "artifacts/current_run/02_forecast")

    for rec in workflow_refs:
        add(Path(rec["path"]), "workflow/current reference")

    # Narrow fallback: current_run files with "forecast" + either "current"
    # or the current-date token in their filename, excluding the calibration
    # history area.
    current_run = repo / "artifacts/current_run"
    if current_run.is_dir():
        for path in current_run.rglob("*"):
            if not path.is_file():
                continue
            name = path.name.lower()
            if "forecast" not in name:
                continue
            if not (
                "current" in name
                or "20260827" in name
                or "2026-08-27" in name
            ):
                continue
            if "calibration" in str(path).lower():
                continue
            add(path, "narrow current-run fallback")

    return sorted(
        records.values(),
        key=lambda r: (
            0 if "workflow/current reference" in r["sources"] else 1,
            0 if "artifacts/current_run/02_forecast" in r["sources"] else 1,
            r["size_bytes"],
            r["path"],
        ),
    )


def get_nested_mappings(row: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    out = [("$", row)]
    for key, value in row.items():
        if isinstance(value, dict):
            out.append((key, value))
    return out


def bind_row_paths(row: dict[str, Any]) -> dict[str, Any]:
    date_hits = []
    symbol_hits = []
    horizon_hits = []
    descriptor_hits = {key: [] for key in PRESERVE_DESCRIPTOR_FIELDS}
    physical_hits = {key: [] for key in PHYSICAL_COORDINATE_NAMES}

    for prefix, mapping in get_nested_mappings(row):
        for key, value in mapping.items():
            path = key if prefix == "$" else f"{prefix}.{key}"
            low = key.lower()

            if low in ("decision_date", "date", "as_of_date"):
                date_hits.append(path)
            if low in ("symbol", "ticker", "underlying"):
                symbol_hits.append(path)
            if low in ("horizon", "horizon_days", "forecast_horizon"):
                horizon_hits.append(path)

            for field in PRESERVE_DESCRIPTOR_FIELDS:
                if key == field:
                    descriptor_hits[field].append(path)

            for field in PHYSICAL_COORDINATE_NAMES:
                if key == field:
                    physical_hits[field].append(path)

    return {
        "date_hits": date_hits,
        "symbol_hits": symbol_hits,
        "horizon_hits": horizon_hits,
        "descriptor_hits": descriptor_hits,
        "physical_hits": physical_hits,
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


def select_unique_path(
    hits: list[str],
    row: dict[str, Any],
    expected_type: str,
) -> str | None:
    valid = []

    for path in hits:
        value = get_by_dotted(row, path)
        if expected_type == "str" and isinstance(value, str):
            valid.append(path)
        elif expected_type == "horizon":
            try:
                int(value)
                valid.append(path)
            except Exception:
                pass

    return valid[0] if len(valid) == 1 else None


def scan_jsonl_candidate(path: Path) -> dict[str, Any]:
    if path.stat().st_size > MAX_SCAN_BYTES:
        return {
            "path": str(path),
            "scanned": False,
            "skip_reason": "file_exceeds_256_mib_scan_cap",
            "size_bytes": path.stat().st_size,
        }

    total_rows = 0
    matching_rows = 0
    symbols = set()
    horizons = set()
    descriptor_path_union = {
        key: set() for key in PRESERVE_DESCRIPTOR_FIELDS
    }
    physical_path_union = {
        key: set() for key in PHYSICAL_COORDINATE_NAMES
    }

    schema_keys = set()
    first_matching_row = None
    binding = None
    malformed_rows = 0

    with path.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue

            try:
                row = json.loads(raw)
            except Exception:
                malformed_rows += 1
                continue

            if not isinstance(row, dict):
                malformed_rows += 1
                continue

            total_rows += 1
            schema_keys.update(row.keys())

            if binding is None:
                candidate_binding = bind_row_paths(row)
                date_path = select_unique_path(
                    candidate_binding["date_hits"], row, "str"
                )
                symbol_path = select_unique_path(
                    candidate_binding["symbol_hits"], row, "str"
                )
                horizon_path = select_unique_path(
                    candidate_binding["horizon_hits"], row, "horizon"
                )

                if date_path and symbol_path and horizon_path:
                    binding = {
                        **candidate_binding,
                        "decision_date_path": date_path,
                        "symbol_path": symbol_path,
                        "horizon_path": horizon_path,
                    }

            if binding is None:
                continue

            decision = get_by_dotted(
                row,
                binding["decision_date_path"],
            )

            if not isinstance(decision, str):
                continue

            decision = decision[:10]

            if decision != DECISION_DATE:
                continue

            matching_rows += 1

            if first_matching_row is None:
                first_matching_row = row

            symbol = get_by_dotted(
                row,
                binding["symbol_path"],
            )
            horizon = get_by_dotted(
                row,
                binding["horizon_path"],
            )

            if isinstance(symbol, str):
                symbols.add(symbol)

            try:
                horizons.add(int(horizon))
            except Exception:
                pass

            row_binding = bind_row_paths(row)

            for field in PRESERVE_DESCRIPTOR_FIELDS:
                descriptor_path_union[field].update(
                    row_binding["descriptor_hits"][field]
                )

            for field in PHYSICAL_COORDINATE_NAMES:
                physical_path_union[field].update(
                    row_binding["physical_hits"][field]
                )

    exact_current_contract = (
        matching_rows == EXPECTED_ROW_COUNT
        and len(symbols) == EXPECTED_SYMBOL_COUNT
        and sorted(horizons) == EXPECTED_HORIZONS
    )

    return {
        "path": str(path),
        "scanned": True,
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "total_rows": total_rows,
        "malformed_rows": malformed_rows,
        "matching_2026_08_27_rows": matching_rows,
        "matching_symbol_count": len(symbols),
        "matching_horizons": sorted(horizons),
        "exact_current_contract": exact_current_contract,
        "binding": binding,
        "descriptor_paths": {
            key: sorted(values)
            for key, values in descriptor_path_union.items()
        },
        "existing_physical_coordinate_paths": {
            key: sorted(values)
            for key, values in physical_path_union.items()
        },
        "top_level_schema_keys": sorted(schema_keys),
        "sample_current_row": first_matching_row,
    }


def scan_json_candidate(path: Path) -> dict[str, Any]:
    if path.stat().st_size > MAX_SCAN_BYTES:
        return {
            "path": str(path),
            "scanned": False,
            "skip_reason": "file_exceeds_256_mib_scan_cap",
            "size_bytes": path.stat().st_size,
        }

    try:
        obj = read_json(path)
    except Exception as exc:
        return {
            "path": str(path),
            "scanned": False,
            "skip_reason": f"json_read_failed:{type(exc).__name__}",
            "size_bytes": path.stat().st_size,
        }

    rows = None
    if isinstance(obj, list):
        rows = obj
    elif isinstance(obj, dict):
        for key in ("rows", "forecasts", "data", "records"):
            value = obj.get(key)
            if isinstance(value, list):
                rows = value
                break

    if not isinstance(rows, list):
        return {
            "path": str(path),
            "scanned": False,
            "skip_reason": "json_not_row_collection",
            "size_bytes": path.stat().st_size,
        }

    # Reuse the JSONL logic in-memory.
    temp_lines = []
    for row in rows:
        if isinstance(row, dict):
            temp_lines.append(json.dumps(row, separators=(",", ":")))

    # Inline minimal scan.
    total_rows = 0
    matching_rows = 0
    symbols = set()
    horizons = set()
    binding = None
    descriptor_path_union = {
        key: set() for key in PRESERVE_DESCRIPTOR_FIELDS
    }
    physical_path_union = {
        key: set() for key in PHYSICAL_COORDINATE_NAMES
    }
    schema_keys = set()
    first_matching_row = None

    for raw in temp_lines:
        row = json.loads(raw)
        total_rows += 1
        schema_keys.update(row.keys())

        if binding is None:
            candidate_binding = bind_row_paths(row)
            date_path = select_unique_path(
                candidate_binding["date_hits"], row, "str"
            )
            symbol_path = select_unique_path(
                candidate_binding["symbol_hits"], row, "str"
            )
            horizon_path = select_unique_path(
                candidate_binding["horizon_hits"], row, "horizon"
            )
            if date_path and symbol_path and horizon_path:
                binding = {
                    **candidate_binding,
                    "decision_date_path": date_path,
                    "symbol_path": symbol_path,
                    "horizon_path": horizon_path,
                }

        if binding is None:
            continue

        decision = get_by_dotted(row, binding["decision_date_path"])
        if not isinstance(decision, str) or decision[:10] != DECISION_DATE:
            continue

        matching_rows += 1
        if first_matching_row is None:
            first_matching_row = row

        symbol = get_by_dotted(row, binding["symbol_path"])
        horizon = get_by_dotted(row, binding["horizon_path"])

        if isinstance(symbol, str):
            symbols.add(symbol)
        try:
            horizons.add(int(horizon))
        except Exception:
            pass

        row_binding = bind_row_paths(row)
        for field in PRESERVE_DESCRIPTOR_FIELDS:
            descriptor_path_union[field].update(
                row_binding["descriptor_hits"][field]
            )
        for field in PHYSICAL_COORDINATE_NAMES:
            physical_path_union[field].update(
                row_binding["physical_hits"][field]
            )

    exact_current_contract = (
        matching_rows == EXPECTED_ROW_COUNT
        and len(symbols) == EXPECTED_SYMBOL_COUNT
        and sorted(horizons) == EXPECTED_HORIZONS
    )

    return {
        "path": str(path),
        "scanned": True,
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "total_rows": total_rows,
        "malformed_rows": 0,
        "matching_2026_08_27_rows": matching_rows,
        "matching_symbol_count": len(symbols),
        "matching_horizons": sorted(horizons),
        "exact_current_contract": exact_current_contract,
        "binding": binding,
        "descriptor_paths": {
            key: sorted(values)
            for key, values in descriptor_path_union.items()
        },
        "existing_physical_coordinate_paths": {
            key: sorted(values)
            for key, values in physical_path_union.items()
        },
        "top_level_schema_keys": sorted(schema_keys),
        "sample_current_row": first_matching_row,
    }


def source_semantic_hits(repo: Path) -> dict[str, Any]:
    root = repo / "tools/workflow/forecasting"
    hits = {
        field: []
        for field in (
            *PRESERVE_DESCRIPTOR_FIELDS,
            *PHYSICAL_COORDINATE_NAMES,
        )
    }

    if not root.is_dir():
        return hits

    for path in sorted(root.glob("*.py")):
        try:
            text = path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except Exception:
            continue

        for field in hits:
            if field not in text:
                continue

            line_hits = []
            for line_number, line in enumerate(text.splitlines(), 1):
                if field in line:
                    line_hits.append({
                        "line": line_number,
                        "text": line.strip()[:500],
                    })

            if line_hits:
                hits[field].append({
                    "path": str(path),
                    "line_hits": line_hits[:30],
                })

    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    lock_path = repo / LOCK_REL
    workflow_root = repo / WORKFLOW_CURRENT_REL

    if not lock_path.is_file():
        raise RuntimeError(f"v1395 lock missing: {lock_path}")

    lock = read_json(lock_path)

    blockers = []

    if lock.get("is_ready") is not True:
        blockers.append("v1395_lock_not_ready")
    if lock.get("decision") != (
        "CORRECTED_PHYSICAL_FORECAST_CALIBRATION_15_CELL_POLICY_LOCKED"
    ):
        blockers.append("v1395_lock_decision_mismatch")
    if lock.get("status") != "LOCKED_ACCEPTED":
        blockers.append("v1395_lock_status_not_locked_accepted")

    result_summary = lock.get("result_summary") or {}
    if result_summary.get("calibrated_model_cell_count") != 0:
        blockers.append("locked_calibrated_cell_count_not_0")
    if result_summary.get("zero_change_fallback_cell_count") != 15:
        blockers.append("locked_zero_change_cell_count_not_15")
    if result_summary.get("live_physical_calibration_behavior") != (
        "ZERO_CHANGE_FOR_ALL_15_CELLS"
    ):
        blockers.append("locked_live_behavior_not_all_zero_change")

    workflow_refs = extract_existing_path_candidates(
        repo,
        workflow_root,
    )
    data_candidates = candidate_data_files(
        repo,
        workflow_refs,
    )

    scans = []

    for rec in data_candidates:
        path = Path(rec["path"])

        if path.suffix.lower() == ".jsonl":
            scan = scan_jsonl_candidate(path)
        else:
            scan = scan_json_candidate(path)

        scan["candidate_sources"] = rec["sources"]
        scans.append(scan)

    exact = [
        rec for rec in scans
        if rec.get("exact_current_contract") is True
    ]

    # Prefer workflow/current referenced candidate, then 02_forecast.
    exact.sort(
        key=lambda rec: (
            0 if "workflow/current reference" in rec["candidate_sources"] else 1,
            0 if "artifacts/current_run/02_forecast" in rec["candidate_sources"] else 1,
            rec["size_bytes"],
            rec["path"],
        )
    )

    selected = None

    if len(exact) == 1:
        selected = exact[0]
    elif len(exact) > 1:
        top_rank = (
            0 if "workflow/current reference" in exact[0]["candidate_sources"] else 1,
            0 if "artifacts/current_run/02_forecast" in exact[0]["candidate_sources"] else 1,
        )
        tied = []
        for rec in exact:
            rank = (
                0 if "workflow/current reference" in rec["candidate_sources"] else 1,
                0 if "artifacts/current_run/02_forecast" in rec["candidate_sources"] else 1,
            )
            if rank == top_rank:
                tied.append(rec)

        if len(tied) == 1:
            selected = tied[0]
        else:
            blockers.append(
                "multiple_equally_ranked_current_forecast_authorities:"
                + "|".join(rec["path"] for rec in tied)
            )
    else:
        blockers.append("no_exact_2026_08_27_forecast_authority_bound")

    if selected is not None:
        binding = selected.get("binding") or {}

        if not binding.get("decision_date_path"):
            blockers.append("current_forecast_decision_date_path_unbound")
        if not binding.get("symbol_path"):
            blockers.append("current_forecast_symbol_path_unbound")
        if not binding.get("horizon_path"):
            blockers.append("current_forecast_horizon_path_unbound")

        descriptor_paths = selected.get("descriptor_paths") or {}

        for field in PRESERVE_DESCRIPTOR_FIELDS:
            if len(descriptor_paths.get(field, [])) != 1:
                blockers.append(
                    f"descriptor_path_not_unique:{field}:"
                    f"{descriptor_paths.get(field, [])}"
                )

    source_hits = source_semantic_hits(repo)

    ready = not blockers

    application_contract = {
        "contract":
            "signalforge_2026_08_27_physical_forecast_policy_application",
        "version":
            VERSION,
        "status":
            "BOUND_READY" if ready else "BLOCKED",
        "decision_date":
            DECISION_DATE,
        "locked_policy":
            {
                "source_lock":
                    str(lock_path),
                "source_lock_sha256":
                    sha256_file(lock_path),
                "cell_count":
                    15,
                "behavior":
                    "ZERO_CHANGE_FOR_ALL_15_CELLS",
            },
        "current_forecast_authority":
            (
                {
                    "path": selected["path"],
                    "sha256": selected["sha256"],
                    "size_bytes": selected["size_bytes"],
                    "row_count": selected["matching_2026_08_27_rows"],
                    "symbol_count": selected["matching_symbol_count"],
                    "horizons": selected["matching_horizons"],
                    "binding": selected["binding"],
                    "descriptor_paths": selected["descriptor_paths"],
                    "existing_physical_coordinate_paths":
                        selected["existing_physical_coordinate_paths"],
                    "candidate_sources": selected["candidate_sources"],
                }
                if selected is not None
                else None
            ),
        "preservation_rule": {
            "must_not_overwrite": list(PRESERVE_DESCRIPTOR_FIELDS),
            "reason": (
                "descriptor/frozen Forecast semantics remain distinct from "
                "the accepted physical calibration outputs"
            ),
        },
        "physical_policy_semantics": {
            "atm_iv_change": {
                "5": 0.0,
                "10": 0.0,
                "20": 0.0,
                "40": 0.0,
                "60": 0.0,
            },
            "skew_25delta_iv_change": {
                "5": 0.0,
                "10": 0.0,
                "20": 0.0,
                "40": 0.0,
                "60": 0.0,
            },
            "atm_term_slope_change": {
                "5": 0.0,
                "10": 0.0,
                "20": 0.0,
                "40": 0.0,
                "60": 0.0,
            },
        },
        "application_mode_required":
            "ADDITIVE_SEPARATE_PHYSICAL_OUTPUT_SURFACE",
        "in_place_overwrite_authorized":
            False,
        "source_forecast_mutation_authorized":
            False,
        "workflow_mutation_authorized":
            False,
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    contract_path = (
        out_dir
        / "forecast_2026_08_27_physical_policy_application_contract_v1396.json"
    )
    write_json(contract_path, application_contract)

    result = {
        "artifact_type":
            "signalforge_forecast_2026_08_27_physical_policy_application_binding",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "CURRENT_2026_08_27_FORECAST_PHYSICAL_POLICY_APPLICATION_BOUND"
            if ready
            else "CURRENT_2026_08_27_FORECAST_PHYSICAL_POLICY_APPLICATION_BINDING_BLOCKED"
        ),
        "v1395_lock":
            str(lock_path),
        "workflow_current_reference_count":
            len(workflow_refs),
        "candidate_data_file_count":
            len(data_candidates),
        "candidate_scans":
            scans,
        "exact_current_authority_count":
            len(exact),
        "selected_current_forecast_authority":
            selected,
        "forecasting_source_semantic_hits":
            source_hits,
        "application_contract":
            str(contract_path),
        "application_contract_sha256":
            sha256_file(contract_path),
        "current_forecast_mutation":
            False,
        "physical_output_application":
            False,
        "workflow_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "BUILD_2026_08_27_CURRENT_FORECAST_ZERO_CHANGE_PHYSICAL_OUTPUT_DERIVATIVE"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1396_BINDING_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "forecast_2026_08_27_physical_policy_application_binding_v1396.json"
    )
    write_json(result_path, result)

    print(
        "--- Forecast 2026-08-27 physical policy application binding "
        "v1.0.396 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print("locked_policy:                    ZERO_CHANGE_FOR_ALL_15_CELLS")
    print(f"workflow_reference_count:         {len(workflow_refs)}")
    print(f"candidate_data_file_count:        {len(data_candidates)}")
    print(f"exact_current_authority_count:    {len(exact)}")

    if selected is not None:
        print(f"current_forecast_authority:       {selected['path']}")
        print(
            f"current_forecast_rows:            "
            f"{selected['matching_2026_08_27_rows']}"
        )
        print(
            f"current_forecast_symbols:         "
            f"{selected['matching_symbol_count']}"
        )
        print(
            f"current_forecast_horizons:        "
            f"{selected['matching_horizons']}"
        )
        print(
            f"decision_date_path:               "
            f"{selected['binding'].get('decision_date_path')}"
        )
        print(
            f"symbol_path:                      "
            f"{selected['binding'].get('symbol_path')}"
        )
        print(
            f"horizon_path:                     "
            f"{selected['binding'].get('horizon_path')}"
        )

        for field in PRESERVE_DESCRIPTOR_FIELDS:
            print(
                f"preserve_{field}_path: "
                f"{selected['descriptor_paths'].get(field)}"
            )

        for field in PHYSICAL_COORDINATE_NAMES:
            print(
                f"existing_{field}_paths: "
                f"{selected['existing_physical_coordinate_paths'].get(field)}"
            )

    print("application_mode_required:        ADDITIVE_SEPARATE_PHYSICAL_OUTPUT_SURFACE")
    print("in_place_overwrite_authorized:    False")
    print("current_forecast_mutation:        False")
    print("physical_output_application:      False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"application_contract:              {contract_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
