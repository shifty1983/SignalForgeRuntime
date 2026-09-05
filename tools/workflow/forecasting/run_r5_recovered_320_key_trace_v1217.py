
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any, Iterable

VERSION = "1.0.217"

V1215_EVIDENCE_REL = Path(
    "artifacts/current_run/04_historical_quote_offset_drift_reconciliation_v1215/"
    "historical_quote_offset_drift_reconciliation_evidence_v1215.json"
)
V1216_SUMMARY_REL = Path(
    "artifacts/current_run/04_july10_repaired_quote_key_trace_v1216/"
    "july10_repaired_quote_key_trace_summary_v1216.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_r5_recovered_320_key_trace_v1217"
)

# Exact R5 lineage only. No repository discovery.
R5_ROOTS_REL = [
    Path("artifacts/r5_recovered_option_persistence_reconciliation_v100"),
    Path("artifacts/r5_additive_option_authority_candidate_rebuild_v103"),
]

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

# Huge additive JSONLs, if still present, are expected to append the recovered
# 320 rows. Read only the tail, never the whole file.
HUGE_FILE_BYTES = 256 * 1024 * 1024
TAIL_BYTES = 128 * 1024 * 1024

SUPPORTED_SUFFIXES = {
    ".jsonl", ".json", ".csv", ".tsv", ".txt",
}

ALIASES = {
    "quote_date": [
        "quote_date", "date", "as_of", "decision_date",
        "observation_date", "trade_date",
    ],
    "symbol": [
        "symbol", "ticker", "underlying_symbol", "underlying_ticker",
    ],
    "expiration": [
        "expiration", "expiry", "expiration_date", "expiry_date",
    ],
    "option_type": [
        "option_type", "right", "put_call", "call_put", "type",
    ],
    "strike": [
        "strike", "strike_price",
    ],
    "bid": [
        "bid", "bid_price",
    ],
    "ask": [
        "ask", "ask_price",
    ],
    "delta": [
        "delta", "option_delta",
    ],
    "iv": [
        "implied_volatility", "implied_vol", "iv",
        "mark_iv", "mid_iv",
    ],
    "underlying": [
        "underlying_price", "underlying", "spot",
        "underlying_last", "stock_price",
    ],
    "source_path": [
        "source_path", "path", "source_file", "file_path",
        "origin_path", "raw_path",
    ],
    "source_offset": [
        "source_offset", "offset", "byte_offset",
    ],
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def nk(v: Any) -> str:
    return re.sub(
        r"[^a-z0-9]+",
        "_",
        str(v).strip().lower(),
    ).strip("_")


def finite(v: Any) -> float | None:
    try:
        x = float(v)
    except Exception:
        return None
    return x if math.isfinite(x) else None


def normalize_type(v: Any) -> str | None:
    s = str(v).strip().lower() if v is not None else ""
    if s in {"c", "call", "calls"}:
        return "call"
    if s in {"p", "put", "puts"}:
        return "put"
    return None


def bind_fields(obj: dict[str, Any]) -> dict[str, str | None]:
    by_norm = {}
    for key in obj:
        by_norm.setdefault(nk(key), key)

    out = {}
    for field, aliases in ALIASES.items():
        found = None
        for alias in aliases:
            hit = by_norm.get(nk(alias))
            if hit is not None:
                found = hit
                break
        out[field] = found
    return out


def get_bound(
    obj: dict[str, Any],
    bindings: dict[str, str | None],
    field: str,
) -> Any:
    key = bindings.get(field)
    return obj.get(key) if key else None


def exact_key(idx: dict[str, Any]) -> tuple[str, str, str, str, float]:
    return (
        str(idx["quote_date"])[:10],
        str(idx["symbol"]).upper().strip(),
        str(idx["expiration"])[:10],
        normalize_type(idx["option_type"]) or "",
        float(idx["strike"]),
    )


def object_key(
    obj: dict[str, Any],
    bindings: dict[str, str | None],
) -> tuple[str, str, str, str, float | None]:
    return (
        str(get_bound(obj, bindings, "quote_date"))[:10],
        str(get_bound(obj, bindings, "symbol")).upper().strip(),
        str(get_bound(obj, bindings, "expiration"))[:10],
        normalize_type(get_bound(obj, bindings, "option_type")) or "",
        finite(get_bound(obj, bindings, "strike")),
    )


def key_matches(
    wanted: tuple[str, str, str, str, float],
    got: tuple[str, str, str, str, float | None],
) -> bool:
    return (
        got[4] is not None
        and wanted[:4] == got[:4]
        and abs(wanted[4] - got[4]) <= 1e-8
    )


def unresolved_keys(ev1215: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for rec in ev1215.get("reconciliations") or []:
        if rec.get("is_reconciled"):
            continue
        idx = rec.get("index_row")
        if isinstance(idx, dict):
            rows.append(idx)
    return rows


def candidate_files(repo: Path) -> list[dict[str, Any]]:
    out = []

    for root_rel in R5_ROOTS_REL:
        root = repo / root_rel
        if not root.exists():
            out.append({
                "root": str(root_rel),
                "path": str(root),
                "exists": False,
                "is_file": False,
                "size_bytes": None,
                "suffix": None,
            })
            continue

        if root.is_file():
            paths = [root]
        else:
            paths = [
                p for p in root.rglob("*")
                if p.is_file()
                and p.suffix.lower() in SUPPORTED_SUFFIXES
            ]

        for path in sorted(paths):
            out.append({
                "root": str(root_rel),
                "path": str(path),
                "relative_path": str(path.relative_to(repo)),
                "exists": True,
                "is_file": True,
                "size_bytes": path.stat().st_size,
                "suffix": path.suffix.lower(),
            })

    return out


def row_payload(
    obj: dict[str, Any],
    bindings: dict[str, str | None],
) -> dict[str, Any]:
    return {
        "delta": finite(get_bound(obj, bindings, "delta")),
        "iv": finite(get_bound(obj, bindings, "iv")),
        "bid": finite(get_bound(obj, bindings, "bid")),
        "ask": finite(get_bound(obj, bindings, "ask")),
        "underlying": finite(get_bound(obj, bindings, "underlying")),
        "source_path": get_bound(obj, bindings, "source_path"),
        "source_offset": get_bound(obj, bindings, "source_offset"),
        "bindings": bindings,
        "source_keys": sorted(obj.keys()),
    }


def process_object(
    obj: dict[str, Any],
    pending: dict[
        tuple[str, str, str, str, float],
        dict[str, Any],
    ],
    source_path: Path,
    source_location: str,
    matches: list[dict[str, Any]],
) -> None:
    bindings = bind_fields(obj)

    # Cheap date cut first; all unresolved rows are July 10.
    date_value = str(
        get_bound(obj, bindings, "quote_date")
    )[:10]
    if date_value != "2026-07-10":
        return

    got = object_key(obj, bindings)

    matched = None
    for wanted in list(pending):
        if key_matches(wanted, got):
            matched = wanted
            break

    if matched is None:
        return

    payload = row_payload(obj, bindings)

    record = {
        "key": {
            "quote_date": matched[0],
            "symbol": matched[1],
            "expiration": matched[2],
            "option_type": matched[3],
            "strike": matched[4],
        },
        "source_file": str(source_path),
        "source_location": source_location,
        **payload,
        "surface_fields_present": (
            payload["delta"] is not None
            and payload["iv"] is not None
        ),
    }
    matches.append(record)

    # Exact row with delta+IV closes the key. A provenance-only row stays open.
    if record["surface_fields_present"]:
        del pending[matched]


def scan_jsonl(
    path: Path,
    pending: dict,
) -> dict[str, Any]:
    size = path.stat().st_size
    mode = "full" if size <= HUGE_FILE_BYTES else "tail"

    result = {
        "path": str(path),
        "suffix": ".jsonl",
        "size_bytes": size,
        "scan_mode": mode,
        "start_offset": 0,
        "rows_scanned": 0,
        "json_objects": 0,
        "parse_errors": 0,
        "matches": [],
        "stopped_early": False,
    }

    with path.open("rb") as fh:
        if mode == "tail":
            start = max(0, size - TAIL_BYTES)
            fh.seek(start)
            if start > 0:
                fh.readline()
            result["start_offset"] = fh.tell()

        while pending:
            offset = fh.tell()
            raw = fh.readline()
            if not raw:
                break

            result["rows_scanned"] += 1

            try:
                obj = json.loads(raw.decode("utf-8"))
            except Exception:
                result["parse_errors"] += 1
                continue

            if not isinstance(obj, dict):
                continue

            result["json_objects"] += 1
            process_object(
                obj,
                pending,
                path,
                f"byte_offset:{offset}",
                result["matches"],
            )

            if result["rows_scanned"] % 500000 == 0:
                print(
                    f"  {path.name}: rows={result['rows_scanned']:,} "
                    f"matches={len(result['matches'])} "
                    f"remaining={len(pending)}",
                    flush=True,
                )

        if not pending:
            result["stopped_early"] = True

    return result


def iter_json_nested(value: Any, path: str = "$") -> Iterable[tuple[str, dict[str, Any]]]:
    if isinstance(value, dict):
        yield path, value
        for k, v in value.items():
            yield from iter_json_nested(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from iter_json_nested(v, f"{path}[{i}]")


def scan_json(
    path: Path,
    pending: dict,
) -> dict[str, Any]:
    size = path.stat().st_size
    result = {
        "path": str(path),
        "suffix": ".json",
        "size_bytes": size,
        "scan_mode": "full_json" if size <= HUGE_FILE_BYTES else "skipped_huge_json",
        "objects_examined": 0,
        "matches": [],
        "error": None,
    }

    if size > HUGE_FILE_BYTES:
        return result

    try:
        value = read_json(path)
    except Exception as exc:
        result["error"] = str(exc)
        return result

    for location, obj in iter_json_nested(value):
        if not pending:
            break
        result["objects_examined"] += 1
        process_object(
            obj,
            pending,
            path,
            location,
            result["matches"],
        )

    return result


def scan_delimited(
    path: Path,
    pending: dict,
    delimiter: str,
) -> dict[str, Any]:
    result = {
        "path": str(path),
        "suffix": path.suffix.lower(),
        "size_bytes": path.stat().st_size,
        "scan_mode": "full_delimited",
        "rows_scanned": 0,
        "matches": [],
        "error": None,
    }

    try:
        with path.open(
            "r",
            encoding="utf-8-sig",
            errors="ignore",
            newline="",
        ) as fh:
            reader = csv.DictReader(fh, delimiter=delimiter)
            for i, obj in enumerate(reader, 2):
                if not pending:
                    break
                result["rows_scanned"] += 1
                process_object(
                    dict(obj),
                    pending,
                    path,
                    f"line:{i}",
                    result["matches"],
                )
    except Exception as exc:
        result["error"] = str(exc)

    return result


def scan_text(
    path: Path,
    pending: dict,
) -> dict[str, Any]:
    result = {
        "path": str(path),
        "suffix": path.suffix.lower(),
        "size_bytes": path.stat().st_size,
        "scan_mode": "text_metadata_only",
        "rows_scanned": 0,
        "matches": [],
        "source_literal_hits": [],
        "error": None,
    }

    try:
        with path.open(
            "r",
            encoding="utf-8-sig",
            errors="ignore",
        ) as fh:
            for i, line in enumerate(fh, 1):
                result["rows_scanned"] += 1

                lower = line.lower()
                if "2026-07-10" not in line and "source" not in lower:
                    continue

                # Try JSON object lines first.
                try:
                    obj = json.loads(line)
                except Exception:
                    obj = None

                if isinstance(obj, dict):
                    process_object(
                        obj,
                        pending,
                        path,
                        f"line:{i}",
                        result["matches"],
                    )

                if any(
                    token in lower
                    for token in (
                        "source_path",
                        "raw_path",
                        "recovered",
                        "quote",
                        "jsonl",
                    )
                ):
                    result["source_literal_hits"].append({
                        "line": i,
                        "text": line[:2000],
                    })
    except Exception as exc:
        result["error"] = str(exc)

    result["source_literal_hits"] = result["source_literal_hits"][:200]
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1215_evidence": repo / V1215_EVIDENCE_REL,
        "v1216_summary": repo / V1216_SUMMARY_REL,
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

    s1216 = read_json(required["v1216_summary"])
    if s1216.get("decision") != "JULY10_REPAIRED_QUOTE_KEY_TRACE_BLOCKED":
        raise RuntimeError("v1.0.216 is not in expected blocked state")

    if s1216.get("unresolved_count") != 6:
        raise RuntimeError("v1.0.216 unresolved count changed from 6")

    ev1215 = read_json(required["v1215_evidence"])
    failed = unresolved_keys(ev1215)

    if len(failed) != 6:
        raise RuntimeError(f"expected 6 unresolved keys; got {len(failed)}")

    pending = {
        exact_key(row): row
        for row in failed
    }

    files = candidate_files(repo)

    print("--- R5 recovered-320 key trace v1.0.217 ---")
    print(f"unresolved exact keys:        {len(pending)}")
    print("all unresolved date:          2026-07-10")
    print("scope:                        R5 RECOVERED-320 LINEAGE ONLY")
    print("repository search:            NO")
    print("canonical scan:               NO")
    print("known roots:")
    for root_rel in R5_ROOTS_REL:
        root = repo / root_rel
        print(f"  {root_rel} exists={root.exists()}")
    print(f"candidate files:              {sum(1 for x in files if x.get('is_file'))}")
    print()

    print("--- unresolved keys ---")
    for key in pending:
        print(
            f"  {key[0]} {key[1]} "
            f"{key[2]} {key[3]} K={key[4]}"
        )
    print()

    scan_results = []
    recovered = {}
    provenance_only_matches = []

    # Prefer reconciliation files before any huge additive candidate.
    real_files = [x for x in files if x.get("is_file")]
    real_files.sort(
        key=lambda x: (
            "r5_additive_option_authority_candidate_rebuild_v103"
            in x["relative_path"].lower(),
            x["size_bytes"] or 0,
            x["relative_path"],
        )
    )

    for item in real_files:
        if not pending:
            break

        path = Path(item["path"])
        suffix = path.suffix.lower()

        print(
            f"--- inspect {item['relative_path']} "
            f"bytes={item['size_bytes']:,} ---",
            flush=True,
        )

        if suffix == ".jsonl":
            result = scan_jsonl(path, pending)
        elif suffix == ".json":
            result = scan_json(path, pending)
        elif suffix == ".csv":
            result = scan_delimited(path, pending, ",")
        elif suffix == ".tsv":
            result = scan_delimited(path, pending, "\t")
        else:
            result = scan_text(path, pending)

        scan_results.append(result)

        for match in result.get("matches") or []:
            key_obj = match["key"]
            key = (
                key_obj["quote_date"],
                key_obj["symbol"],
                key_obj["expiration"],
                key_obj["option_type"],
                float(key_obj["strike"]),
            )
            if match["surface_fields_present"]:
                recovered[key] = match
            else:
                provenance_only_matches.append(match)

        print(
            f"matches={len(result.get('matches') or [])} "
            f"remaining={len(pending)} "
            f"mode={result.get('scan_mode')}",
            flush=True,
        )
        print()

    recovered_count = len(recovered)
    unresolved_count = len(pending)

    source_counts = {}
    for rec in recovered.values():
        src = rec["source_file"]
        source_counts[src] = source_counts.get(src, 0) + 1

    blockers = []
    warnings = []

    if unresolved_count:
        blockers.append(
            f"r5_recovered_320_keys_not_all_recovered:"
            f"{recovered_count}/6"
        )

    if provenance_only_matches:
        warnings.append(
            f"exact_keys_found_without_delta_iv:{len(provenance_only_matches)}"
        )

    ready = not blockers

    if ready:
        decision = "R5_RECOVERED_320_DELTA_IV_KEYS_PROVEN"
        next_gate = (
            "BUILD_HISTORICAL_SURFACE_PANEL_USING_OFFSET_PRIMARY_"
            "AND_R5_RECOVERED_KEY_OVERRIDE"
        )
    else:
        decision = "R5_RECOVERED_320_KEY_TRACE_BLOCKED"
        next_gate = (
            "TRACE_ONLY_REPORTED_R5_PROVENANCE_ROWS_TO_THEIR_SOURCE_FILE"
            if provenance_only_matches
            else "RECOVER_ONLY_MISSING_R5_320_CANDIDATE_ARTIFACT_PROVENANCE"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    override_rows = []
    for key in sorted(recovered):
        rec = recovered[key]
        override_rows.append({
            "quote_date": key[0],
            "symbol": key[1],
            "expiration": key[2],
            "option_type": key[3],
            "strike": key[4],
            "delta": rec["delta"],
            "iv": rec["iv"],
            "bid": rec["bid"],
            "ask": rec["ask"],
            "underlying": rec["underlying"],
            "source_file": rec["source_file"],
            "source_location": rec["source_location"],
            "source_path_field": rec["source_path"],
            "source_offset_field": rec["source_offset"],
        })

    override_path = (
        out_dir / "r5_recovered_320_surface_overrides_v1217.json"
    )
    write_json(
        override_path,
        {
            "runtime_version": VERSION,
            "override_count": len(override_rows),
            "rows": override_rows,
        },
    )

    evidence = {
        "artifact_type": "signalforge_r5_recovered_320_key_trace_evidence",
        "runtime_version": VERSION,
        "input_unresolved_keys": failed,
        "known_roots": [
            {
                "relative_path": str(rel),
                "resolved_path": str(repo / rel),
                "exists": (repo / rel).exists(),
            }
            for rel in R5_ROOTS_REL
        ],
        "candidate_files": files,
        "scan_results": scan_results,
        "recovered_count": recovered_count,
        "unresolved_count": unresolved_count,
        "unresolved_keys": [
            {
                "quote_date": key[0],
                "symbol": key[1],
                "expiration": key[2],
                "option_type": key[3],
                "strike": key[4],
            }
            for key in sorted(pending)
        ],
        "source_counts": source_counts,
        "provenance_only_matches": provenance_only_matches,
        "override_artifact": str(override_path),
        "repository_search_used": False,
        "canonical_scan_used": False,
        "huge_candidate_full_scan_used": False,
        "huge_candidate_tail_bytes": TAIL_BYTES,
    }
    evidence_path = out_dir / "r5_recovered_320_key_trace_evidence_v1217.json"
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": "signalforge_r5_recovered_320_key_trace_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "input_key_count": 6,
        "known_root_count": len(R5_ROOTS_REL),
        "existing_root_count": sum(
            1 for rel in R5_ROOTS_REL
            if (repo / rel).exists()
        ),
        "candidate_file_count": sum(
            1 for x in files if x.get("is_file")
        ),
        "recovered_count": recovered_count,
        "unresolved_count": unresolved_count,
        "source_counts": source_counts,
        "provenance_only_match_count": len(provenance_only_matches),
        "provenance_only_matches": provenance_only_matches[:50],
        "override_count": len(override_rows),
        "override_artifact": str(override_path),
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }
    summary_path = out_dir / "r5_recovered_320_key_trace_summary_v1217.json"
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"input_key_count:              6")
    print(
        f"existing_r5_roots:            "
        f"{summary['existing_root_count']}/{len(R5_ROOTS_REL)}"
    )
    print(f"candidate_file_count:         {summary['candidate_file_count']}")
    print(f"recovered_count:              {recovered_count}")
    print(f"unresolved_count:             {unresolved_count}")
    print(f"source_counts:                {source_counts}")
    print(
        f"provenance_only_matches:      "
        f"{len(provenance_only_matches)}"
    )
    print(f"override_count:               {len(override_rows)}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"override:                     {override_path}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
