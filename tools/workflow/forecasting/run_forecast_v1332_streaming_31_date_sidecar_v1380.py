
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.380"

PRODUCER_REL = Path(
    "tools/workflow/forecasting/"
    "run_physical_forecast_calibration_panel_binding_v1332.py"
)
EXPECTED_PRODUCER_SHA = (
    "db07cfb3518ec5ab766c66c50eba9dd0ad92833f213a6fecc909fc7625a7dd3d"
)

V1375_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_exact_producer_join_binding_v1375/"
    "forecast_v1332_exact_producer_join_binding_v1375.json"
)
V1376_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_exact_scope_output_binding_v1376/"
    "forecast_v1332_exact_scope_output_binding_v1376.json"
)
V1379_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_exact_output_sink_row_binding_v1379/"
    "forecast_v1332_exact_output_sink_row_binding_v1379.json"
)

OLD_PANEL_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_binding_v1332/"
    "physical_forecast_calibration_panel_v1332.jsonl"
)
ORIGINAL_AUTH_REL = Path(
    "artifacts/current_run/"
    "04_v148_full_history_materialization_design_wide_v1256/"
    "required_forecast_decision_dates_v1256.json"
)
CORRECTED_AUTH_REL = Path(
    "artifacts/current_run/"
    "04_v1256_corrected_current_scope_date_authority_v1358/"
    "required_forecast_decision_dates_current_scope_v1358.json"
)
V1314_TARGET_REL = Path(
    "artifacts/current_run/"
    "04_physical_surface_semantic_closure_v1314/"
    "historical_physical_surface_forward_targets_canonical_v1314.jsonl"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1380"
)
SIDECAR_NAME = (
    "physical_forecast_calibration_panel_additive_31_dates_v1380.jsonl"
)
EPHEMERAL_NAME = (
    "run_physical_forecast_calibration_panel_binding_v1332_"
    "streaming_sidecar_v1380_ephemeral.py"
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


def snapshot(path: Path) -> dict[str, Any]:
    return {
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "mtime_ns": path.stat().st_mtime_ns,
    }


def find_date_list(obj: Any) -> list[str]:
    if isinstance(obj, dict):
        for key in (
            "dates",
            "required_dates",
            "required_forecast_decision_dates",
            "target_dates",
        ):
            value = obj.get(key)
            if (
                isinstance(value, list)
                and value
                and all(isinstance(x, str) for x in value)
            ):
                return value
        for value in obj.values():
            found = find_date_list(value)
            if found:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = find_date_list(value)
            if found:
                return found
    return []


def parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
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


def node_source(source: str, node: ast.AST) -> str:
    return ast.get_source_segment(source, node) or ""


def find_main(tree: ast.Module) -> ast.FunctionDef:
    matches = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "main"
    ]
    if len(matches) != 1:
        raise RuntimeError(f"expected one main(), found {len(matches)}")
    return matches[0]


def find_output_assignment(
    source: str,
    tree: ast.Module,
) -> tuple[ast.Assign, str]:
    parents = parent_map(tree)
    literals = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and OUTPUT_MARKER in node.value
    ]
    if len(literals) != 1:
        raise RuntimeError(
            f"expected one output literal, found {len(literals)}"
        )

    stmt = enclosing_statement(literals[0], parents)
    if not isinstance(stmt, ast.Assign):
        raise RuntimeError(
            "output literal enclosing statement is not Assign: "
            f"{type(stmt).__name__}"
        )

    names = [
        target.id
        for target in stmt.targets
        if isinstance(target, ast.Name)
    ]
    if names != ["panel_path"]:
        raise RuntimeError(
            f"output assignment target changed: {names}"
        )

    return stmt, node_source(source, stmt)


def find_panel_with_statement(
    source: str,
    main_fn: ast.FunctionDef,
) -> ast.With:
    candidates = []
    for node in ast.walk(main_fn):
        if not isinstance(node, ast.With):
            continue
        seg = node_source(source, node)
        if "panel_path.open" in seg:
            candidates.append(node)

    if len(candidates) != 1:
        raise RuntimeError(
            "expected exactly one with panel_path.open sink, "
            f"found {len(candidates)}"
        )
    return candidates[0]


def find_forecast_partition_loop(
    source: str,
    panel_with: ast.With,
) -> ast.For:
    candidates = []

    for node in ast.walk(panel_with):
        if not isinstance(node, ast.For):
            continue

        iter_seg = node_source(source, node.iter)
        target_seg = node_source(source, node.target)

        if (
            "forecast_files.items()" in iter_seg
            and "partition_date" in target_seg
            and "replay_path" in target_seg
        ):
            candidates.append(node)

    if len(candidates) != 1:
        raise RuntimeError(
            "expected exactly one forecast_files partition loop, "
            f"found {len(candidates)}"
        )

    return candidates[0]


def replace_statement_lines(
    source: str,
    stmt: ast.stmt,
    replacement_lines: list[str],
) -> str:
    lines = source.splitlines()
    start = stmt.lineno - 1
    end = (stmt.end_lineno or stmt.lineno)
    original_line = lines[start]
    indent = original_line[
        : len(original_line) - len(original_line.lstrip())
    ]
    repl = [indent + line if line else "" for line in replacement_lines]
    lines[start:end] = repl
    patched = "\n".join(lines)
    if source.endswith("\n"):
        patched += "\n"
    return patched


def insert_before_statement(
    source: str,
    stmt: ast.stmt,
    insertion_lines: list[str],
) -> str:
    lines = source.splitlines()
    idx = stmt.lineno - 1
    original_line = lines[idx]
    indent = original_line[
        : len(original_line) - len(original_line.lstrip())
    ]
    ins = [indent + line if line else "" for line in insertion_lines]
    lines[idx:idx] = ins
    patched = "\n".join(lines)
    if source.endswith("\n"):
        patched += "\n"
    return patched


def build_ephemeral(
    source: str,
    sidecar_path: Path,
    additive_dates: list[str],
) -> tuple[str, dict[str, Any]]:
    # Bind source before any patch.
    tree = ast.parse(source)
    main_fn = find_main(tree)
    output_stmt, output_stmt_source = find_output_assignment(
        source, tree
    )
    panel_with = find_panel_with_statement(source, main_fn)
    partition_loop = find_forecast_partition_loop(
        source, panel_with
    )

    binding = {
        "output_assignment_line": output_stmt.lineno,
        "output_assignment_end_line": output_stmt.end_lineno,
        "output_assignment_source": output_stmt_source,
        "panel_sink_with_line": panel_with.lineno,
        "panel_sink_with_end_line": panel_with.end_lineno,
        "partition_loop_line": partition_loop.lineno,
        "partition_loop_end_line": partition_loop.end_lineno,
        "partition_loop_iter_source": node_source(
            source, partition_loop.iter
        ),
        "partition_loop_target_source": node_source(
            source, partition_loop.target
        ),
    }

    # Patch the COMPLETE output assignment statement to an absolute sidecar
    # Path. This guarantees no file is written into the old v1332 artifact dir.
    output_replacement = [
        f"panel_path = Path({str(sidecar_path)!r})"
    ]
    patched = replace_statement_lines(
        source,
        output_stmt,
        output_replacement,
    )
    ast.parse(patched)

    # Re-bind after line-number changes from the output assignment replacement.
    tree2 = ast.parse(patched)
    main2 = find_main(tree2)
    panel_with2 = find_panel_with_statement(patched, main2)
    partition_loop2 = find_forecast_partition_loop(
        patched, panel_with2
    )

    # Filter the producer-native partition dictionary BEFORE the existing
    # streaming output sink. No row-construction code is changed.
    exact_dates_repr = repr(additive_dates)
    scope_guard = [
        "# v1380 exact 31-date streaming sidecar scope guard",
        f"_v1380_allowed_dates = set({exact_dates_repr})",
        (
            "forecast_files = {"
            "_d: _p for _d, _p in forecast_files.items() "
            "if _d in _v1380_allowed_dates}"
        ),
        (
            "if sorted(forecast_files) != "
            "sorted(_v1380_allowed_dates):"
        ),
        "    raise RuntimeError(",
        "        'v1380 forecast_files scope mismatch: '",
        "        f'found={sorted(forecast_files)} '",
        "        f'expected={sorted(_v1380_allowed_dates)}'",
        "    )",
    ]

    patched = insert_before_statement(
        patched,
        panel_with2,
        scope_guard,
    )

    # Mandatory parse before derivative creation/execution.
    ast.parse(patched)

    # Re-bind once more and prove the existing streaming loop is untouched.
    tree3 = ast.parse(patched)
    main3 = find_main(tree3)
    panel_with3 = find_panel_with_statement(patched, main3)
    partition_loop3 = find_forecast_partition_loop(
        patched, panel_with3
    )

    binding["patched_panel_sink_with_line"] = panel_with3.lineno
    binding["patched_partition_loop_line"] = partition_loop3.lineno
    binding["patched_partition_loop_iter_source"] = node_source(
        patched, partition_loop3.iter
    )
    binding["streaming_loop_semantics_unchanged"] = (
        "forecast_files.items()"
        in binding["patched_partition_loop_iter_source"]
    )
    binding["scope_control_variable"] = "forecast_files"
    binding["sidecar_path"] = str(sidecar_path)

    if not binding["streaming_loop_semantics_unchanged"]:
        raise RuntimeError(
            "streaming partition-loop semantics changed unexpectedly"
        )

    return patched, binding


def summarize_sidecar(path: Path) -> dict[str, Any]:
    row_count = 0
    dates = set()
    missing_join = 0
    missing_chronology = 0
    chronology_failures = 0
    keys = set()
    symbol_count = set()
    horizon_count = set()

    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue

            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue

            row_count += 1
            keys.update(obj.keys())

            d = obj.get("decision_date")
            r = obj.get("target_realization_date")
            s = obj.get("symbol")
            h = obj.get("horizon")

            if isinstance(d, str):
                dates.add(d)
            if isinstance(s, str):
                symbol_count.add(s)
            if h is not None:
                horizon_count.add(h)

            if any(
                key not in obj
                for key in ("symbol", "decision_date", "horizon")
            ):
                missing_join += 1

            if not isinstance(d, str) or not isinstance(r, str):
                missing_chronology += 1
            elif r <= d:
                chronology_failures += 1

    return {
        "row_count": row_count,
        "decision_dates": sorted(dates),
        "decision_date_count": len(dates),
        "symbol_count": len(symbol_count),
        "horizons": sorted(horizon_count),
        "key_union": sorted(keys),
        "join_keys_missing_row_count": missing_join,
        "chronology_missing_row_count": missing_chronology,
        "chronology_failure_row_count": chronology_failures,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    producer = repo / PRODUCER_REL
    v1375_path = repo / V1375_REL
    v1376_path = repo / V1376_REL
    v1379_path = repo / V1379_REL
    old_panel = repo / OLD_PANEL_REL
    original_auth = repo / ORIGINAL_AUTH_REL
    corrected_auth = repo / CORRECTED_AUTH_REL
    target = repo / V1314_TARGET_REL

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)
    sidecar = out_dir / SIDECAR_NAME
    ephemeral = out_dir / EPHEMERAL_NAME

    for label, path in (
        ("producer", producer),
        ("v1375", v1375_path),
        ("v1376", v1376_path),
        ("v1379", v1379_path),
        ("old panel", old_panel),
        ("original authority", original_auth),
        ("corrected authority", corrected_auth),
        ("v1314 target", target),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    if sha256_file(producer) != EXPECTED_PRODUCER_SHA:
        raise RuntimeError("frozen v1332 producer SHA mismatch")

    v1375 = read_json(v1375_path)
    v1376 = read_json(v1376_path)
    v1379 = read_json(v1379_path)

    if v1375.get("is_ready") is not True:
        raise RuntimeError("v1375 is not ready")
    if v1376.get("is_ready") is not True:
        raise RuntimeError("v1376 is not ready")

    # v1379 is expected to be blocked by its now-understood false premise:
    # it searched for a row collection in a streaming writer.
    if (
        v1379.get("decision")
        != "V1332_EXACT_OUTPUT_SINK_ROW_BINDING_BLOCKED"
    ):
        raise RuntimeError("v1379 diagnostic decision unexpected")

    if v1379.get("output_path_variable") != "panel_path":
        raise RuntimeError("v1379 output path variable is not panel_path")

    blockers1379 = v1379.get("blockers") or []
    if blockers1379 != [
        "exact_output_row_collection_not_uniquely_bound"
    ]:
        raise RuntimeError(
            f"v1379 had unexpected blockers: {blockers1379}"
        )

    old_dates = find_date_list(read_json(original_auth))
    corrected_dates = find_date_list(read_json(corrected_auth))

    if len(old_dates) != 1282:
        raise RuntimeError("old authority count is not 1282")
    if len(corrected_dates) != 1313:
        raise RuntimeError("corrected authority count is not 1313")

    additions = sorted(
        set(corrected_dates) - set(old_dates)
    )

    if len(additions) != 31:
        raise RuntimeError(
            f"additive date count is {len(additions)}, expected 31"
        )
    if additions[0] != "2022-01-20":
        raise RuntimeError("first additive date is not 2022-01-20")
    if additions[-1] != "2026-08-21":
        raise RuntimeError("last additive date is not 2026-08-21")

    producer_before = snapshot(producer)
    old_panel_before = snapshot(old_panel)
    target_before = snapshot(target)

    source = producer.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    patched, binding = build_ephemeral(
        source,
        sidecar,
        additions,
    )

    # The sidecar path must be absolute and outside the old v1332 root.
    if old_panel.parent in sidecar.parents:
        raise RuntimeError(
            "sidecar path incorrectly resides in old v1332 artifact root"
        )

    ephemeral.write_text(
        patched,
        encoding="utf-8",
        newline="\n",
    )

    preflight = {
        "artifact_type":
            "signalforge_v1332_streaming_31_date_sidecar_preflight",
        "runtime_version": VERSION,
        "is_ready": True,
        "decision":
            "V1332_STREAMING_31_DATE_SIDECAR_EPHEMERAL_READY",
        "frozen_producer": str(producer),
        "frozen_producer_sha256": producer_before["sha256"],
        "ephemeral_derivative": str(ephemeral),
        "ephemeral_derivative_sha256": sha256_file(ephemeral),
        "sidecar": str(sidecar),
        "exact_additive_dates": additions,
        "streaming_scope_binding": binding,
        "v1379_reconciliation": {
            "prior_blocker":
                "exact_output_row_collection_not_uniquely_bound",
            "reconciled_reason":
                "producer streams output_row directly inside forecast_files loop; "
                "no aggregate row collection exists",
            "correct_scope_control":
                "forecast_files",
        },
        "producer_source_mutation": False,
        "old_panel_mutation_authorized": False,
        "v1314_target_mutation_authorized": False,
        "full_v1332_rebuild_authorized": False,
        "historical_forecast_replay_required": False,
        "workflow_mutation": False,
    }

    preflight_path = (
        out_dir
        / "v1332_streaming_31_date_sidecar_preflight_v1380.json"
    )
    write_json(preflight_path, preflight)

    print("--- v1332 streaming 31-date sidecar v1.0.380 preflight ---")
    print("is_ready:                         True")
    print("decision:                         V1332_STREAMING_31_DATE_SIDECAR_EPHEMERAL_READY")
    print(f"exact_additive_date_count:        {len(additions)}")
    print(f"first_additive_date:              {additions[0]}")
    print(f"last_additive_date:               {additions[-1]}")
    print(f"scope_control_variable:           {binding['scope_control_variable']}")
    print(f"output_path_variable:             panel_path")
    print(f"partition_loop_iter:              {binding['partition_loop_iter_source']}")
    print(f"streaming_loop_unchanged:         {binding['streaming_loop_semantics_unchanged']}")
    print(f"sidecar:                          {sidecar}")
    print("old_panel_mutation:               NOT_AUTHORIZED")
    print("producer_source_mutation:         False")
    print("historical_forecast_replay:       False")
    print(f"preflight_evidence:               {preflight_path}")

    if sidecar.exists():
        sidecar.unlink()

    proc = subprocess.run(
        [sys.executable, "-u", str(ephemeral)],
        cwd=str(repo),
        text=True,
        capture_output=True,
    )

    stdout_path = out_dir / "ephemeral_stdout_v1380.txt"
    stderr_path = out_dir / "ephemeral_stderr_v1380.txt"
    stdout_path.write_text(proc.stdout, encoding="utf-8")
    stderr_path.write_text(proc.stderr, encoding="utf-8")

    if proc.returncode != 0:
        raise RuntimeError(
            "v1380 ephemeral derivative failed with exit code "
            f"{proc.returncode}; stdout={stdout_path}; stderr={stderr_path}"
        )

    if not sidecar.is_file():
        raise RuntimeError(
            f"expected sidecar was not created: {sidecar}"
        )

    summary = summarize_sidecar(sidecar)

    blockers = []

    if summary["decision_dates"] != additions:
        blockers.append("sidecar_exact_31_date_set_mismatch")
    if summary["decision_date_count"] != 31:
        blockers.append("sidecar_decision_date_count_not_31")
    if summary["row_count"] <= 0:
        blockers.append("sidecar_row_count_zero")
    if summary["join_keys_missing_row_count"] != 0:
        blockers.append("sidecar_join_keys_missing")
    if summary["chronology_missing_row_count"] != 0:
        blockers.append("sidecar_chronology_fields_missing")
    if summary["chronology_failure_row_count"] != 0:
        blockers.append("sidecar_chronology_failure")

    producer_after = snapshot(producer)
    old_panel_after = snapshot(old_panel)
    target_after = snapshot(target)

    if producer_before != producer_after:
        blockers.append("frozen_producer_changed")
    if old_panel_before != old_panel_after:
        blockers.append("old_v1332_panel_changed")
    if target_before != target_after:
        blockers.append("v1314_target_changed")

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v1332_streaming_31_date_additive_calibration_sidecar",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1332_STREAMING_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_READY"
            if ready
            else
            "V1332_STREAMING_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_BLOCKED"
        ),
        "sidecar": str(sidecar),
        "sidecar_sha256": sha256_file(sidecar),
        "sidecar_size_bytes": sidecar.stat().st_size,
        "sidecar_summary": summary,
        "exact_additive_dates": additions,
        "streaming_scope_binding": binding,
        "old_panel_unchanged": old_panel_before == old_panel_after,
        "producer_unchanged": producer_before == producer_after,
        "v1314_target_unchanged": target_before == target_after,
        "full_v1332_rebuild": False,
        "historical_forecast_replay": False,
        "workflow_mutation": False,
        "ephemeral_returncode": proc.returncode,
        "ephemeral_stdout": str(stdout_path),
        "ephemeral_stderr": str(stderr_path),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "VALIDATE_LOGICAL_COMBINED_V1332_PLUS_V1380_CALIBRATION_PANEL"
            if ready
            else
            "RECONCILE_ONLY_REPORTED_V1380_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "v1332_streaming_31_date_additive_calibration_sidecar_v1380.json"
    )
    write_json(result_path, result)

    print()
    print("--- v1332 streaming 31-date sidecar v1.0.380 result ---")
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"sidecar_size_mib:                 {sidecar.stat().st_size/(1024**2):.3f}")
    print(f"sidecar_row_count:                {summary['row_count']}")
    print(f"sidecar_decision_date_count:      {summary['decision_date_count']}")
    print(f"sidecar_first_date:               {summary['decision_dates'][0] if summary['decision_dates'] else None}")
    print(f"sidecar_last_date:                {summary['decision_dates'][-1] if summary['decision_dates'] else None}")
    print(f"sidecar_symbol_count:             {summary['symbol_count']}")
    print(f"sidecar_horizons:                 {summary['horizons']}")
    print(f"join_keys_missing_rows:           {summary['join_keys_missing_row_count']}")
    print(f"chronology_missing_rows:          {summary['chronology_missing_row_count']}")
    print(f"chronology_failure_rows:          {summary['chronology_failure_row_count']}")
    print(f"old_panel_unchanged:              {result['old_panel_unchanged']}")
    print(f"producer_unchanged:               {result['producer_unchanged']}")
    print(f"v1314_target_unchanged:           {result['v1314_target_unchanged']}")
    print("full_v1332_rebuild:               False")
    print("historical_forecast_replay:       False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
