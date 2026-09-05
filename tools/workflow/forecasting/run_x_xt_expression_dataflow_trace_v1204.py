
from __future__ import annotations

import argparse
import ast
import collections
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.204"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V1203_EVIDENCE_REL = Path(
    "artifacts/current_run/04_x_xt_helper_binding_trace_v1203/"
    "x_xt_helper_binding_trace_evidence_v1203.json"
)
V1203_SUMMARY_REL = Path(
    "artifacts/current_run/04_x_xt_helper_binding_trace_v1203/"
    "x_xt_helper_binding_trace_summary_v1203.json"
)
V1200_EVIDENCE_REL = Path(
    "artifacts/current_run/04_exact_reader_schema_trace_v1200/"
    "exact_reader_schema_trace_evidence_v1200.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_x_xt_expression_dataflow_trace_v1204"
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


def build_parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    return parents


def enclosing(node: ast.AST, parents: dict[ast.AST, ast.AST], kinds):
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, kinds):
            return cur
    return None


def assigned_names(target: ast.AST) -> list[str]:
    out = []
    for node in ast.walk(target):
        if isinstance(node, ast.Name):
            out.append(node.id)
    return out


def function_map(tree: ast.Module) -> dict[str, ast.AST]:
    return {
        n.name: n
        for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def call_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        parts = [node.func.attr]
        cur = node.func.value
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        return ".".join(reversed(parts))
    return None


def const_index(node: ast.AST) -> int | str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, str)):
        return node.value
    return None


def local_assignments(fn: ast.AST) -> dict[str, list[ast.AST]]:
    out = collections.defaultdict(list)

    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                for name in assigned_names(tgt):
                    out[name].append(node)
        elif isinstance(node, ast.AnnAssign):
            for name in assigned_names(node.target):
                out[name].append(node)
        elif isinstance(node, ast.For):
            for name in assigned_names(node.target):
                out[name].append(node)

    for name in out:
        out[name].sort(key=lambda n: getattr(n, "lineno", -1))
    return out


def rhs_of(node: ast.AST) -> ast.AST | None:
    if isinstance(node, ast.Assign):
        return node.value
    if isinstance(node, ast.AnnAssign):
        return node.value
    if isinstance(node, ast.For):
        return node.iter
    return None


def latest_prior_assignment(
    assignments: dict[str, list[ast.AST]],
    name: str,
    line: int | None,
) -> ast.AST | None:
    candidates = []
    for node in assignments.get(name, []):
        nline = getattr(node, "lineno", None)
        if line is None or nline is None or nline <= line:
            candidates.append(node)
    return candidates[-1] if candidates else None


def expr_slice(
    source: str,
    expr: ast.AST,
    fn: ast.AST,
    fmap: dict[str, ast.AST],
    assignments: dict[str, list[ast.AST]],
    seen_names: set[str] | None = None,
    depth: int = 0,
) -> dict[str, Any]:
    if seen_names is None:
        seen_names = set()

    rec = {
        "depth": depth,
        "type": type(expr).__name__,
        "source": node_source(source, expr),
        "children": [],
        "concrete_bindings": [],
        "external_boundaries": [],
    }

    # Concrete row/key/index leaf.
    if isinstance(expr, ast.Subscript):
        base = node_source(source, expr.value)
        idx = const_index(expr.slice)
        rec["concrete_bindings"].append({
            "kind": "subscript",
            "base": base,
            "position": idx if isinstance(idx, int) else None,
            "key": idx if isinstance(idx, str) else None,
            "source": rec["source"],
        })
        # Still trace base expression in case it aliases a row object.
        rec["children"].append(
            expr_slice(
                source, expr.value, fn, fmap, assignments,
                seen_names=set(seen_names), depth=depth + 1
            )
        )
        return rec

    # Alias resolution.
    if isinstance(expr, ast.Name):
        name = expr.id
        if name in seen_names:
            rec["external_boundaries"].append({
                "kind": "alias_cycle",
                "name": name,
            })
            return rec

        prior = latest_prior_assignment(
            assignments,
            name,
            getattr(expr, "lineno", None),
        )
        if prior is None:
            rec["external_boundaries"].append({
                "kind": "unbound_local_or_argument",
                "name": name,
            })
            return rec

        rhs = rhs_of(prior)
        rec["alias_assignment"] = {
            "line": getattr(prior, "lineno", None),
            "source": node_source(source, prior),
        }

        if rhs is not None:
            rec["children"].append(
                expr_slice(
                    source, rhs, fn, fmap, assignments,
                    seen_names=seen_names | {name},
                    depth=depth + 1,
                )
            )
        return rec

    # Calls: trace receiver + args for method/builtin transforms.
    if isinstance(expr, ast.Call):
        cname = call_name(expr)
        rec["callee"] = cname

        # Concrete dict.get("key") leaf.
        if (
            isinstance(expr.func, ast.Attribute)
            and expr.func.attr == "get"
            and expr.args
            and isinstance(expr.args[0], ast.Constant)
            and isinstance(expr.args[0].value, str)
        ):
            rec["concrete_bindings"].append({
                "kind": "mapping_get",
                "base": node_source(source, expr.func.value),
                "position": None,
                "key": expr.args[0].value,
                "source": rec["source"],
            })

        # Trace method receiver.
        if isinstance(expr.func, ast.Attribute):
            rec["children"].append(
                expr_slice(
                    source, expr.func.value, fn, fmap, assignments,
                    seen_names=set(seen_names), depth=depth + 1,
                )
            )

        # Trace all arguments.
        for arg in expr.args:
            rec["children"].append(
                expr_slice(
                    source, arg, fn, fmap, assignments,
                    seen_names=set(seen_names), depth=depth + 1,
                )
            )

        for kw in expr.keywords:
            if kw.value is not None:
                rec["children"].append(
                    expr_slice(
                        source, kw.value, fn, fmap, assignments,
                        seen_names=set(seen_names), depth=depth + 1,
                    )
                )

        # Mark module-level helper but do not recursively descend here; v1203
        # already tested one helper layer. We only want same-function flow now.
        if isinstance(expr.func, ast.Name) and expr.func.id in fmap:
            rec["external_boundaries"].append({
                "kind": "module_helper_call",
                "callee": expr.func.id,
            })
        else:
            rec["external_boundaries"].append({
                "kind": "builtin_method_or_external_call",
                "callee": cname,
            })
        return rec

    # Comprehensions/generators.
    if isinstance(expr, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        rec["children"].append(
            expr_slice(
                source, expr.elt, fn, fmap, assignments,
                seen_names=set(seen_names), depth=depth + 1,
            )
        )
        for gen in expr.generators:
            rec["children"].append(
                expr_slice(
                    source, gen.iter, fn, fmap, assignments,
                    seen_names=set(seen_names), depth=depth + 1,
                )
            )
            for cond in gen.ifs:
                rec["children"].append(
                    expr_slice(
                        source, cond, fn, fmap, assignments,
                        seen_names=set(seen_names), depth=depth + 1,
                    )
                )
        return rec

    if isinstance(expr, ast.DictComp):
        for child in (expr.key, expr.value):
            rec["children"].append(
                expr_slice(
                    source, child, fn, fmap, assignments,
                    seen_names=set(seen_names), depth=depth + 1,
                )
            )
        for gen in expr.generators:
            rec["children"].append(
                expr_slice(
                    source, gen.iter, fn, fmap, assignments,
                    seen_names=set(seen_names), depth=depth + 1,
                )
            )
        return rec

    # Lambda body.
    if isinstance(expr, ast.Lambda):
        rec["children"].append(
            expr_slice(
                source, expr.body, fn, fmap, assignments,
                seen_names=set(seen_names), depth=depth + 1,
            )
        )
        return rec

    # Generic expression descent for IfExp/BinOp/BoolOp/Compare/UnaryOp/
    # Attribute/Tuple/List/JoinedStr/etc.
    for child in ast.iter_child_nodes(expr):
        if isinstance(child, (ast.Load, ast.Store, ast.Del, ast.operator, ast.unaryop, ast.boolop, ast.cmpop)):
            continue
        rec["children"].append(
            expr_slice(
                source, child, fn, fmap, assignments,
                seen_names=set(seen_names), depth=depth + 1,
            )
        )

    return rec


def collect_leaves(slice_rec: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    concrete = []
    boundaries = []

    def walk(node: Any, path: list[str]):
        if not isinstance(node, dict):
            return

        for binding in node.get("concrete_bindings", []):
            b = dict(binding)
            b["dataflow_path"] = list(path) + [str(node.get("source"))]
            concrete.append(b)

        for boundary in node.get("external_boundaries", []):
            b = dict(boundary)
            b["dataflow_path"] = list(path) + [str(node.get("source"))]
            boundaries.append(b)

        for child in node.get("children", []):
            walk(child, path + [str(node.get("source"))])

    walk(slice_rec, [])
    return {
        "concrete": concrete,
        "boundaries": boundaries,
    }


def exact_target_assignments(
    source: str,
    tree: ast.Module,
    target: str,
) -> list[dict[str, Any]]:
    parents = build_parent_map(tree)
    fmap = function_map(tree)
    rows = []

    for name_node in ast.walk(tree):
        if not (
            isinstance(name_node, ast.Name)
            and isinstance(name_node.ctx, ast.Store)
            and name_node.id == target
        ):
            continue

        fn = enclosing(
            name_node,
            parents,
            (ast.FunctionDef, ast.AsyncFunctionDef),
        )
        assignment = enclosing(
            name_node,
            parents,
            (ast.Assign, ast.AnnAssign),
        )
        if fn is None or assignment is None:
            continue

        rhs = rhs_of(assignment)
        if rhs is None:
            continue

        assigns = local_assignments(fn)
        sliced = expr_slice(
            source,
            rhs,
            fn,
            fmap,
            assigns,
            seen_names={target},
            depth=0,
        )
        leaves = collect_leaves(sliced)

        rows.append({
            "target": target,
            "function": fn.name,
            "line": getattr(assignment, "lineno", None),
            "assignment_source": node_source(source, assignment),
            "rhs_source": node_source(source, rhs),
            "expression_slice": sliced,
            "concrete_leaves": leaves["concrete"],
            "external_boundaries": leaves["boundaries"],
        })

    # stable unique
    seen = set()
    out = []
    for rec in rows:
        key = (
            rec["target"],
            rec["function"],
            rec["line"],
            rec["assignment_source"],
        )
        if key not in seen:
            seen.add(key)
            out.append(rec)
    return out


def summarize_binding(records: list[dict[str, Any]]) -> dict[str, Any]:
    concrete = [
        leaf
        for rec in records
        for leaf in rec["concrete_leaves"]
    ]
    boundaries = [
        leaf
        for rec in records
        for leaf in rec["external_boundaries"]
    ]

    positions = sorted({
        x["position"]
        for x in concrete
        if isinstance(x.get("position"), int)
    })
    keys = sorted({
        x["key"]
        for x in concrete
        if isinstance(x.get("key"), str)
    })

    bases = sorted({
        str(x.get("base"))
        for x in concrete
        if x.get("base")
    })

    boundary_kinds = collections.Counter(
        x.get("kind") for x in boundaries
    )
    boundary_callees = collections.Counter(
        x.get("callee") for x in boundaries
        if x.get("callee")
    )

    return {
        "concrete_leaf_count": len(concrete),
        "positions": positions,
        "keys": keys,
        "bases": bases,
        "concrete_leaves": concrete,
        "external_boundary_count": len(boundaries),
        "external_boundary_kinds": dict(boundary_kinds),
        "external_boundary_callees": dict(boundary_callees),
        "external_boundaries": boundaries,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v1203_evidence": repo / V1203_EVIDENCE_REL,
        "v1203_summary": repo / V1203_SUMMARY_REL,
        "v1200_evidence": repo / V1200_EVIDENCE_REL,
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

    s1203 = read_json(required["v1203_summary"])
    if s1203.get("decision") != "X_XT_ONE_HELPER_BINDING_BLOCKED":
        raise RuntimeError("v1.0.203 is not in expected blocked state")

    if s1203.get("x_second_helper_count") != 0 or s1203.get("xt_second_helper_count") != 0:
        raise RuntimeError(
            "v1.0.203 unexpectedly found second-helper bindings; "
            "this dataflow trace is not the correct next gate"
        )

    source = required["source"].read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(source, filename=str(required["source"]))

    target_records = {}
    target_summaries = {}

    print("--- x/xt same-function expression dataflow trace v1.0.204 ---")
    print("v1.0.203 helper result:        BLOCKED WITHOUT SECOND HELPER")
    print("trace scope:                   SAME FUNCTION ONLY")
    print("compound expressions:         EXPANDED")
    print("method/builtin args:           EXPANDED")
    print("comprehensions/generators:    EXPANDED")
    print("module helper recursion:       NO")
    print("full file scans:               NO")
    print()

    for target in sorted(TARGETS):
        records = exact_target_assignments(source, tree, target)
        summary = summarize_binding(records)
        target_records[target] = records
        target_summaries[target] = summary

        print(f"--- {target} exact assignment(s) ---")
        for rec in records:
            print(
                f"{rec['function']}:{rec['line']} "
                f"{rec['assignment_source']}"
            )
            print(f"RHS: {rec['rhs_source']}")
            print(
                "concrete leaves: "
                + json.dumps(
                    rec["concrete_leaves"],
                    indent=2,
                    sort_keys=True,
                    default=str,
                )
            )
            print(
                "external boundaries: "
                + json.dumps(
                    rec["external_boundaries"],
                    indent=2,
                    sort_keys=True,
                    default=str,
                )
            )
        print()

        print(
            f"{target} positions={summary['positions']} "
            f"keys={summary['keys']} "
            f"bases={summary['bases']}"
        )
        print(
            f"{target} external callees="
            f"{summary['external_boundary_callees']}"
        )
        print()

    blockers = []
    warnings = []

    for target in sorted(TARGETS):
        summary = target_summaries[target]

        if not summary["concrete_leaves"]:
            blockers.append(
                f"{target}_same_function_dataflow_has_no_concrete_raw_leaf"
            )

        if (
            len(summary["positions"]) > 1
            and not summary["keys"]
        ):
            warnings.append(
                f"{target}_has_multiple_raw_positions_requires_reader_context"
            )

        if (
            len(summary["keys"]) > 1
            and not summary["positions"]
        ):
            warnings.append(
                f"{target}_has_multiple_raw_keys_requires_expression_selection"
            )

    ready = not blockers

    if ready:
        decision = "X_XT_SAME_FUNCTION_DATAFLOW_TO_RAW_INPUTS_PROVEN"
        next_gate = "RECONCILE_X_XT_RAW_LEAF_TO_LOADER_HEADERS_AND_DERIVE_CALENDAR"
    else:
        decision = "X_XT_SAME_FUNCTION_DATAFLOW_BLOCKED"
        # Report the exact external boundary rather than another generic helper
        # audit.
        next_gate = "TRACE_ONLY_REPORTED_EXTERNAL_CALL_BOUNDARY_FOR_X_XT"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": "signalforge_x_xt_expression_dataflow_trace_evidence",
        "runtime_version": VERSION,
        "target_records": target_records,
        "target_summaries": target_summaries,
        "scope": "same_function_backward_expression_slice",
        "module_helper_recursion_used": False,
        "full_file_scan_used": False,
    }
    evidence_path = out_dir / "x_xt_expression_dataflow_trace_evidence_v1204.json"
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": "signalforge_x_xt_expression_dataflow_trace_contract",
        "runtime_version": VERSION,
        "blocked_authority": "v1.0.203",
        "same_function_expression_expansion_required": True,
        "module_helper_recursive_trace_allowed": False,
        "concrete_raw_leaf_required_per_target": True,
        "full_file_scan_allowed": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "x_xt_expression_dataflow_trace_contract_v1204.json"
    write_json(contract_path, contract)

    summary = {
        "artifact_type": "signalforge_x_xt_expression_dataflow_trace_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "x_positions": target_summaries["x"]["positions"],
        "x_keys": target_summaries["x"]["keys"],
        "x_bases": target_summaries["x"]["bases"],
        "x_concrete_leaf_count": target_summaries["x"]["concrete_leaf_count"],
        "x_external_boundary_callees": target_summaries["x"]["external_boundary_callees"],
        "xt_positions": target_summaries["xt"]["positions"],
        "xt_keys": target_summaries["xt"]["keys"],
        "xt_bases": target_summaries["xt"]["bases"],
        "xt_concrete_leaf_count": target_summaries["xt"]["concrete_leaf_count"],
        "xt_external_boundary_callees": target_summaries["xt"]["external_boundary_callees"],
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }
    summary_path = out_dir / "x_xt_expression_dataflow_trace_summary_v1204.json"
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"x_positions:                  {summary['x_positions']}")
    print(f"x_keys:                       {summary['x_keys']}")
    print(f"x_bases:                      {summary['x_bases']}")
    print(f"x_concrete_leaf_count:        {summary['x_concrete_leaf_count']}")
    print(f"x_external_callees:           {summary['x_external_boundary_callees']}")
    print(f"xt_positions:                 {summary['xt_positions']}")
    print(f"xt_keys:                      {summary['xt_keys']}")
    print(f"xt_bases:                     {summary['xt_bases']}")
    print(f"xt_concrete_leaf_count:       {summary['xt_concrete_leaf_count']}")
    print(f"xt_external_callees:          {summary['xt_external_boundary_callees']}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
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
