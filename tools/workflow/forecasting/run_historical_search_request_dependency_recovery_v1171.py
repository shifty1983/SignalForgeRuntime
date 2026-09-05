
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.171"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V170_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_adapter_failure_attribution_v1170/"
    "historical_adapter_failure_summary_v1170.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_search_request_dependency_recovery_v1171"
)

TARGET_DATE = "2026-07-10"
CURRENT_DATE = "2026-08-27"

SEARCH_REQUEST_NAME_TOKENS = (
    "search_request",
    "structure_search_request",
    "construction_search_request",
)

MAX_CANDIDATES = 500
MAX_SAMPLE_BYTES = 2_000_000
DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def norm(v: Any) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


def source_context(path: Path, line_no: int, radius: int = 35) -> dict[str, Any]:
    lines = read_text(path).splitlines()
    start = max(1, line_no - radius)
    end = min(len(lines), line_no + radius)

    return {
        "path": str(path),
        "line": line_no,
        "start_line": start,
        "end_line": end,
        "lines": [
            {
                "line": i,
                "text": lines[i - 1],
                "is_failure_line": i == line_no,
            }
            for i in range(start, end + 1)
        ],
    }


def enclosing_function(path: Path, line_no: int) -> dict[str, Any] | None:
    text = read_text(path)
    tree = ast.parse(text, filename=str(path))
    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        start = getattr(node, "lineno", None)
        end = getattr(node, "end_lineno", None)
        if start is None or end is None:
            continue
        if start <= line_no <= end:
            matches.append(node)

    if not matches:
        return None

    matches.sort(
        key=lambda n: getattr(n, "end_lineno") - getattr(n, "lineno")
    )
    node = matches[0]

    try:
        source = ast.get_source_segment(text, node) or ast.unparse(node)
    except Exception:
        source = None

    return {
        "function": node.name,
        "line": node.lineno,
        "end_line": node.end_lineno,
        "source": source,
    }


def find_search_request_source_evidence(path: Path) -> dict[str, Any]:
    text = read_text(path)
    tree = ast.parse(text, filename=str(path))
    rows = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            low = node.value.lower()
            if any(tok in low for tok in SEARCH_REQUEST_NAME_TOKENS):
                rows.append({
                    "kind": "string_literal",
                    "value": node.value,
                    "line_number": getattr(node, "lineno", None),
                    "col_offset": getattr(node, "col_offset", None),
                })

        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            try:
                src = ast.get_source_segment(text, node) or ast.unparse(node)
            except Exception:
                src = ""
            low = src.lower()
            if "search_request" in low or "search request" in low:
                rows.append({
                    "kind": "assignment",
                    "source": src,
                    "line_number": getattr(node, "lineno", None),
                    "end_line_number": getattr(node, "end_lineno", None),
                })

        elif isinstance(node, ast.Call):
            try:
                src = ast.get_source_segment(text, node) or ast.unparse(node)
            except Exception:
                src = ""
            low = src.lower()
            if "search_request" in low or "search request" in low:
                rows.append({
                    "kind": "call",
                    "source": src,
                    "line_number": getattr(node, "lineno", None),
                    "end_line_number": getattr(node, "end_lineno", None),
                })

    # Dedupe stable JSON form.
    seen = set()
    deduped = []
    for row in rows:
        key = json.dumps(row, sort_keys=True, default=str)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)

    return {
        "rows": sorted(
            deduped,
            key=lambda x: (
                x.get("line_number") or 10**9,
                x.get("kind") or "",
            ),
        )
    }


def infer_current_search_request_paths(
    source_evidence: dict[str, Any],
    repo: Path,
) -> list[dict[str, Any]]:
    out = []
    seen = set()

    for row in source_evidence["rows"]:
        values = []
        if row.get("value"):
            values.append(row["value"])
        if row.get("source"):
            values.append(row["source"])

        for value in values:
            # Capture path-like fragments ending in supported file types.
            for m in re.finditer(
                r'(?:(?:[A-Za-z]:[\\/])|(?:artifacts[\\/])|(?:workflow[\\/]))'
                r'[^"\']+?\.(?:jsonl|json|csv|parquet)',
                value,
                flags=re.I,
            ):
                raw = m.group(0).strip()
                key = raw.lower().replace("\\", "/")
                if key in seen:
                    continue
                seen.add(key)

                p = Path(raw)
                if not p.is_absolute():
                    p = repo / raw

                out.append({
                    "raw": raw,
                    "resolved": str(p),
                    "exists": p.exists(),
                    "source_row": row,
                })

    return out


def candidate_files(repo: Path) -> list[Path]:
    roots = [
        repo / "artifacts",
    ]
    found = []

    for root in roots:
        if not root.exists():
            continue

        for p in root.rglob("*"):
            if len(found) >= MAX_CANDIDATES:
                break
            if not p.is_file():
                continue
            if p.suffix.lower() not in {".jsonl", ".json", ".csv", ".parquet"}:
                continue

            low = p.name.lower()
            if not any(tok in low for tok in SEARCH_REQUEST_NAME_TOKENS):
                continue

            found.append(p)

        if len(found) >= MAX_CANDIDATES:
            break

    return sorted(found)


def first_jsonl_row(path: Path) -> dict[str, Any] | None:
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            return obj if isinstance(obj, dict) else None
    return None


def inspect_candidate(path: Path, repo: Path) -> dict[str, Any]:
    result = {
        "relative": str(path.relative_to(repo)).replace("\\", "/"),
        "suffix": path.suffix.lower(),
        "size_bytes": path.stat().st_size,
        "inspection_status": "uninspected",
        "decision_date_values": [],
        "row_count": None,
        "symbol_count": None,
        "fields": [],
        "target_date_match": False,
    }

    if path.stat().st_size > MAX_SAMPLE_BYTES and path.suffix.lower() == ".json":
        result["inspection_status"] = "large_json_skipped"
        return result

    try:
        if path.suffix.lower() == ".jsonl":
            dates = set()
            symbols = set()
            fields = None
            rows = 0

            with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
                for line in f:
                    if not line.strip():
                        continue
                    obj = json.loads(line)
                    if not isinstance(obj, dict):
                        continue
                    rows += 1
                    if fields is None:
                        fields = list(obj.keys())

                    for k, v in obj.items():
                        nk = norm(k)
                        if nk in {
                            "decision_date",
                            "quote_date",
                            "as_of_date",
                            "as_of",
                            "trade_date",
                            "date",
                        } and v is not None:
                            dates.add(str(v)[:10])

                    for key in ("symbol", "underlying", "ticker"):
                        if key in obj and obj[key] is not None:
                            symbols.add(str(obj[key]).upper())
                            break

            result["inspection_status"] = "jsonl_inspected"
            result["row_count"] = rows
            result["symbol_count"] = len(symbols)
            result["fields"] = fields or []
            result["decision_date_values"] = sorted(dates)
            result["target_date_match"] = TARGET_DATE in dates
            return result

        if path.suffix.lower() == ".json":
            obj = read_json(path)
            result["inspection_status"] = "json_inspected"

            dates = set()
            fields = []

            def walk(x: Any, depth: int = 0):
                if depth > 6:
                    return
                if isinstance(x, dict):
                    if not fields:
                        fields.extend(list(x.keys()))
                    for k, v in x.items():
                        nk = norm(k)
                        if nk in {
                            "decision_date",
                            "quote_date",
                            "as_of_date",
                            "as_of",
                            "trade_date",
                            "date",
                        } and v is not None:
                            dates.add(str(v)[:10])
                        walk(v, depth + 1)
                elif isinstance(x, list):
                    for item in x[:100]:
                        walk(item, depth + 1)

            walk(obj)

            result["fields"] = fields
            result["decision_date_values"] = sorted(dates)
            result["target_date_match"] = TARGET_DATE in dates
            return result

        result["inspection_status"] = "filename_only_for_nonjson"
        # We intentionally do not depend on pandas/pyarrow here.
        if TARGET_DATE.replace("-", "") in path.name:
            result["target_date_match"] = True
        return result

    except Exception as exc:
        result["inspection_status"] = "inspection_failed"
        result["inspection_error"] = f"{type(exc).__name__}: {exc}"
        return result


def score_candidate(rec: dict[str, Any]) -> int:
    score = 0
    relative = rec["relative"].lower()

    if rec["target_date_match"]:
        score += 200

    if TARGET_DATE.replace("-", "") in relative or TARGET_DATE in relative:
        score += 100

    if "structure_search_request" in relative:
        score += 80

    if "04_construction_search_request" in relative:
        score += 50

    if rec.get("row_count") == 965:
        score += 30

    if rec.get("symbol_count") == 193:
        score += 20

    if CURRENT_DATE in rec.get("decision_date_values", []):
        score -= 100

    return score


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v170_summary": repo / V170_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    v170 = read_json(required["v170_summary"])

    if v170.get("decision") != "EXACT_HISTORICAL_ADAPTER_FAILURE_ATTRIBUTED":
        raise RuntimeError("v1.0.170 did not establish exact historical failure")

    if v170.get("exception_message") != "search-request decision date mismatch":
        raise RuntimeError(
            f"unexpected v1.0.170 exception: {v170.get('exception_message')}"
        )

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    context = source_context(required["source"], 334)
    fn = enclosing_function(required["source"], 334)
    source_evidence = find_search_request_source_evidence(required["source"])
    current_paths = infer_current_search_request_paths(source_evidence, repo)

    candidates = candidate_files(repo)
    inspected = [inspect_candidate(p, repo) for p in candidates]

    for rec in inspected:
        rec["score"] = score_candidate(rec)

    inspected.sort(
        key=lambda x: (
            -x["score"],
            x["relative"],
        )
    )

    target_candidates = [
        rec for rec in inspected
        if rec["target_date_match"]
    ]

    top = target_candidates[0] if target_candidates else None
    unique = False

    if top is not None:
        second = target_candidates[1] if len(target_candidates) > 1 else None
        if second is None or top["score"] > second["score"]:
            unique = True
        elif (
            second is not None
            and top["score"] == second["score"]
            and top.get("row_count") == 965
            and second.get("row_count") != 965
        ):
            unique = True

    print("--- historical search-request dependency recovery v1.0.171 ---")
    print(f"historical target date:       {TARGET_DATE}")
    print("v1.0.170 failure:             search-request decision date mismatch")
    print("mismatch bypass allowed:      NO")
    print("new historical chain run:     NO")
    print("Forecast mutation:            NO")
    print("Opportunity mutation:         NO")
    print("Construction mutation:        NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- accepted producer source context around line 334 ---")
    for rec in context["lines"]:
        marker = ">>" if rec["is_failure_line"] else "  "
        print(f"{marker} {rec['line']:5d}: {rec['text']}")
    print()

    print("--- search-request source evidence ---")
    for rec in source_evidence["rows"]:
        print(json.dumps(rec, sort_keys=True, default=str))
    print()

    print("--- explicit current search-request paths ---")
    if current_paths:
        for rec in current_paths:
            print(
                f"{rec['raw']} exists={rec['exists']} resolved={rec['resolved']}"
            )
    else:
        print("none recovered as literal path")
    print()

    print("--- historical search-request candidates ---")
    print(f"candidate files inspected:    {len(inspected)}")
    print(f"target-date candidates:       {len(target_candidates)}")
    for rec in inspected[:40]:
        print(
            f"score={rec['score']:4d} target={rec['target_date_match']} "
            f"rows={rec.get('row_count')} symbols={rec.get('symbol_count')} "
            f"dates={rec.get('decision_date_values')} "
            f"{rec['relative']}"
        )
    print()

    blockers = []
    warnings = []

    if top is not None and unique:
        decision = "EXACT_20260710_SEARCH_REQUEST_ARTIFACT_RECOVERED"
        next_gate = "PARAMETERIZE_STAGE04A_SEARCH_REQUEST_PATH_AND_RERUN_HISTORICAL_CANARY"
        ready = True
    elif target_candidates:
        decision = "MULTIPLE_20260710_SEARCH_REQUEST_ARTIFACTS_REQUIRE_SEMANTIC_SELECTION"
        next_gate = "SELECT_20260710_SEARCH_REQUEST_MATCHING_ACCEPTED_V1120_CONTRACT"
        ready = True
        warnings.append("multiple target-date search-request candidates recovered")
    else:
        decision = "NO_20260710_SEARCH_REQUEST_ARTIFACT_RECOVERED"
        next_gate = "BUILD_HISTORICAL_SEARCH_REQUEST_FROM_ACCEPTED_FORECAST_OPPORTUNITY_PATH"
        ready = True

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": "signalforge_historical_search_request_dependency_recovery",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "source_context": context,
        "enclosing_function": fn,
        "search_request_source_evidence": source_evidence,
        "explicit_current_search_request_paths": current_paths,
        "candidate_count": len(inspected),
        "candidates": inspected,
        "target_date_candidates": target_candidates,
        "selected_candidate": top if unique else None,
        "selected_unique": unique,
    }

    evidence_path = out_dir / "historical_search_request_dependency_evidence_v1171.json"
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_historical_search_request_dependency_contract",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "search_request_date_mismatch_bypass_allowed": False,
        "new_historical_chain_run": False,
        "forecast_mutated": False,
        "opportunity_mutated": False,
        "construction_mutated": False,
        "strategy_family_eligibility_used": False,
        "workflow_current_mutated": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "historical_search_request_dependency_contract_v1171.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_historical_search_request_dependency_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "target_date": TARGET_DATE,
        "explicit_current_path_count": len(current_paths),
        "candidate_count": len(inspected),
        "target_date_candidate_count": len(target_candidates),
        "selected_candidate": top if unique else None,
        "selected_unique": unique,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "historical_search_request_dependency_summary_v1171.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"target_date:                  {TARGET_DATE}")
    print(f"explicit_current_paths:       {len(current_paths)}")
    print(f"candidate_count:              {len(inspected)}")
    print(f"target_date_candidates:       {len(target_candidates)}")
    print(
        "selected_candidate:           "
        + (
            top["relative"]
            if top is not None and unique
            else "None"
        )
    )
    print(f"selected_unique:              {unique}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    print(f"next_gate:                     {next_gate}")
    print(f"evidence:                      {evidence_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
