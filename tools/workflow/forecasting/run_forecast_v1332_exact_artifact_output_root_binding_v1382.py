
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.382"

V1380_EPHEMERAL_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1380/"
    "run_physical_forecast_calibration_panel_binding_v1332_"
    "streaming_sidecar_v1380_ephemeral.py"
)

V1380_PREFLIGHT_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1380/"
    "v1332_streaming_31_date_sidecar_preflight_v1380.json"
)

PRODUCER_REL = Path(
    "tools/workflow/forecasting/"
    "run_physical_forecast_calibration_panel_binding_v1332.py"
)

EXPECTED_PRODUCER_SHA = (
    "db07cfb3518ec5ab766c66c50eba9dd0ad92833f213a6fecc909fc7625a7dd3d"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_exact_artifact_output_root_binding_v1382"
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


def loaded_names(node: ast.AST) -> list[str]:
    return sorted({
        n.id
        for n in ast.walk(node)
        if isinstance(n, ast.Name)
        and isinstance(n.ctx, ast.Load)
    })


def assigned_names(stmt: ast.AST) -> list[str]:
    if isinstance(stmt, ast.Assign):
        targets = stmt.targets
    elif isinstance(stmt, ast.AnnAssign):
        targets = [stmt.target]
    else:
        return []

    names = []
    for target in targets:
        if isinstance(target, ast.Name):
            names.append(target.id)
    return names


def find_main(tree: ast.Module) -> ast.FunctionDef:
    matches = [
        n for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == "main"
    ]
    if len(matches) != 1:
        raise RuntimeError(f"expected one main(), found {len(matches)}")
    return matches[0]


def classify_path_assignment(source: str, stmt: ast.AST) -> dict[str, Any] | None:
    names = assigned_names(stmt)
    if not names:
        return None

    seg = node_source(source, stmt)
    low = seg.lower()

    if not any(
        token in low
        for token in (
            "path",
            "dir",
            "output",
            "artifact",
            "json",
            "jsonl",
            "txt",
            "csv",
        )
    ):
        return None

    return {
        "line": stmt.lineno,
        "end_line": getattr(stmt, "end_lineno", stmt.lineno),
        "names": names,
        "source": seg,
        "loaded_names": loaded_names(stmt),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    ephemeral = repo / V1380_EPHEMERAL_REL
    preflight_path = repo / V1380_PREFLIGHT_REL
    producer = repo / PRODUCER_REL

    for label, path in (
        ("v1380 ephemeral", ephemeral),
        ("v1380 preflight", preflight_path),
        ("frozen v1332 producer", producer),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    preflight = read_json(preflight_path)

    if preflight.get("is_ready") is not True:
        raise RuntimeError("v1380 preflight is not ready")

    if preflight.get("decision") != (
        "V1332_STREAMING_31_DATE_SIDECAR_EPHEMERAL_READY"
    ):
        raise RuntimeError(
            f"unexpected v1380 preflight decision: "
            f"{preflight.get('decision')!r}"
        )

    if sha256_file(producer) != EXPECTED_PRODUCER_SHA:
        raise RuntimeError("frozen producer SHA mismatch")

    source = ephemeral.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    tree = ast.parse(source)
    main_fn = find_main(tree)

    path_assignments = []

    for stmt in ast.walk(main_fn):
        if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            rec = classify_path_assignment(source, stmt)
            if rec:
                path_assignments.append(rec)

    path_assignments.sort(key=lambda r: (r["line"], r["names"]))

    # Track every filesystem-ish call in main().
    filesystem_calls = []

    for node in ast.walk(main_fn):
        if not isinstance(node, ast.Call):
            continue

        name = call_name(node)
        seg = node_source(source, node)
        low_name = name.lower()
        low_seg = seg.lower()

        if any(
            token in low_name or token in low_seg
            for token in (
                ".open",
                "write_text",
                "write_bytes",
                "mkdir",
                "json.dump",
                "json.dumps",
            )
        ):
            filesystem_calls.append(
                {
                    "line": node.lineno,
                    "end_line": getattr(node, "end_lineno", node.lineno),
                    "name": name,
                    "source": seg,
                    "loaded_names": loaded_names(node),
                }
            )

    filesystem_calls.sort(key=lambda r: r["line"])

    # Candidate output-root assignments.
    output_root_candidates = []

    for rec in path_assignments:
        for name in rec["names"]:
            if name in ("out_dir", "output_dir", "artifact_dir", "output_root"):
                output_root_candidates.append({
                    **rec,
                    "bound_name": name,
                })

    # Bind every file path assignment that directly loads an output-root variable.
    root_names = {r["bound_name"] for r in output_root_candidates}

    derived_output_paths = []

    for rec in path_assignments:
        roots_used = sorted(root_names & set(rec["loaded_names"]))
        if roots_used:
            derived_output_paths.append({
                **rec,
                "derived_from_output_roots": roots_used,
            })

    # Filesystem sinks and the variables they depend on.
    sink_dependencies = []

    path_variable_names = {
        name
        for rec in path_assignments
        for name in rec["names"]
    }

    for call in filesystem_calls:
        deps = sorted(
            path_variable_names & set(call["loaded_names"])
        )
        if deps:
            sink_dependencies.append({
                **call,
                "path_variable_dependencies": deps,
            })

    # We expect exactly one producer output-root variable if we are going to
    # safely redirect the whole evidence/output surface.
    blockers = []

    if len(output_root_candidates) != 1:
        blockers.append(
            f"output_root_candidate_count_{len(output_root_candidates)}"
        )

    bound_root = (
        output_root_candidates[0]["bound_name"]
        if len(output_root_candidates) == 1
        else None
    )

    # Ensure panel_path is already redirected by v1380.
    panel_assignments = [
        rec
        for rec in path_assignments
        if "panel_path" in rec["names"]
    ]

    if len(panel_assignments) != 1:
        blockers.append(
            f"panel_path_assignment_count_{len(panel_assignments)}"
        )

    panel_path_source = (
        panel_assignments[0]["source"]
        if len(panel_assignments) == 1
        else None
    )

    if (
        panel_path_source
        and "04_physical_forecast_calibration_panel_streaming_sidecar_v1380"
        not in panel_path_source
    ):
        blockers.append("v1380_panel_path_not_redirected")

    # Identify direct sinks not depending on panel_path or the bound output root.
    safe_names = {"panel_path"}
    if bound_root:
        safe_names.add(bound_root)

    unsafe_sink_calls = []

    for rec in sink_dependencies:
        deps = set(rec["path_variable_dependencies"])
        if deps & safe_names:
            continue

        # If dependency is a path derived from the output root, it is safe.
        derived_names = {
            name
            for d in derived_output_paths
            for name in d["names"]
        }
        if deps & derived_names:
            continue

        unsafe_sink_calls.append(rec)

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_forecast_v1332_exact_artifact_output_root_binding",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1332_EXACT_ARTIFACT_OUTPUT_ROOT_AND_FILE_SINKS_BOUND"
            if ready
            else "V1332_ARTIFACT_OUTPUT_ROOT_BINDING_BLOCKED"
        ),
        "v1380_ephemeral": str(ephemeral),
        "v1380_ephemeral_sha256": sha256_file(ephemeral),
        "frozen_producer": str(producer),
        "frozen_producer_sha256": sha256_file(producer),
        "path_assignments": path_assignments,
        "output_root_candidates": output_root_candidates,
        "exact_output_root_variable": bound_root,
        "derived_output_paths": derived_output_paths,
        "filesystem_calls": filesystem_calls,
        "sink_dependencies": sink_dependencies,
        "unsafe_sink_calls": unsafe_sink_calls,
        "panel_path_assignment": (
            panel_assignments[0]
            if len(panel_assignments) == 1
            else None
        ),
        "v1381_failure_reconciled": {
            "failed_assumption": "summary_path variable exists",
            "actual_summary_path_variable": None,
            "resolution": (
                "redirect exact producer output root instead of guessing "
                "a summary variable name"
            ),
        },
        "sidecar_execution": False,
        "producer_source_mutation": False,
        "old_v1332_root_mutation": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "BUILD_V1383_CLI_RECOVERY_BY_REDIRECTING_EXACT_OUTPUT_ROOT"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1382_BINDING_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = (
        out_dir
        / "forecast_v1332_exact_artifact_output_root_binding_v1382.json"
    )
    write_json(out_path, result)

    print(
        "--- Forecast v1332 exact artifact output-root "
        "binding v1.0.382 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(
        f"output_root_candidate_count:      "
        f"{len(output_root_candidates)}"
    )
    print(
        f"exact_output_root_variable:       "
        f"{bound_root}"
    )

    if len(output_root_candidates) == 1:
        rec = output_root_candidates[0]
        print(
            f"output_root_assignment_line:      "
            f"{rec['line']}"
        )
        print(
            f"output_root_assignment_source:    "
            f"{rec['source']}"
        )

    print(
        f"path_assignment_count:             "
        f"{len(path_assignments)}"
    )
    print(
        f"derived_output_path_count:         "
        f"{len(derived_output_paths)}"
    )
    for rec in derived_output_paths:
        print(
            f"  derived_path:                   "
            f"{rec['names']} <- "
            f"{rec['derived_from_output_roots']} "
            f"@ line {rec['line']}"
        )

    print(
        f"filesystem_call_count:             "
        f"{len(filesystem_calls)}"
    )
    print(
        f"sink_dependency_count:             "
        f"{len(sink_dependencies)}"
    )
    print(
        f"unsafe_sink_call_count:            "
        f"{len(unsafe_sink_calls)}"
    )

    print(
        f"panel_path_redirected:             "
        f"{not any(b == 'v1380_panel_path_not_redirected' for b in blockers)}"
    )
    print(
        "v1381_summary_path_assumption:     "
        "REJECTED"
    )
    print(
        "sidecar_execution:                False"
    )
    print(
        "old_v1332_root_mutation:          False"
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

    print()
    print("--- path assignments ---")
    for rec in path_assignments:
        print(
            f"[{rec['line']}-{rec['end_line']}] "
            f"{rec['names']}: {rec['source']}"
        )

    print()
    print("--- filesystem sink dependencies ---")
    for rec in sink_dependencies:
        print(
            f"[{rec['line']}] {rec['name']} "
            f"deps={rec['path_variable_dependencies']} "
            f"source={rec['source'][:400]}"
        )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
