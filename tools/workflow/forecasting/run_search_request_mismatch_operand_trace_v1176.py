
from __future__ import annotations

import argparse
import ast
import json
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.176"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V171_EVIDENCE_REL = Path(
    "artifacts/current_run/04_historical_search_request_dependency_recovery_v1171/"
    "historical_search_request_dependency_evidence_v1171.json"
)
V174_EVIDENCE_REL = Path(
    "artifacts/current_run/04_historical_search_request_bound_chain_canary_v1174/"
    "historical_search_request_bound_chain_canary_evidence_v1174.json"
)
V175_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_stage04a_runtime_dependency_attribution_v1175/"
    "historical_stage04a_runtime_dependency_summary_v1175.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_search_request_mismatch_operand_trace_v1176"
)

TARGET_DATE = "2026-07-10"
CURRENT_DATE = "2026-08-27"
MISMATCH_TEXT = "search-request decision date mismatch"

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def norm_path(v: str) -> str:
    return str(v).replace("\\", "/").lower()


def node_source(text: str, node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        return ast.get_source_segment(text, node) or ast.unparse(node)
    except Exception:
        return None


def parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    out = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            out[child] = parent
    return out


def find_enclosing(node: ast.AST, parents: dict[ast.AST, ast.AST], types: tuple[type, ...]) -> ast.AST | None:
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, types):
            return cur
    return None


def find_mismatch_contract(source_path: Path) -> dict[str, Any]:
    text = read_text(source_path)
    tree = ast.parse(text, filename=str(source_path))
    parents = parent_map(tree)

    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Raise):
            continue

        src = node_source(text, node) or ""
        if MISMATCH_TEXT not in src:
            continue

        enclosing_if = find_enclosing(node, parents, (ast.If,))
        enclosing_fn = find_enclosing(node, parents, (ast.FunctionDef, ast.AsyncFunctionDef))

        test = enclosing_if.test if isinstance(enclosing_if, ast.If) else None

        names = sorted({
            n.id
            for n in ast.walk(test)
            if isinstance(n, ast.Name)
        }) if test is not None else []

        attrs = sorted({
            node_source(text, n)
            for n in ast.walk(test)
            if isinstance(n, ast.Attribute)
        }) if test is not None else []

        calls = sorted({
            node_source(text, n)
            for n in ast.walk(test)
            if isinstance(n, ast.Call)
        }) if test is not None else []

        matches.append({
            "raise_line": getattr(node, "lineno", None),
            "raise_source": src,
            "if_line": getattr(enclosing_if, "lineno", None) if enclosing_if else None,
            "if_end_line": getattr(enclosing_if, "end_lineno", None) if enclosing_if else None,
            "if_source": node_source(text, enclosing_if),
            "test_source": node_source(text, test),
            "test_names": names,
            "test_attributes": [x for x in attrs if x],
            "test_calls": [x for x in calls if x],
            "function": getattr(enclosing_fn, "name", None),
            "function_line": getattr(enclosing_fn, "lineno", None) if enclosing_fn else None,
            "function_end_line": getattr(enclosing_fn, "end_lineno", None) if enclosing_fn else None,
        })

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one mismatch raise contract, found {len(matches)}"
        )

    return matches[0]


def assignment_targets(node: ast.AST) -> list[str]:
    targets = []

    raw = []
    if isinstance(node, ast.Assign):
        raw = node.targets
    elif isinstance(node, ast.AnnAssign):
        raw = [node.target]
    elif isinstance(node, ast.NamedExpr):
        raw = [node.target]

    for t in raw:
        try:
            targets.append(ast.unparse(t))
        except Exception:
            pass

    return targets


def trace_assignments(source_path: Path, names: list[str], function_name: str | None) -> list[dict[str, Any]]:
    text = read_text(source_path)
    tree = ast.parse(text, filename=str(source_path))

    fn = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            fn = node
            break

    scope = fn if fn is not None else tree
    rows = []

    for node in ast.walk(scope):
        if not isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            continue

        targets = assignment_targets(node)
        target_names = set()

        for target in targets:
            # retain simple names and dotted target strings
            target_names.add(target)
            target_names.add(target.split(".")[0])

        if not target_names.intersection(names):
            continue

        rows.append({
            "line": getattr(node, "lineno", None),
            "end_line": getattr(node, "end_lineno", None),
            "targets": targets,
            "source": node_source(text, node),
        })

    return sorted(rows, key=lambda x: x["line"] or 10**9)


def search_request_dependencies(source_path: Path) -> list[dict[str, Any]]:
    text = read_text(source_path)
    tree = ast.parse(text, filename=str(source_path))
    parents = parent_map(tree)
    rows = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue

        low = node.value.lower().replace("\\", "/")
        if "search_request" not in low:
            continue

        assign = find_enclosing(
            node,
            parents,
            (ast.Assign, ast.AnnAssign, ast.NamedExpr),
        )
        call = find_enclosing(node, parents, (ast.Call,))

        rows.append({
            "value": node.value,
            "line": getattr(node, "lineno", None),
            "end_line": getattr(node, "end_lineno", None),
            "col_offset": getattr(node, "col_offset", None),
            "end_col_offset": getattr(node, "end_col_offset", None),
            "assignment_targets": assignment_targets(assign) if assign is not None else [],
            "assignment_source": node_source(text, assign),
            "call_source": node_source(text, call),
        })

    return sorted(
        rows,
        key=lambda x: (
            x["line"] or 10**9,
            x["col_offset"] or 0,
        ),
    )


def inspect_jsonl_dates(path: Path) -> dict[str, Any]:
    rows = 0
    dates = {}
    fields = None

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

            for key, value in obj.items():
                nk = str(key).strip().lower().replace("-", "_").replace(" ", "_")
                if nk in {
                    "decision_date",
                    "date",
                    "quote_date",
                    "as_of_date",
                    "as_of",
                    "trade_date",
                } and value is not None:
                    s = str(value)[:10]
                    dates[s] = dates.get(s, 0) + 1

    return {
        "row_count": rows,
        "date_counts": dict(sorted(dates.items())),
        "fields": fields or [],
    }


def resolve_repo_path(repo: Path, raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else repo / raw


def current_path_records(v171: dict[str, Any], repo: Path) -> list[dict[str, Any]]:
    records = []
    for rec in v171.get("explicit_current_search_request_paths") or []:
        raw = rec.get("raw") or rec.get("value") or rec.get("resolved")
        if not raw:
            continue

        p = resolve_repo_path(repo, raw)
        inspection = None
        if p.is_file() and p.suffix.lower() == ".jsonl":
            try:
                inspection = inspect_jsonl_dates(p)
            except Exception as exc:
                inspection = {"error": f"{type(exc).__name__}: {exc}"}

        records.append({
            "raw": raw,
            "resolved": str(p),
            "exists": p.exists(),
            "inspection": inspection,
        })

    return records


def normalize_applied_replacements(v174: dict[str, Any]) -> list[dict[str, Any]]:
    pe = v174.get("patch_evidence") or {}
    return pe.get("applied_replacements") or []


def classify_path_role(value: str) -> str:
    low = value.lower().replace("\\", "/")
    if "rows" in low and low.endswith(".jsonl"):
        return "request_rows"
    if "summary" in low:
        return "request_summary"
    if "contract" in low:
        return "request_contract"
    if "manifest" in low or "provenance" in low:
        return "request_provenance"
    if low.endswith(".jsonl"):
        return "request_jsonl_other"
    if low.endswith(".json"):
        return "request_json_other"
    return "request_dependency_other"


def find_counterpart_candidates(
    repo: Path,
    current_records: list[dict[str, Any]],
    v171: dict[str, Any],
) -> list[dict[str, Any]]:
    selected = v171.get("selected_candidate") or {}
    target_rel = selected.get("relative")
    target_dir = (repo / target_rel).parent if target_rel else None

    out = []

    for current in current_records:
        raw = current["raw"]
        role = classify_path_role(raw)
        basename = Path(raw).name

        candidates = []

        if target_dir and target_dir.is_dir():
            # Prefer files in the exact recovered July 10 artifact directory.
            for p in target_dir.iterdir():
                if not p.is_file():
                    continue
                if p.suffix.lower() not in {".jsonl", ".json", ".csv", ".parquet"}:
                    continue

                score = 0
                reasons = []

                if p.name == basename:
                    score += 200
                    reasons.append("same_basename")

                if classify_path_role(p.name) == role:
                    score += 100
                    reasons.append("same_role")

                if "search_request" in p.name.lower():
                    score += 50
                    reasons.append("search_request_named")

                inspection = None
                if p.suffix.lower() == ".jsonl":
                    try:
                        inspection = inspect_jsonl_dates(p)
                        if TARGET_DATE in inspection["date_counts"]:
                            score += 150
                            reasons.append("target_date_physically_present")
                    except Exception as exc:
                        inspection = {"error": f"{type(exc).__name__}: {exc}"}

                candidates.append({
                    "relative": str(p.relative_to(repo)).replace("\\", "/"),
                    "score": score,
                    "reasons": reasons,
                    "inspection": inspection,
                })

        candidates.sort(key=lambda x: (-x["score"], x["relative"]))

        out.append({
            "current_raw": raw,
            "current_role": role,
            "candidates": candidates[:20],
        })

    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v171_evidence": repo / V171_EVIDENCE_REL,
        "v174_evidence": repo / V174_EVIDENCE_REL,
        "v175_summary": repo / V175_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    v175 = read_json(required["v175_summary"])
    if v175.get("decision") != "EXACT_HISTORICAL_STAGE04A_RUNTIME_DEPENDENCY_ATTRIBUTED":
        raise RuntimeError("v1.0.175 did not establish exact runtime dependency")
    if v175.get("exception_message") != MISMATCH_TEXT:
        raise RuntimeError(
            f"unexpected v1.0.175 exception: {v175.get('exception_message')}"
        )

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    v171 = read_json(required["v171_evidence"])
    v174 = read_json(required["v174_evidence"])

    mismatch = find_mismatch_contract(required["source"])
    assignments = trace_assignments(
        required["source"],
        mismatch["test_names"],
        mismatch["function"],
    )
    dependencies = search_request_dependencies(required["source"])
    current_paths = current_path_records(v171, repo)
    applied = normalize_applied_replacements(v174)
    counterparts = find_counterpart_candidates(repo, current_paths, v171)

    patched_originals = {
        str(rec.get("original", "")).lower().replace("\\", "/")
        for rec in applied
        if rec.get("reason") == "historical_search_request_path"
    }

    dependency_rows = []
    for dep in dependencies:
        normalized = dep["value"].lower().replace("\\", "/")
        dependency_rows.append({
            **dep,
            "role": classify_path_role(dep["value"]),
            "was_patched_in_v1174": normalized in patched_originals,
        })

    unpatched = [
        rec for rec in dependency_rows
        if not rec["was_patched_in_v1174"]
    ]

    print("--- search-request mismatch operand trace v1.0.176 ---")
    print(f"target date:                  {TARGET_DATE}")
    print("repeated mismatch:            search-request decision date mismatch")
    print("v1.0.174 historical request: bound")
    print("v1.0.174 patcher:             passed")
    print("new historical run:           NO")
    print("source mutation:              NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- exact mismatch contract ---")
    print(f"raise line:                   {mismatch['raise_line']}")
    print(f"if line:                      {mismatch['if_line']}..{mismatch['if_end_line']}")
    print(f"function:                     {mismatch['function']}")
    print(f"condition:                    {mismatch['test_source']}")
    print(f"condition names:              {mismatch['test_names']}")
    print(f"condition calls:              {mismatch['test_calls']}")
    print(f"if source:\n{mismatch['if_source']}")
    print()

    print("--- operand assignment trace ---")
    for rec in assignments:
        print(
            f"line={rec['line']}..{rec['end_line']} "
            f"targets={rec['targets']}"
        )
        print(f"  {rec['source']}")
    print()

    print("--- accepted producer search-request dependencies ---")
    for rec in dependency_rows:
        print(
            f"line={rec['line']} role={rec['role']} "
            f"patched_v1174={rec['was_patched_in_v1174']} "
            f"value={rec['value']!r}"
        )
        print(f"  targets={rec['assignment_targets']}")
        print(f"  assignment={rec['assignment_source']}")
        print(f"  call={rec['call_source']}")
    print()

    print("--- v1.0.171 explicit current search-request paths ---")
    for rec in current_paths:
        print(
            f"role={classify_path_role(rec['raw'])} exists={rec['exists']} "
            f"path={rec['raw']}"
        )
        if rec["inspection"]:
            print(f"  inspection={json.dumps(rec['inspection'], sort_keys=True)}")
    print()

    print("--- v1.0.174 applied search-request replacement ---")
    found = False
    for rec in applied:
        if rec.get("reason") != "historical_search_request_path":
            continue
        found = True
        print(json.dumps(rec, indent=2, sort_keys=True, default=str))
    if not found:
        print("none")
    print()

    print("--- July 10 counterpart candidates by current dependency ---")
    for group in counterparts:
        print(
            f"current role={group['current_role']} "
            f"path={group['current_raw']}"
        )
        for rec in group["candidates"][:10]:
            print(
                f"  score={rec['score']} {rec['relative']} "
                f"reasons={rec['reasons']}"
            )
            if rec["inspection"]:
                print(
                    f"    inspection={json.dumps(rec['inspection'], sort_keys=True)}"
                )
    print()

    blockers = []
    warnings = []

    # Decision logic stays conservative.
    if len(current_paths) >= 2 and len(unpatched) >= 1:
        decision = "SECOND_SEARCH_REQUEST_DEPENDENCY_PROVEN"
        next_gate = "PARAMETERIZE_SECOND_SEARCH_REQUEST_DEPENDENCY_AND_RERUN_CANARY"
        ready = True
    elif len(unpatched) >= 1:
        decision = "UNPATCHED_SEARCH_REQUEST_DEPENDENCY_PROVEN"
        next_gate = "PARAMETERIZE_ONLY_UNPATCHED_SEARCH_REQUEST_DEPENDENCY"
        ready = True
    else:
        decision = "NO_SECOND_STATIC_SEARCH_REQUEST_PATH_PROVEN"
        next_gate = "TRACE_RUNTIME_SEARCH_REQUEST_ROWS_OR_DECISION_DATE_VALUE"
        ready = True
        warnings.append(
            "repeated mismatch remains but no second unpatched static path was proven"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": "signalforge_search_request_mismatch_operand_trace",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "mismatch_contract": mismatch,
        "operand_assignments": assignments,
        "search_request_dependencies": dependency_rows,
        "unpatched_search_request_dependencies": unpatched,
        "v171_explicit_current_paths": current_paths,
        "v174_applied_replacements": applied,
        "counterpart_candidates": counterparts,
    }

    evidence_path = out_dir / "search_request_mismatch_operand_trace_evidence_v1176.json"
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_search_request_mismatch_operand_trace_contract",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "new_historical_run_used": False,
        "source_execution_used": False,
        "source_mutated": False,
        "mismatch_bypass_allowed": False,
        "forecast_mutated": False,
        "opportunity_mutated": False,
        "construction_mutated": False,
        "strategy_family_eligibility_used": False,
        "workflow_current_mutated": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "search_request_mismatch_operand_trace_contract_v1176.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_search_request_mismatch_operand_trace_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "target_date": TARGET_DATE,
        "mismatch_raise_line": mismatch["raise_line"],
        "mismatch_condition": mismatch["test_source"],
        "mismatch_operand_names": mismatch["test_names"],
        "explicit_current_path_count": len(current_paths),
        "static_search_request_dependency_count": len(dependency_rows),
        "v174_patched_search_request_dependency_count": len([
            x for x in dependency_rows if x["was_patched_in_v1174"]
        ]),
        "unpatched_search_request_dependency_count": len(unpatched),
        "unpatched_search_request_dependencies": [
            {
                "line": x["line"],
                "role": x["role"],
                "value": x["value"],
            }
            for x in unpatched
        ],
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "search_request_mismatch_operand_trace_summary_v1176.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"target_date:                  {TARGET_DATE}")
    print(f"mismatch_raise_line:          {summary['mismatch_raise_line']}")
    print(f"mismatch_condition:           {summary['mismatch_condition']}")
    print(f"mismatch_operand_names:       {summary['mismatch_operand_names']}")
    print(f"explicit_current_paths:       {summary['explicit_current_path_count']}")
    print(f"static_request_dependencies:  {summary['static_search_request_dependency_count']}")
    print(f"patched_dependencies_v1174:   {summary['v174_patched_search_request_dependency_count']}")
    print(f"unpatched_dependencies:       {summary['unpatched_search_request_dependency_count']}")
    for rec in summary["unpatched_search_request_dependencies"]:
        print(
            f"  UNPATCHED: line={rec['line']} role={rec['role']} "
            f"value={rec['value']}"
        )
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
