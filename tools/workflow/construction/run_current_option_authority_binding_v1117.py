from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any

VERSION = "1.0.117"
TARGET_DATE = "2026-08-27"

WORKFLOW_REL = Path("workflow/current/workflow_contract.json")
STALE_V21_REL = Path(
    "artifacts/current_run/00_sources/options/"
    "signalforge_option_contract_execution_features_v21.jsonl"
)
PROMOTION_REL = Path(
    "artifacts/current_run/00_sources/options/"
    "incremental_normalization_q3_promotion_v1020/"
    "signalforge_options_incremental_normalization_q3_promotion_v1020_summary.json"
)

READY_MANIFEST_SUFFIX = Path("manifests/option_dataset_incremental_ready_v1020.json")

TEMP_RUNNER_NAMES = (
    "install_and_validate_current_option_chain_adapter_v1523b.ps1",
    "install_and_validate_current_option_chain_adapter_v1523a.ps1",
)

CURRENT_ENGINE_CANDIDATES = (
    Path("src/signalforge/engines/construction/option_chain_adapter_v1523.py"),
    Path("src/signalforge/engines/construction/option_chain_adapter_v1523a.py"),
)

DATE_KEYS = (
    "decision_date", "quote_date", "observation_date", "date", "as_of",
)

SYMBOL_KEYS = (
    "symbol", "underlying_symbol",
)

DELTA_KEYS = (
    "delta", "greeks.delta", "option_delta",
)

def sha256_file(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None

def safe_text(path: Path, max_bytes: int = 20_000_000) -> str | None:
    try:
        if path.stat().st_size > max_bytes:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None

def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))

def get_nested(obj: Any, dotted: str) -> Any:
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur

def extract_paths(obj: Any, prefix: str = "") -> list[dict[str, Any]]:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            kp = f"{prefix}.{k}" if prefix else str(k)
            out.extend(extract_paths(v, kp))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.extend(extract_paths(v, f"{prefix}[{i}]"))
    elif isinstance(obj, str):
        low = obj.lower()
        if (
            "\\" in obj or "/" in obj
        ) and any(t in low for t in (
            "option", "theta", "normalized", "jsonl", "parquet", "manifest",
            "shard", "authority", "current_run"
        )):
            out.append({"json_path": prefix, "value": obj})
    return out

def workflow_contract(repo: Path) -> dict[str, Any]:
    path = repo / WORKFLOW_REL
    if not path.is_file():
        raise RuntimeError(f"Missing workflow contract: {path}")
    obj = read_json(path)
    norm = obj.get("options_incremental_normalization") or {}
    return {
        "path": str(path),
        "sha256": sha256_file(path),
        "coverage_through": obj.get("coverage_through") or norm.get("coverage_through"),
        "decision": norm.get("decision"),
        "normalized_authority": norm.get("normalized_authority"),
        "normalized_row_count": norm.get("normalized_row_count"),
        "ledger_count": norm.get("ledger_count"),
        "conflict_rows": norm.get("conflict_rows"),
        "malformed_rows": norm.get("malformed_rows"),
        "all_option_path_refs": [
            x for x in extract_paths(obj)
            if "option" in x["value"].lower() or "theta" in x["value"].lower()
        ][:500],
    }

def inspect_json_evidence(path: Path) -> dict[str, Any]:
    rec = {
        "path": str(path),
        "exists": path.is_file(),
        "sha256": sha256_file(path) if path.is_file() else None,
        "scalars": {},
        "path_refs": [],
    }
    if not path.is_file():
        return rec
    try:
        obj = read_json(path)
    except Exception as exc:
        rec["error"] = f"{type(exc).__name__}:{exc}"
        return rec

    wanted = (
        "decision", "is_ready", "status", "coverage_through", "row_count",
        "normalized_row_count", "symbol_count", "date", "start_date", "end_date",
        "max_date", "min_date", "blocker_count", "duplicate", "conflict",
    )
    def walk(v: Any, prefix=""):
        if isinstance(v, dict):
            for k, vv in v.items():
                kp = f"{prefix}.{k}" if prefix else str(k)
                if not isinstance(vv, (dict, list)):
                    low = kp.lower()
                    if any(w in low for w in wanted):
                        rec["scalars"][kp] = vv
                walk(vv, kp)
        elif isinstance(v, list):
            for i, vv in enumerate(v):
                walk(vv, f"{prefix}[{i}]")
    walk(obj)
    rec["path_refs"] = extract_paths(obj)[:1000]
    return rec

def normalized_files(authority: Path) -> dict[str, Any]:
    if not authority.is_dir():
        return {
            "exists": False,
            "file_count": 0,
            "suffix_counts": {},
            "q3_candidate_files": [],
            "recent_manifests": [],
        }

    suffix_counts = Counter()
    q3 = []
    manifests = []
    total = 0

    for p in authority.rglob("*"):
        if not p.is_file():
            continue
        total += 1
        suffix_counts[p.suffix.lower()] += 1
        low = str(p).lower().replace("\\", "/")

        if (
            p.suffix.lower() in {".jsonl", ".ndjson", ".json", ".parquet", ".csv"}
            and any(t in low for t in (
                "2026q3", "2026_q3", "2026-08", "202608", "2026/08",
                "2026-08-27", "20260827"
            ))
        ):
            q3.append({
                "path": str(p),
                "size": p.stat().st_size,
                "mtime_utc": dt.datetime.fromtimestamp(
                    p.stat().st_mtime, tz=dt.timezone.utc
                ).isoformat(),
                "sha256": sha256_file(p) if p.stat().st_size < 250_000_000 else None,
            })

        if "manifest" in low and p.suffix.lower() == ".json":
            manifests.append({
                "path": str(p),
                "mtime": p.stat().st_mtime,
            })

    manifests.sort(key=lambda r: r["mtime"], reverse=True)
    return {
        "exists": True,
        "file_count": total,
        "suffix_counts": dict(suffix_counts),
        "q3_candidate_files": sorted(q3, key=lambda r: r["path"])[:1000],
        "recent_manifests": [
            {"path": r["path"]} for r in manifests[:100]
        ],
    }

def row_date(row: dict[str, Any]) -> str | None:
    for k in DATE_KEYS:
        v = row.get(k)
        if v is not None:
            return str(v)[:10]
    for container in ("identity", "provenance", "contract", "quote", "observation"):
        v = row.get(container)
        if isinstance(v, dict):
            for k in DATE_KEYS:
                vv = v.get(k)
                if vv is not None:
                    return str(vv)[:10]
    return None

def row_symbol(row: dict[str, Any]) -> str | None:
    for k in SYMBOL_KEYS:
        v = row.get(k)
        if v:
            return str(v).strip().upper()
    for container in ("identity", "contract"):
        v = row.get(container)
        if isinstance(v, dict):
            for k in SYMBOL_KEYS:
                vv = v.get(k)
                if vv:
                    return str(vv).strip().upper()
    return None

def nested_delta(row: dict[str, Any]) -> float | None:
    vals = []
    if "delta" in row:
        vals.append(row.get("delta"))
    greeks = row.get("greeks")
    if isinstance(greeks, dict):
        vals.append(greeks.get("delta"))
    for v in vals:
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, str):
            try:
                return float(v)
            except ValueError:
                pass
    return None

def targeted_jsonl_date_scan(files: list[dict[str, Any]], target_date: str) -> dict[str, Any]:
    """
    Scan only Q3/date-named normalized JSONL candidates. This is bounded to the
    repaired Q3 surface, not the full 20.9M-row authority.
    """
    rows = 0
    symbols = Counter()
    files_with_rows = []
    deltas = []
    parse_failures = 0
    sample = []

    for rec in files:
        p = Path(rec["path"])
        if p.suffix.lower() not in {".jsonl", ".ndjson"}:
            continue
        file_rows = 0
        try:
            with p.open("r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if target_date not in line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        parse_failures += 1
                        continue
                    if not isinstance(obj, dict):
                        continue
                    if row_date(obj) != target_date:
                        continue
                    rows += 1
                    file_rows += 1
                    sym = row_symbol(obj)
                    if sym:
                        symbols[sym] += 1
                    d = nested_delta(obj)
                    if d is not None:
                        deltas.append(d)
                    if len(sample) < 20:
                        sample.append(obj)
        except OSError:
            continue

        if file_rows:
            files_with_rows.append({
                "path": str(p),
                "target_date_rows": file_rows,
            })

    invalid_delta = sum(1 for d in deltas if d < -1.000001 or d > 1.000001)

    return {
        "target_date": target_date,
        "row_count": rows,
        "symbol_count": len(symbols),
        "top_symbol_counts": dict(symbols.most_common(30)),
        "files_with_target_rows": files_with_rows,
        "parse_failure_count": parse_failures,
        "delta_count": len(deltas),
        "delta_min": min(deltas) if deltas else None,
        "delta_max": max(deltas) if deltas else None,
        "invalid_delta_count": invalid_delta,
        "sample_rows": sample,
    }

def find_temp_runners(repo: Path) -> list[dict[str, Any]]:
    roots = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Temp",
        Path.home() / "Downloads",
        repo,
    ]
    needles = {n.lower() for n in TEMP_RUNNER_NAMES}
    out = []
    seen = set()

    for root in roots:
        if not root.exists():
            continue
        count = 0
        for p in root.rglob("*"):
            count += 1
            if count > 350_000:
                break
            if not p.is_file() or p.name.lower() not in needles:
                continue
            key = str(p.resolve())
            if key in seen:
                continue
            seen.add(key)
            out.append({
                "path": str(p),
                "sha256": sha256_file(p),
                "size": p.stat().st_size,
                "text": safe_text(p, 2_000_000),
            })
    return out

def inspect_engines(repo: Path) -> list[dict[str, Any]]:
    out = []
    for relp in CURRENT_ENGINE_CANDIDATES:
        p = repo / relp
        rec = {
            "path": str(p),
            "exists": p.is_file(),
            "sha256": sha256_file(p) if p.is_file() else None,
            "relevant_lines": [],
        }
        if p.is_file():
            text = safe_text(p, 4_000_000)
            if text:
                for i, line in enumerate(text.splitlines(), 1):
                    low = line.lower()
                    if any(k in low for k in (
                        "def ", "argparse", "decision_date", "quote_date",
                        "normalized", "theta", "option", "delta", "output"
                    )):
                        rec["relevant_lines"].append({
                            "line": i,
                            "text": line,
                        })
        out.append(rec)
    return out

def stale_v21_compact(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"exists": False}
    min_date = None
    max_date = None
    rows = 0
    target_rows = 0
    symbols = set()
    invalid_delta = 0
    delta_count = 0
    delta_max = None
    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if not line.strip():
                continue
            rows += 1
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue
            d = row_date(obj)
            if d:
                min_date = d if min_date is None or d < min_date else min_date
                max_date = d if max_date is None or d > max_date else max_date
                if d == TARGET_DATE:
                    target_rows += 1
            s = row_symbol(obj)
            if s:
                symbols.add(s)
            delta = nested_delta(obj)
            if delta is not None:
                delta_count += 1
                delta_max = delta if delta_max is None or delta > delta_max else delta_max
                if delta < -1.000001 or delta > 1.000001:
                    invalid_delta += 1
    return {
        "exists": True,
        "path": str(path),
        "sha256": sha256_file(path),
        "row_count": rows,
        "symbol_count": len(symbols),
        "min_date": min_date,
        "max_date": max_date,
        "target_date_rows": target_rows,
        "delta_count": delta_count,
        "invalid_delta_count": invalid_delta,
        "delta_max": delta_max,
        "authorized_for_current_construction": False,
    }

def scan_current_run_option_evidence(repo: Path) -> list[dict[str, Any]]:
    roots = [
        repo / "artifacts/current_run/00_sources/options",
        repo / "artifacts/current_run/01_state/option_state",
        repo / "artifacts/current_run/04_construction",
        repo / "artifacts/current_run/05_construction",
    ]
    out = []
    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*.json"):
            if not p.is_file() or p.stat().st_size > 20_000_000:
                continue
            try:
                obj = read_json(p)
            except Exception:
                continue
            refs = extract_paths(obj)
            scalar_blob = json.dumps(obj, default=str)
            if (
                TARGET_DATE in scalar_blob
                or any("normalized" in x["value"].lower() or "theta" in x["value"].lower() for x in refs)
            ):
                out.append({
                    "path": str(p),
                    "sha256": sha256_file(p),
                    "path_refs": refs[:500],
                })
    return out[:300]

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    wf = workflow_contract(repo)
    normalized_path_value = wf.get("normalized_authority")
    normalized_root = Path(normalized_path_value) if normalized_path_value else None
    if normalized_root is not None and not normalized_root.is_absolute():
        normalized_root = repo / normalized_root

    promotion = inspect_json_evidence(repo / PROMOTION_REL)

    ready_manifest = None
    if normalized_root is not None:
        ready_manifest = inspect_json_evidence(normalized_root / READY_MANIFEST_SUFFIX)
    else:
        ready_manifest = {"exists": False}

    normalized_inventory = (
        normalized_files(normalized_root)
        if normalized_root is not None
        else {"exists": False, "q3_candidate_files": []}
    )

    targeted = targeted_jsonl_date_scan(
        normalized_inventory.get("q3_candidate_files", []),
        TARGET_DATE,
    )

    stale = stale_v21_compact(repo / STALE_V21_REL)
    runners = find_temp_runners(repo)
    engines = inspect_engines(repo)
    current_evidence = scan_current_run_option_evidence(repo)

    blockers = []
    if wf.get("decision") != "OPTION_DATASET_INCREMENTAL_READY_FOR_STATE":
        blockers.append("workflow_option_incremental_decision_not_ready")
    if str(wf.get("coverage_through"))[:10] != TARGET_DATE:
        blockers.append("workflow_coverage_not_through_2026_08_27")
    if normalized_root is None or not normalized_root.is_dir():
        blockers.append("normalized_option_authority_missing")
    if not ready_manifest.get("exists"):
        blockers.append("normalized_ready_manifest_missing")
    if stale.get("target_date_rows", 0) != 0:
        # If this ever changes, it needs reclassification rather than automatic reuse.
        blockers.append("legacy_v21_snapshot_changed_requires_review")

    # Targeted scan can be zero if authority files are encoded/partitioned in a way
    # not captured by filename heuristics. That is not itself a blocker because the
    # accepted manifest is authoritative; it means the next adapter must use its
    # exact bound loader rather than raw JSONL guessing.
    if targeted.get("invalid_delta_count", 0) > 0:
        blockers.append("normalized_target_date_delta_out_of_range")

    current_authority_ready = not blockers

    if targeted.get("row_count", 0) > 0:
        binding_mode = "DIRECT_TARGET_DATE_NORMALIZED_ROWS_IDENTIFIED"
    else:
        binding_mode = "USE_ACCEPTED_NORMALIZED_AUTHORITY_THROUGH_EXISTING_BOUND_ADAPTER"

    out_dir = repo / "artifacts/current_run/04_current_option_authority_binding"
    out_dir.mkdir(parents=True, exist_ok=True)

    report = {
        "artifact_type": "signalforge_current_option_authority_binding_reconciliation",
        "runtime_version": VERSION,
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "decision_date": TARGET_DATE,
        "mutation": "none",
        "workflow_contract": wf,
        "normalized_authority_root": str(normalized_root) if normalized_root else None,
        "normalized_ready_manifest": ready_manifest,
        "incremental_promotion_summary": promotion,
        "normalized_inventory": normalized_inventory,
        "target_date_normalized_scan": targeted,
        "legacy_v21_snapshot": stale,
        "current_option_chain_adapter_runners": runners,
        "current_option_chain_adapter_engines": engines,
        "current_run_option_evidence": current_evidence,
        "binding_mode": binding_mode,
        "policy": {
            "legacy_v21_snapshot_authorized_for_current_construction": False,
            "normalized_theta_authority_is_current_dataset": True,
            "strategy_family_eligibility_used": False,
            "construction_materialization_authorized": False,
            "next_step_must_bind_current_date_option_surface": True,
        },
        "blockers": blockers,
        "blocker_count": len(blockers),
        "is_ready": current_authority_ready,
        "decision": (
            "CURRENT_2026_08_27_OPTION_AUTHORITY_IDENTIFIED"
            if current_authority_ready
            else "CURRENT_OPTION_AUTHORITY_BINDING_BLOCKED"
        ),
        "next_gate": (
            "MATERIALIZE_BOUNDED_CURRENT_DATE_OPTION_CHAIN_SURFACE"
            if current_authority_ready
            else "RESOLVE_CURRENT_OPTION_AUTHORITY_BLOCKERS"
        ),
    }

    out_path = out_dir / "current_option_authority_binding_summary_v1117.json"
    out_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print("--- current 2026-08-27 Options authority binding reconciliation v1.0.117 ---")
    print(f"workflow coverage:            {wf.get('coverage_through')}")
    print(f"workflow option decision:     {wf.get('decision')}")
    print(f"normalized authority:         {normalized_root}")
    print(f"normalized rows (contract):   {wf.get('normalized_row_count')}")
    print(f"normalized ledger count:      {wf.get('ledger_count')}")
    print(f"ready manifest exists:        {ready_manifest.get('exists')}")
    print()
    print("--- stale compatibility snapshot ---")
    if stale.get("exists"):
        print(f"path:                         {stale.get('path')}")
        print(f"rows:                         {stale.get('row_count')}")
        print(f"date range:                   {stale.get('min_date')} -> {stale.get('max_date')}")
        print(f"2026-08-27 rows:              {stale.get('target_date_rows')}")
        print(f"invalid deltas:               {stale.get('invalid_delta_count')}")
        print(f"max delta:                    {stale.get('delta_max')}")
        print("authorized for Construction:  False")
    else:
        print("legacy v21 snapshot missing")
    print()
    print("--- normalized authority inventory ---")
    print(f"exists:                       {normalized_inventory.get('exists')}")
    print(f"files:                        {normalized_inventory.get('file_count')}")
    print(f"suffix counts:                {normalized_inventory.get('suffix_counts')}")
    print(f"Q3/date candidates:           {len(normalized_inventory.get('q3_candidate_files', []))}")
    print()
    print("--- targeted 2026-08-27 normalized scan ---")
    print(f"rows identified:              {targeted.get('row_count')}")
    print(f"symbols identified:           {targeted.get('symbol_count')}")
    print(f"files with rows:              {len(targeted.get('files_with_target_rows', []))}")
    print(f"delta count:                  {targeted.get('delta_count')}")
    print(f"delta range:                  {targeted.get('delta_min')} -> {targeted.get('delta_max')}")
    print(f"invalid deltas:               {targeted.get('invalid_delta_count')}")
    for rec in targeted.get("files_with_target_rows", [])[:50]:
        print(f"  {rec['path']} rows={rec['target_date_rows']}")
    print()
    print("--- current chain adapter recovery ---")
    print(f"exact retained runners:       {len(runners)}")
    for rec in runners:
        print(f"  {rec['path']} sha256={rec['sha256']}")
    for rec in engines:
        print(f"  engine {rec['path']} exists={rec['exists']} sha256={rec['sha256']}")
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {current_authority_ready}")
    print(f"decision:                     {report['decision']}")
    print(f"binding_mode:                 {binding_mode}")
    print(f"blocker_count:                 {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {report['next_gate']}")
    print(f"summary:                       {out_path}")

    if blockers:
        raise RuntimeError(
            "Current option authority binding reconciliation blocked: " + ",".join(blockers)
        )
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
