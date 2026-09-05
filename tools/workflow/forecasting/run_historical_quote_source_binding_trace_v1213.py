
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any

VERSION = "1.0.213"

INDEX_DB_REL = Path(
    "artifacts/expectancy_quote_history_index_v1534/"
    "signalforge_option_history_index_v1534.sqlite"
)
INDEX_MANIFEST_REL = Path(
    "artifacts/expectancy_quote_history_index_v1534/"
    "signalforge_option_history_index_v1534_manifest.json"
)
INVENTORY_DIR_REL = Path(
    "artifacts/option_quote_daily_location_inventory_v142a_20260822T095647Z"
)
INVENTORY_SUMMARY_REL = (
    INVENTORY_DIR_REL / "option_quote_daily_location_inventory_summary.json"
)
V1212_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_physical_surface_panel_v1212/"
    "historical_physical_surface_panel_summary_v1212.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_quote_source_binding_trace_v1213"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

KNOWN_DATES = ["2026-07-10", "2026-06-15", "2025-12-15"]
SAMPLE_LIMIT = 12

SOURCEISH_KEY_RE = re.compile(
    r"(source|path|file|root|dir|location|shard|quote|greek|iv|delta|theta|vega|gamma)",
    re.IGNORECASE,
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sqlite_readonly(path: Path) -> sqlite3.Connection:
    uri = f"file:{path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def preview(v: Any) -> Any:
    if isinstance(v, str):
        return v[:1000]
    if isinstance(v, (int, float, bool)) or v is None:
        return v
    if isinstance(v, list):
        return f"list[{len(v)}]"
    if isinstance(v, dict):
        return f"dict[{len(v)}]"
    return str(v)[:1000]


def looks_like_path(s: str) -> bool:
    lower = s.lower()
    if "\\" in s or "/" in s:
        return True
    return any(
        lower.endswith(ext)
        for ext in (
            ".csv", ".jsonl", ".json", ".sqlite",
            ".parquet", ".zip", ".txt",
        )
    )


def walk_sourceish(
    value: Any,
    path: str = "$",
    inherited_key: str | None = None,
    out: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if out is None:
        out = []

    if isinstance(value, dict):
        for k, v in value.items():
            child_path = f"{path}.{k}"
            if SOURCEISH_KEY_RE.search(str(k)):
                out.append({
                    "json_path": child_path,
                    "key": str(k),
                    "value_type": type(v).__name__,
                    "value_preview": preview(v),
                })
            walk_sourceish(v, child_path, str(k), out)

    elif isinstance(value, list):
        for i, v in enumerate(value[:5000]):
            walk_sourceish(v, f"{path}[{i}]", inherited_key, out)

    elif isinstance(value, str):
        s = value.strip()
        if looks_like_path(s) or SOURCEISH_KEY_RE.search(inherited_key or ""):
            out.append({
                "json_path": path,
                "key": inherited_key,
                "value_type": "str",
                "value_preview": s[:1000],
            })

    return out


def resolve_possible_path(repo: Path, raw: str) -> dict[str, Any]:
    raw = raw.strip().strip('"').strip("'")
    result = {
        "raw": raw,
        "resolved": None,
        "exists": False,
        "is_file": False,
        "is_dir": False,
    }

    try:
        p = Path(raw)
        if not p.is_absolute():
            p = repo / Path(raw.replace("\\", os.sep).replace("/", os.sep))
        result["resolved"] = str(p)
        result["exists"] = p.exists()
        result["is_file"] = p.is_file()
        result["is_dir"] = p.is_dir()
    except Exception:
        pass

    return result


def row_samples(conn: sqlite3.Connection) -> dict[str, Any]:
    cols = [
        row["name"]
        for row in conn.execute(
            'PRAGMA table_info("quotes")'
        ).fetchall()
    ]

    samples = {}
    for day in KNOWN_DATES:
        sql = (
            'SELECT * FROM "quotes" '
            'WHERE "quote_date" = ? '
            'ORDER BY "symbol", "expiration", "strike" '
            f'LIMIT {SAMPLE_LIMIT}'
        )
        rows = conn.execute(sql, (day,)).fetchall()
        samples[day] = [dict(r) for r in rows]

    earliest_sql = (
        'SELECT * FROM "quotes" '
        'ORDER BY "quote_date", "symbol", "expiration", "strike" '
        f'LIMIT {SAMPLE_LIMIT}'
    )
    latest_sql = (
        'SELECT * FROM "quotes" '
        'ORDER BY "quote_date" DESC, "symbol", "expiration", "strike" '
        f'LIMIT {SAMPLE_LIMIT}'
    )

    earliest = conn.execute(earliest_sql).fetchall()
    latest = conn.execute(latest_sql).fetchall()

    return {
        "columns": cols,
        "known_date_samples": samples,
        "earliest_rows": [dict(r) for r in earliest],
        "latest_rows": [dict(r) for r in latest],
    }


def inspect_inventory_dir(repo: Path) -> dict[str, Any]:
    root = repo / INVENTORY_DIR_REL
    result = {
        "root": str(root),
        "exists": root.is_dir(),
        "children": [],
    }

    if not root.is_dir():
        return result

    for child in sorted(root.iterdir()):
        result["children"].append({
            "name": child.name,
            "path": str(child),
            "is_file": child.is_file(),
            "is_dir": child.is_dir(),
            "size_bytes": child.stat().st_size if child.is_file() else None,
        })

    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "db": repo / INDEX_DB_REL,
        "manifest": repo / INDEX_MANIFEST_REL,
        "inventory_summary": repo / INVENTORY_SUMMARY_REL,
        "v1212_summary": repo / V1212_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    s1212 = read_json(required["v1212_summary"])
    if s1212.get("decision") != "HISTORICAL_SURFACE_DIRECT_SQLITE_BINDING_BLOCKED":
        raise RuntimeError("v1.0.212 is not in expected direct-SQLite blocked state")

    missing = sorted(s1212.get("missing_direct_fields") or [])
    if missing != ["delta", "iv"]:
        raise RuntimeError(
            f"v1.0.212 missing-field contract changed: {missing}"
        )

    manifest = read_json(required["manifest"])
    inventory_summary = read_json(required["inventory_summary"])

    print("--- historical quote source binding trace v1.0.213 ---")
    print("v1.0.212 block:               delta + iv absent from SQLite")
    print(f"SQLite:                       {required['db']}")
    print(f"manifest:                     {required['manifest']}")
    print(f"inventory summary:            {required['inventory_summary']}")
    print("repository walk:              NO")
    print("option data read:             NO")
    print("SQLite mutation:              NO")
    print()

    conn = sqlite_readonly(required["db"])
    try:
        samples = row_samples(conn)
    finally:
        conn.close()

    print("--- quotes table columns ---")
    print(samples["columns"])
    print()

    print("--- known-date row samples ---")
    for day, rows in samples["known_date_samples"].items():
        print(f"{day}: {len(rows)} rows")
        for row in rows[:4]:
            print("  " + json.dumps(row, sort_keys=True, default=str)[:1800])
    print()

    sourceish_manifest = walk_sourceish(manifest)
    sourceish_inventory = walk_sourceish(inventory_summary)

    resolved_manifest_paths = []
    resolved_inventory_paths = []
    seen = set()

    for rec in sourceish_manifest:
        value = rec.get("value_preview")
        if not isinstance(value, str) or not looks_like_path(value):
            continue
        rp = resolve_possible_path(repo, value)
        key = (rp["raw"], rp["resolved"])
        if key in seen:
            continue
        seen.add(key)
        resolved_manifest_paths.append({
            "json_path": rec["json_path"],
            **rp,
        })

    for rec in sourceish_inventory:
        value = rec.get("value_preview")
        if not isinstance(value, str) or not looks_like_path(value):
            continue
        rp = resolve_possible_path(repo, value)
        key = (rp["raw"], rp["resolved"])
        if key in seen:
            continue
        seen.add(key)
        resolved_inventory_paths.append({
            "json_path": rec["json_path"],
            **rp,
        })

    inventory_dir = inspect_inventory_dir(repo)

    print("--- manifest source/path candidates ---")
    for rec in sourceish_manifest[:120]:
        print(f"{rec['json_path']}: {rec['value_preview']}")
    print()

    print("--- existing manifest path bindings ---")
    for rec in resolved_manifest_paths:
        if rec["exists"]:
            print(
                f"{rec['json_path']} -> {rec['resolved']} "
                f"(file={rec['is_file']} dir={rec['is_dir']})"
            )
    print()

    print("--- inventory source/path candidates ---")
    for rec in sourceish_inventory[:120]:
        print(f"{rec['json_path']}: {rec['value_preview']}")
    print()

    likely_quote_sources = []
    for rec in resolved_manifest_paths + resolved_inventory_paths:
        raw_lower = rec["raw"].lower()
        if (
            rec["exists"]
            and any(
                token in raw_lower
                for token in (
                    "option", "quote", "greek", "theta",
                    "normalized", "canonical", "history",
                )
            )
        ):
            likely_quote_sources.append(rec)

    source_literals = []
    for rec in sourceish_manifest + sourceish_inventory:
        val = rec.get("value_preview")
        if isinstance(val, str) and any(
            token in val.lower()
            for token in (
                "option", "quote", "greek", "theta",
                "normalized", "canonical", "history",
            )
        ):
            source_literals.append({
                "json_path": rec["json_path"],
                "value": val,
            })

    uniq_literals = []
    lit_seen = set()
    for rec in source_literals:
        key = (rec["json_path"], rec["value"])
        if key not in lit_seen:
            lit_seen.add(key)
            uniq_literals.append(rec)

    blockers = []
    warnings = []

    if not sourceish_manifest and not sourceish_inventory:
        blockers.append("no_source_or_path_binding_present_in_manifest_or_inventory")

    if not likely_quote_sources and not uniq_literals:
        blockers.append("no_historical_quote_source_provenance_recovered")

    if not likely_quote_sources and uniq_literals:
        warnings.append(
            "historical_quote_source_literals_recovered_but_no_existing_path_binding"
        )

    ready = not blockers

    if ready:
        decision = "HISTORICAL_QUOTE_SOURCE_BINDING_TRACED"
        next_gate = "INSPECT_ONLY_REPORTED_HISTORICAL_QUOTE_SOURCE_SCHEMA_FOR_GREEKS_IV"
    else:
        decision = "HISTORICAL_QUOTE_SOURCE_BINDING_TRACE_BLOCKED"
        next_gate = "INSPECT_ONLY_INVENTORY_CSV_HEADERS_FOR_SOURCE_LOCATION_FIELDS"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": "signalforge_historical_quote_source_binding_trace_evidence",
        "runtime_version": VERSION,
        "v1212_missing_fields": missing,
        "quotes_table_samples": samples,
        "manifest_sourceish_entries": sourceish_manifest,
        "inventory_sourceish_entries": sourceish_inventory,
        "resolved_manifest_paths": resolved_manifest_paths,
        "resolved_inventory_paths": resolved_inventory_paths,
        "inventory_directory": inventory_dir,
        "likely_existing_quote_sources": likely_quote_sources,
        "source_literals": uniq_literals,
        "repository_walk_used": False,
        "option_data_read": False,
        "sqlite_readonly": True,
    }
    evidence_path = out_dir / "historical_quote_source_binding_trace_evidence_v1213.json"
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": "signalforge_historical_quote_source_binding_trace_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "quotes_columns": samples["columns"],
        "known_date_sample_counts": {
            k: len(v)
            for k, v in samples["known_date_samples"].items()
        },
        "manifest_sourceish_entry_count": len(sourceish_manifest),
        "inventory_sourceish_entry_count": len(sourceish_inventory),
        "existing_manifest_path_count": sum(
            1 for x in resolved_manifest_paths if x["exists"]
        ),
        "existing_inventory_path_count": sum(
            1 for x in resolved_inventory_paths if x["exists"]
        ),
        "likely_existing_quote_source_count": len(likely_quote_sources),
        "likely_existing_quote_sources": likely_quote_sources[:100],
        "source_literal_count": len(uniq_literals),
        "source_literals": uniq_literals[:150],
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }
    summary_path = out_dir / "historical_quote_source_binding_trace_summary_v1213.json"
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"quotes_columns:               {samples['columns']}")
    print(f"known_date_sample_counts:     {summary['known_date_sample_counts']}")
    print(f"manifest_sourceish_entries:   {len(sourceish_manifest)}")
    print(f"inventory_sourceish_entries:  {len(sourceish_inventory)}")
    print(f"likely_existing_sources:      {len(likely_quote_sources)}")
    for rec in likely_quote_sources[:25]:
        print(f"  SOURCE: {rec['json_path']} -> {rec['resolved']}")
    print(f"source_literal_count:         {len(uniq_literals)}")
    for rec in uniq_literals[:25]:
        print(f"  LITERAL: {rec['json_path']} -> {rec['value']}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
