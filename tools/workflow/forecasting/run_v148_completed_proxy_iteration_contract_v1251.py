
from __future__ import annotations

import argparse
import ast
import json
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.251"

V1250_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_completed_proxy_contract_reconciliation_v1250/"
    "v148_completed_proxy_contract_reconciliation_summary_v1250.json"
)
CORE_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_multi_target.py"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_completed_proxy_iteration_contract_v1251"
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


def parent_map(root: ast.AST) -> dict[ast.AST, ast.AST]:
    out = {}
    for node in ast.walk(root):
        for child in ast.iter_child_nodes(node):
            out[child] = node
    return out


def containing_function(tree: ast.AST, line: int) -> ast.FunctionDef | None:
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


def find_completed_assignments(
    source: str,
    tree: ast.AST,
) -> list[dict[str, Any]]:
    parents = parent_map(tree)
    records = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        if not (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "_completed"
        ):
            continue

        fn = containing_function(tree, node.lineno)
        if fn is None:
            continue

        assigned = []
        current: ast.AST = node

        for _ in range(8):
            p = parents.get(current)
            if p is None:
                break

            if isinstance(p, ast.Assign):
                for target in p.targets:
                    if isinstance(target, ast.Name):
                        assigned.append(target.id)
                break

            if isinstance(p, ast.AnnAssign):
                if isinstance(p.target, ast.Name):
                    assigned.append(p.target.id)
                break

            current = p

        records.append({
            "line": node.lineno,
            "function": fn.name,
            "function_node": fn,
            "assigned_names": assigned,
            "completed_call": seg(source, node),
        })

    records.sort(key=lambda r: r["line"])
    return records


def classify_name_use(
    node: ast.Name,
    parents: dict[ast.AST, ast.AST],
    source: str,
) -> dict[str, Any]:
    p = parents.get(node)

    rec = {
        "line": node.lineno,
        "name": node.id,
        "classification": None,
        "required_operations": [],
        "parent_type": type(p).__name__ if p else None,
        "parent_source": seg(source, p),
        "index_expression": None,
        "returned_row_attributes": [],
        "iteration_row_value_keys": [],
    }

    # _summarize(rows)
    if isinstance(p, ast.Call):
        if (
            isinstance(p.func, ast.Attribute)
            and p.func.attr == "_summarize"
            and node in p.args
        ):
            rec["classification"] = "summary_consumer"
            rec["required_operations"] = ["summary_token"]
            return rec

    # rows[-1]
    if isinstance(p, ast.Subscript) and p.value is node:
        rec["classification"] = "fixed_index_consumer"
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

        rec["returned_row_attributes"] = attrs
        return rec

    # rows in "x if rows else y"
    if isinstance(p, ast.IfExp) and p.test is node:
        rec["classification"] = "conditional_truthiness_consumer"
        rec["required_operations"] = ["__bool__"]
        return rec

    # if rows:
    if isinstance(p, ast.If) and p.test is node:
        rec["classification"] = "if_truthiness_consumer"
        rec["required_operations"] = ["__bool__"]
        return rec

    # not rows
    if isinstance(p, ast.UnaryOp) and isinstance(p.op, ast.Not):
        rec["classification"] = "not_truthiness_consumer"
        rec["required_operations"] = ["__bool__"]
        return rec

    # len(rows)
    if isinstance(p, ast.Call):
        if (
            isinstance(p.func, ast.Name)
            and p.func.id == "len"
            and node in p.args
        ):
            rec["classification"] = "length_consumer"
            rec["required_operations"] = ["__len__"]
            return rec

    # Generator / list / set / dict comprehension:
    # "... for row in rows if ..."
    if isinstance(p, ast.comprehension) and p.iter is node:
        rec["classification"] = "comprehension_iteration_consumer"
        rec["required_operations"] = ["__iter__"]

        # Inspect the comprehension's filter/body neighborhood for the
        # row.values[...] fields physically read from yielded HistoryRow objects.
        target_name = None
        if isinstance(p.target, ast.Name):
            target_name = p.target.id

        if target_name:
            comp_parent = parents.get(p)
            if comp_parent is not None:
                keys = set()
                for sub in ast.walk(comp_parent):
                    if not isinstance(sub, ast.Subscript):
                        continue

                    value = sub.value
                    if not (
                        isinstance(value, ast.Attribute)
                        and value.attr == "values"
                        and isinstance(value.value, ast.Name)
                        and value.value.id == target_name
                    ):
                        continue

                    try:
                        key_text = seg(source, sub.slice)
                        keys.add(key_text.strip("'\""))
                    except Exception:
                        pass

                rec["iteration_row_value_keys"] = sorted(keys)

        return rec

    # Normal for loop.
    if isinstance(p, ast.For) and p.iter is node:
        rec["classification"] = "for_iteration_consumer"
        rec["required_operations"] = ["__iter__"]
        return rec

    rec["classification"] = "unclassified"
    rec["required_operations"] = [
        f"unclassified:{seg(source, p) or node.id}"
    ]
    return rec


def trace_uses(
    source: str,
    tree: ast.AST,
) -> list[dict[str, Any]]:
    parents = parent_map(tree)
    assignments = find_completed_assignments(source, tree)
    out = []

    for rec in assignments:
        fn = rec["function_node"]
        uses_by_name = {}

        for name in rec["assigned_names"]:
            uses = []

            for node in ast.walk(fn):
                if not (
                    isinstance(node, ast.Name)
                    and isinstance(node.ctx, ast.Load)
                    and node.id == name
                    and node.lineno > rec["line"]
                ):
                    continue

                uses.append(
                    classify_name_use(
                        node,
                        parents,
                        source,
                    )
                )

            uses.sort(
                key=lambda x: (
                    x["line"],
                    x["classification"],
                )
            )
            uses_by_name[name] = uses

        out.append({
            "completed_call_line": rec["line"],
            "function": rec["function"],
            "assigned_names": rec["assigned_names"],
            "completed_call": rec["completed_call"],
            "uses_by_name": uses_by_name,
        })

    return out


def derive_contract(records: list[dict[str, Any]]) -> dict[str, Any]:
    required = set()
    unclassified = []
    index_expressions = set()
    row_attrs = set()
    iteration_value_keys = set()
    non_summary = []

    for rec in records:
        for name, uses in rec["uses_by_name"].items():
            for use in uses:
                required.update(use["required_operations"])

                if use["classification"] != "summary_consumer":
                    non_summary.append({
                        "completed_call_line": rec["completed_call_line"],
                        "function": rec["function"],
                        "name": name,
                        **use,
                    })

                if use["classification"] == "unclassified":
                    unclassified.append(use)

                if use["index_expression"] is not None:
                    index_expressions.add(use["index_expression"])

                row_attrs.update(use["returned_row_attributes"])
                iteration_value_keys.update(use["iteration_row_value_keys"])

    bounded_ops = {
        "summary_token",
        "__bool__",
        "__getitem__",
        "__iter__",
        "__len__",
    }

    fixed_integer_indexing = all(
        expr.lstrip("-").isdigit()
        for expr in index_expressions
    )

    bounded = (
        not unclassified
        and all(op in bounded_ops for op in required)
        and fixed_integer_indexing
    )

    return {
        "required_operations": sorted(required),
        "unclassified_use_count": len(unclassified),
        "non_summary_consumers": non_summary,
        "index_expressions": sorted(index_expressions),
        "returned_history_row_attributes": sorted(row_attrs),
        "iteration_history_row_value_keys": sorted(iteration_value_keys),
        "fixed_integer_indexing_only": fixed_integer_indexing,
        "bounded_minimal_proxy_contract": bounded,
        "exact_proxy_semantics": {
            "__bool__": (
                "return stop > 0, where stop = bisect_left(target_dates, as_of)"
            ),
            "__getitem__": (
                "integer indexing only; translate against eligible prefix [0:stop] "
                "with normal negative-index semantics and return exact underlying HistoryRow"
            ),
            "__iter__": (
                "yield exact underlying HistoryRow objects at indices 0..stop-1 "
                "without constructing or copying rows[:stop]"
            ),
            "summary_token": (
                "patched _summarize(proxy) uses the proven corrected rolling "
                "seeded-target summary instead of iterating the proxy"
            ),
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1250_summary": repo / V1250_SUMMARY_REL,
        "core": repo / CORE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    s1250 = read_json(required["v1250_summary"])

    if (
        s1250.get("decision")
        != "V148_EXACT_MINIMAL_COMPLETED_PROXY_CONTRACT_BLOCKED"
    ):
        raise RuntimeError(
            "v1.0.250 is not in expected remaining-consumer state"
        )

    if s1250.get("index_expressions") != ["-1"]:
        raise RuntimeError("v1.0.250 exact -1 index binding absent")

    if s1250.get("returned_history_row_attributes") != ["target_dt"]:
        raise RuntimeError("v1.0.250 target_dt row-attribute binding absent")

    print("--- v1.4.8 completed-proxy iteration contract v1.0.251 ---")
    print("Forecast replay:              NO")
    print("history read:                 NO")
    print("model load:                   NO")
    print("source mutation:              NO")
    print("remaining v1250 consumer:     comprehension iteration")
    print()

    source = required["core"].read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(source)

    records = trace_uses(source, tree)
    contract = derive_contract(records)

    print("--- exact reconciled consumers ---")
    for rec in records:
        print(
            f"line={rec['completed_call_line']} "
            f"function={rec['function']} assigned={rec['assigned_names']}"
        )
        for name, uses in rec["uses_by_name"].items():
            for use in uses:
                print(
                    f"  {name} line={use['line']} "
                    f"class={use['classification']} "
                    f"ops={use['required_operations']} "
                    f"parent={use['parent_source']}"
                )
                if use["iteration_row_value_keys"]:
                    print(
                        f"    iteration row.values keys="
                        f"{use['iteration_row_value_keys']}"
                    )
        print()

    print("--- final minimal proxy contract ---")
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

    if contract["unclassified_use_count"] != 0:
        blockers.append(
            "one_or_more_completed_consumers_remain_unclassified"
        )

    expected_ops = {
        "__bool__",
        "__getitem__",
        "__iter__",
        "summary_token",
    }

    required_ops = set(contract["required_operations"])
    if required_ops != expected_ops:
        blockers.append(
            "required_operations_not_exact_final_contract:"
            f"{sorted(required_ops)}"
        )

    if contract["index_expressions"] != ["-1"]:
        blockers.append(
            "index_contract_not_exactly_negative_one"
        )

    if (
        contract["returned_history_row_attributes"]
        != ["target_dt"]
    ):
        blockers.append(
            "indexed_row_attribute_contract_not_exactly_target_dt"
        )

    if (
        contract["iteration_history_row_value_keys"]
        != ["expected_return"]
    ):
        blockers.append(
            "iteration_row_value_key_contract_not_exactly_expected_return:"
            f"{contract['iteration_history_row_value_keys']}"
        )

    if not contract["bounded_minimal_proxy_contract"]:
        blockers.append(
            "final_minimal_proxy_contract_not_bounded"
        )

    ready = not blockers

    if ready:
        decision = (
            "V148_FINAL_MINIMAL_COMPLETED_PROXY_CONTRACT_PROVEN"
        )
        next_gate = (
            "BUILD_JULY10_FAST_HISTORY_FORECAST_CANARY_WITH_FINAL_PROXY"
        )
    else:
        decision = (
            "V148_FINAL_MINIMAL_COMPLETED_PROXY_CONTRACT_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REMAINING_EXACT_PROXY_CONSUMER"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_v148_completed_proxy_iteration_contract_evidence"
        ),
        "runtime_version": VERSION,
        "records": records,
        "final_minimal_proxy_contract": contract,
        "forecast_replay_used": False,
        "history_data_read_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_completed_proxy_iteration_contract_evidence_v1251.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_v148_completed_proxy_iteration_contract_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "required_operations": contract["required_operations"],
        "unclassified_use_count": contract["unclassified_use_count"],
        "index_expressions": contract["index_expressions"],
        "returned_history_row_attributes": (
            contract["returned_history_row_attributes"]
        ),
        "iteration_history_row_value_keys": (
            contract["iteration_history_row_value_keys"]
        ),
        "bounded_minimal_proxy_contract": (
            contract["bounded_minimal_proxy_contract"]
        ),
        "full_history_materialization_authorized": False,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }

    summary_path = (
        out_dir
        / "v148_completed_proxy_iteration_contract_summary_v1251.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        f"required_operations:          "
        f"{contract['required_operations']}"
    )
    print(
        f"unclassified_use_count:       "
        f"{contract['unclassified_use_count']}"
    )
    print(
        f"index_expressions:            "
        f"{contract['index_expressions']}"
    )
    print(
        f"returned_row_attributes:      "
        f"{contract['returned_history_row_attributes']}"
    )
    print(
        f"iteration_row_value_keys:     "
        f"{contract['iteration_history_row_value_keys']}"
    )
    print(
        f"bounded_proxy_contract:       "
        f"{contract['bounded_minimal_proxy_contract']}"
    )
    print("Forecast replay used:         False")
    print("history read used:            False")
    print("full_history_authorized:      False")
    print(f"warning_count:                {len(warnings)}")
    for warning in warnings:
        print(f"  WARNING: {warning}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
