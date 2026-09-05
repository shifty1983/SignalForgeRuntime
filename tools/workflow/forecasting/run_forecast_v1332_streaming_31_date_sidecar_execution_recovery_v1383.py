
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.383"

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
V1382_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_exact_artifact_output_root_binding_v1382/"
    "forecast_v1332_exact_artifact_output_root_binding_v1382.json"
)

PRODUCER_REL = Path(
    "tools/workflow/forecasting/"
    "run_physical_forecast_calibration_panel_binding_v1332.py"
)
EXPECTED_PRODUCER_SHA = (
    "db07cfb3518ec5ab766c66c50eba9dd0ad92833f213a6fecc909fc7625a7dd3d"
)

OLD_V1332_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_binding_v1332"
)
OLD_PANEL_REL = (
    OLD_V1332_ROOT_REL / "physical_forecast_calibration_panel_v1332.jsonl"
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
TARGET_REL = Path(
    "artifacts/current_run/"
    "04_physical_surface_semantic_closure_v1314/"
    "historical_physical_surface_forward_targets_canonical_v1314.jsonl"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1383"
)
SIDECAR_NAME = (
    "physical_forecast_calibration_panel_additive_31_dates_v1383.jsonl"
)
PRODUCER_EVIDENCE_NAME = (
    "physical_forecast_calibration_panel_binding_v1383_producer.json"
)
EPHEMERAL_NAME = (
    "run_physical_forecast_calibration_panel_binding_v1332_"
    "streaming_sidecar_v1383_ephemeral.py"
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


def snapshot_file(path: Path) -> dict[str, Any]:
    return {
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "mtime_ns": path.stat().st_mtime_ns,
    }


def snapshot_dir(root: Path) -> dict[str, Any]:
    return {
        str(path.relative_to(root)).replace("\\", "/"): snapshot_file(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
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


def assigned_names(stmt: ast.AST) -> list[str]:
    if isinstance(stmt, ast.Assign):
        targets = stmt.targets
    elif isinstance(stmt, ast.AnnAssign):
        targets = [stmt.target]
    else:
        return []

    return [
        target.id
        for target in targets
        if isinstance(target, ast.Name)
    ]


def replace_assignment(
    source: str,
    variable_name: str,
    replacement_source: str,
) -> tuple[str, dict[str, Any]]:
    tree = ast.parse(source)

    matches = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        if variable_name in assigned_names(node):
            matches.append(node)

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one {variable_name} assignment, "
            f"found {len(matches)}"
        )

    stmt = matches[0]
    lines = source.splitlines()
    start = stmt.lineno - 1
    end = stmt.end_lineno or stmt.lineno
    indent = lines[start][
        : len(lines[start]) - len(lines[start].lstrip())
    ]

    replacement_lines = [
        indent + line if line else ""
        for line in replacement_source.splitlines()
    ]

    original = ast.get_source_segment(source, stmt) or ""
    lines[start:end] = replacement_lines

    patched = "\n".join(lines)
    if source.endswith("\n"):
        patched += "\n"

    ast.parse(patched)

    return patched, {
        "variable": variable_name,
        "line": stmt.lineno,
        "end_line": stmt.end_lineno,
        "original_source": original,
        "replacement_source": replacement_source,
    }


def first_jsonl_keys(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                return sorted(obj.keys())
    return []


def summarize_sidecar(path: Path) -> dict[str, Any]:
    rows = 0
    dates = set()
    symbols = set()
    horizons = set()
    key_union = set()
    missing_join = 0
    duplicate_join = 0
    missing_chronology = 0
    chronology_failures = 0
    seen_join = set()

    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue

            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue

            rows += 1
            key_union.update(obj.keys())

            symbol = obj.get("symbol")
            decision = obj.get("decision_date")
            horizon = obj.get("horizon")
            realization = obj.get("target_realization_date")

            if isinstance(symbol, str):
                symbols.add(symbol)
            if isinstance(decision, str):
                dates.add(decision)
            if horizon is not None:
                horizons.add(horizon)

            if symbol is None or decision is None or horizon is None:
                missing_join += 1
            else:
                key = (str(symbol), str(decision), str(horizon))
                if key in seen_join:
                    duplicate_join += 1
                seen_join.add(key)

            if (
                not isinstance(decision, str)
                or not isinstance(realization, str)
            ):
                missing_chronology += 1
            elif realization <= decision:
                chronology_failures += 1

    return {
        "row_count": rows,
        "decision_dates": sorted(dates),
        "decision_date_count": len(dates),
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "key_union": sorted(key_union),
        "join_keys_missing_row_count": missing_join,
        "duplicate_join_key_count": duplicate_join,
        "chronology_missing_row_count": missing_chronology,
        "chronology_failure_row_count": chronology_failures,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1380_ephemeral = repo / V1380_EPHEMERAL_REL
    v1380_preflight_path = repo / V1380_PREFLIGHT_REL
    v1382_path = repo / V1382_REL
    producer = repo / PRODUCER_REL
    old_root = repo / OLD_V1332_ROOT_REL
    old_panel = repo / OLD_PANEL_REL
    original_auth = repo / ORIGINAL_AUTH_REL
    corrected_auth = repo / CORRECTED_AUTH_REL
    target = repo / TARGET_REL

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    sidecar = out_dir / SIDECAR_NAME
    producer_evidence = out_dir / PRODUCER_EVIDENCE_NAME
    ephemeral = out_dir / EPHEMERAL_NAME

    for label, path, is_dir in (
        ("v1380 ephemeral", v1380_ephemeral, False),
        ("v1380 preflight", v1380_preflight_path, False),
        ("v1382 evidence", v1382_path, False),
        ("frozen producer", producer, False),
        ("old v1332 root", old_root, True),
        ("old v1332 panel", old_panel, False),
        ("original date authority", original_auth, False),
        ("corrected date authority", corrected_auth, False),
        ("v1314 target", target, False),
    ):
        ok = path.is_dir() if is_dir else path.is_file()
        if not ok:
            raise RuntimeError(f"{label} missing: {path}")

    if sha256_file(producer) != EXPECTED_PRODUCER_SHA:
        raise RuntimeError("frozen v1332 producer SHA mismatch")

    v1380_preflight = read_json(v1380_preflight_path)
    v1382 = read_json(v1382_path)

    if v1380_preflight.get("is_ready") is not True:
        raise RuntimeError("v1380 preflight not ready")
    if v1380_preflight.get("decision") != (
        "V1332_STREAMING_31_DATE_SIDECAR_EPHEMERAL_READY"
    ):
        raise RuntimeError("v1380 preflight decision mismatch")

    scope_binding = v1380_preflight.get("streaming_scope_binding") or {}
    if scope_binding.get("scope_control_variable") != "forecast_files":
        raise RuntimeError("v1380 scope control is not forecast_files")
    if scope_binding.get("streaming_loop_semantics_unchanged") is not True:
        raise RuntimeError("v1380 streaming loop not proven unchanged")

    if v1382.get("is_ready") is not True:
        raise RuntimeError("v1382 is not ready")
    if v1382.get("decision") != (
        "V1332_EXACT_ARTIFACT_OUTPUT_ROOT_AND_FILE_SINKS_BOUND"
    ):
        raise RuntimeError("v1382 decision mismatch")
    if v1382.get("exact_output_root_variable") != "out_dir":
        raise RuntimeError("v1382 exact output-root variable is not out_dir")

    # The two v1382 "unsafe sink" classifications are row serialization,
    # not independent filesystem destinations. Require the observed count and
    # exact filesystem sink shape before proceeding.
    unsafe = v1382.get("unsafe_sink_calls") or []
    if len(unsafe) != 2:
        raise RuntimeError(
            f"unexpected v1382 unsafe sink count: {len(unsafe)}"
        )
    for rec in unsafe:
        src = (rec.get("source") or "").lower()
        if not (
            "output_row" in src
            and ("write" in src or "json.dumps" in src)
        ):
            raise RuntimeError(
                f"unexpected unsafe sink classification: {rec}"
            )

    old_dates = find_date_list(read_json(original_auth))
    corrected_dates = find_date_list(read_json(corrected_auth))
    additions = sorted(set(corrected_dates) - set(old_dates))

    if len(old_dates) != 1282:
        raise RuntimeError("old date authority count is not 1282")
    if len(corrected_dates) != 1313:
        raise RuntimeError("corrected date authority count is not 1313")
    if len(additions) != 31:
        raise RuntimeError("additive date count is not 31")
    if additions[0] != "2022-01-20":
        raise RuntimeError("first additive date mismatch")
    if additions[-1] != "2026-08-21":
        raise RuntimeError("last additive date mismatch")
    if v1380_preflight.get("exact_additive_dates") != additions:
        raise RuntimeError("v1380 additive date set mismatch")

    old_root_before = snapshot_dir(old_root)
    producer_before = snapshot_file(producer)
    target_before = snapshot_file(target)

    source = v1380_ephemeral.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    ast.parse(source)

    # Redirect the whole producer evidence root first.
    patched, out_dir_patch = replace_assignment(
        source,
        "out_dir",
        f"out_dir = Path({str(out_dir)!r}).resolve()",
    )

    # Redirect panel_path into the same fresh v1383 artifact root.
    patched, panel_path_patch = replace_assignment(
        patched,
        "panel_path",
        f"panel_path = Path({str(sidecar)!r})",
    )

    # The producer derives result_path from out_dir with its old filename.
    # Redirect result_path explicitly so lineage is clear and filename is v1383.
    patched, result_path_patch = replace_assignment(
        patched,
        "result_path",
        f"result_path = Path({str(producer_evidence)!r})",
    )

    # Confirm required CLI argument is declared.
    tree = ast.parse(patched)
    repo_arg_declared = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_argument"
        ):
            continue
        for arg in node.args:
            if (
                isinstance(arg, ast.Constant)
                and arg.value == "--repo"
            ):
                repo_arg_declared = True

    if not repo_arg_declared:
        raise RuntimeError("patched ephemeral does not declare --repo")

    # Exact 31-date forecast_files guard must still exist.
    if "_v1380_allowed_dates" not in patched:
        raise RuntimeError("v1380 exact additive-scope guard missing")
    if "forecast_files = {" not in patched:
        raise RuntimeError("v1380 forecast_files filtering missing")

    ast.parse(patched)

    ephemeral.write_text(
        patched,
        encoding="utf-8",
        newline="\n",
    )

    preflight = {
        "artifact_type":
            "signalforge_v1332_streaming_sidecar_execution_recovery_preflight",
        "runtime_version": VERSION,
        "is_ready": True,
        "decision":
            "V1332_STREAMING_31_DATE_SIDECAR_V1383_EXECUTION_READY",
        "reused_v1380_streaming_scope":
            str(v1380_preflight_path),
        "reused_v1382_output_root_binding":
            str(v1382_path),
        "frozen_producer": str(producer),
        "frozen_producer_sha256": producer_before["sha256"],
        "ephemeral": str(ephemeral),
        "ephemeral_sha256": sha256_file(ephemeral),
        "out_dir_patch": out_dir_patch,
        "panel_path_patch": panel_path_patch,
        "result_path_patch": result_path_patch,
        "exact_additive_dates": additions,
        "scope_control_variable": "forecast_files",
        "streaming_loop_semantics_unchanged": True,
        "repo_argument_declared": True,
        "invocation": [
            sys.executable,
            "-u",
            str(ephemeral),
            "--repo",
            str(repo),
        ],
        "v1382_unsafe_sink_reconciliation": {
            "unsafe_sink_count": 2,
            "classification": "ROW_SERIALIZATION_NOT_INDEPENDENT_PATH_SINKS",
        },
        "old_v1332_root_mutation_authorized": False,
        "producer_mutation_authorized": False,
        "v1314_target_mutation_authorized": False,
        "historical_forecast_replay_required": False,
        "full_v1332_rebuild_authorized": False,
        "workflow_mutation": False,
    }

    preflight_path = (
        out_dir
        / "v1332_streaming_sidecar_execution_recovery_preflight_v1383.json"
    )
    write_json(preflight_path, preflight)

    print("--- v1332 streaming 31-date sidecar execution recovery v1.0.383 preflight ---")
    print("is_ready:                         True")
    print("decision:                         V1332_STREAMING_31_DATE_SIDECAR_V1383_EXECUTION_READY")
    print("scope_control_variable:           forecast_files")
    print("streaming_loop_unchanged:         True")
    print("exact_output_root_variable:       out_dir")
    print("repo_argument_declared:           True")
    print("v1382_unsafe_sinks:               ROW_SERIALIZATION_ONLY")
    print(f"exact_additive_date_count:        {len(additions)}")
    print(f"first_additive_date:              {additions[0]}")
    print(f"last_additive_date:               {additions[-1]}")
    print(f"sidecar:                          {sidecar}")
    print(f"producer_evidence:                {producer_evidence}")
    print(f"ephemeral:                        {ephemeral}")
    print(f"preflight_evidence:               {preflight_path}")

    if sidecar.exists():
        sidecar.unlink()
    if producer_evidence.exists():
        producer_evidence.unlink()

    invocation = [
        sys.executable,
        "-u",
        str(ephemeral),
        "--repo",
        str(repo),
    ]

    proc = subprocess.run(
        invocation,
        cwd=str(repo),
        text=True,
        capture_output=True,
    )

    stdout_path = out_dir / "ephemeral_stdout_v1383.txt"
    stderr_path = out_dir / "ephemeral_stderr_v1383.txt"
    stdout_path.write_text(proc.stdout, encoding="utf-8")
    stderr_path.write_text(proc.stderr, encoding="utf-8")

    old_root_after = snapshot_dir(old_root)
    producer_after = snapshot_file(producer)
    target_after = snapshot_file(target)

    if proc.returncode != 0:
        result = {
            "artifact_type":
                "signalforge_v1332_streaming_sidecar_execution_recovery",
            "runtime_version": VERSION,
            "is_ready": False,
            "decision":
                "V1332_STREAMING_31_DATE_SIDECAR_V1383_EXECUTION_BLOCKED",
            "returncode": proc.returncode,
            "stdout": str(stdout_path),
            "stderr": str(stderr_path),
            "old_v1332_root_unchanged": old_root_before == old_root_after,
            "producer_unchanged": producer_before == producer_after,
            "v1314_target_unchanged": target_before == target_after,
            "blocker_count": 1,
            "blockers": ["ephemeral_derivative_nonzero_exit"],
            "next_gate": "RECONCILE_ONLY_REPORTED_V1383_EXECUTION_BLOCKER",
        }
        result_path = (
            out_dir
            / "v1332_streaming_sidecar_execution_recovery_v1383.json"
        )
        write_json(result_path, result)

        print()
        print("--- v1332 streaming 31-date sidecar execution recovery v1.0.383 result ---")
        print("is_ready:                         False")
        print("decision:                         V1332_STREAMING_31_DATE_SIDECAR_V1383_EXECUTION_BLOCKED")
        print(f"returncode:                       {proc.returncode}")
        print(f"old_v1332_root_unchanged:         {result['old_v1332_root_unchanged']}")
        print(f"producer_unchanged:               {result['producer_unchanged']}")
        print(f"v1314_target_unchanged:           {result['v1314_target_unchanged']}")
        print("blocker_count:                     1")
        print("  BLOCKER: ephemeral_derivative_nonzero_exit")
        print(f"stdout:                           {stdout_path}")
        print(f"stderr:                           {stderr_path}")
        print(f"evidence:                          {result_path}")
        return 1

    if not sidecar.is_file():
        raise RuntimeError(f"v1383 sidecar missing after successful producer exit: {sidecar}")
    if not producer_evidence.is_file():
        raise RuntimeError(
            f"v1383 producer evidence missing after successful producer exit: "
            f"{producer_evidence}"
        )

    sidecar_summary = summarize_sidecar(sidecar)
    old_schema = first_jsonl_keys(old_panel)
    producer_result = read_json(producer_evidence)

    blockers = []

    if sidecar_summary["decision_dates"] != additions:
        blockers.append("sidecar_exact_31_date_set_mismatch")
    if sidecar_summary["decision_date_count"] != 31:
        blockers.append("sidecar_decision_date_count_not_31")
    if sidecar_summary["row_count"] <= 0:
        blockers.append("sidecar_row_count_zero")
    if sidecar_summary["join_keys_missing_row_count"] != 0:
        blockers.append("sidecar_join_keys_missing")
    if sidecar_summary["duplicate_join_key_count"] != 0:
        blockers.append("sidecar_duplicate_symbol_date_horizon_keys")
    if sidecar_summary["chronology_missing_row_count"] != 0:
        blockers.append("sidecar_chronology_fields_missing")
    if sidecar_summary["chronology_failure_row_count"] != 0:
        blockers.append("sidecar_chronology_failure")
    if sidecar_summary["key_union"] != old_schema:
        blockers.append("sidecar_schema_not_exact_old_v1332_schema")

    if producer_result.get("is_ready") is not True:
        blockers.append("producer_result_not_ready")
    if producer_result.get("blocker_count") != 0:
        blockers.append("producer_result_has_blockers")
    if producer_result.get("forecast_partition_count") != 31:
        blockers.append("producer_forecast_partition_count_not_31")
    if producer_result.get("forecast_partition_first_date") != additions[0]:
        blockers.append("producer_first_partition_date_mismatch")
    if producer_result.get("forecast_partition_last_date") != additions[-1]:
        blockers.append("producer_last_partition_date_mismatch")
    if producer_result.get("calibration_panel") != str(sidecar):
        blockers.append("producer_calibration_panel_path_mismatch")

    if old_root_before != old_root_after:
        blockers.append("old_v1332_root_changed")
    if producer_before != producer_after:
        blockers.append("frozen_producer_changed")
    if target_before != target_after:
        blockers.append("v1314_target_changed")

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v1332_streaming_31_date_sidecar_execution_recovery",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1332_STREAMING_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_READY"
            if ready
            else
            "V1332_STREAMING_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_BLOCKED"
        ),
        "recovery_lineage": {
            "v1380": "streaming_scope_and_panel_redirect",
            "v1381": "failed_summary_path_assumption_no_execution",
            "v1382": "exact_out_dir_and_file_sink_binding",
            "v1383": "out_dir_panel_path_result_path_redirect_plus_required_repo_cli",
        },
        "sidecar": str(sidecar),
        "sidecar_sha256": sha256_file(sidecar),
        "sidecar_size_bytes": sidecar.stat().st_size,
        "sidecar_summary": sidecar_summary,
        "producer_evidence": str(producer_evidence),
        "producer_evidence_sha256": sha256_file(producer_evidence),
        "producer_result_is_ready": producer_result.get("is_ready"),
        "producer_result_decision": producer_result.get("decision"),
        "producer_forecast_partition_count":
            producer_result.get("forecast_partition_count"),
        "producer_forecast_partition_first_date":
            producer_result.get("forecast_partition_first_date"),
        "producer_forecast_partition_last_date":
            producer_result.get("forecast_partition_last_date"),
        "exact_additive_dates": additions,
        "scope_control_variable": "forecast_files",
        "streaming_loop_semantics_unchanged": True,
        "schema_exact_old_v1332":
            sidecar_summary["key_union"] == old_schema,
        "old_v1332_root_unchanged": old_root_before == old_root_after,
        "producer_unchanged": producer_before == producer_after,
        "v1314_target_unchanged": target_before == target_after,
        "full_v1332_rebuild": False,
        "historical_forecast_replay": False,
        "workflow_mutation": False,
        "returncode": proc.returncode,
        "stdout": str(stdout_path),
        "stderr": str(stderr_path),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "VALIDATE_LOGICAL_COMBINED_V1332_PLUS_V1383_CALIBRATION_PANEL"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1383_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "v1332_streaming_sidecar_execution_recovery_v1383.json"
    )
    write_json(result_path, result)

    print()
    print("--- v1332 streaming 31-date sidecar execution recovery v1.0.383 result ---")
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"sidecar_size_mib:                 {sidecar.stat().st_size/(1024**2):.3f}")
    print(f"sidecar_row_count:                {sidecar_summary['row_count']}")
    print(f"sidecar_decision_date_count:      {sidecar_summary['decision_date_count']}")
    print(f"sidecar_first_date:               {sidecar_summary['decision_dates'][0] if sidecar_summary['decision_dates'] else None}")
    print(f"sidecar_last_date:                {sidecar_summary['decision_dates'][-1] if sidecar_summary['decision_dates'] else None}")
    print(f"sidecar_symbol_count:             {sidecar_summary['symbol_count']}")
    print(f"sidecar_horizons:                 {sidecar_summary['horizons']}")
    print(f"join_keys_missing_rows:           {sidecar_summary['join_keys_missing_row_count']}")
    print(f"duplicate_join_keys:              {sidecar_summary['duplicate_join_key_count']}")
    print(f"chronology_missing_rows:          {sidecar_summary['chronology_missing_row_count']}")
    print(f"chronology_failure_rows:          {sidecar_summary['chronology_failure_row_count']}")
    print(f"schema_exact_old_v1332:           {result['schema_exact_old_v1332']}")
    print(f"producer_result_is_ready:         {result['producer_result_is_ready']}")
    print(f"producer_partition_count:         {result['producer_forecast_partition_count']}")
    print(f"producer_partition_first_date:    {result['producer_forecast_partition_first_date']}")
    print(f"producer_partition_last_date:     {result['producer_forecast_partition_last_date']}")
    print(f"old_v1332_root_unchanged:         {result['old_v1332_root_unchanged']}")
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
