
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.377"

PRODUCER_REL = Path("tools/workflow/forecasting/run_physical_forecast_calibration_panel_binding_v1332.py")
EXPECTED_PRODUCER_SHA = "db07cfb3518ec5ab766c66c50eba9dd0ad92833f213a6fecc909fc7625a7dd3d"

V1375_REL = Path("artifacts/current_run/04_forecast_v1332_exact_producer_join_binding_v1375/forecast_v1332_exact_producer_join_binding_v1375.json")
V1376_REL = Path("artifacts/current_run/04_forecast_v1332_exact_scope_output_binding_v1376/forecast_v1332_exact_scope_output_binding_v1376.json")
OLD_PANEL_REL = Path("artifacts/current_run/04_physical_forecast_calibration_panel_binding_v1332/physical_forecast_calibration_panel_v1332.jsonl")
CORRECTED_AUTH_REL = Path("artifacts/current_run/04_v1256_corrected_current_scope_date_authority_v1358/required_forecast_decision_dates_current_scope_v1358.json")
ORIGINAL_AUTH_REL = Path("artifacts/current_run/04_v148_full_history_materialization_design_wide_v1256/required_forecast_decision_dates_v1256.json")
V1314_TARGET_REL = Path("artifacts/current_run/04_physical_surface_semantic_closure_v1314/historical_physical_surface_forward_targets_canonical_v1314.jsonl")

OUT_REL = Path("artifacts/current_run/04_physical_forecast_calibration_panel_additive_sidecar_v1377")
SIDECAR_NAME = "physical_forecast_calibration_panel_additive_31_dates_v1377.jsonl"
EPHEMERAL_NAME = "run_physical_forecast_calibration_panel_binding_v1332_sidecar_v1377_ephemeral.py"

OUTPUT_MARKER = "physical_forecast_calibration_panel_v1332.jsonl"
TARGET_MARKERS = ("historical_physical_surface_forward_targets", "physical_surface_forward_targets")
DATE_RE = re.compile(r"20\d{2}-\d{2}-\d{2}")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def find_date_list(obj: Any) -> list[str]:
    if isinstance(obj, dict):
        for key in ("dates", "required_dates", "required_forecast_decision_dates", "target_dates"):
            value = obj.get(key)
            if isinstance(value, list) and value and all(isinstance(x, str) for x in value):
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


def snapshot(path: Path) -> dict[str, Any]:
    return {
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "mtime_ns": path.stat().st_mtime_ns,
    }


def string_nodes(tree: ast.AST) -> list[ast.Constant]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def replace_literal(source: str, node: ast.Constant, replacement_value: str) -> str:
    if node.lineno != node.end_lineno:
        raise RuntimeError(f"multiline literal patch not authorized at line {node.lineno}")

    lines = source.splitlines(keepends=True)
    idx = node.lineno - 1
    line = lines[idx]
    frag = line[node.col_offset:node.end_col_offset]

    if not ((frag.startswith('"') and frag.endswith('"')) or (frag.startswith("'") and frag.endswith("'"))):
        raise RuntimeError(f"not a simple string literal at line {node.lineno}: {frag!r}")

    quote = frag[0]
    escaped = replacement_value.replace("\\", "\\\\")
    escaped = escaped.replace(quote, "\\" + quote)
    lines[idx] = line[:node.col_offset] + quote + escaped + quote + line[node.end_col_offset:]
    return "".join(lines)


def patch_output(source: str, sidecar_path: Path, repo: Path) -> tuple[str, dict[str, Any]]:
    tree = ast.parse(source)
    matches = [n for n in string_nodes(tree) if OUTPUT_MARKER in n.value]
    if len(matches) != 1:
        raise RuntimeError(f"expected one output literal; found {len(matches)}")

    node = matches[0]
    old = node.value

    if "/" not in old and "\\" not in old:
        new = sidecar_path.name
    elif re.match(r"^[A-Za-z]:[\\/]", old):
        new = str(sidecar_path.resolve())
    else:
        new = str(sidecar_path.relative_to(repo)).replace("\\", "/")

    return replace_literal(source, node, new), {"line": node.lineno, "original": old, "replacement": new}


def patch_target_if_unique(source: str, target_path: Path, repo: Path) -> tuple[str, dict[str, Any]]:
    tree = ast.parse(source)
    candidates = [
        n for n in string_nodes(tree)
        if any(marker in n.value.lower() for marker in TARGET_MARKERS)
    ]

    if any("v1314" in n.value for n in candidates):
        return source, {
            "patch_required": False,
            "reason": "producer already references v1314",
            "candidate_count": len(candidates),
        }

    if len(candidates) != 1:
        raise RuntimeError(f"physical target input not uniquely patchable: {len(candidates)} candidates")

    node = candidates[0]
    old = node.value

    if re.match(r"^[A-Za-z]:[\\/]", old):
        new = str(target_path.resolve())
    else:
        new = str(target_path.relative_to(repo)).replace("\\", "/")

    return replace_literal(source, node, new), {
        "patch_required": True,
        "line": node.lineno,
        "original": old,
        "replacement": new,
    }


def inject_output_filter(source: str, additive_dates: list[str]) -> tuple[str, dict[str, Any]]:
    tree = ast.parse(source)
    main_fn = next(
        (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main"),
        None,
    )
    if main_fn is None:
        raise RuntimeError("main() not found")

    output_nodes = [n for n in string_nodes(tree) if SIDECAR_NAME in n.value]
    if len(output_nodes) != 1:
        raise RuntimeError(f"patched sidecar output literal not unique: {len(output_nodes)}")

    output_line = output_nodes[0].lineno

    list_vars = set()
    append_vars = set()

    for node in ast.walk(main_fn):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if not isinstance(target, ast.Name):
                    continue
                if isinstance(node.value, ast.List):
                    list_vars.add(target.id)
                elif (
                    isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Name)
                    and node.value.func.id == "list"
                ):
                    list_vars.add(target.id)

        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "append" and isinstance(node.func.value, ast.Name):
                append_vars.add(node.func.value.id)

    candidates = sorted(list_vars & append_vars)
    lines = source.splitlines()

    scored = []
    for name in candidates:
        score = 0
        refs = []
        for i, line in enumerate(lines, 1):
            if name in line:
                refs.append(i)
                if abs(i - output_line) <= 35:
                    score += 3
                if ".append(" in line:
                    score += 1
                if any(tok in line.lower() for tok in ("write", "json", "open(")):
                    score += 5
        scored.append((score, name, refs))

    scored.sort(reverse=True)
    if not scored or scored[0][0] <= 0:
        raise RuntimeError(f"could not prove output row-list variable; candidates={candidates}")
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        raise RuntimeError(f"ambiguous row-list variable binding: {scored[:5]}")

    row_var = scored[0][1]
    indent = lines[output_line - 1][: len(lines[output_line - 1]) - len(lines[output_line - 1].lstrip())]

    injected = [
        f"{indent}# v1377 exact additive-scope output guard",
        f"{indent}_v1377_allowed_dates = set({repr(additive_dates)})",
        f"{indent}{row_var} = [_r for _r in {row_var} if _r.get('decision_date') in _v1377_allowed_dates]",
        f"{indent}if not {row_var}:",
        f"{indent}    raise RuntimeError('v1377 sidecar filter produced zero rows')",
    ]

    lines[output_line - 1:output_line - 1] = injected
    patched = "\n".join(lines) + ("\n" if source.endswith("\n") else "")

    return patched, {
        "row_variable": row_var,
        "output_line_before_injection": output_line,
        "candidate_scores": scored[:10],
    }


def summarize_sidecar(path: Path) -> dict[str, Any]:
    rows = 0
    dates = set()
    missing_join = 0
    missing_chron = 0
    chron_fail = 0
    keys = set()

    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue

            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue

            rows += 1
            keys.update(obj.keys())

            decision = obj.get("decision_date")
            realization = obj.get("target_realization_date")

            if isinstance(decision, str):
                dates.add(decision)

            if any(k not in obj for k in ("symbol", "decision_date", "horizon")):
                missing_join += 1

            if not isinstance(decision, str) or not isinstance(realization, str):
                missing_chron += 1
            elif realization <= decision:
                chron_fail += 1

    return {
        "row_count": rows,
        "decision_dates": sorted(dates),
        "decision_date_count": len(dates),
        "key_union": sorted(keys),
        "join_keys_missing_row_count": missing_join,
        "chronology_missing_row_count": missing_chron,
        "chronology_failure_row_count": chron_fail,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    producer = repo / PRODUCER_REL
    v1375_path = repo / V1375_REL
    v1376_path = repo / V1376_REL
    old_panel = repo / OLD_PANEL_REL
    corrected_auth = repo / CORRECTED_AUTH_REL
    original_auth = repo / ORIGINAL_AUTH_REL
    v1314_target = repo / V1314_TARGET_REL
    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    sidecar = out_dir / SIDECAR_NAME
    ephemeral = out_dir / EPHEMERAL_NAME

    for label, path in (
        ("producer", producer),
        ("v1375", v1375_path),
        ("v1376", v1376_path),
        ("old panel", old_panel),
        ("corrected authority", corrected_auth),
        ("original authority", original_auth),
        ("v1314 target", v1314_target),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    if sha256_file(producer) != EXPECTED_PRODUCER_SHA:
        raise RuntimeError("v1332 producer SHA mismatch")

    v1375 = read_json(v1375_path)
    v1376 = read_json(v1376_path)

    if v1375.get("is_ready") is not True:
        raise RuntimeError("v1375 is not ready")
    if v1376.get("is_ready") is not True:
        raise RuntimeError("v1376 is not ready")

    old_dates = find_date_list(read_json(original_auth))
    new_dates = find_date_list(read_json(corrected_auth))

    if len(old_dates) != 1282 or len(new_dates) != 1313:
        raise RuntimeError("date authority counts do not match 1282/1313")

    additions = sorted(set(new_dates) - set(old_dates))
    if len(additions) != 31:
        raise RuntimeError(f"expected 31 additive dates, found {len(additions)}")
    if additions[0] != "2022-01-20" or additions[-1] != "2026-08-21":
        raise RuntimeError("additive-date edge mismatch")

    producer_before = snapshot(producer)
    old_panel_before = snapshot(old_panel)
    target_before = snapshot(v1314_target)

    source = producer.read_text(encoding="utf-8-sig")

    patched, target_patch = patch_target_if_unique(source, v1314_target, repo)
    patched, output_patch = patch_output(patched, sidecar, repo)
    patched, filter_binding = inject_output_filter(patched, additions)
    ast.parse(patched)

    ephemeral.write_text(patched, encoding="utf-8", newline="\n")

    preflight = {
        "artifact_type": "signalforge_v1332_31_date_sidecar_preflight",
        "runtime_version": VERSION,
        "is_ready": True,
        "decision": "V1332_31_DATE_ADDITIVE_SIDECAR_EPHEMERAL_DERIVATIVE_READY",
        "frozen_producer": str(producer),
        "frozen_producer_sha256": producer_before["sha256"],
        "ephemeral_derivative": str(ephemeral),
        "ephemeral_derivative_sha256": sha256_file(ephemeral),
        "target_patch": target_patch,
        "output_patch": output_patch,
        "sidecar_filter_binding": filter_binding,
        "exact_additive_dates": additions,
        "sidecar_output": str(sidecar),
        "producer_source_mutation": False,
        "old_panel_mutation_authorized": False,
        "full_v1332_rebuild_authorized": False,
        "historical_forecast_replay_required": False,
        "workflow_mutation": False,
    }
    preflight_path = out_dir / "v1332_31_date_sidecar_preflight_v1377.json"
    write_json(preflight_path, preflight)

    print("--- v1332 31-date additive sidecar v1.0.377 preflight ---")
    print("is_ready:                         True")
    print("decision:                         V1332_31_DATE_ADDITIVE_SIDECAR_EPHEMERAL_DERIVATIVE_READY")
    print(f"exact_additive_date_count:        {len(additions)}")
    print(f"first_additive_date:              {additions[0]}")
    print(f"last_additive_date:               {additions[-1]}")
    print(f"target_patch_required:            {target_patch['patch_required']}")
    print(f"sidecar_row_variable:             {filter_binding['row_variable']}")
    print(f"ephemeral_derivative:             {ephemeral}")

    if sidecar.exists():
        sidecar.unlink()

    proc = subprocess.run(
        [sys.executable, "-u", str(ephemeral)],
        cwd=str(repo),
        text=True,
        capture_output=True,
    )

    stdout_path = out_dir / "ephemeral_stdout_v1377.txt"
    stderr_path = out_dir / "ephemeral_stderr_v1377.txt"
    stdout_path.write_text(proc.stdout, encoding="utf-8")
    stderr_path.write_text(proc.stderr, encoding="utf-8")

    if proc.returncode != 0:
        raise RuntimeError(
            f"ephemeral derivative failed with exit code {proc.returncode}; "
            f"stdout={stdout_path}; stderr={stderr_path}"
        )

    if not sidecar.is_file():
        candidates = list(out_dir.rglob(SIDECAR_NAME))
        if len(candidates) == 1:
            sidecar = candidates[0]
        else:
            raise RuntimeError(f"sidecar output not found or ambiguous: {candidates}")

    summary = summarize_sidecar(sidecar)

    blockers = []
    if summary["decision_dates"] != additions:
        blockers.append("sidecar_date_set_mismatch")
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
    target_after = snapshot(v1314_target)

    if producer_before != producer_after:
        blockers.append("frozen_producer_changed")
    if old_panel_before != old_panel_after:
        blockers.append("old_panel_changed")
    if target_before != target_after:
        blockers.append("v1314_target_changed")

    ready = not blockers

    result = {
        "artifact_type": "signalforge_v1332_31_date_additive_calibration_panel_sidecar",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1332_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_READY"
            if ready
            else "V1332_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_BLOCKED"
        ),
        "sidecar": str(sidecar),
        "sidecar_sha256": sha256_file(sidecar),
        "sidecar_size_bytes": sidecar.stat().st_size,
        "sidecar_summary": summary,
        "exact_additive_dates": additions,
        "target_patch": target_patch,
        "output_patch": output_patch,
        "sidecar_filter_binding": filter_binding,
        "old_panel_unchanged": old_panel_before == old_panel_after,
        "producer_unchanged": producer_before == producer_after,
        "v1314_target_unchanged": target_before == target_after,
        "producer_source_mutation": False,
        "old_panel_mutation": False,
        "full_v1332_rebuild": False,
        "historical_forecast_replay": False,
        "workflow_mutation": False,
        "ephemeral_returncode": proc.returncode,
        "ephemeral_stdout": str(stdout_path),
        "ephemeral_stderr": str(stderr_path),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "VALIDATE_COMBINED_OLD_V1332_PLUS_31_DATE_SIDECAR_CALIBRATION_PANEL_CONTRACT"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1377_BLOCKERS"
        ),
    }

    result_path = out_dir / "v1332_31_date_additive_calibration_panel_sidecar_v1377.json"
    write_json(result_path, result)

    print()
    print("--- v1332 31-date additive sidecar v1.0.377 result ---")
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"sidecar_size_mib:                 {sidecar.stat().st_size/(1024**2):.3f}")
    print(f"sidecar_row_count:                {summary['row_count']}")
    print(f"sidecar_decision_date_count:      {summary['decision_date_count']}")
    print(f"sidecar_first_date:               {summary['decision_dates'][0] if summary['decision_dates'] else None}")
    print(f"sidecar_last_date:                {summary['decision_dates'][-1] if summary['decision_dates'] else None}")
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
