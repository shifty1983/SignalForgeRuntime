
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.379"

PRODUCER_REL = Path(
    "tools/workflow/forecasting/"
    "run_physical_forecast_calibration_panel_binding_v1332.py"
)
EXPECTED_PRODUCER_SHA = (
    "db07cfb3518ec5ab766c66c50eba9dd0ad92833f213a6fecc909fc7625a7dd3d"
)

V1376_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_exact_scope_output_binding_v1376/"
    "forecast_v1332_exact_scope_output_binding_v1376.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_exact_output_sink_row_binding_v1379"
)

OUTPUT_MARKER = "physical_forecast_calibration_panel_v1332.jsonl"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parents_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    out = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            out[child] = node
    return out


def enclosing_statement(
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
) -> ast.stmt:
    current = node
    while current in parents:
        current = parents[current]
        if isinstance(current, ast.stmt):
            return current
    raise RuntimeError("could not bind enclosing statement")


def enclosing_function(
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
) -> ast.FunctionDef | None:
    current = node
    while current in parents:
        current = parents[current]
        if isinstance(current, ast.FunctionDef):
            return current
    return None


def assigned_names(stmt: ast.stmt) -> list[str]:
    names = []
    if isinstance(stmt, ast.Assign):
        targets = stmt.targets
    elif isinstance(stmt, ast.AnnAssign):
        targets = [stmt.target]
    else:
        return names

    for target in targets:
        if isinstance(target, ast.Name):
            names.append(target.id)
    return names


def node_source(source: str, node: ast.AST) -> str:
    seg = ast.get_source_segment(source, node)
    return seg if seg is not None else ""


def names_loaded(node: ast.AST) -> list[str]:
    return sorted({
        n.id
        for n in ast.walk(node)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
    })


def names_stored(node: ast.AST) -> list[str]:
    return sorted({
        n.id
        for n in ast.walk(node)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
    })


def context_lines(
    source: str,
    start_line: int,
    end_line: int,
    radius: int = 5,
) -> list[dict[str, Any]]:
    lines = source.splitlines()
    a = max(1, start_line - radius)
    b = min(len(lines), end_line + radius)
    return [
        {"line": i, "text": lines[i - 1]}
        for i in range(a, b + 1)
    ]


def call_name(call: ast.Call) -> str:
    fn = call.func
    if isinstance(fn, ast.Name):
        return fn.id
    if isinstance(fn, ast.Attribute):
        parts = [fn.attr]
        cur = fn.value
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        return ".".join(reversed(parts))
    return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    producer = repo / PRODUCER_REL
    v1376_path = repo / V1376_REL

    if not producer.is_file():
        raise RuntimeError(f"producer missing: {producer}")
    if not v1376_path.is_file():
        raise RuntimeError(f"v1376 evidence missing: {v1376_path}")

    v1376 = read_json(v1376_path)
    if v1376.get("is_ready") is not True:
        raise RuntimeError("v1376 is not ready")

    producer_sha = sha256_file(producer)
    if producer_sha != EXPECTED_PRODUCER_SHA:
        raise RuntimeError(
            f"producer SHA mismatch: {producer_sha}"
        )

    source = producer.read_text(
        encoding="utf-8-sig",
        errors="replace",
    )
    tree = ast.parse(source)
    parents = parents_map(tree)

    output_literals = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and OUTPUT_MARKER in node.value
    ]

    if len(output_literals) != 1:
        raise RuntimeError(
            f"expected one output literal; found {len(output_literals)}"
        )

    output_literal = output_literals[0]
    output_stmt = enclosing_statement(
        output_literal,
        parents,
    )
    output_fn = enclosing_function(
        output_literal,
        parents,
    )

    if output_fn is None:
        raise RuntimeError("output path assignment is not inside a function")

    output_path_names = assigned_names(output_stmt)
    if len(output_path_names) != 1:
        raise RuntimeError(
            "expected output assignment to bind exactly one variable; "
            f"got {output_path_names}"
        )

    output_path_var = output_path_names[0]

    # Trace every later statement in the same function that loads output_path_var.
    sink_statement_records = []

    for stmt in output_fn.body:
        if stmt.lineno <= output_stmt.lineno:
            continue

        loads = names_loaded(stmt)
        if output_path_var not in loads:
            continue

        calls = [
            node
            for node in ast.walk(stmt)
            if isinstance(node, ast.Call)
        ]

        sink_statement_records.append(
            {
                "line": stmt.lineno,
                "end_line": getattr(stmt, "end_lineno", stmt.lineno),
                "statement_type": type(stmt).__name__,
                "source": node_source(source, stmt),
                "loaded_names": loads,
                "stored_names": names_stored(stmt),
                "calls": [
                    {
                        "name": call_name(call),
                        "line": call.lineno,
                        "source": node_source(source, call),
                        "loaded_names": names_loaded(call),
                    }
                    for call in calls
                ],
            }
        )

    # Also inspect all call sites in the function likely to be serialization sinks.
    serialization_calls = []

    for node in ast.walk(output_fn):
        if not isinstance(node, ast.Call):
            continue

        name = call_name(node)
        low = name.lower()
        seg = node_source(source, node)
        seg_low = seg.lower()

        if any(
            token in low or token in seg_low
            for token in (
                "write",
                "dump",
                "jsonl",
                "open",
            )
        ):
            serialization_calls.append(
                {
                    "name": name,
                    "line": node.lineno,
                    "end_line": getattr(node, "end_lineno", node.lineno),
                    "source": seg,
                    "loaded_names": names_loaded(node),
                    "contains_output_path_var": (
                        output_path_var in names_loaded(node)
                    ),
                }
            )

    # Exact candidate row variables are names co-used with the output path
    # in a serialization sink, excluding obvious non-row/support variables.
    excluded = {
        output_path_var,
        "repo",
        "out_dir",
        "summary_path",
        "blockers",
        "args",
        "Path",
        "json",
        "fh",
        "f",
    }

    exact_row_candidates = {}

    for rec in sink_statement_records:
        for call in rec["calls"]:
            call_low = call["name"].lower()
            source_low = call["source"].lower()

            if not any(
                token in call_low or token in source_low
                for token in ("write", "dump", "jsonl", "open")
            ):
                continue

            for name in call["loaded_names"]:
                if name in excluded:
                    continue
                exact_row_candidates.setdefault(name, []).append(
                    {
                        "sink_line": call["line"],
                        "sink_name": call["name"],
                        "sink_source": call["source"],
                    }
                )

    # Examine loops immediately surrounding write/json serialization calls.
    loop_records = []

    for node in ast.walk(output_fn):
        if not isinstance(node, (ast.For, ast.comprehension)):
            continue

        if isinstance(node, ast.For):
            body_src = "\n".join(
                node_source(source, stmt)
                for stmt in node.body
            )
            low = body_src.lower()

            if any(
                token in low
                for token in ("write", "dump", "json")
            ):
                loop_records.append(
                    {
                        "line": node.lineno,
                        "end_line": getattr(node, "end_lineno", node.lineno),
                        "target_source": node_source(source, node.target),
                        "iter_source": node_source(source, node.iter),
                        "iter_loaded_names": names_loaded(node.iter),
                        "source": node_source(source, node),
                    }
                )

    # Build exact context around output assignment + every sink statement.
    focus_context = context_lines(
        source,
        output_stmt.lineno,
        max(
            [rec["end_line"] for rec in sink_statement_records]
            or [output_stmt.end_lineno or output_stmt.lineno]
        ),
        radius=8,
    )

    # We do not declare a unique row variable unless the sink proves it.
    unique_candidate = None
    candidate_names = sorted(exact_row_candidates)

    if len(candidate_names) == 1:
        unique_candidate = candidate_names[0]

    # A common producer pattern is:
    #   with out_path.open(...) as f:
    #       for row in rows:
    #           f.write(...)
    # In that case the true collection is the loop iterable.
    loop_iter_candidates = sorted({
        name
        for rec in loop_records
        for name in rec["iter_loaded_names"]
        if name not in excluded
    })

    if unique_candidate is None and len(loop_iter_candidates) == 1:
        unique_candidate = loop_iter_candidates[0]

    blockers = []

    if not sink_statement_records:
        blockers.append("no_later_statement_consumes_output_path_variable")

    if not serialization_calls:
        blockers.append("no_serialization_calls_found_in_main")

    if unique_candidate is None:
        blockers.append("exact_output_row_collection_not_uniquely_bound")

    # Explicitly prevent the known bad binding.
    if unique_candidate == "blockers":
        blockers.append("row_collection_bound_to_blockers_forbidden")

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_forecast_v1332_exact_output_sink_row_binding",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1332_EXACT_OUTPUT_SINK_AND_ROW_COLLECTION_BOUND"
            if ready
            else "V1332_EXACT_OUTPUT_SINK_ROW_BINDING_BLOCKED"
        ),
        "producer": str(producer),
        "producer_sha256": producer_sha,
        "output_literal_line": output_literal.lineno,
        "output_assignment_statement": {
            "line": output_stmt.lineno,
            "end_line": getattr(
                output_stmt,
                "end_lineno",
                output_stmt.lineno,
            ),
            "statement_type": type(output_stmt).__name__,
            "source": node_source(source, output_stmt),
        },
        "output_path_variable": output_path_var,
        "sink_statements_using_output_path": sink_statement_records,
        "serialization_calls": serialization_calls,
        "write_loop_records": loop_records,
        "exact_row_candidate_evidence": exact_row_candidates,
        "loop_iterable_candidates": loop_iter_candidates,
        "exact_output_row_collection": unique_candidate,
        "known_v1378_bad_binding": "blockers",
        "known_v1378_bad_binding_rejected": (
            unique_candidate != "blockers"
        ),
        "focused_output_sink_context": focus_context,
        "producer_source_mutation": False,
        "old_panel_mutation": False,
        "sidecar_execution": False,
        "historical_forecast_replay": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "BUILD_V1380_31_DATE_SIDECAR_USING_EXACT_BOUND_ROW_COLLECTION"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1379_BINDING_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    out_path = (
        out_dir
        / "forecast_v1332_exact_output_sink_row_binding_v1379.json"
    )
    write_json(out_path, result)

    print(
        "--- Forecast v1332 exact output sink / "
        "row binding v1.0.379 ---"
    )
    print(
        f"is_ready:                         {ready}"
    )
    print(
        f"decision:                         {result['decision']}"
    )
    print(
        f"producer_sha_match:               "
        f"{producer_sha == EXPECTED_PRODUCER_SHA}"
    )
    print(
        f"output_literal_line:              "
        f"{output_literal.lineno}"
    )
    print(
        f"output_assignment_line:           "
        f"{output_stmt.lineno}"
    )
    print(
        f"output_path_variable:             "
        f"{output_path_var}"
    )
    print(
        f"sink_statement_count:             "
        f"{len(sink_statement_records)}"
    )
    print(
        f"serialization_call_count:         "
        f"{len(serialization_calls)}"
    )
    print(
        f"write_loop_count:                 "
        f"{len(loop_records)}"
    )
    print(
        f"exact_row_candidate_names:        "
        f"{candidate_names}"
    )
    print(
        f"loop_iterable_candidates:         "
        f"{loop_iter_candidates}"
    )
    print(
        f"exact_output_row_collection:      "
        f"{unique_candidate}"
    )
    print(
        "known_bad_binding_blockers:       "
        f"{unique_candidate == 'blockers'}"
    )
    print(
        "sidecar_execution:                False"
    )
    print(
        "old_panel_mutation:               False"
    )
    print(
        "workflow_mutation:                False"
    )
    print(
        f"blocker_count:                     "
        f"{len(blockers)}"
    )

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(
        f"next_gate:                         "
        f"{result['next_gate']}"
    )
    print(
        f"evidence:                          "
        f"{out_path}"
    )

    # Print concise sink evidence directly for the next turn.
    print()
    print("--- exact sink statements ---")
    for rec in sink_statement_records:
        print(
            f"[{rec['line']}-{rec['end_line']}] "
            f"{rec['statement_type']}: "
            f"{rec['source'][:500]}"
        )

    print()
    print("--- write loops ---")
    for rec in loop_records:
        print(
            f"[{rec['line']}-{rec['end_line']}] "
            f"target={rec['target_source']} "
            f"iter={rec['iter_source']} "
            f"iter_names={rec['iter_loaded_names']}"
        )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
