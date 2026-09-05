
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.390"

V1389_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1333_logical_panel_calibrator_binding_v1389/"
    "forecast_v1333_logical_panel_calibrator_binding_v1389.json"
)
V1388_MANIFEST_REL = Path(
    "artifacts/current_run/"
    "04_forecast_logical_combined_panel_sparse_target_reconciliation_v1388/"
    "logical_combined_calibration_panel_manifest_v1388.json"
)
V1333_REL = Path(
    "tools/workflow/forecasting/"
    "run_expanding_walk_forward_physical_forecast_calibration_v1333.py"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1333_exact_two_file_stream_adapter_binding_v1390"
)

EXPECTED_V1333_SHA = (
    "67c320446a775b6e6edc97e3a948898ad81a95edc16df3ffbb67bc0525c719f9"
)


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


def node_source(source: str, node: ast.AST) -> str:
    return ast.get_source_segment(source, node) or ""


def parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    out = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            out[child] = node
    return out


def enclosing_statement(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> ast.stmt:
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, ast.stmt):
            return cur
    raise RuntimeError("could not bind enclosing statement")


def enclosing_with(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> ast.With | None:
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, ast.With):
            return cur
    return None


def enclosing_for(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> ast.For | None:
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, ast.For):
            return cur
    return None


def assigned_names(stmt: ast.AST) -> list[str]:
    if isinstance(stmt, ast.Assign):
        targets = stmt.targets
    elif isinstance(stmt, ast.AnnAssign):
        targets = [stmt.target]
    else:
        return []
    return [
        t.id for t in targets
        if isinstance(t, ast.Name)
    ]


def loaded_names(node: ast.AST) -> list[str]:
    return sorted({
        n.id for n in ast.walk(node)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
    })


def context_lines(source: str, start: int, end: int, radius: int = 4):
    lines = source.splitlines()
    lo = max(1, start - radius)
    hi = min(len(lines), end + radius)
    return [{"line": i, "text": lines[i-1]} for i in range(lo, hi+1)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1389_path = repo / V1389_REL
    manifest_path = repo / V1388_MANIFEST_REL
    producer = repo / V1333_REL

    for label, path in (
        ("v1389 evidence", v1389_path),
        ("v1388 logical manifest", manifest_path),
        ("v1333 producer", producer),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1389 = read_json(v1389_path)
    manifest = read_json(manifest_path)

    if v1389.get("is_ready") is not True:
        raise RuntimeError("v1389 is not ready")
    if v1389.get("next_gate") != (
        "CREATE_EPHEMERAL_V1333_LOGICAL_TWO_FILE_STREAM_ADAPTER"
    ):
        raise RuntimeError(
            f"unexpected v1389 next gate: {v1389.get('next_gate')}"
        )

    producer_sha = sha256_file(producer)
    if producer_sha != EXPECTED_V1333_SHA:
        raise RuntimeError(
            f"v1333 producer SHA mismatch: {producer_sha}"
        )

    components = manifest.get("components_in_order") or []
    if len(components) != 2:
        raise RuntimeError("logical manifest does not have exactly two components")
    if manifest.get("storage_mode") != "TWO_FILE_LOGICAL_UNION_NO_COPY":
        raise RuntimeError("logical manifest storage mode mismatch")

    source = producer.read_text(encoding="utf-8-sig", errors="strict")
    tree = ast.parse(source)
    parents = parent_map(tree)

    # Bind exact evidence input.
    evidence_assignments = []
    panel_assignments = []
    panel_sha_assignments = []
    panel_open_calls = []
    json_line_loops = []
    monotonic_guards = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            names = assigned_names(node)
            seg = node_source(source, node)

            if "evidence_path" in names:
                evidence_assignments.append({
                    "line": node.lineno,
                    "end_line": getattr(node, "end_lineno", node.lineno),
                    "source": seg,
                })

            if "panel_path" in names:
                panel_assignments.append({
                    "line": node.lineno,
                    "end_line": getattr(node, "end_lineno", node.lineno),
                    "source": seg,
                })

            if "expected_panel_sha" in names or "current_panel_sha" in names:
                panel_sha_assignments.append({
                    "line": node.lineno,
                    "end_line": getattr(node, "end_lineno", node.lineno),
                    "names": names,
                    "source": seg,
                })

        if isinstance(node, ast.Call):
            seg = node_source(source, node)
            if "panel_path.open" in seg:
                with_node = enclosing_with(node, parents)
                panel_open_calls.append({
                    "line": node.lineno,
                    "end_line": getattr(node, "end_lineno", node.lineno),
                    "source": seg,
                    "with_line": with_node.lineno if with_node else None,
                    "with_end_line": (
                        getattr(with_node, "end_lineno", None)
                        if with_node else None
                    ),
                    "with_source": (
                        node_source(source, with_node)
                        if with_node else None
                    ),
                })

        if isinstance(node, ast.For):
            seg = node_source(source, node)
            iter_seg = node_source(source, node.iter)
            target_seg = node_source(source, node.target)
            if "fh" in iter_seg and "line" in target_seg:
                json_line_loops.append({
                    "line": node.lineno,
                    "end_line": getattr(node, "end_lineno", node.lineno),
                    "target_source": target_seg,
                    "iter_source": iter_seg,
                    "source": seg,
                })

        if isinstance(node, ast.If):
            test_seg = node_source(source, node.test)
            if (
                "decision_date < current_date" in test_seg
                or "decision_date != current_date" in test_seg
                or "current_date is None" in test_seg
            ):
                monotonic_guards.append({
                    "line": node.lineno,
                    "end_line": getattr(node, "end_lineno", node.lineno),
                    "test_source": test_seg,
                    "source": node_source(source, node),
                })

    blockers = []

    if len(evidence_assignments) != 1:
        blockers.append(
            f"evidence_path_assignment_count_{len(evidence_assignments)}"
        )
    if len(panel_assignments) != 1:
        blockers.append(
            f"panel_path_assignment_count_{len(panel_assignments)}"
        )
    if len(panel_open_calls) != 1:
        blockers.append(
            f"panel_path_open_call_count_{len(panel_open_calls)}"
        )
    if len(json_line_loops) != 1:
        blockers.append(
            f"panel_line_loop_count_{len(json_line_loops)}"
        )
    if len(monotonic_guards) < 3:
        blockers.append(
            f"monotonic_guard_count_{len(monotonic_guards)}"
        )

    # Determine exact patch strategy from the bound structure.
    patch_strategy = None
    if not blockers:
        with_src = panel_open_calls[0]["with_source"] or ""
        loop_src = json_line_loops[0]["source"] or ""

        if (
            "with panel_path.open" in with_src
            and "json.loads" in loop_src
            and "decision_date" in loop_src
        ):
            patch_strategy = {
                "adapter_mode": "DATE_ORDERED_TWO_FILE_MERGE",
                "replace_panel_path_source_of_truth": True,
                "replace_single_file_open_loop": True,
                "preserve_loop_body_from_json_decode_forward": True,
                "preserve_release_before": True,
                "preserve_refresh_models": True,
                "preserve_pending_heap": True,
                "preserve_model_fit_logic": True,
                "preserve_zero_baseline": True,
                "required_ordering": (
                    "merge rows from both immutable JSONL components by "
                    "(decision_date, component_order, line_order)"
                ),
                "reason": (
                    "sidecar contains 2022-01-20 plus post-2026-07-10 dates; "
                    "base-then-sidecar concatenation would violate monotonic "
                    "decision-date guard"
                ),
            }
        else:
            blockers.append("single_file_loop_shape_not_patchable_as_expected")

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_forecast_v1333_exact_two_file_stream_adapter_binding",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1333_EXACT_TWO_FILE_DATE_ORDERED_STREAM_ADAPTER_PATCH_POINTS_BOUND"
            if ready
            else "V1333_TWO_FILE_STREAM_ADAPTER_BINDING_BLOCKED"
        ),
        "v1389_evidence": str(v1389_path),
        "logical_manifest": str(manifest_path),
        "logical_components": components,
        "v1333_producer": str(producer),
        "v1333_producer_sha256": producer_sha,
        "evidence_path_binding": evidence_assignments,
        "panel_path_binding": panel_assignments,
        "panel_sha_binding": panel_sha_assignments,
        "panel_open_binding": panel_open_calls,
        "panel_line_loop_binding": json_line_loops,
        "monotonic_date_guards": monotonic_guards,
        "patch_strategy": patch_strategy,
        "logical_panel_read_order": {
            "concatenation_authorized": False,
            "date_ordered_merge_required": True,
            "historical_insertion_date": "2022-01-20",
            "base_terminal_date": "2026-07-10",
            "sidecar_terminal_date": "2026-08-21",
        },
        "statistical_semantics_mutation_authorized": False,
        "v1333_source_mutation": False,
        "calibration_execution": False,
        "model_fitting": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "BUILD_EPHEMERAL_V1333_DATE_ORDERED_TWO_FILE_STREAM_ADAPTER"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1390_BINDING_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = (
        out_dir
        / "forecast_v1333_exact_two_file_stream_adapter_binding_v1390.json"
    )
    write_json(out_path, result)

    print(
        "--- Forecast v1333 exact two-file stream adapter binding "
        "v1.0.390 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"v1333_producer_sha_match:         {producer_sha == EXPECTED_V1333_SHA}")
    print(f"evidence_path_assignment_count:   {len(evidence_assignments)}")
    print(f"panel_path_assignment_count:      {len(panel_assignments)}")
    print(f"panel_sha_assignment_count:       {len(panel_sha_assignments)}")
    print(f"panel_open_call_count:            {len(panel_open_calls)}")
    print(f"panel_line_loop_count:            {len(json_line_loops)}")
    print(f"monotonic_guard_count:            {len(monotonic_guards)}")
    print("concatenation_authorized:         False")
    print("date_ordered_merge_required:      True")
    print("historical_insertion_date:        2022-01-20")
    print("base_terminal_date:               2026-07-10")
    print("sidecar_terminal_date:            2026-08-21")
    print("calibration_execution:            False")
    print("model_fitting:                    False")
    print("v1333_source_mutation:            False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print()
    print("--- evidence path binding ---")
    for rec in evidence_assignments:
        print(
            f"[{rec['line']}-{rec['end_line']}] "
            f"{rec['source']}"
        )

    print()
    print("--- panel path / SHA binding ---")
    for rec in panel_assignments:
        print(
            f"[{rec['line']}-{rec['end_line']}] "
            f"{rec['source']}"
        )
    for rec in panel_sha_assignments:
        print(
            f"[{rec['line']}-{rec['end_line']}] "
            f"{rec['names']}: {rec['source']}"
        )

    print()
    print("--- panel open / line loop binding ---")
    for rec in panel_open_calls:
        print(
            f"open [{rec['line']}-{rec['end_line']}]: "
            f"{rec['source']}"
        )
        print(
            f"with [{rec['with_line']}-{rec['with_end_line']}]: "
            f"{(rec['with_source'] or '')[:1800]}"
        )
    for rec in json_line_loops:
        print(
            f"loop [{rec['line']}-{rec['end_line']}]: "
            f"target={rec['target_source']} iter={rec['iter_source']}"
        )

    print()
    print("--- monotonic guards ---")
    for rec in monotonic_guards:
        print(
            f"[{rec['line']}-{rec['end_line']}] "
            f"{rec['test_source']}"
        )

    print()
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {out_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
