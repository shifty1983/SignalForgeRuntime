from __future__ import annotations

import argparse
import ast
import datetime as dt
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any


TARGET_TERMS = (
    "option_rows_path",
    "qualified_candidate_rows_path",
    "signalforge_feature_native_historical_strategy_leg_selection_summary",
    "_build_option_index",
    "historical_strategy_leg_selection",
    "selected_rows_path",
)

FILTER_TERMS = (
    "spread",
    "delta",
    "dte",
    "expiration",
    "liquidity",
    "open_interest",
    "volume",
    "bid",
    "ask",
    "mid",
    "valid_option",
    "execution",
    "eligible",
    "qualified",
    "filter",
    "option_index",
)

SEARCH_ROOTS = (
    Path("src/signalforge"),
    Path("tools/workflow"),
)


def rel(repo: Path, path: Path) -> str:
    return path.resolve().relative_to(repo.resolve()).as_posix()


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def matching_lines(source: str, terms: tuple[str, ...], context: int = 2) -> list[dict[str, Any]]:
    lines = source.splitlines()
    hits = []
    for i, line in enumerate(lines):
        low = line.lower()
        found = [term for term in terms if term.lower() in low]
        if not found:
            continue
        lo = max(0, i - context)
        hi = min(len(lines), i + context + 1)
        hits.append(
            {
                "lineno": i + 1,
                "terms": found,
                "context": [
                    {"lineno": j + 1, "line": lines[j]}
                    for j in range(lo, hi)
                ],
            }
        )
    return hits


def function_records(source: str, path: Path) -> list[dict[str, Any]]:
    try:
        tree = ast.parse(source)
    except Exception:
        return []

    out = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        seg = ast.get_source_segment(source, node) or ""
        low = seg.lower()
        target_hits = [t for t in TARGET_TERMS if t.lower() in low]
        filter_hits = [t for t in FILTER_TERMS if t.lower() in low]
        if not target_hits and not filter_hits:
            continue
        calls = []
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                if isinstance(child.func, ast.Name):
                    calls.append(child.func.id)
                elif isinstance(child.func, ast.Attribute):
                    calls.append(child.func.attr)
        out.append(
            {
                "function": node.name,
                "lineno": node.lineno,
                "target_hits": target_hits,
                "filter_hits": filter_hits,
                "calls": sorted(set(calls)),
                "source": seg,
            }
        )
    return out


def discover(repo: Path) -> list[dict[str, Any]]:
    rows = []
    for root_rel in SEARCH_ROOTS:
        root = repo / root_rel
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            source = read(path)
            low = source.lower()
            if not any(term.lower() in low for term in TARGET_TERMS):
                continue
            rows.append(
                {
                    "path": rel(repo, path),
                    "target_lines": matching_lines(source, TARGET_TERMS, context=3),
                    "filter_lines": matching_lines(source, FILTER_TERMS, context=1),
                    "functions": function_records(source, path),
                }
            )
    return rows


def infer_writer_candidates(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for rec in records:
        score = 0
        reasons = []
        source_blob = json.dumps(rec).lower()

        if "signalforge_feature_native_historical_strategy_leg_selection_summary" in source_blob:
            score += 10
            reasons.append("owns_or_references_leg_selection_summary")
        if "option_rows_path" in source_blob:
            score += 8
            reasons.append("references_option_rows_path")
        if "write_json" in source_blob or "json.dump" in source_blob:
            score += 3
            reasons.append("writes_json")
        if "selected_rows_path" in source_blob:
            score += 3
            reasons.append("references_selected_rows_path")
        if "build_historical_strategy_leg_selection_rows" in source_blob:
            score += 5
            reasons.append("calls_historical_leg_selection_builder")

        if score:
            out.append(
                {
                    "path": rec["path"],
                    "score": score,
                    "reasons": reasons,
                }
            )

    return sorted(out, key=lambda r: (-r["score"], r["path"]))


def extract_option_path_assignments(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for rec in records:
        for fn in rec["functions"]:
            src = fn["source"]
            if "option_rows_path" not in src:
                continue
            lines = src.splitlines()
            matches = []
            for i, line in enumerate(lines, start=fn["lineno"]):
                if "option_rows_path" in line:
                    matches.append({"lineno": i, "line": line.strip()})
            rows.append(
                {
                    "path": rec["path"],
                    "function": fn["function"],
                    "lineno": fn["lineno"],
                    "matches": matches,
                    "source": src,
                }
            )
    return rows


def current_density(repo: Path) -> dict[str, Any]:
    preflight = (
        repo
        / "artifacts/current_run/05_construction/preflight/construction_preflight_summary.json"
    )
    if not preflight.is_file():
        return {"available": False}

    try:
        obj = json.loads(preflight.read_text(encoding="utf-8"))
    except Exception:
        return {"available": False}

    contracts = int(obj.get("adapted_option_contract_count") or 0)

    candidate_basis = (
        repo
        / "artifacts/current_run/04_strategy_family_eligibility/"
        "signalforge_feature_native_strategy_candidate_basis_v1.jsonl"
    )
    symbols = set()
    if candidate_basis.is_file():
        for line in candidate_basis.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            if isinstance(row, dict) and row.get("symbol"):
                symbols.add(str(row["symbol"]).upper())

    symbol_dates = len(symbols)
    return {
        "available": True,
        "adapted_option_contract_count": contracts,
        "candidate_symbol_date_count": symbol_dates,
        "contracts_per_symbol_date": contracts / symbol_dates if symbol_dates else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    records = discover(repo)
    writers = infer_writer_candidates(records)
    assignments = extract_option_path_assignments(records)
    density = current_density(repo)

    # Determine whether option_rows_path appears to be passed straight from a
    # prior source artifact or materialized locally after filtering.
    lineage_evidence = []
    for rec in records:
        for fn in rec["functions"]:
            blob = fn["source"].lower()
            if "option_rows_path" not in blob:
                continue
            classification = []
            if "_build_option_index" in blob:
                classification.append("indexed_downstream")
            if "build_historical_strategy_leg_selection_rows" in blob:
                classification.append("leg_selection_consumer")
            if any(x in blob for x in ("write_jsonl", "writerow", "write_parquet", "to_parquet")):
                classification.append("may_materialize_rows")
            if "inputs" in blob and "option_rows_path" in blob:
                classification.append("persists_input_lineage")
            lineage_evidence.append(
                {
                    "path": rec["path"],
                    "function": fn["function"],
                    "lineno": fn["lineno"],
                    "classification": classification,
                    "filter_hits": fn["filter_hits"],
                    "calls": fn["calls"],
                    "source": fn["source"],
                }
            )

    # Search for likely producer vocabulary around "qualified option" artifacts.
    likely_option_producers = []
    for root_rel in SEARCH_ROOTS:
        root = repo / root_rel
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            source = read(path)
            low = source.lower()
            if "option_rows" not in low and "option rows" not in low:
                continue
            filter_hits = [t for t in FILTER_TERMS if t.lower() in low]
            if len(filter_hits) < 3:
                continue
            likely_option_producers.append(
                {
                    "path": rel(repo, path),
                    "filter_hits": filter_hits,
                    "target_lines": matching_lines(
                        source,
                        ("option_rows", "option rows", "output", "path"),
                        context=1,
                    )[:40],
                }
            )

    report = {
        "audit": "signalforge_historical_option_rows_provenance_audit_v1_0_91",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": str(repo),
        "mutation": "none",
        "current_density": density,
        "files_with_historical_option_row_lineage": records,
        "writer_candidates": writers,
        "option_rows_path_assignments": assignments,
        "lineage_evidence": lineage_evidence,
        "likely_option_row_producers": likely_option_producers,
        "conclusion": (
            "TRACE_HISTORICAL_OPTION_ROWS_SOURCE_BEFORE_CORE_PROMOTION"
        ),
        "recommended_next_action": (
            "Identify the physical producer of historical option_rows_path and "
            "reproduce its option-universe qualification against the current date. "
            "Do not promote core Construction until that upstream option population "
            "is reconciled."
        ),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = repo / "artifacts" / f"historical_option_rows_provenance_v1091_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    out_path = out_dir / "signalforge_historical_option_rows_provenance_v1091.json"
    out_path.write_text(
        json.dumps(report, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("--- historical option_rows_path provenance audit v1.0.91 ---")
    print(f"files with lineage evidence: {len(records)}")
    print(f"writer candidates:           {len(writers)}")
    print(f"option-path assignments:     {len(assignments)}")
    print(f"likely option producers:     {len(likely_option_producers)}")
    if density.get("available"):
        print(f"current option contracts:     {density['adapted_option_contract_count']:,}")
        print(f"current symbol-dates:         {density['candidate_symbol_date_count']:,}")
        print(f"current contracts/sym-date:   {density['contracts_per_symbol_date']:,.3f}")
    print("mutation:                     none")
    print()

    print("--- ranked writer / owner candidates ---")
    for row in writers[:20]:
        print(
            f"score={row['score']:>2} "
            f"path={row['path']} "
            f"reasons={','.join(row['reasons'])}"
        )
    print()

    print("--- option_rows_path assignments / consumers ---")
    for row in assignments:
        print(f"{row['path']} :: {row['function']} line={row['lineno']}")
        for m in row["matches"]:
            print(f"  line {m['lineno']}: {m['line']}")
    print()

    print("--- lineage evidence ---")
    for row in lineage_evidence:
        print(
            f"{row['path']} :: {row['function']} line={row['lineno']} "
            f"class={','.join(row['classification']) or 'unclassified'} "
            f"filters={','.join(row['filter_hits']) or 'none'}"
        )
        print(f"  calls={','.join(row['calls'])}")
    print()

    print("--- likely upstream option-row producers ---")
    for row in likely_option_producers[:30]:
        print(
            f"{row['path']} "
            f"filters={','.join(row['filter_hits'])}"
        )

    print()
    print(f"conclusion: {report['conclusion']}")
    print(f"full report: {out_path}")
    print(
        "next action: use the strongest producer candidate above to trace the "
        "historical option-row qualification contract."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
