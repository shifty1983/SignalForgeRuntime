
from __future__ import annotations

import argparse
import ast
import json
import os
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.374"

CURRENT_RUN_REL = Path("artifacts/current_run")
V1332_DIR_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_binding_v1332"
)
V1373_REL = Path(
    "artifacts/current_run/"
    "04_forecast_corrected_calibration_input_preflight_v1373/"
    "forecast_corrected_calibration_input_preflight_v1373.json"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_producer_storage_schema_binding_v1374"
)

TOOLS_ROOT_REL = Path("tools/workflow/forecasting")

DATE_RE = re.compile(r"20\d{2}-\d{2}-\d{2}")
PRODUCER_TERMS = (
    "04_physical_forecast_calibration_panel_binding_v1332",
    "physical_forecast_calibration_panel_binding_v1332",
    "v1332",
)

MAX_TEXT_FILE_BYTES = 5 * 1024 * 1024
MAX_JSONL_SAMPLE_LINES = 20
MAX_SEARCH_FILES = 10000


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def file_inventory(root: Path) -> list[dict[str, Any]]:
    rows = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rows.append(
            {
                "path": str(p),
                "relative_path": str(p.relative_to(root)).replace("\\", "/"),
                "name": p.name,
                "suffix": p.suffix.lower(),
                "size_bytes": p.stat().st_size,
                "size_mib": p.stat().st_size / (1024**2),
            }
        )
    return rows


def safe_json(path: Path) -> Any | None:
    if path.stat().st_size > MAX_TEXT_FILE_BYTES:
        return None
    try:
        return read_json(path)
    except Exception:
        return None


def summarize_json(path: Path) -> dict[str, Any] | None:
    obj = safe_json(path)
    if not isinstance(obj, dict):
        return None

    interesting = {}
    for k, v in obj.items():
        kl = k.lower()
        if (
            any(
                token in kl
                for token in (
                    "ready", "decision", "row", "date", "source",
                    "input", "output", "panel", "path", "file",
                    "count", "producer", "version", "schema",
                )
            )
            and not isinstance(v, (dict, list))
        ):
            interesting[k] = v

    return {
        "path": str(path),
        "top_level_keys": sorted(obj.keys()),
        "interesting_top_level_fields": interesting,
    }


def sample_jsonl(path: Path) -> dict[str, Any]:
    first_records = []
    line_count_sampled = 0
    key_union = set()
    date_candidates: dict[str, list[str]] = {}
    scalar_types: dict[str, set[str]] = {}

    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line_count_sampled >= MAX_JSONL_SAMPLE_LINES:
                break
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue

            line_count_sampled += 1
            if len(first_records) < 3:
                first_records.append(obj)

            for k, v in obj.items():
                key_union.add(k)
                scalar_types.setdefault(k, set()).add(type(v).__name__)

                if isinstance(v, str) and DATE_RE.fullmatch(v):
                    date_candidates.setdefault(k, []).append(v)

    # Read last nonblank line without loading whole file.
    last_obj = None
    with path.open("rb") as fh:
        fh.seek(0, os.SEEK_END)
        pos = fh.tell()
        buf = b""
        while pos > 0 and b"\n" not in buf:
            step = min(65536, pos)
            pos -= step
            fh.seek(pos)
            buf = fh.read(step) + buf
        for raw in reversed(buf.splitlines()):
            raw = raw.strip()
            if not raw:
                continue
            try:
                candidate = json.loads(raw.decode("utf-8"))
            except Exception:
                continue
            if isinstance(candidate, dict):
                last_obj = candidate
                break

    return {
        "path": str(path),
        "sampled_record_count": line_count_sampled,
        "top_level_key_union": sorted(key_union),
        "scalar_types": {k: sorted(v) for k, v in sorted(scalar_types.items())},
        "date_key_candidates": {
            k: {
                "sample_values": vals[:10],
                "sample_min": min(vals) if vals else None,
                "sample_max": max(vals) if vals else None,
            }
            for k, vals in sorted(date_candidates.items())
        },
        "first_records": first_records,
        "last_record": last_obj,
    }


def sample_csv(path: Path) -> dict[str, Any]:
    import csv

    rows = []
    with path.open("r", encoding="utf-8-sig", newline="", errors="replace") as fh:
        reader = csv.DictReader(fh)
        fieldnames = reader.fieldnames or []
        for idx, row in enumerate(reader):
            rows.append(row)
            if idx + 1 >= 5:
                break

    date_candidates = {}
    for key in fieldnames:
        vals = []
        for row in rows:
            v = row.get(key)
            if isinstance(v, str) and DATE_RE.fullmatch(v):
                vals.append(v)
        if vals:
            date_candidates[key] = vals

    return {
        "path": str(path),
        "fieldnames": fieldnames,
        "sample_rows": rows,
        "date_key_candidates": date_candidates,
    }


def discover_producer(repo: Path, tools_root: Path) -> list[dict[str, Any]]:
    matches = []
    count = 0

    for p in sorted(tools_root.rglob("*.py")):
        count += 1
        if count > MAX_SEARCH_FILES:
            break

        if p.stat().st_size > MAX_TEXT_FILE_BYTES:
            continue

        try:
            text = p.read_text(encoding="utf-8-sig", errors="replace")
        except Exception:
            continue

        hit_terms = [term for term in PRODUCER_TERMS if term in text or term in p.name]
        if not hit_terms:
            continue

        lines = []
        for no, line in enumerate(text.splitlines(), 1):
            if any(term in line for term in PRODUCER_TERMS):
                lines.append({"line": no, "text": line.strip()})

        parse_ok = True
        try:
            ast.parse(text)
        except Exception:
            parse_ok = False

        matches.append(
            {
                "path": str(p),
                "relative_path": str(p.relative_to(repo)).replace("\\", "/"),
                "name": p.name,
                "hit_terms": hit_terms,
                "matching_lines": lines[:50],
                "python_parse_ok": parse_ok,
            }
        )

    return matches


def find_path_strings(obj: Any, prefix: str = "") -> list[dict[str, Any]]:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            child = f"{prefix}/{k}"
            if isinstance(v, str):
                low = v.lower()
                if (
                    "\\" in v
                    or "/" in v
                    or ".json" in low
                    or ".jsonl" in low
                    or ".csv" in low
                    or ".parquet" in low
                    or ".py" in low
                ):
                    out.append({"pointer": child, "value": v})
            else:
                out.extend(find_path_strings(v, child))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.extend(find_path_strings(v, f"{prefix}/{i}"))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    v1332_root = repo / V1332_DIR_REL
    v1373_path = repo / V1373_REL
    tools_root = repo / TOOLS_ROOT_REL

    for label, path, is_dir in (
        ("v1332 root", v1332_root, True),
        ("v1373 evidence", v1373_path, False),
        ("forecasting tools root", tools_root, True),
    ):
        ok = path.is_dir() if is_dir else path.is_file()
        if not ok:
            raise RuntimeError(f"{label} missing: {path}")

    v1373 = read_json(v1373_path)
    if v1373.get("is_ready") is not True:
        raise RuntimeError("v1373 is not ready")
    if v1373.get("recommended_materialization_mode") != (
        "BIND_V1332_PANEL_PRODUCER_AND_STORAGE_SCHEMA_BEFORE_MATERIALIZATION"
    ):
        raise RuntimeError(
            "v1373 did not authorize this narrow producer/schema binding"
        )

    files = file_inventory(v1332_root)
    large_files = sorted(files, key=lambda x: x["size_bytes"], reverse=True)

    json_summaries = []
    metadata_path_strings = []
    for rec in files:
        if rec["suffix"] == ".json":
            p = Path(rec["path"])
            summary = summarize_json(p)
            if summary:
                json_summaries.append(summary)
            obj = safe_json(p)
            if obj is not None:
                for hit in find_path_strings(obj):
                    metadata_path_strings.append(
                        {"source_json": str(p), **hit}
                    )

    data_candidates = [
        rec for rec in large_files
        if rec["suffix"] in (".jsonl", ".csv", ".parquet")
    ]

    sampled_data = []
    for rec in data_candidates[:5]:
        p = Path(rec["path"])
        if rec["suffix"] == ".jsonl":
            sampled_data.append(
                {
                    "kind": "jsonl",
                    "size_bytes": rec["size_bytes"],
                    "sample": sample_jsonl(p),
                }
            )
        elif rec["suffix"] == ".csv":
            sampled_data.append(
                {
                    "kind": "csv",
                    "size_bytes": rec["size_bytes"],
                    "sample": sample_csv(p),
                }
            )
        else:
            sampled_data.append(
                {
                    "kind": "parquet",
                    "size_bytes": rec["size_bytes"],
                    "sample": {
                        "path": str(p),
                        "note": "parquet schema not opened by preflight; producer binding will govern",
                    },
                }
            )

    producer_matches = discover_producer(repo, tools_root)

    blockers = []
    if not data_candidates:
        blockers.append("no_v1332_data_file_candidate_found")
    if not producer_matches:
        blockers.append("no_v1332_producer_reference_found_under_forecasting_tools")

    primary_data = data_candidates[0] if data_candidates else None
    primary_kind = primary_data["suffix"] if primary_data else None

    date_key_candidates = []
    join_key_candidates = []
    first_date = None
    last_date = None

    if sampled_data:
        sample = sampled_data[0]["sample"]
        if sampled_data[0]["kind"] == "jsonl":
            date_key_candidates = sorted(
                sample.get("date_key_candidates", {}).keys()
            )
            keys = set(sample.get("top_level_key_union", []))
            for candidate in (
                "symbol",
                "decision_date",
                "date",
                "horizon",
                "target_name",
                "coordinate",
                "forecast_horizon",
            ):
                if candidate in keys:
                    join_key_candidates.append(candidate)

            first_rec = (sample.get("first_records") or [None])[0]
            last_rec = sample.get("last_record")
            for key in date_key_candidates:
                if isinstance(first_rec, dict) and isinstance(first_rec.get(key), str):
                    first_date = first_rec.get(key)
                if isinstance(last_rec, dict) and isinstance(last_rec.get(key), str):
                    last_date = last_rec.get(key)

        elif sampled_data[0]["kind"] == "csv":
            date_key_candidates = sorted(
                sample.get("date_key_candidates", {}).keys()
            )
            fields = set(sample.get("fieldnames", []))
            for candidate in (
                "symbol",
                "decision_date",
                "date",
                "horizon",
                "target_name",
                "coordinate",
                "forecast_horizon",
            ):
                if candidate in fields:
                    join_key_candidates.append(candidate)

    producer_confidence = (
        "EXACT_SINGLE_MATCH"
        if len(producer_matches) == 1
        else "MULTIPLE_MATCHES_REQUIRE_NARROW_NEXT_BINDING"
        if len(producer_matches) > 1
        else "NO_MATCH"
    )

    sidecar_feasible = (
        bool(primary_data)
        and primary_kind in (".jsonl", ".csv", ".parquet")
        and bool(date_key_candidates)
        and bool(producer_matches)
    )

    result = {
        "artifact_type": "signalforge_forecast_v1332_producer_storage_schema_binding",
        "runtime_version": VERSION,
        "is_ready": not blockers,
        "decision": (
            "V1332_PRODUCER_AND_STORAGE_SCHEMA_BOUND"
            if not blockers
            else "V1332_PRODUCER_STORAGE_SCHEMA_BINDING_BLOCKED"
        ),
        "v1332_root": str(v1332_root),
        "v1332_file_inventory": files,
        "v1332_json_summaries": json_summaries,
        "v1332_metadata_path_strings": metadata_path_strings,
        "data_file_candidates": data_candidates[:20],
        "primary_data_candidate": primary_data,
        "sampled_data_candidates": sampled_data,
        "producer_matches": producer_matches,
        "producer_binding_confidence": producer_confidence,
        "date_key_candidates": date_key_candidates,
        "join_key_candidates": join_key_candidates,
        "first_date_from_primary_sample": first_date,
        "last_date_from_primary_sample": last_date,
        "monolithic_storage_confirmed": bool(primary_data),
        "sidecar_extension_feasible_candidate": sidecar_feasible,
        "required_scope_delta_count": 31,
        "full_v1332_rebuild_authorized": False,
        "old_v1334_interpretation_authorized": False,
        "historical_forecast_replay_required": False,
        "canonical_mutation": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "BIND_EXACT_V1332_PRODUCER_JOIN_AND_BUILD_31_DATE_ADDITIVE_SIDECAR"
            if not blockers and sidecar_feasible and producer_confidence == "EXACT_SINGLE_MATCH"
            else
            "NARROW_EXACT_V1332_PRODUCER_AND_JOIN_SCHEMA_BINDING"
            if not blockers
            else
            "RECONCILE_ONLY_REPORTED_V1374_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "forecast_v1332_producer_storage_schema_binding_v1374.json"
    write_json(out_path, result)

    print("--- Forecast v1332 producer/storage schema binding v1.0.374 ---")
    print(f"is_ready:                         {result['is_ready']}")
    print(f"decision:                         {result['decision']}")
    print(f"v1332_file_count:                 {len(files)}")
    if primary_data:
        print(f"primary_data_file:                {primary_data['path']}")
        print(f"primary_data_kind:                {primary_kind}")
        print(f"primary_data_gib:                 {primary_data['size_bytes']/(1024**3):.3f}")
    print(f"producer_match_count:             {len(producer_matches)}")
    print(f"producer_binding_confidence:      {producer_confidence}")
    for m in producer_matches[:10]:
        print(f"  producer_candidate:             {m['relative_path']}")
    print(f"date_key_candidates:              {date_key_candidates}")
    print(f"join_key_candidates:              {join_key_candidates}")
    print(f"first_date_from_primary_sample:   {first_date}")
    print(f"last_date_from_primary_sample:    {last_date}")
    print(f"monolithic_storage_confirmed:     {bool(primary_data)}")
    print(f"sidecar_extension_candidate:      {sidecar_feasible}")
    print(f"required_scope_delta_count:       31")
    print(f"full_v1332_rebuild:               NOT_AUTHORIZED")
    print(f"old_v1334_interpretation:         NOT_AUTHORIZED")
    print(f"historical_forecast_replay:       False")
    print(f"workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {out_path}")

    return 0 if not blockers else 1


if __name__ == "__main__":
    raise SystemExit(main())
