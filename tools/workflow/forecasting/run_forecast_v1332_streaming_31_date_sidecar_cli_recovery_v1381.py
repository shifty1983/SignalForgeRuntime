
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.381"

V1380_PREFLIGHT_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1380/"
    "v1332_streaming_31_date_sidecar_preflight_v1380.json"
)
V1380_EPHEMERAL_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1380/"
    "run_physical_forecast_calibration_panel_binding_v1332_"
    "streaming_sidecar_v1380_ephemeral.py"
)
V1380_SIDECAR_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_streaming_sidecar_v1380/"
    "physical_forecast_calibration_panel_additive_31_dates_v1380.jsonl"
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
OLD_PANEL_REL = OLD_V1332_ROOT_REL / "physical_forecast_calibration_panel_v1332.jsonl"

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
    "04_physical_forecast_calibration_panel_streaming_sidecar_cli_recovery_v1381"
)
RECOVERY_EPHEMERAL_NAME = (
    "run_physical_forecast_calibration_panel_binding_v1332_"
    "streaming_sidecar_v1381_cli_recovery_ephemeral.py"
)
RECOVERY_SUMMARY_NAME = (
    "physical_forecast_calibration_panel_streaming_sidecar_"
    "producer_summary_v1381.json"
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


def file_snapshot(path: Path) -> dict[str, Any]:
    return {
        "exists": path.exists(),
        "size_bytes": path.stat().st_size if path.exists() else None,
        "sha256": sha256_file(path) if path.exists() else None,
        "mtime_ns": path.stat().st_mtime_ns if path.exists() else None,
    }


def directory_snapshot(root: Path) -> dict[str, Any]:
    records = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = str(path.relative_to(root)).replace("\\", "/")
        records[rel] = file_snapshot(path)
    return records


def replace_statement(
    source: str,
    stmt: ast.stmt,
    replacement_source: str,
) -> str:
    lines = source.splitlines()
    start = stmt.lineno - 1
    end = stmt.end_lineno or stmt.lineno
    original_line = lines[start]
    indent = original_line[
        : len(original_line) - len(original_line.lstrip())
    ]
    replacement_lines = [
        indent + line if line else ""
        for line in replacement_source.splitlines()
    ]
    lines[start:end] = replacement_lines
    patched = "\n".join(lines)
    if source.endswith("\n"):
        patched += "\n"
    return patched


def bind_and_redirect_summary(
    source: str,
    recovery_summary_path: Path,
) -> tuple[str, dict[str, Any]]:
    """
    v1380 correctly redirected panel_path but the frozen producer also writes
    its own summary evidence. Redirect that summary away from the old v1332
    artifact root before executing the already-valid sidecar derivative.
    """
    tree = ast.parse(source)

    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue

        if isinstance(node, ast.Assign):
            targets = node.targets
        else:
            targets = [node.target]

        names = [
            target.id
            for target in targets
            if isinstance(target, ast.Name)
        ]

        if "summary_path" in names:
            matches.append(node)

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one summary_path assignment, found {len(matches)}"
        )

    stmt = matches[0]
    original = ast.get_source_segment(source, stmt) or ""

    replacement = (
        f"summary_path = Path({str(recovery_summary_path)!r})"
    )

    patched = replace_statement(
        source,
        stmt,
        replacement,
    )
    ast.parse(patched)

    return patched, {
        "assignment_line": stmt.lineno,
        "assignment_end_line": stmt.end_lineno,
        "original_source": original,
        "replacement_source": replacement,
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
    row_count = 0
    dates = set()
    symbols = set()
    horizons = set()
    key_union = set()
    missing_join = 0
    missing_chronology = 0
    chronology_failures = 0
    duplicate_join_keys = 0
    seen_join_keys = set()

    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue

            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue

            row_count += 1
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

            if (
                symbol is None
                or decision is None
                or horizon is None
            ):
                missing_join += 1
            else:
                join_key = (
                    str(symbol),
                    str(decision),
                    str(horizon),
                )
                if join_key in seen_join_keys:
                    duplicate_join_keys += 1
                seen_join_keys.add(join_key)

            if (
                not isinstance(decision, str)
                or not isinstance(realization, str)
            ):
                missing_chronology += 1
            elif realization <= decision:
                chronology_failures += 1

    return {
        "row_count": row_count,
        "decision_dates": sorted(dates),
        "decision_date_count": len(dates),
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "key_union": sorted(key_union),
        "join_keys_missing_row_count": missing_join,
        "duplicate_join_key_count": duplicate_join_keys,
        "chronology_missing_row_count": missing_chronology,
        "chronology_failure_row_count": chronology_failures,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    preflight_path = repo / V1380_PREFLIGHT_REL
    v1380_ephemeral = repo / V1380_EPHEMERAL_REL
    sidecar = repo / V1380_SIDECAR_REL
    producer = repo / PRODUCER_REL
    old_root = repo / OLD_V1332_ROOT_REL
    old_panel = repo / OLD_PANEL_REL
    original_auth = repo / ORIGINAL_AUTH_REL
    corrected_auth = repo / CORRECTED_AUTH_REL
    target = repo / V1314_TARGET_REL

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    recovery_ephemeral = out_dir / RECOVERY_EPHEMERAL_NAME
    recovery_summary = out_dir / RECOVERY_SUMMARY_NAME

    for label, path, is_dir in (
        ("v1380 preflight", preflight_path, False),
        ("v1380 ephemeral", v1380_ephemeral, False),
        ("frozen producer", producer, False),
        ("old v1332 root", old_root, True),
        ("old v1332 panel", old_panel, False),
        ("old authority", original_auth, False),
        ("corrected authority", corrected_auth, False),
        ("v1314 target", target, False),
    ):
        ok = path.is_dir() if is_dir else path.is_file()
        if not ok:
            raise RuntimeError(f"{label} missing: {path}")

    preflight = read_json(preflight_path)

    if preflight.get("is_ready") is not True:
        raise RuntimeError("v1380 preflight is not ready")
    if preflight.get("decision") != (
        "V1332_STREAMING_31_DATE_SIDECAR_EPHEMERAL_READY"
    ):
        raise RuntimeError(
            f"unexpected v1380 preflight decision: {preflight.get('decision')!r}"
        )

    scope_binding = preflight.get("streaming_scope_binding") or {}
    if scope_binding.get("scope_control_variable") != "forecast_files":
        raise RuntimeError("v1380 scope control is not forecast_files")
    if scope_binding.get("streaming_loop_semantics_unchanged") is not True:
        raise RuntimeError("v1380 streaming loop was not proven unchanged")

    if sha256_file(producer) != EXPECTED_PRODUCER_SHA:
        raise RuntimeError("frozen producer SHA mismatch")

    old_dates = find_date_list(read_json(original_auth))
    corrected_dates = find_date_list(read_json(corrected_auth))
    additions = sorted(set(corrected_dates) - set(old_dates))

    if len(old_dates) != 1282:
        raise RuntimeError("old authority count is not 1282")
    if len(corrected_dates) != 1313:
        raise RuntimeError("corrected authority count is not 1313")
    if len(additions) != 31:
        raise RuntimeError("additive authority delta is not 31")
    if additions[0] != "2022-01-20":
        raise RuntimeError("first additive date is not 2022-01-20")
    if additions[-1] != "2026-08-21":
        raise RuntimeError("last additive date is not 2026-08-21")

    preflight_dates = preflight.get("exact_additive_dates")
    if preflight_dates != additions:
        raise RuntimeError("v1380 preflight additive dates do not match authorities")

    producer_before = file_snapshot(producer)
    target_before = file_snapshot(target)
    old_root_before = directory_snapshot(old_root)

    source = v1380_ephemeral.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    ast.parse(source)

    patched, summary_redirect = bind_and_redirect_summary(
        source,
        recovery_summary,
    )

    # Verify --repo is indeed required by the derivative before invocation.
    tree = ast.parse(patched)
    repo_argument_found = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        attr = func.attr if isinstance(func, ast.Attribute) else None
        if attr != "add_argument":
            continue
        for arg in node.args:
            if (
                isinstance(arg, ast.Constant)
                and arg.value == "--repo"
            ):
                repo_argument_found = True

    if not repo_argument_found:
        raise RuntimeError("ephemeral derivative does not declare --repo")

    recovery_ephemeral.write_text(
        patched,
        encoding="utf-8",
        newline="\n",
    )

    if sidecar.exists():
        sidecar.unlink()
    if recovery_summary.exists():
        recovery_summary.unlink()

    invocation = [
        sys.executable,
        "-u",
        str(recovery_ephemeral),
        "--repo",
        str(repo),
    ]

    evidence_pre = {
        "artifact_type":
            "signalforge_v1332_streaming_sidecar_cli_recovery_preflight",
        "runtime_version": VERSION,
        "is_ready": True,
        "decision":
            "V1380_STREAMING_SIDECAR_CLI_RECOVERY_READY",
        "reused_v1380_preflight": str(preflight_path),
        "reused_v1380_ephemeral": str(v1380_ephemeral),
        "recovery_ephemeral": str(recovery_ephemeral),
        "recovery_ephemeral_sha256": sha256_file(recovery_ephemeral),
        "summary_redirect": summary_redirect,
        "repo_argument_declared": repo_argument_found,
        "invocation": invocation,
        "exact_additive_dates": additions,
        "scope_control_variable": "forecast_files",
        "streaming_loop_semantics_unchanged": True,
        "old_v1332_root_mutation_authorized": False,
        "producer_mutation_authorized": False,
        "v1314_target_mutation_authorized": False,
        "historical_forecast_replay_required": False,
        "workflow_mutation": False,
    }
    pre_path = out_dir / "v1380_streaming_sidecar_cli_recovery_preflight_v1381.json"
    write_json(pre_path, evidence_pre)

    print("--- v1380 streaming sidecar CLI recovery v1.0.381 preflight ---")
    print("is_ready:                         True")
    print("decision:                         V1380_STREAMING_SIDECAR_CLI_RECOVERY_READY")
    print("v1380_scope_control:              forecast_files")
    print("v1380_streaming_loop_unchanged:   True")
    print("repo_argument_declared:           True")
    print(f"summary_redirect_line:            {summary_redirect['assignment_line']}")
    print(f"exact_additive_date_count:        {len(additions)}")
    print(f"first_additive_date:              {additions[0]}")
    print(f"last_additive_date:               {additions[-1]}")
    print(f"recovery_ephemeral:               {recovery_ephemeral}")
    print(f"preflight_evidence:               {pre_path}")

    proc = subprocess.run(
        invocation,
        cwd=str(repo),
        text=True,
        capture_output=True,
    )

    stdout_path = out_dir / "recovery_stdout_v1381.txt"
    stderr_path = out_dir / "recovery_stderr_v1381.txt"
    stdout_path.write_text(proc.stdout, encoding="utf-8")
    stderr_path.write_text(proc.stderr, encoding="utf-8")

    producer_after = file_snapshot(producer)
    target_after = file_snapshot(target)
    old_root_after = directory_snapshot(old_root)

    if proc.returncode != 0:
        result = {
            "artifact_type":
                "signalforge_v1332_streaming_sidecar_cli_recovery",
            "runtime_version": VERSION,
            "is_ready": False,
            "decision":
                "V1380_STREAMING_SIDECAR_CLI_RECOVERY_EXECUTION_BLOCKED",
            "returncode": proc.returncode,
            "stdout": str(stdout_path),
            "stderr": str(stderr_path),
            "old_v1332_root_unchanged": old_root_before == old_root_after,
            "producer_unchanged": producer_before == producer_after,
            "v1314_target_unchanged": target_before == target_after,
            "blocker_count": 1,
            "blockers": ["ephemeral_derivative_nonzero_exit"],
            "next_gate": "RECONCILE_ONLY_REPORTED_V1381_EXECUTION_BLOCKER",
        }
        result_path = out_dir / "v1332_streaming_sidecar_cli_recovery_v1381.json"
        write_json(result_path, result)

        print()
        print("--- v1380 streaming sidecar CLI recovery v1.0.381 result ---")
        print("is_ready:                         False")
        print("decision:                         V1380_STREAMING_SIDECAR_CLI_RECOVERY_EXECUTION_BLOCKED")
        print(f"returncode:                       {proc.returncode}")
        print(f"old_v1332_root_unchanged:         {result['old_v1332_root_unchanged']}")
        print(f"producer_unchanged:               {result['producer_unchanged']}")
        print(f"v1314_target_unchanged:           {result['v1314_target_unchanged']}")
        print("blocker_count:                     1")
        print("  BLOCKER: ephemeral_derivative_nonzero_exit")
        print(f"stderr:                           {stderr_path}")
        print(f"stdout:                           {stdout_path}")
        print(f"evidence:                         {result_path}")
        return 1

    if not sidecar.is_file():
        raise RuntimeError(f"sidecar not produced: {sidecar}")

    summary = summarize_sidecar(sidecar)
    old_panel_keys = first_jsonl_keys(old_panel)

    blockers = []

    if summary["decision_dates"] != additions:
        blockers.append("sidecar_exact_date_set_mismatch")
    if summary["decision_date_count"] != 31:
        blockers.append("sidecar_decision_date_count_not_31")
    if summary["row_count"] <= 0:
        blockers.append("sidecar_row_count_zero")
    if summary["join_keys_missing_row_count"] != 0:
        blockers.append("sidecar_join_keys_missing")
    if summary["duplicate_join_key_count"] != 0:
        blockers.append("sidecar_duplicate_symbol_date_horizon_keys")
    if summary["chronology_missing_row_count"] != 0:
        blockers.append("sidecar_chronology_fields_missing")
    if summary["chronology_failure_row_count"] != 0:
        blockers.append("sidecar_chronology_failure")
    if summary["key_union"] != old_panel_keys:
        blockers.append("sidecar_schema_not_exact_old_panel_schema")

    if old_root_before != old_root_after:
        blockers.append("old_v1332_root_changed")
    if producer_before != producer_after:
        blockers.append("frozen_producer_changed")
    if target_before != target_after:
        blockers.append("v1314_target_changed")

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v1332_streaming_31_date_sidecar_cli_recovery",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1332_STREAMING_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_READY"
            if ready
            else "V1332_STREAMING_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_BLOCKED"
        ),
        "recovery_from_v1380": {
            "failure":
                "ephemeral argparse exit code 2 because required --repo was omitted",
            "fix":
                "reuse v1380 AST-validated streaming derivative and invoke with --repo",
            "sidecar_design_changed": False,
        },
        "reused_v1380_preflight": str(preflight_path),
        "recovery_ephemeral": str(recovery_ephemeral),
        "recovery_ephemeral_sha256": sha256_file(recovery_ephemeral),
        "summary_redirect": summary_redirect,
        "sidecar": str(sidecar),
        "sidecar_sha256": sha256_file(sidecar),
        "sidecar_size_bytes": sidecar.stat().st_size,
        "sidecar_summary": summary,
        "old_panel_schema_keys": old_panel_keys,
        "exact_additive_dates": additions,
        "scope_control_variable": "forecast_files",
        "streaming_loop_semantics_unchanged": True,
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
            "VALIDATE_LOGICAL_COMBINED_V1332_PLUS_V1380_SIDECAR_CALIBRATION_PANEL"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1381_BLOCKERS"
        ),
    }

    result_path = out_dir / "v1332_streaming_sidecar_cli_recovery_v1381.json"
    write_json(result_path, result)

    print()
    print("--- v1380 streaming sidecar CLI recovery v1.0.381 result ---")
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print("v1380_cli_failure_reconciled:     True")
    print("sidecar_design_changed:           False")
    print(f"sidecar_size_mib:                 {sidecar.stat().st_size/(1024**2):.3f}")
    print(f"sidecar_row_count:                {summary['row_count']}")
    print(f"sidecar_decision_date_count:      {summary['decision_date_count']}")
    print(f"sidecar_first_date:               {summary['decision_dates'][0] if summary['decision_dates'] else None}")
    print(f"sidecar_last_date:                {summary['decision_dates'][-1] if summary['decision_dates'] else None}")
    print(f"sidecar_symbol_count:             {summary['symbol_count']}")
    print(f"sidecar_horizons:                 {summary['horizons']}")
    print(f"join_keys_missing_rows:           {summary['join_keys_missing_row_count']}")
    print(f"duplicate_join_keys:              {summary['duplicate_join_key_count']}")
    print(f"chronology_missing_rows:          {summary['chronology_missing_row_count']}")
    print(f"chronology_failure_rows:          {summary['chronology_failure_row_count']}")
    print(f"schema_exact_old_panel:           {summary['key_union'] == old_panel_keys}")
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
