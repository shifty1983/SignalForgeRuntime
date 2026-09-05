
from __future__ import annotations

import argparse
import ast
import json
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.247"

CORE_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_multi_target.py"
)
REPLAY_REL = Path(
    "src/signalforge/engines/forecasting/calibrated_replay.py"
)
V1245_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_corrected_rolling_summary_shadow_v1245/"
    "v148_corrected_rolling_history_summary_shadow_summary_v1245.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_completed_indirect_usage_trace_v1247"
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


def src(source: str, node: ast.AST) -> str:
    try:
        return ast.get_source_segment(source, node) or ast.unparse(node)
    except Exception:
        return ""


def parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    return parents


def containing_function(
    tree: ast.AST,
    lineno: int,
) -> ast.FunctionDef | None:
    matches = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        end = getattr(node, "end_lineno", node.lineno)
        if node.lineno <= lineno <= end:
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


def assigned_names_for_call(
    call: ast.Call,
    parents: dict[ast.AST, ast.AST],
) -> list[str]:
    p = parents.get(call)
    names = []

    while p is not None:
        if isinstance(p, ast.Assign):
            for target in p.targets:
                if isinstance(target, ast.Name):
                    names.append(target.id)
                elif isinstance(target, (ast.Tuple, ast.List)):
                    for elt in target.elts:
                        if isinstance(elt, ast.Name):
                            names.append(elt.id)
            break

        if isinstance(p, ast.AnnAssign):
            target = p.target
            if isinstance(target, ast.Name):
                names.append(target.id)
            break

        if isinstance(
            p,
            (
                ast.Expr,
                ast.Return,
                ast.Call,
                ast.If,
                ast.For,
                ast.While,
            ),
        ):
            break

        p = parents.get(p)

    return names


def direct_parent_context(
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
    source: str,
) -> dict[str, Any]:
    chain = []
    current = node

    for _ in range(5):
        p = parents.get(current)
        if p is None:
            break

        chain.append({
            "type": type(p).__name__,
            "line": getattr(p, "lineno", None),
            "source": src(source, p)[:5000],
        })
        current = p

    return {
        "parent_chain": chain,
    }


def classify_name_uses(
    fn: ast.FunctionDef,
    name: str,
    source: str,
    assignment_line: int,
) -> list[dict[str, Any]]:
    uses = []

    for node in ast.walk(fn):
        if not (
            isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Load)
            and node.id == name
        ):
            continue

        if getattr(node, "lineno", 0) <= assignment_line:
            continue

        parent = None
        # Build a local parent map just for the function.
        # Cheap at this bounded scale.
        pmap = parent_map(fn)
        parent = pmap.get(node)

        use_type = "other"

        if isinstance(parent, ast.Call):
            if node in parent.args:
                if isinstance(parent.func, ast.Attribute):
                    if parent.func.attr == "_summarize":
                        use_type = "passed_to_summarize"
                    else:
                        use_type = f"passed_to_call:{parent.func.attr}"
                elif isinstance(parent.func, ast.Name):
                    use_type = f"passed_to_call:{parent.func.id}"
            elif node is parent.func:
                use_type = "called_directly"

        elif isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.Not):
            use_type = "truth_test_not"

        elif isinstance(parent, ast.Compare):
            use_type = "comparison"

        elif isinstance(parent, ast.Subscript):
            use_type = "subscript"

        elif isinstance(parent, ast.For) and node is parent.iter:
            use_type = "iteration"

        elif isinstance(parent, ast.Attribute):
            use_type = f"attribute:{parent.attr}"

        elif isinstance(parent, ast.BoolOp):
            use_type = "boolean_expression"

        elif isinstance(parent, ast.If):
            use_type = "if_condition"

        elif isinstance(parent, ast.Return):
            use_type = "returned"

        elif isinstance(parent, ast.Assign):
            use_type = "reassigned"

        uses.append({
            "line": node.lineno,
            "use_type": use_type,
            "parent_type": type(parent).__name__ if parent else None,
            "parent_source": src(source, parent)[:5000] if parent else None,
        })

    uses.sort(
        key=lambda r: (
            r["line"],
            r["use_type"],
        )
    )

    return uses


def inspect_file(path: Path) -> dict[str, Any]:
    source = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )
    tree = ast.parse(source)
    parents = parent_map(tree)

    calls = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        func = node.func
        if not (
            isinstance(func, ast.Attribute)
            and func.attr == "_completed"
        ):
            continue

        line = node.lineno
        fn = containing_function(tree, line)
        assigned_names = assigned_names_for_call(node, parents)

        name_use_records = {}
        if fn is not None:
            for name in assigned_names:
                name_use_records[name] = classify_name_uses(
                    fn,
                    name,
                    source,
                    line,
                )

        calls.append({
            "line": line,
            "call_source": src(source, node),
            "function": fn.name if fn else None,
            "function_line": fn.lineno if fn else None,
            "assigned_names": assigned_names,
            "assigned_name_uses": name_use_records,
            **direct_parent_context(
                node,
                parents,
                source,
            ),
        })

    calls.sort(key=lambda r: r["line"])

    return {
        "path": str(path),
        "call_count": len(calls),
        "calls": calls,
        "source_context": [
            {
                "line": i,
                "text": line,
            }
            for i, line in enumerate(
                source.splitlines(),
                1,
            )
            if 185 <= i <= 235
        ],
    }


def classify_calls(records: list[dict[str, Any]]) -> dict[str, Any]:
    total = 0
    direct_nested = 0
    indirect_summary_only = 0
    unsafe = []

    for file_rec in records:
        for call in file_rec["calls"]:
            total += 1

            chain = call.get("parent_chain") or []
            direct = any(
                item.get("type") == "Call"
                and "_summarize" in str(item.get("source"))
                for item in chain[:2]
            )

            if direct:
                direct_nested += 1
                continue

            assigned = call.get("assigned_names") or []

            if not assigned:
                unsafe.append({
                    "file": file_rec["path"],
                    "line": call["line"],
                    "reason": "indirect_completed_result_not_assigned",
                    "call": call,
                })
                continue

            all_uses_summary_only = True

            for name in assigned:
                uses = (
                    call.get("assigned_name_uses", {})
                    .get(name, [])
                )

                if not uses:
                    all_uses_summary_only = False
                    unsafe.append({
                        "file": file_rec["path"],
                        "line": call["line"],
                        "reason": f"assigned_name_has_no_followup_use:{name}",
                        "call": call,
                    })
                    continue

                for use in uses:
                    if use["use_type"] != "passed_to_summarize":
                        all_uses_summary_only = False
                        unsafe.append({
                            "file": file_rec["path"],
                            "line": call["line"],
                            "reason": (
                                f"assigned_name_non_summarize_use:"
                                f"{name}:{use['use_type']}"
                            ),
                            "use": use,
                            "call": call,
                        })

            if all_uses_summary_only:
                indirect_summary_only += 1

    return {
        "total_completed_calls": total,
        "direct_nested_completed_calls": direct_nested,
        "indirect_summary_only_calls": indirect_summary_only,
        "unsafe_call_count": len(unsafe),
        "unsafe": unsafe,
        "token_adapter_safe_if_indirect_assignment_supported": (
            total > 0
            and len(unsafe) == 0
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "core": repo / CORE_REL,
        "replay": repo / REPLAY_REL,
        "v1245_summary": repo / V1245_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    wf = read_json(required["workflow"])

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

    s1245 = read_json(
        required["v1245_summary"]
    )

    if (
        s1245.get("decision")
        != "CORRECTED_ROLLING_HISTORY_SUMMARY_SHADOW_PARITY_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.245 corrected summary parity is not proven"
        )

    print(
        "--- v1.4.8 _completed indirect usage trace v1.0.247 ---"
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
    print()

    records = [
        inspect_file(
            required["core"]
        ),
        inspect_file(
            required["replay"]
        ),
    ]

    for rec in records:
        print(
            f"--- {rec['path']} ---"
        )
        print(
            f"_completed call count: {rec['call_count']}"
        )

        for call in rec["calls"]:
            print(
                f"line={call['line']} "
                f"function={call['function']} "
                f"assigned={call['assigned_names']}"
            )
            print(
                f"  call: {call['call_source']}"
            )

            for name, uses in (
                call["assigned_name_uses"].items()
            ):
                print(
                    f"  {name} uses:"
                )
                for use in uses:
                    print(
                        f"    line={use['line']} "
                        f"type={use['use_type']} "
                        f"{use['parent_source']}"
                    )
        print()

    classification = classify_calls(
        records
    )

    print(
        "--- usage classification ---"
    )
    print(
        json.dumps(
            classification,
            indent=2,
            sort_keys=True,
            default=str,
        )
    )
    print()

    blockers = []
    warnings = []

    if (
        classification[
            "total_completed_calls"
        ] == 0
    ):
        blockers.append(
            "zero_completed_calls_found"
        )

    if (
        classification[
            "unsafe_call_count"
        ] != 0
    ):
        blockers.append(
            "completed_result_has_non_summary_consumer"
        )

    safe = (
        classification[
            "token_adapter_safe_if_indirect_assignment_supported"
        ]
        and not blockers
    )

    if safe:
        decision = (
            "V148_COMPLETED_INDIRECT_USAGE_SUMMARY_ONLY_PROVEN"
        )
        next_gate = (
            "REBUILD_JULY10_FAST_HISTORY_CANARY_WITH_INDIRECT_TOKEN_SUPPORT"
        )
    else:
        decision = (
            "V148_COMPLETED_INDIRECT_USAGE_NOT_SUMMARY_ONLY"
        )
        next_gate = (
            "DESIGN_ROW_SEQUENCE_COMPATIBLE_FAST_COMPLETED_PROXY"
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
            "signalforge_v148_completed_indirect_usage_trace_evidence"
        ),
        "runtime_version": VERSION,
        "files": records,
        "classification": classification,
        "forecast_replay_used": False,
        "history_data_read_used": False,
        "model_load_used": False,
        "source_mutation_used": False,
    }

    evidence_path = (
        out_dir
        / "v148_completed_indirect_usage_trace_evidence_v1247.json"
    )

    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_completed_indirect_usage_trace_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": safe,
        "decision": decision,
        "total_completed_calls": (
            classification[
                "total_completed_calls"
            ]
        ),
        "direct_nested_completed_calls": (
            classification[
                "direct_nested_completed_calls"
            ]
        ),
        "indirect_summary_only_calls": (
            classification[
                "indirect_summary_only_calls"
            ]
        ),
        "unsafe_call_count": (
            classification[
                "unsafe_call_count"
            ]
        ),
        "token_adapter_safe_with_indirect_support": safe,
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
        / "v148_completed_indirect_usage_trace_summary_v1247.json"
    )

    write_json(
        summary_path,
        summary,
    )

    print(
        "--- source context 185-235 ---"
    )
    for line in records[0]["source_context"]:
        print(
            f"{line['line']:5d}: {line['text']}"
        )
    print()

    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     "
        f"{safe}"
    )
    print(
        f"decision:                     "
        f"{decision}"
    )
    print(
        f"total_completed_calls:        "
        f"{classification['total_completed_calls']}"
    )
    print(
        f"direct_nested_calls:          "
        f"{classification['direct_nested_completed_calls']}"
    )
    print(
        f"indirect_summary_only_calls:  "
        f"{classification['indirect_summary_only_calls']}"
    )
    print(
        f"unsafe_call_count:            "
        f"{classification['unsafe_call_count']}"
    )
    print(
        f"token_adapter_safe:           "
        f"{safe}"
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
