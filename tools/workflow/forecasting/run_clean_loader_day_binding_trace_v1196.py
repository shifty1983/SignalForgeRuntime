
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.196"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V190_EVIDENCE_REL = Path(
    "artifacts/current_run/04_stage04a_chain_loader_extraction_trace_v1190/"
    "stage04a_chain_loader_extraction_trace_evidence_v1190.json"
)
V190_SUMMARY_REL = Path(
    "artifacts/current_run/04_stage04a_chain_loader_extraction_trace_v1190/"
    "stage04a_chain_loader_extraction_summary_v1190.json"
)
V192_SUMMARY_REL = Path(
    "artifacts/current_run/04_standalone_chain_loader_parity_pilot_v1192/"
    "standalone_chain_loader_parity_pilot_summary_v1192.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_clean_loader_day_binding_trace_v1196"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def node_source(source: str, node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        return ast.get_source_segment(source, node) or ast.unparse(node)
    except Exception:
        return None


def parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    out = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            out[child] = parent
    return out


def enclosing(node: ast.AST, parents: dict[ast.AST, ast.AST], kinds) -> ast.AST | None:
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, kinds):
            return cur
    return None


def function_map(tree: ast.Module) -> dict[str, ast.AST]:
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def string_keys(node: ast.AST) -> list[dict[str, Any]]:
    out = []

    for sub in ast.walk(node):
        # dict["field"]
        if isinstance(sub, ast.Subscript):
            sl = sub.slice
            if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                out.append({
                    "kind": "subscript",
                    "value": sl.value,
                    "line": getattr(sl, "lineno", None),
                })

        # dict.get("field"), df.get("field")
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
            if sub.func.attr == "get" and sub.args:
                a0 = sub.args[0]
                if isinstance(a0, ast.Constant) and isinstance(a0.value, str):
                    out.append({
                        "kind": "get",
                        "value": a0.value,
                        "line": getattr(a0, "lineno", None),
                    })

    # stable unique
    seen = set()
    rows = []
    for rec in out:
        key = (rec["kind"], rec["value"], rec["line"])
        if key not in seen:
            seen.add(key)
            rows.append(rec)
    return rows


def names_loaded(node: ast.AST) -> list[str]:
    return sorted({
        sub.id
        for sub in ast.walk(node)
        if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load)
    })


def day_references(
    source: str,
    tree: ast.Module,
    merge_closure: set[str],
) -> list[dict[str, Any]]:
    parents = parent_map(tree)
    funcs = function_map(tree)
    rows = []

    for fn_name in sorted(merge_closure):
        fn = funcs.get(fn_name)
        if fn is None:
            continue

        for node in ast.walk(fn):
            if not (
                isinstance(node, ast.Name)
                and isinstance(node.ctx, ast.Load)
                and node.id == "DAY"
            ):
                continue

            stmt = enclosing(node, parents, ast.stmt)
            compare = enclosing(node, parents, ast.Compare)
            call = enclosing(node, parents, ast.Call)
            subscript = enclosing(node, parents, ast.Subscript)

            local_container = stmt or compare or call or node

            rows.append({
                "function": fn_name,
                "day_line": getattr(node, "lineno", None),
                "day_col": getattr(node, "col_offset", None),
                "statement_type": type(stmt).__name__ if stmt else None,
                "statement_line": getattr(stmt, "lineno", None) if stmt else None,
                "statement_end_line": getattr(stmt, "end_lineno", None) if stmt else None,
                "statement_source": node_source(source, stmt),
                "compare_source": node_source(source, compare),
                "call_source": node_source(source, call),
                "subscript_source": node_source(source, subscript),
                "string_keys_in_statement": string_keys(local_container),
                "loaded_names_in_statement": names_loaded(local_container),
            })

    return rows


def direct_day_call_dependencies(
    source: str,
    tree: ast.Module,
    day_refs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    funcs = function_map(tree)
    out = []

    by_fn = {}
    for rec in day_refs:
        by_fn.setdefault(rec["function"], []).append(rec)

    for fn_name in sorted(by_fn):
        fn = funcs.get(fn_name)
        if fn is None:
            continue

        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue

            contains_day = any(
                isinstance(sub, ast.Name) and sub.id == "DAY"
                for sub in ast.walk(node)
            )
            if not contains_day:
                continue

            callee = None
            if isinstance(node.func, ast.Name):
                callee = node.func.id
            elif isinstance(node.func, ast.Attribute):
                callee = node.func.attr

            out.append({
                "function": fn_name,
                "line": getattr(node, "lineno", None),
                "callee": callee,
                "call_source": node_source(source, node),
                "string_keys": string_keys(node),
                "loaded_names": names_loaded(node),
            })

    return out


def module_day_assignment(source: str, tree: ast.Module) -> list[dict[str, Any]]:
    out = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
            value = node.value
        else:
            continue

        for target in targets:
            if isinstance(target, ast.Name) and target.id == "DAY":
                out.append({
                    "line": getattr(node, "lineno", None),
                    "source": node_source(source, node),
                    "value_source": node_source(source, value),
                    "literal_value": (
                        value.value
                        if isinstance(value, ast.Constant)
                        else None
                    ),
                })
    return out


def candidate_date_keys(day_refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts = {}

    for rec in day_refs:
        for keyrec in rec.get("string_keys_in_statement", []):
            key = keyrec["value"]
            norm = re.sub(r"[^a-z0-9]+", "_", key.lower()).strip("_")

            # Do not assume one alias. Rank anything with temporal semantics,
            # while excluding option expiration coordinates.
            score = 0
            reasons = []

            if any(tok in norm for tok in (
                "date", "day", "time", "timestamp", "asof", "as_of",
                "quote", "trade", "snapshot", "observation"
            )):
                score += 3
                reasons.append("temporal_name")

            if any(tok in norm for tok in ("expiry", "expiration")):
                score -= 10
                reasons.append("expiration_exclusion")

            entry = counts.setdefault(key, {
                "key": key,
                "count": 0,
                "score": 0,
                "reasons": set(),
                "functions": set(),
                "lines": [],
            })
            entry["count"] += 1
            entry["score"] = max(entry["score"], score)
            entry["reasons"].update(reasons)
            entry["functions"].add(rec["function"])
            entry["lines"].append(keyrec.get("line"))

    rows = []
    for entry in counts.values():
        rows.append({
            "key": entry["key"],
            "count": entry["count"],
            "score": entry["score"],
            "reasons": sorted(entry["reasons"]),
            "functions": sorted(entry["functions"]),
            "lines": sorted(x for x in entry["lines"] if x is not None),
        })

    rows.sort(key=lambda x: (-x["score"], -x["count"], x["key"]))
    return rows


def classify_binding(
    day_refs: list[dict[str, Any]],
    day_calls: list[dict[str, Any]],
    candidate_keys: list[dict[str, Any]],
) -> dict[str, Any]:
    direct_filter_refs = []
    path_refs = []
    function_arg_refs = []

    for rec in day_refs:
        blob = "\n".join(
            str(rec.get(k) or "")
            for k in (
                "statement_source",
                "compare_source",
                "call_source",
                "subscript_source",
            )
        ).lower()

        if any(tok in blob for tok in (
            "== day",
            "day ==",
            ".eq(day",
            "isin",
            "filter",
            "where",
            "query",
        )):
            direct_filter_refs.append(rec)

        if any(tok in blob for tok in (
            "path",
            "glob",
            "rglob",
            "filename",
            "file",
            "partition",
        )):
            path_refs.append(rec)

    for rec in day_calls:
        src = (rec.get("call_source") or "").lower()
        if "day" in src:
            function_arg_refs.append(rec)

    viable_keys = [
        x for x in candidate_keys
        if x["score"] > 0
    ]

    if viable_keys:
        recommended = (
            "DERIVE_CALENDAR_FROM_EXACT_DAY_BOUND_SOURCE_FIELD_OR_HELPER"
        )
    elif function_arg_refs:
        recommended = (
            "TRACE_DAY_ARGUMENT_INTO_EXACT_LOADER_HELPER_AND_DERIVE_CALENDAR_THERE"
        )
    elif path_refs:
        recommended = (
            "DERIVE_CALENDAR_FROM_EXACT_DAY_BOUND_PATH_OR_PARTITION_SOURCE"
        )
    else:
        recommended = (
            "TRACE_ONE_LEVEL_DEEPER_FROM_DAY_CONSUMER_BEFORE_CALENDAR_BUILD"
        )

    return {
        "day_reference_count": len(day_refs),
        "direct_filter_reference_count": len(direct_filter_refs),
        "path_reference_count": len(path_refs),
        "day_call_reference_count": len(function_arg_refs),
        "candidate_date_keys": viable_keys,
        "recommended_next_gate": recommended,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v190_evidence": repo / V190_EVIDENCE_REL,
        "v190_summary": repo / V190_SUMMARY_REL,
        "v192_summary": repo / V192_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    v190_summary = read_json(required["v190_summary"])
    if (
        v190_summary.get("decision")
        != "ACCEPTED_STAGE04A_CHAIN_LOADER_EXTRACTION_SLICE_PROVEN"
    ):
        raise RuntimeError("v1.0.190 clean loader slice is not proven")

    v192 = read_json(required["v192_summary"])
    if (
        v192.get("decision")
        != "DATE_PARAMETERIZED_STANDALONE_CHAIN_LOADER_PARITY_PILOT_PROVEN"
    ):
        raise RuntimeError("v1.0.192 standalone historical loader is not proven")

    v190 = read_json(required["v190_evidence"])
    merge_closure = set(v190.get("merge_symbol_closure") or [])

    if len(merge_closure) != 9:
        raise RuntimeError(
            f"v1.0.190 merge closure changed: {len(merge_closure)} != 9"
        )

    source = required["source"].read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(source, filename=str(required["source"]))

    day_assignment = module_day_assignment(source, tree)
    refs = day_references(source, tree, merge_closure)
    calls = direct_day_call_dependencies(source, tree, refs)
    keys = candidate_date_keys(refs)
    classification = classify_binding(refs, calls, keys)

    blockers = []
    warnings = []

    if len(day_assignment) != 1:
        blockers.append(
            f"expected_exactly_one_module_DAY_assignment_found_{len(day_assignment)}"
        )

    if not refs:
        blockers.append("no_DAY_reference_found_inside_proven_merge_closure")

    ready = not blockers

    decision = (
        "CLEAN_LOADER_DAY_BINDING_TRACED"
        if ready
        else "CLEAN_LOADER_DAY_BINDING_TRACE_BLOCKED"
    )

    next_gate = (
        classification["recommended_next_gate"]
        if ready
        else "RECONCILE_ONLY_MISSING_DAY_BINDING_EVIDENCE"
    )

    print("--- clean loader DAY binding trace v1.0.196 ---")
    print("clean merge slice:             PROVEN v1.0.190")
    print("standalone historical loader: PROVEN v1.0.192")
    print("new chain run:                 NO")
    print("calendar parser guessing:      STOPPED")
    print("accepted source mutation:      NO")
    print()

    print("--- DAY assignment ---")
    for rec in day_assignment:
        print(
            f"line {rec['line']}: "
            f"{rec['source']}"
        )
    print()

    print("--- DAY references inside proven 9-function merge closure ---")
    for i, rec in enumerate(refs, 1):
        print(
            f"{i}. function={rec['function']} "
            f"line={rec['day_line']} "
            f"statement={rec['statement_type']}"
        )
        print(f"   statement: {rec['statement_source']}")
        if rec["compare_source"]:
            print(f"   compare:   {rec['compare_source']}")
        if rec["call_source"]:
            print(f"   call:      {rec['call_source']}")
        if rec["string_keys_in_statement"]:
            print(
                "   string keys: "
                + str([
                    x["value"]
                    for x in rec["string_keys_in_statement"]
                ])
            )
    print()

    print("--- calls that consume DAY ---")
    for rec in calls:
        print(
            f"{rec['function']}:{rec['line']} "
            f"callee={rec['callee']} "
            f"call={rec['call_source']}"
        )
    print()

    print("--- candidate physical date keys near DAY use ---")
    for rec in keys:
        print(
            f"{rec['key']}: score={rec['score']} "
            f"count={rec['count']} "
            f"functions={rec['functions']} "
            f"reasons={rec['reasons']}"
        )
    print()

    print("--- binding classification ---")
    print(
        f"DAY references:                "
        f"{classification['day_reference_count']}"
    )
    print(
        f"direct filter refs:            "
        f"{classification['direct_filter_reference_count']}"
    )
    print(
        f"path refs:                     "
        f"{classification['path_reference_count']}"
    )
    print(
        f"DAY call refs:                 "
        f"{classification['day_call_reference_count']}"
    )
    print(
        f"candidate date keys:           "
        f"{[x['key'] for x in classification['candidate_date_keys']]}"
    )
    print()

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": "signalforge_clean_loader_day_binding_trace_evidence",
        "runtime_version": VERSION,
        "accepted_source": SOURCE_REL.as_posix(),
        "merge_symbol_closure": sorted(merge_closure),
        "module_DAY_assignment": day_assignment,
        "DAY_references": refs,
        "DAY_consuming_calls": calls,
        "candidate_date_keys": keys,
        "classification": classification,
        "new_chain_run_used": False,
        "calendar_parser_guessing_allowed": False,
    }
    evidence_path = out_dir / "clean_loader_day_binding_trace_evidence_v1196.json"
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": "signalforge_clean_loader_day_binding_trace_contract",
        "runtime_version": VERSION,
        "loader_authority": "v1.0.192",
        "merge_slice_authority": "v1.0.190",
        "separate_calendar_schema_guessing_allowed": False,
        "calendar_must_be_derived_from_exact_loader_DAY_binding": True,
        "accepted_source_mutation_allowed": False,
        "new_chain_run_used": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "clean_loader_day_binding_trace_contract_v1196.json"
    write_json(contract_path, contract)

    summary = {
        "artifact_type": "signalforge_clean_loader_day_binding_trace_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "DAY_assignment_count": len(day_assignment),
        "DAY_reference_count": len(refs),
        "DAY_call_reference_count": len(calls),
        "candidate_date_keys": [
            x["key"]
            for x in classification["candidate_date_keys"]
        ],
        "candidate_date_key_details": classification[
            "candidate_date_keys"
        ],
        "direct_filter_reference_count": classification[
            "direct_filter_reference_count"
        ],
        "path_reference_count": classification[
            "path_reference_count"
        ],
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }
    summary_path = out_dir / "clean_loader_day_binding_trace_summary_v1196.json"
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"DAY_assignment_count:         {len(day_assignment)}")
    print(f"DAY_reference_count:          {len(refs)}")
    print(f"DAY_call_reference_count:     {len(calls)}")
    print(
        "candidate_date_keys:          "
        + str(summary["candidate_date_keys"])
    )
    print(
        "direct_filter_refs:           "
        + str(summary["direct_filter_reference_count"])
    )
    print(
        "path_refs:                    "
        + str(summary["path_reference_count"])
    )
    print(f"warning_count:                {len(warnings)}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"contract:                     {contract_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
