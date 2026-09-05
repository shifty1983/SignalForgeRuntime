
from __future__ import annotations

import argparse
import ast
import collections
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.205"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V1204_EVIDENCE_REL = Path(
    "artifacts/current_run/04_x_xt_expression_dataflow_trace_v1204/"
    "x_xt_expression_dataflow_trace_evidence_v1204.json"
)
V1204_SUMMARY_REL = Path(
    "artifacts/current_run/04_x_xt_expression_dataflow_trace_v1204/"
    "x_xt_expression_dataflow_trace_summary_v1204.json"
)
V190_EVIDENCE_REL = Path(
    "artifacts/current_run/04_stage04a_chain_loader_extraction_trace_v1190/"
    "stage04a_chain_loader_extraction_trace_evidence_v1190.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_x_xt_argument_origin_trace_v1205"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

TARGETS = {"x", "xt"}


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


def function_map(tree: ast.Module) -> dict[str, ast.AST]:
    return {
        n.name: n
        for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        parts = [call.func.attr]
        cur = call.func.value
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        return ".".join(reversed(parts))
    return None


def collect_unresolved_boundaries(node: Any) -> list[dict[str, Any]]:
    rows = []

    def walk(value: Any):
        if isinstance(value, dict):
            for boundary in value.get("external_boundaries", []) or []:
                if isinstance(boundary, dict):
                    rows.append(boundary)
            for child in value.get("children", []) or []:
                walk(child)
            # evidence can contain nested expression_slice objects
            for key, child in value.items():
                if key not in {"external_boundaries", "children"} and isinstance(
                    child, (dict, list)
                ):
                    walk(child)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(node)

    seen = set()
    out = []
    for row in rows:
        key = json.dumps(row, sort_keys=True, default=str)
        if key not in seen:
            seen.add(key)
            out.append(row)
    return out


def exact_target_records(ev1204: dict[str, Any], target: str) -> list[dict[str, Any]]:
    records = (
        ev1204.get("target_records", {}).get(target)
        if isinstance(ev1204.get("target_records"), dict)
        else None
    )
    if not isinstance(records, list):
        return []
    return [x for x in records if isinstance(x, dict)]


def function_arguments(fn: ast.AST) -> list[str]:
    if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return []
    args = []
    args.extend(a.arg for a in fn.args.posonlyargs)
    args.extend(a.arg for a in fn.args.args)
    if fn.args.vararg:
        args.append(fn.args.vararg.arg)
    args.extend(a.arg for a in fn.args.kwonlyargs)
    if fn.args.kwarg:
        args.append(fn.args.kwarg.arg)
    return args


def unresolved_names_from_boundaries(
    boundaries: list[dict[str, Any]],
) -> list[str]:
    names = set()
    for row in boundaries:
        if row.get("kind") == "unbound_local_or_argument":
            name = row.get("name")
            if isinstance(name, str) and name:
                names.add(name)
    return sorted(names)


def call_sites_for_function(
    source: str,
    tree: ast.Module,
    function_name: str,
    closure: set[str],
) -> list[dict[str, Any]]:
    fmap = function_map(tree)
    rows = []

    for caller_name in sorted(closure):
        caller = fmap.get(caller_name)
        if caller is None:
            continue

        for node in ast.walk(caller):
            if not isinstance(node, ast.Call):
                continue

            cname = call_name(node)
            if cname != function_name:
                continue

            rows.append({
                "caller_function": caller_name,
                "line": getattr(node, "lineno", None),
                "call_source": node_source(source, node),
                "positional_args": [
                    node_source(source, arg)
                    for arg in node.args
                ],
                "keyword_args": {
                    kw.arg: node_source(source, kw.value)
                    for kw in node.keywords
                    if kw.arg is not None
                },
            })

    return rows


def bind_call_arguments(
    fn: ast.AST,
    call_site: dict[str, Any],
) -> dict[str, Any]:
    params = function_arguments(fn)
    positional = call_site.get("positional_args") or []
    keywords = call_site.get("keyword_args") or {}

    binding = {}

    for idx, value in enumerate(positional):
        if idx < len(params):
            binding[params[idx]] = {
                "mode": "positional",
                "value_source": value,
            }

    for key, value in keywords.items():
        binding[key] = {
            "mode": "keyword",
            "value_source": value,
        }

    return binding


def assignment_source_records(
    source: str,
    tree: ast.Module,
    function_name: str,
    target_names: set[str],
) -> list[dict[str, Any]]:
    fmap = function_map(tree)
    fn = fmap.get(function_name)
    if fn is None:
        return []

    rows = []
    for node in ast.walk(fn):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue

        targets = node.targets if isinstance(node, ast.Assign) else [node.target]

        names = set()
        for tgt in targets:
            for sub in ast.walk(tgt):
                if isinstance(sub, ast.Name):
                    names.add(sub.id)

        hit = names & target_names
        if hit:
            rows.append({
                "line": getattr(node, "lineno", None),
                "targets": sorted(hit),
                "source": node_source(source, node),
            })

    return sorted(rows, key=lambda x: x["line"] or -1)


def trace_target_argument_origin(
    source: str,
    tree: ast.Module,
    closure: set[str],
    ev1204: dict[str, Any],
    target: str,
) -> dict[str, Any]:
    fmap = function_map(tree)
    records = exact_target_records(ev1204, target)

    out_records = []

    for rec in records:
        function_name = rec.get("function")
        fn = fmap.get(function_name)
        if fn is None:
            continue

        boundaries = collect_unresolved_boundaries(
            rec.get("expression_slice")
        )
        unresolved_names = unresolved_names_from_boundaries(boundaries)
        fn_args = function_arguments(fn)

        argument_names = sorted(
            set(unresolved_names) & set(fn_args)
        )
        local_unresolved_names = sorted(
            set(unresolved_names) - set(fn_args)
        )

        call_sites = call_sites_for_function(
            source,
            tree,
            function_name,
            closure,
        )

        bound_call_sites = []
        for site in call_sites:
            binding = bind_call_arguments(fn, site)
            bound_call_sites.append({
                **site,
                "parameter_binding": binding,
                "target_argument_bindings": {
                    name: binding.get(name)
                    for name in argument_names
                },
            })

        local_assignments = assignment_source_records(
            source,
            tree,
            function_name,
            set(local_unresolved_names),
        )

        out_records.append({
            "target": target,
            "function": function_name,
            "target_assignment_line": rec.get("line"),
            "target_assignment_source": rec.get("assignment_source"),
            "target_rhs_source": rec.get("rhs_source"),
            "unresolved_boundaries": boundaries,
            "unresolved_names": unresolved_names,
            "function_arguments": fn_args,
            "unresolved_argument_names": argument_names,
            "unresolved_local_names": local_unresolved_names,
            "call_sites_inside_clean_closure": bound_call_sites,
            "local_assignment_candidates": local_assignments,
        })

    return {
        "target": target,
        "records": out_records,
    }


def concrete_callsite_origins(target_trace: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []

    for rec in target_trace["records"]:
        for site in rec["call_sites_inside_clean_closure"]:
            for arg_name, binding in site["target_argument_bindings"].items():
                if not binding:
                    continue

                rows.append({
                    "target": target_trace["target"],
                    "callee_function": rec["function"],
                    "caller_function": site["caller_function"],
                    "call_line": site["line"],
                    "call_source": site["call_source"],
                    "parameter": arg_name,
                    "value_source": binding["value_source"],
                    "binding_mode": binding["mode"],
                })

    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v1204_evidence": repo / V1204_EVIDENCE_REL,
        "v1204_summary": repo / V1204_SUMMARY_REL,
        "v190_evidence": repo / V190_EVIDENCE_REL,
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

    s1204 = read_json(required["v1204_summary"])
    if s1204.get("decision") != "X_XT_SAME_FUNCTION_DATAFLOW_BLOCKED":
        raise RuntimeError("v1.0.204 is not in expected blocked state")

    if s1204.get("x_external_boundary_callees") != {"finite": 1, "float": 1}:
        raise RuntimeError(
            "v1.0.204 x external callees changed: "
            f"{s1204.get('x_external_boundary_callees')}"
        )

    if s1204.get("xt_external_boundary_callees") != {}:
        raise RuntimeError(
            "v1.0.204 xt external callees changed: "
            f"{s1204.get('xt_external_boundary_callees')}"
        )

    ev190 = read_json(required["v190_evidence"])
    closure = set(ev190.get("merge_symbol_closure") or [])
    if len(closure) != 9:
        raise RuntimeError(
            f"v1.0.190 merge closure changed: {len(closure)} != 9"
        )

    ev1204 = read_json(required["v1204_evidence"])

    source = required["source"].read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(source, filename=str(required["source"]))

    traces = {}
    origins = {}

    print("--- x/xt argument-origin trace v1.0.205 ---")
    print("v1.0.204 unresolved x calls:  finite, float")
    print("v1.0.204 unresolved xt calls: none")
    print("new file reads:               NO")
    print("chain materialization:        NO")
    print("source scope:                  target function + clean call sites")
    print()

    for target in sorted(TARGETS):
        trace = trace_target_argument_origin(
            source,
            tree,
            closure,
            ev1204,
            target,
        )
        origin = concrete_callsite_origins(trace)
        traces[target] = trace
        origins[target] = origin

        print(f"--- {target} unresolved origin ---")
        for rec in trace["records"]:
            print(
                f"target assignment: "
                f"{rec['function']}:{rec['target_assignment_line']} "
                f"{rec['target_assignment_source']}"
            )
            print(
                f"RHS: {rec['target_rhs_source']}"
            )
            print(
                f"unresolved names: {rec['unresolved_names']}"
            )
            print(
                f"function args: {rec['function_arguments']}"
            )
            print(
                f"unresolved argument names: "
                f"{rec['unresolved_argument_names']}"
            )
            print(
                f"unresolved local names: "
                f"{rec['unresolved_local_names']}"
            )

            for site in rec["call_sites_inside_clean_closure"]:
                print(
                    f"  callsite "
                    f"{site['caller_function']}:{site['line']} "
                    f"{site['call_source']}"
                )
                print(
                    f"    target argument bindings: "
                    f"{site['target_argument_bindings']}"
                )

            for local in rec["local_assignment_candidates"]:
                print(
                    f"  local candidate "
                    f"{local['line']}: {local['source']}"
                )

        print()

    blockers = []
    warnings = []

    for target in sorted(TARGETS):
        all_records = traces[target]["records"]

        if not all_records:
            blockers.append(
                f"{target}_v1204_target_record_not_recovered"
            )
            continue

        any_unresolved_names = any(
            rec["unresolved_names"]
            for rec in all_records
        )

        if not any_unresolved_names:
            blockers.append(
                f"{target}_no_unresolved_name_recorded_in_v1204_tree"
            )

        # Authorization requires either:
        # 1) clean-closure caller binds unresolved function argument, or
        # 2) unresolved same-function local assignment is explicitly identified.
        has_origin = bool(origins[target]) or any(
            rec["local_assignment_candidates"]
            for rec in all_records
        )

        if not has_origin:
            blockers.append(
                f"{target}_unresolved_name_origin_not_bound_to_callsite_or_local_assignment"
            )

    ready = not blockers

    if ready:
        decision = "X_XT_ARGUMENT_OR_LOCAL_ORIGIN_TRACED"
        next_gate = "TRACE_ONLY_IDENTIFIED_X_XT_ORIGIN_EXPRESSIONS_TO_RAW_ROW"
    else:
        decision = "X_XT_ARGUMENT_ORIGIN_TRACE_BLOCKED"
        next_gate = "RECONCILE_ONLY_V1204_UNRESOLVED_NAME_CAPTURE"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": "signalforge_x_xt_argument_origin_trace_evidence",
        "runtime_version": VERSION,
        "clean_merge_closure": sorted(closure),
        "target_traces": traces,
        "callsite_origins": origins,
        "new_file_reads_used": False,
        "chain_materialization_used": False,
    }
    evidence_path = out_dir / "x_xt_argument_origin_trace_evidence_v1205.json"
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": "signalforge_x_xt_argument_origin_trace_contract",
        "runtime_version": VERSION,
        "blocked_authority": "v1.0.204",
        "source_scope": "target function plus clean-closure call sites only",
        "new_file_reads_allowed": False,
        "broad_recursive_source_trace_allowed": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "x_xt_argument_origin_trace_contract_v1205.json"
    write_json(contract_path, contract)

    summary = {
        "artifact_type": "signalforge_x_xt_argument_origin_trace_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "x_unresolved_names": sorted({
            name
            for rec in traces["x"]["records"]
            for name in rec["unresolved_names"]
        }),
        "x_unresolved_argument_names": sorted({
            name
            for rec in traces["x"]["records"]
            for name in rec["unresolved_argument_names"]
        }),
        "x_unresolved_local_names": sorted({
            name
            for rec in traces["x"]["records"]
            for name in rec["unresolved_local_names"]
        }),
        "x_callsite_origin_count": len(origins["x"]),
        "x_callsite_origins": origins["x"],
        "xt_unresolved_names": sorted({
            name
            for rec in traces["xt"]["records"]
            for name in rec["unresolved_names"]
        }),
        "xt_unresolved_argument_names": sorted({
            name
            for rec in traces["xt"]["records"]
            for name in rec["unresolved_argument_names"]
        }),
        "xt_unresolved_local_names": sorted({
            name
            for rec in traces["xt"]["records"]
            for name in rec["unresolved_local_names"]
        }),
        "xt_callsite_origin_count": len(origins["xt"]),
        "xt_callsite_origins": origins["xt"],
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }
    summary_path = out_dir / "x_xt_argument_origin_trace_summary_v1205.json"
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"x_unresolved_names:           {summary['x_unresolved_names']}")
    print(
        f"x_unresolved_argument_names:  "
        f"{summary['x_unresolved_argument_names']}"
    )
    print(
        f"x_unresolved_local_names:     "
        f"{summary['x_unresolved_local_names']}"
    )
    print(
        f"x_callsite_origin_count:      "
        f"{summary['x_callsite_origin_count']}"
    )
    for rec in summary["x_callsite_origins"]:
        print(
            "  X ORIGIN: "
            f"{rec['caller_function']}:{rec['call_line']} "
            f"{rec['parameter']} <- {rec['value_source']}"
        )

    print(f"xt_unresolved_names:          {summary['xt_unresolved_names']}")
    print(
        f"xt_unresolved_argument_names: "
        f"{summary['xt_unresolved_argument_names']}"
    )
    print(
        f"xt_unresolved_local_names:    "
        f"{summary['xt_unresolved_local_names']}"
    )
    print(
        f"xt_callsite_origin_count:     "
        f"{summary['xt_callsite_origin_count']}"
    )
    for rec in summary["xt_callsite_origins"]:
        print(
            "  XT ORIGIN: "
            f"{rec['caller_function']}:{rec['call_line']} "
            f"{rec['parameter']} <- {rec['value_source']}"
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
