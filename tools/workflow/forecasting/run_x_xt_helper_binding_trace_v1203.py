
from __future__ import annotations

import argparse
import ast
import collections
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.203"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V1202_EVIDENCE_REL = Path(
    "artifacts/current_run/04_exact_x_xt_positional_binding_trace_v1202/"
    "exact_x_xt_positional_binding_trace_evidence_v1202.json"
)
V1202_SUMMARY_REL = Path(
    "artifacts/current_run/04_exact_x_xt_positional_binding_trace_v1202/"
    "exact_x_xt_positional_binding_trace_summary_v1202.json"
)
V1200_EVIDENCE_REL = Path(
    "artifacts/current_run/04_exact_reader_schema_trace_v1200/"
    "exact_reader_schema_trace_evidence_v1200.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_x_xt_helper_binding_trace_v1203"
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


def call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        parts = [call.func.attr]
        value = call.func.value
        while isinstance(value, ast.Attribute):
            parts.append(value.attr)
            value = value.value
        if isinstance(value, ast.Name):
            parts.append(value.id)
        return ".".join(reversed(parts))
    return None


def function_map(tree: ast.Module) -> dict[str, ast.AST]:
    return {
        n.name: n
        for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def build_parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    return parents


def enclosing(
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
    kinds,
) -> ast.AST | None:
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, kinds):
            return cur
    return None


def assigned_names(target: ast.AST) -> list[tuple[str, tuple[int, ...]]]:
    out = []

    def walk(node: ast.AST, path: tuple[int, ...]):
        if isinstance(node, ast.Name):
            out.append((node.id, path))
        elif isinstance(node, (ast.Tuple, ast.List)):
            for idx, elt in enumerate(node.elts):
                walk(elt, path + (idx,))
        elif isinstance(node, ast.Starred):
            walk(node.value, path + (-1,))

    walk(target, ())
    return out


def constant_index(node: ast.AST) -> int | str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, str)):
        return node.value
    return None


def assignment_for_name(
    fn: ast.AST,
    name: str,
    before_line: int | None = None,
) -> list[ast.AST]:
    rows = []
    for node in ast.walk(fn):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        line = getattr(node, "lineno", None)
        if before_line is not None and line is not None and line > before_line:
            continue

        if isinstance(node, ast.Assign):
            targets = node.targets
        else:
            targets = [node.target]

        for tgt in targets:
            if any(n == name for n, _ in assigned_names(tgt)):
                rows.append(node)
                break

    rows.sort(key=lambda x: getattr(x, "lineno", -1))
    return rows


def rhs_of_assignment(node: ast.AST) -> ast.AST | None:
    if isinstance(node, ast.Assign):
        return node.value
    if isinstance(node, ast.AnnAssign):
        return node.value
    return None


def trace_expr(
    source: str,
    expr: ast.AST,
    fn: ast.AST,
    fmap: dict[str, ast.AST],
    depth: int = 0,
) -> dict[str, Any]:
    rec = {
        "depth": depth,
        "expr_type": type(expr).__name__,
        "expr_source": node_source(source, expr),
        "binding_type": None,
        "base": None,
        "position": None,
        "key": None,
        "callee": None,
        "alias_chain": [],
        "helper": None,
        "stops_at_second_helper": False,
    }

    if isinstance(expr, ast.Subscript):
        rec["binding_type"] = "subscript"
        rec["base"] = node_source(source, expr.value)
        idx = constant_index(expr.slice)
        if isinstance(idx, int):
            rec["position"] = idx
        elif isinstance(idx, str):
            rec["key"] = idx
        return rec

    if isinstance(expr, ast.Call):
        cname = call_name(expr)
        rec["callee"] = cname

        if (
            isinstance(expr.func, ast.Attribute)
            and expr.func.attr == "get"
            and expr.args
            and isinstance(expr.args[0], ast.Constant)
            and isinstance(expr.args[0].value, str)
        ):
            rec["binding_type"] = "mapping_get"
            rec["base"] = node_source(source, expr.func.value)
            rec["key"] = expr.args[0].value
            return rec

        rec["binding_type"] = "helper_call"

        # Only trace a direct module-level helper one layer deeper.
        helper_name = None
        if isinstance(expr.func, ast.Name):
            helper_name = expr.func.id

        helper = fmap.get(helper_name) if helper_name else None
        if helper is None:
            return rec

        rec["helper"] = trace_helper_returns(
            source,
            helper,
            fmap,
            depth=depth + 1,
        )
        return rec

    if isinstance(expr, ast.Name):
        rec["binding_type"] = "name_alias"
        rec["base"] = expr.id

        assigns = assignment_for_name(
            fn,
            expr.id,
            before_line=getattr(expr, "lineno", None),
        )
        if assigns:
            latest = assigns[-1]
            rhs = rhs_of_assignment(latest)
            rec["alias_chain"].append({
                "name": expr.id,
                "line": getattr(latest, "lineno", None),
                "assignment_source": node_source(source, latest),
            })
            if rhs is not None:
                rec["alias_resolution"] = trace_expr(
                    source,
                    rhs,
                    fn,
                    fmap,
                    depth=depth,
                )
        return rec

    if isinstance(expr, (ast.Tuple, ast.List)):
        rec["binding_type"] = "literal_sequence"
        rec["elements"] = [
            trace_expr(source, elt, fn, fmap, depth=depth)
            for elt in expr.elts
        ]
        return rec

    rec["binding_type"] = type(expr).__name__
    return rec


def trace_helper_returns(
    source: str,
    helper: ast.AST,
    fmap: dict[str, ast.AST],
    depth: int,
) -> dict[str, Any]:
    rows = []
    nested_helper_calls = []

    for node in ast.walk(helper):
        if isinstance(node, ast.Return):
            if node.value is None:
                rows.append({
                    "line": getattr(node, "lineno", None),
                    "return_source": node_source(source, node),
                    "value": None,
                })
                continue

            traced = trace_expr(
                source,
                node.value,
                helper,
                fmap,
                depth=depth,
            )
            rows.append({
                "line": getattr(node, "lineno", None),
                "return_source": node_source(source, node),
                "value": traced,
            })

        if isinstance(node, ast.Call):
            cname = call_name(node)
            if isinstance(node.func, ast.Name) and node.func.id in fmap:
                nested_helper_calls.append({
                    "line": getattr(node, "lineno", None),
                    "callee": cname,
                    "source": node_source(source, node),
                })

    return {
        "helper_name": getattr(helper, "name", None),
        "helper_line": getattr(helper, "lineno", None),
        "arguments": [
            arg.arg
            for arg in getattr(helper.args, "args", [])
        ],
        "return_count": len(rows),
        "returns": rows,
        "nested_module_helper_calls": nested_helper_calls,
    }


def target_assignment_records(
    source: str,
    tree: ast.Module,
    target: str,
) -> list[dict[str, Any]]:
    parents = build_parent_map(tree)
    fmap = function_map(tree)
    rows = []

    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Store)
            and node.id == target
        ):
            continue

        fn = enclosing(
            node,
            parents,
            (ast.FunctionDef, ast.AsyncFunctionDef),
        )
        assignment = enclosing(
            node,
            parents,
            (ast.Assign, ast.AnnAssign),
        )
        if fn is None or assignment is None:
            continue

        if isinstance(assignment, ast.Assign):
            rhs = assignment.value
            path = ()
            for tgt in assignment.targets:
                for name, p in assigned_names(tgt):
                    if name == target:
                        path = p
                        break
        else:
            rhs = assignment.value
            path = ()

        trace = trace_expr(
            source,
            rhs,
            fn,
            fmap,
            depth=0,
        )

        rows.append({
            "target": target,
            "function": fn.name,
            "line": getattr(assignment, "lineno", None),
            "assignment_source": node_source(source, assignment),
            "target_path": list(path),
            "rhs_trace": trace,
        })

    # dedupe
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


def flatten_leaf_bindings(
    target: str,
    trace: dict[str, Any],
) -> list[dict[str, Any]]:
    leaves = []

    def walk(node: Any, provenance: list[str]):
        if not isinstance(node, dict):
            return

        btype = node.get("binding_type")
        src = node.get("expr_source")

        if btype in {"subscript", "mapping_get"}:
            leaves.append({
                "target": target,
                "binding_type": btype,
                "base": node.get("base"),
                "position": node.get("position"),
                "key": node.get("key"),
                "expr_source": src,
                "provenance": provenance,
            })
            return

        if btype == "name_alias":
            nested = node.get("alias_resolution")
            if nested:
                walk(
                    nested,
                    provenance + [
                        f"alias:{node.get('base')}"
                    ],
                )
            return

        if btype == "helper_call":
            helper = node.get("helper")
            if not isinstance(helper, dict):
                return
            hname = helper.get("helper_name")

            for ret in helper.get("returns", []):
                value = ret.get("value")
                if not isinstance(value, dict):
                    continue

                # If helper returns a literal tuple/list, retain each direct
                # element as evidence; target-path interpretation happens later.
                if value.get("binding_type") == "literal_sequence":
                    for idx, element in enumerate(value.get("elements", [])):
                        walk(
                            element,
                            provenance + [
                                f"helper:{hname}",
                                f"return_element:{idx}",
                            ],
                        )
                elif value.get("binding_type") == "helper_call":
                    # One level deeper is our hard boundary.
                    leaves.append({
                        "target": target,
                        "binding_type": "second_helper_call",
                        "base": None,
                        "position": None,
                        "key": None,
                        "expr_source": value.get("expr_source"),
                        "callee": value.get("callee"),
                        "provenance": provenance + [
                            f"helper:{hname}"
                        ],
                    })
                else:
                    walk(
                        value,
                        provenance + [
                            f"helper:{hname}"
                        ],
                    )
            return

        if btype == "literal_sequence":
            for idx, element in enumerate(node.get("elements", [])):
                walk(
                    element,
                    provenance + [
                        f"sequence_element:{idx}"
                    ],
                )

    walk(trace, [])
    return leaves


def resolve_direct_binding(
    assignments: list[dict[str, Any]],
) -> dict[str, Any]:
    leaves = []

    for assignment in assignments:
        target = assignment["target"]
        target_path = assignment.get("target_path") or []
        rhs_trace = assignment["rhs_trace"]

        # If target is tuple-unpacked from a helper call, and the helper returns
        # a literal tuple/list, select only the matching return element.
        if (
            target_path
            and rhs_trace.get("binding_type") == "helper_call"
            and isinstance(rhs_trace.get("helper"), dict)
        ):
            helper = rhs_trace["helper"]

            for ret in helper.get("returns", []):
                value = ret.get("value")
                if (
                    isinstance(value, dict)
                    and value.get("binding_type") == "literal_sequence"
                    and len(target_path) == 1
                ):
                    idx = target_path[0]
                    elements = value.get("elements", [])
                    if isinstance(idx, int) and 0 <= idx < len(elements):
                        leaves.extend(
                            flatten_leaf_bindings(
                                target,
                                elements[idx],
                            )
                        )
                        continue

        leaves.extend(
            flatten_leaf_bindings(
                target,
                rhs_trace,
            )
        )

    concrete = [
        x for x in leaves
        if x["binding_type"] in {"subscript", "mapping_get"}
    ]
    second_helpers = [
        x for x in leaves
        if x["binding_type"] == "second_helper_call"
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

    return {
        "leaves": leaves,
        "concrete_leaves": concrete,
        "second_helper_leaves": second_helpers,
        "positions": positions,
        "keys": keys,
        "unique_position": (
            positions[0]
            if len(positions) == 1 and not keys
            else None
        ),
        "unique_key": (
            keys[0]
            if len(keys) == 1 and not positions
            else None
        ),
    }


def headers_at_position(
    header_records: list[dict[str, Any]],
    position: int | None,
) -> dict[str, Any]:
    if position is None:
        return {
            "resolved": False,
            "position": None,
            "raw_header_counts": {},
            "missing_position_files": len(header_records),
        }

    counts = collections.Counter()
    missing = 0

    for rec in header_records:
        header = rec.get("header") or []
        if position >= len(header):
            missing += 1
            continue
        counts[header[position]] += 1

    return {
        "resolved": True,
        "position": position,
        "raw_header_counts": dict(counts),
        "missing_position_files": missing,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v1202_evidence": repo / V1202_EVIDENCE_REL,
        "v1202_summary": repo / V1202_SUMMARY_REL,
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

    s1202 = read_json(required["v1202_summary"])
    if (
        s1202.get("decision")
        != "EXACT_X_XT_POSITIONAL_BINDING_BLOCKED"
    ):
        raise RuntimeError("v1.0.202 is not in expected blocked state")

    if s1202.get("target_store_count") != 2:
        raise RuntimeError(
            f"v1.0.202 target stores changed: "
            f"{s1202.get('target_store_count')} != 2"
        )

    ev1200 = read_json(required["v1200_evidence"])
    header_records = ev1200.get("header_records") or []
    if len(header_records) != 54:
        raise RuntimeError(
            f"v1.0.200 header record count changed: "
            f"{len(header_records)} != 54"
        )

    source = required["source"].read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(source, filename=str(required["source"]))

    assignments = {}
    resolutions = {}
    mapped_headers = {}

    print("--- x/xt helper binding trace v1.0.203 ---")
    print("v1.0.202 positional block:    ACCEPTED NARROW BLOCK")
    print("target stores:                2")
    print("helper trace depth:           EXACTLY ONE")
    print("full file scans:              NO")
    print("chain materialization:        NO")
    print()

    for target in sorted(TARGETS):
        recs = target_assignment_records(
            source,
            tree,
            target,
        )
        assignments[target] = recs
        resolutions[target] = resolve_direct_binding(recs)
        mapped_headers[target] = headers_at_position(
            header_records,
            resolutions[target]["unique_position"],
        )

        print(f"--- {target} assignment/helper trace ---")
        for rec in recs:
            print(
                f"{rec['function']}:{rec['line']} "
                f"{rec['assignment_source']}"
            )
            print(
                json.dumps(
                    rec["rhs_trace"],
                    indent=2,
                    sort_keys=True,
                    default=str,
                )
            )

        print(
            f"{target} concrete positions: "
            f"{resolutions[target]['positions']}"
        )
        print(
            f"{target} concrete keys: "
            f"{resolutions[target]['keys']}"
        )
        print(
            f"{target} second-helper leaves: "
            f"{len(resolutions[target]['second_helper_leaves'])}"
        )
        print(
            f"{target} raw headers @ unique position: "
            f"{mapped_headers[target]['raw_header_counts']}"
        )
        print()

    blockers = []
    warnings = []

    for target in sorted(TARGETS):
        res = resolutions[target]

        if (
            res["unique_position"] is None
            and res["unique_key"] is None
        ):
            if res["second_helper_leaves"]:
                blockers.append(
                    f"{target}_binding_requires_second_helper_trace"
                )
            else:
                blockers.append(
                    f"{target}_binding_not_resolved_after_one_helper"
                )

        if (
            res["unique_position"] is not None
            and mapped_headers[target]["missing_position_files"] != 0
        ):
            blockers.append(
                f"{target}_resolved_position_missing_in_"
                f"{mapped_headers[target]['missing_position_files']}_headers"
            )

    x_pos = resolutions["x"]["unique_position"]
    xt_pos = resolutions["xt"]["unique_position"]
    if (
        x_pos is not None
        and xt_pos is not None
        and x_pos == xt_pos
    ):
        blockers.append("x_and_xt_resolve_to_same_position")

    x_key = resolutions["x"]["unique_key"]
    xt_key = resolutions["xt"]["unique_key"]
    if (
        x_key is not None
        and xt_key is not None
        and x_key == xt_key
    ):
        blockers.append("x_and_xt_resolve_to_same_key")

    ready = not blockers

    if ready:
        decision = "X_XT_ONE_HELPER_BINDING_PROVEN"
        next_gate = "DERIVE_CALENDAR_FROM_PROVEN_X_XT_BINDING"
    else:
        decision = "X_XT_ONE_HELPER_BINDING_BLOCKED"
        if any("second_helper" in b for b in blockers):
            next_gate = "TRACE_ONLY_IDENTIFIED_SECOND_HELPER_FOR_X_XT"
        else:
            next_gate = "RECONCILE_ONLY_X_XT_HELPER_RETURN_BINDING"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": "signalforge_x_xt_helper_binding_trace_evidence",
        "runtime_version": VERSION,
        "target_assignments": assignments,
        "target_resolutions": resolutions,
        "raw_headers_at_resolved_positions": mapped_headers,
        "helper_trace_depth": 1,
        "full_file_scan_used": False,
        "chain_materialization_used": False,
    }
    evidence_path = out_dir / "x_xt_helper_binding_trace_evidence_v1203.json"
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": "signalforge_x_xt_helper_binding_trace_contract",
        "runtime_version": VERSION,
        "blocked_authority": "v1.0.202",
        "helper_trace_depth_allowed": 1,
        "broad_recursive_source_trace_allowed": False,
        "positional_or_key_binding_must_be_physically_proven": True,
        "full_file_scan_allowed": False,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "x_xt_helper_binding_trace_contract_v1203.json"
    write_json(contract_path, contract)

    summary = {
        "artifact_type": "signalforge_x_xt_helper_binding_trace_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "x_positions": resolutions["x"]["positions"],
        "x_keys": resolutions["x"]["keys"],
        "x_unique_position": resolutions["x"]["unique_position"],
        "x_unique_key": resolutions["x"]["unique_key"],
        "x_second_helper_count": len(
            resolutions["x"]["second_helper_leaves"]
        ),
        "x_raw_header_counts": mapped_headers["x"][
            "raw_header_counts"
        ],
        "xt_positions": resolutions["xt"]["positions"],
        "xt_keys": resolutions["xt"]["keys"],
        "xt_unique_position": resolutions["xt"]["unique_position"],
        "xt_unique_key": resolutions["xt"]["unique_key"],
        "xt_second_helper_count": len(
            resolutions["xt"]["second_helper_leaves"]
        ),
        "xt_raw_header_counts": mapped_headers["xt"][
            "raw_header_counts"
        ],
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }
    summary_path = out_dir / "x_xt_helper_binding_trace_summary_v1203.json"
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"x_positions:                  {summary['x_positions']}")
    print(f"x_keys:                       {summary['x_keys']}")
    print(f"x_unique_position:            {summary['x_unique_position']}")
    print(f"x_unique_key:                 {summary['x_unique_key']}")
    print(f"x_second_helper_count:        {summary['x_second_helper_count']}")
    print(f"x_raw_header_counts:          {summary['x_raw_header_counts']}")
    print(f"xt_positions:                 {summary['xt_positions']}")
    print(f"xt_keys:                      {summary['xt_keys']}")
    print(f"xt_unique_position:           {summary['xt_unique_position']}")
    print(f"xt_unique_key:                {summary['xt_unique_key']}")
    print(f"xt_second_helper_count:       {summary['xt_second_helper_count']}")
    print(f"xt_raw_header_counts:         {summary['xt_raw_header_counts']}")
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
