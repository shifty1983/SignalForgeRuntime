
from __future__ import annotations

import argparse
import ast
import json
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.249"

V1248_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_fast_completed_proxy_contract_v1248/"
    "v148_fast_completed_proxy_contract_evidence_v1248.json"
)
V1248_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_fast_completed_proxy_contract_v1248/"
    "v148_fast_completed_proxy_contract_summary_v1248.json"
)
CORE_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_multi_target.py"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_completed_proxy_exact_consumer_trace_v1249"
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


def seg(source: str, node: ast.AST | None) -> str:
    if node is None:
        return ""
    try:
        return ast.get_source_segment(source, node) or ast.unparse(node)
    except Exception:
        return ""


def build_parent_map(root: ast.AST) -> dict[ast.AST, ast.AST]:
    parents = {}
    for node in ast.walk(root):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    return parents


def smallest_containing_function(
    tree: ast.AST,
    line: int,
) -> ast.FunctionDef | None:
    matches = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        end = getattr(node, "end_lineno", node.lineno)
        if node.lineno <= line <= end:
            matches.append(node)

    if not matches:
        return None

    matches.sort(
        key=lambda n: (
            getattr(n, "end_lineno", n.lineno) - n.lineno,
            n.lineno,
        )
    )
    return matches[0]


def name_loads(
    fn: ast.FunctionDef,
    name: str,
    after_line: int,
) -> list[ast.Name]:
    out = []
    for node in ast.walk(fn):
        if (
            isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Load)
            and node.id == name
            and node.lineno > after_line
        ):
            out.append(node)
    out.sort(key=lambda n: (n.lineno, n.col_offset))
    return out


def full_expression(
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
) -> ast.AST:
    """
    Walk upward through expression nodes so a Name use like rows[-1].regime
    is reported as the full meaningful expression, not merely the Name parent.
    """
    current = node

    while True:
        p = parents.get(current)

        if p is None:
            return current

        if isinstance(
            p,
            (
                ast.Attribute,
                ast.Subscript,
                ast.Call,
                ast.BinOp,
                ast.BoolOp,
                ast.Compare,
                ast.UnaryOp,
                ast.IfExp,
                ast.List,
                ast.Tuple,
                ast.Set,
                ast.Dict,
                ast.FormattedValue,
            ),
        ):
            current = p
            continue

        return current


def classify_use(
    name_node: ast.Name,
    parents: dict[ast.AST, ast.AST],
    source: str,
) -> dict[str, Any]:
    p = parents.get(name_node)
    expr = full_expression(name_node, parents)
    expr_text = seg(source, expr)

    rec = {
        "line": name_node.lineno,
        "column": name_node.col_offset,
        "direct_parent_type": type(p).__name__ if p else None,
        "direct_parent_source": seg(source, p),
        "full_expression": expr_text,
        "classification": None,
        "required_operations": [],
        "index_expression": None,
        "post_index_attributes": [],
    }

    # passed into _summarize(...)
    if isinstance(p, ast.Call):
        if (
            isinstance(p.func, ast.Attribute)
            and p.func.attr == "_summarize"
            and name_node in p.args
        ):
            rec["classification"] = "summary_consumer"
            rec["required_operations"] = ["summary_token"]
            return rec

    # direct subscript rows[...]
    if isinstance(p, ast.Subscript) and p.value is name_node:
        rec["classification"] = "subscript_consumer"
        rec["required_operations"] = ["__getitem__"]
        rec["index_expression"] = seg(source, p.slice)

        current: ast.AST = p
        attrs = []
        while True:
            up = parents.get(current)
            if isinstance(up, ast.Attribute) and up.value is current:
                attrs.append(up.attr)
                current = up
                continue
            break

        rec["post_index_attributes"] = attrs
        return rec

    # bool / not
    if isinstance(p, ast.UnaryOp) and isinstance(p.op, ast.Not):
        rec["classification"] = "truthiness_consumer"
        rec["required_operations"] = ["__bool__"]
        return rec

    # len(rows)
    if isinstance(p, ast.Call):
        if (
            isinstance(p.func, ast.Name)
            and p.func.id == "len"
            and name_node in p.args
        ):
            rec["classification"] = "length_consumer"
            rec["required_operations"] = ["__len__"]
            return rec

    # x in rows or rows == something etc.
    if isinstance(p, ast.Compare):
        rec["classification"] = "comparison_consumer"
        rec["required_operations"] = ["comparison_contract"]
        return rec

    # for x in rows
    if isinstance(p, ast.For) and p.iter is name_node:
        rec["classification"] = "iteration_consumer"
        rec["required_operations"] = ["__iter__"]
        return rec

    # rows.attr
    if isinstance(p, ast.Attribute) and p.value is name_node:
        rec["classification"] = "attribute_consumer"
        rec["required_operations"] = [f"attribute:{p.attr}"]
        return rec

    # f(rows) generic
    if isinstance(p, ast.Call) and name_node in p.args:
        fname = seg(source, p.func)
        rec["classification"] = "generic_call_consumer"
        rec["required_operations"] = [f"call:{fname}"]
        return rec

    # Assignment / tuple packing / expression shape.
    rec["classification"] = "exact_source_expression"
    rec["required_operations"] = [
        f"expression:{expr_text}"
    ]
    return rec


def inspect_completed_assignments(
    source: str,
    tree: ast.AST,
) -> list[dict[str, Any]]:
    parents = build_parent_map(tree)
    records = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        if not (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "_completed"
        ):
            continue

        fn = smallest_containing_function(
            tree,
            node.lineno,
        )

        if fn is None:
            continue

        # Find assignment target by walking ancestors.
        assigned_names = []
        current: ast.AST = node

        for _ in range(6):
            p = parents.get(current)
            if p is None:
                break

            if isinstance(p, ast.Assign):
                for target in p.targets:
                    if isinstance(target, ast.Name):
                        assigned_names.append(target.id)
                break

            if isinstance(p, ast.AnnAssign):
                if isinstance(p.target, ast.Name):
                    assigned_names.append(p.target.id)
                break

            if isinstance(
                p,
                (
                    ast.Expr,
                    ast.Return,
                    ast.If,
                    ast.For,
                    ast.While,
                    ast.Call,
                ),
            ):
                break

            current = p

        uses_by_name = {}

        for name in assigned_names:
            uses = [
                classify_use(
                    name_node,
                    parents,
                    source,
                )
                for name_node in name_loads(
                    fn,
                    name,
                    node.lineno,
                )
            ]
            uses_by_name[name] = uses

        records.append({
            "completed_call_line": node.lineno,
            "completed_call_source": seg(source, node),
            "function": fn.name,
            "function_line": fn.lineno,
            "function_end_line": getattr(fn, "end_lineno", fn.lineno),
            "assigned_names": assigned_names,
            "uses_by_name": uses_by_name,
            "function_source": seg(source, fn),
        })

    records.sort(
        key=lambda r: r["completed_call_line"]
    )
    return records


def derive_minimal_contract(
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    required = {"summary_token"}
    non_summary = []

    for rec in records:
        for name, uses in rec["uses_by_name"].items():
            for use in uses:
                if use["classification"] == "summary_consumer":
                    continue

                required.update(
                    use["required_operations"]
                )
                non_summary.append({
                    "completed_call_line": rec["completed_call_line"],
                    "function": rec["function"],
                    "name": name,
                    **use,
                })

    bounded = all(
        op in {
            "summary_token",
            "__getitem__",
            "__len__",
            "__bool__",
        }
        for op in required
    )

    index_expressions = sorted({
        rec["index_expression"]
        for rec in non_summary
        if rec["classification"] == "subscript_consumer"
        and rec["index_expression"] is not None
    })

    indexed_attrs = sorted({
        attr
        for rec in non_summary
        for attr in rec.get("post_index_attributes") or []
    })

    only_fixed_indexing = (
        bool(index_expressions)
        and all(
            expr in {"0", "-1"}
            or expr.lstrip("-").isdigit()
            for expr in index_expressions
        )
    )

    return {
        "required_operations": sorted(required),
        "non_summary_consumers": non_summary,
        "bounded_minimal_proxy_contract": bounded,
        "index_expressions": index_expressions,
        "indexed_row_attributes": indexed_attrs,
        "only_fixed_integer_indexing": only_fixed_indexing,
        "proxy_design": {
            "state": [
                "store reference",
                "kind",
                "key",
                "as_of",
                "stop = bisect_left(_target_keys[(kind,key)], as_of)",
            ],
            "__getitem__": (
                "translate integer index against eligible prefix [0:stop] "
                "and return the exact underlying HistoryRow without copying"
            ),
            "__len__": "return stop if required",
            "__bool__": "return stop > 0 if required",
            "summary_token": (
                "patched _summarize detects proxy and uses the proven corrected "
                "rolling summary state instead of materializing rows[:stop]"
            ),
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1248_evidence": repo / V1248_EVIDENCE_REL,
        "v1248_summary": repo / V1248_SUMMARY_REL,
        "core": repo / CORE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    wf = read_json(
        required["workflow"]
    )

    if (
        wf.get("active_next_stage_id")
        != "04j_structure_valuation"
    ):
        raise RuntimeError(
            "workflow/current active stage is not 04j"
        )

    free_gib = (
        shutil.disk_usage(repo).free
        / (1024 ** 3)
    )

    if (
        free_gib - DISK_RESERVE_GIB
        < DISK_FLOOR_GIB
    ):
        raise RuntimeError(
            "disk safety floor failed"
        )

    s1248 = read_json(
        required["v1248_summary"]
    )
    ev1248 = read_json(
        required["v1248_evidence"]
    )

    if (
        s1248.get("decision")
        != "V148_MINIMAL_COMPLETED_PROXY_CONTRACT_BLOCKED"
    ):
        raise RuntimeError(
            "v1.0.248 is not in expected exact-consumer trace state"
        )

    if (
        s1248.get("unsafe_consumer_count")
        != 3
    ):
        raise RuntimeError(
            f"expected three unsafe consumers; "
            f"found {s1248.get('unsafe_consumer_count')}"
        )

    print(
        "--- v1.4.8 completed-proxy exact consumer trace v1.0.249 ---"
    )
    print(
        "Forecast replay:              NO"
    )
    print(
        "history read:                 NO"
    )
    print(
        "model load:                   NO"
    )
    print(
        "source mutation:              NO"
    )
    print(
        "v1248 unsafe consumers:       3"
    )
    print()

    source = required["core"].read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(source)

    records = inspect_completed_assignments(
        source,
        tree,
    )

    print(
        "--- exact _completed assignment consumers ---"
    )

    for rec in records:
        print(
            f"line={rec['completed_call_line']} "
            f"function={rec['function']} "
            f"assigned={rec['assigned_names']}"
        )
        print(
            f"  completed: {rec['completed_call_source']}"
        )

        for name, uses in rec["uses_by_name"].items():
            for use in uses:
                print(
                    f"  {name} line={use['line']} "
                    f"class={use['classification']} "
                    f"required={use['required_operations']} "
                    f"expr={use['full_expression']}"
                )

                if use["index_expression"] is not None:
                    print(
                        f"    index={use['index_expression']} "
                        f"attrs={use['post_index_attributes']}"
                    )
        print()

    contract = derive_minimal_contract(
        records
    )

    print(
        "--- exact minimal proxy contract ---"
    )
    print(
        json.dumps(
            contract,
            indent=2,
            sort_keys=True,
            default=str,
        )
    )
    print()

    blockers = []
    warnings = []

    if (
        len(
            contract["non_summary_consumers"]
        )
        != 3
    ):
        warnings.append(
            "exact AST trace did not reproduce exactly three non-summary "
            f"uses; found {len(contract['non_summary_consumers'])}"
        )

    if not contract[
        "bounded_minimal_proxy_contract"
    ]:
        blockers.append(
            "proxy_contract_still_contains_unbounded_operation:"
            + ",".join(
                contract[
                    "required_operations"
                ]
            )
        )

    if (
        "__getitem__"
        in contract["required_operations"]
        and not contract[
            "only_fixed_integer_indexing"
        ]
    ):
        blockers.append(
            "getitem_requires_nonfixed_or_slice_indexing:"
            + ",".join(
                contract[
                    "index_expressions"
                ]
            )
        )

    ready = not blockers

    if ready:
        decision = (
            "V148_EXACT_MINIMAL_COMPLETED_PROXY_CONTRACT_PROVEN"
        )
        next_gate = (
            "BUILD_JULY10_FAST_HISTORY_FORECAST_CANARY_WITH_EXACT_PROXY"
        )
    else:
        decision = (
            "V148_EXACT_MINIMAL_COMPLETED_PROXY_CONTRACT_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_EXACT_UNBOUNDED_PROXY_OPERATION"
        )

    out_dir = (
        repo
        / OUT_DIR_REL
    )
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_completed_proxy_exact_consumer_trace_evidence"
        ),
        "runtime_version": VERSION,
        "v1248_required_operations": (
            s1248.get(
                "required_operations"
            )
        ),
        "completed_assignment_records": records,
        "minimal_proxy_contract": contract,
        "forecast_replay_used": False,
        "history_data_read_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_completed_proxy_exact_consumer_trace_evidence_v1249.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_completed_proxy_exact_consumer_trace_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "non_summary_consumer_count": len(
            contract[
                "non_summary_consumers"
            ]
        ),
        "required_operations": (
            contract[
                "required_operations"
            ]
        ),
        "index_expressions": (
            contract[
                "index_expressions"
            ]
        ),
        "indexed_row_attributes": (
            contract[
                "indexed_row_attributes"
            ]
        ),
        "only_fixed_integer_indexing": (
            contract[
                "only_fixed_integer_indexing"
            ]
        ),
        "bounded_minimal_proxy_contract": (
            contract[
                "bounded_minimal_proxy_contract"
            ]
        ),
        "full_history_materialization_authorized": False,
        "warning_count": len(
            warnings
        ),
        "warnings": warnings,
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(
            evidence_path
        ),
    }

    summary_path = (
        out_dir
        / "v148_completed_proxy_exact_consumer_trace_summary_v1249.json"
    )
    write_json(
        summary_path,
        summary,
    )

    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     "
        f"{ready}"
    )
    print(
        f"decision:                     "
        f"{decision}"
    )
    print(
        f"non_summary_consumers:        "
        f"{len(contract['non_summary_consumers'])}"
    )
    print(
        f"required_operations:          "
        f"{contract['required_operations']}"
    )
    print(
        f"index_expressions:            "
        f"{contract['index_expressions']}"
    )
    print(
        f"indexed_row_attributes:       "
        f"{contract['indexed_row_attributes']}"
    )
    print(
        f"fixed_integer_indexing_only:  "
        f"{contract['only_fixed_integer_indexing']}"
    )
    print(
        f"bounded_proxy_contract:       "
        f"{contract['bounded_minimal_proxy_contract']}"
    )
    print(
        "Forecast replay used:         False"
    )
    print(
        "history read used:            False"
    )
    print(
        "full_history_authorized:      False"
    )
    print(
        f"warning_count:                "
        f"{len(warnings)}"
    )
    for warning in warnings:
        print(
            f"  WARNING: {warning}"
        )
    print(
        f"blocker_count:                "
        f"{len(blockers)}"
    )
    for blocker in blockers:
        print(
            f"  BLOCKER: {blocker}"
        )
    print(
        f"next_gate:                    "
        f"{next_gate}"
    )
    print(
        f"evidence:                     "
        f"{evidence_path}"
    )
    print(
        f"summary:                      "
        f"{summary_path}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
