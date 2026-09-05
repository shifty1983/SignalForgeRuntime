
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

VERSION = "1.0.378"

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

OLD_PANEL_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_binding_v1332/"
    "physical_forecast_calibration_panel_v1332.jsonl"
)

CORRECTED_AUTH_REL = Path(
    "artifacts/current_run/"
    "04_v1256_corrected_current_scope_date_authority_v1358/"
    "required_forecast_decision_dates_current_scope_v1358.json"
)
ORIGINAL_AUTH_REL = Path(
    "artifacts/current_run/"
    "04_v148_full_history_materialization_design_wide_v1256/"
    "required_forecast_decision_dates_v1256.json"
)

V1314_TARGET_REL = Path(
    "artifacts/current_run/"
    "04_physical_surface_semantic_closure_v1314/"
    "historical_physical_surface_forward_targets_canonical_v1314.jsonl"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_additive_sidecar_v1378"
)

SIDECAR_NAME = (
    "physical_forecast_calibration_panel_additive_31_dates_v1378.jsonl"
)
EPHEMERAL_NAME = (
    "run_physical_forecast_calibration_panel_binding_v1332_"
    "sidecar_v1378_ephemeral.py"
)

OUTPUT_MARKER = "physical_forecast_calibration_panel_v1332.jsonl"
TARGET_MARKERS = (
    "historical_physical_surface_forward_targets",
    "physical_surface_forward_targets",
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


def snapshot(path: Path) -> dict[str, Any]:
    return {
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "mtime_ns": path.stat().st_mtime_ns,
    }


def string_nodes(tree: ast.AST) -> list[ast.Constant]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
    ]


def replace_literal(
    source: str,
    node: ast.Constant,
    replacement_value: str,
) -> str:
    if node.lineno != node.end_lineno:
        raise RuntimeError(
            f"multiline literal patch not authorized at line {node.lineno}"
        )

    lines = source.splitlines(keepends=True)
    idx = node.lineno - 1
    line = lines[idx]
    fragment = line[node.col_offset:node.end_col_offset]

    if not (
        (fragment.startswith('"') and fragment.endswith('"'))
        or (fragment.startswith("'") and fragment.endswith("'"))
    ):
        raise RuntimeError(
            f"not a simple string literal at line {node.lineno}: "
            f"{fragment!r}"
        )

    quote = fragment[0]
    escaped = replacement_value.replace("\\", "\\\\")
    escaped = escaped.replace(quote, "\\" + quote)

    lines[idx] = (
        line[:node.col_offset]
        + quote
        + escaped
        + quote
        + line[node.end_col_offset:]
    )
    return "".join(lines)


def patch_output(
    source: str,
    sidecar_path: Path,
    repo: Path,
) -> tuple[str, dict[str, Any]]:
    tree = ast.parse(source)
    matches = [
        node
        for node in string_nodes(tree)
        if OUTPUT_MARKER in node.value
    ]

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one output literal; found {len(matches)}"
        )

    node = matches[0]
    old = node.value

    if "/" not in old and "\\" not in old:
        new = sidecar_path.name
    elif re.match(r"^[A-Za-z]:[\\/]", old):
        new = str(sidecar_path.resolve())
    else:
        new = str(
            sidecar_path.relative_to(repo)
        ).replace("\\", "/")

    patched = replace_literal(source, node, new)

    return patched, {
        "literal_line": node.lineno,
        "original": old,
        "replacement": new,
    }


def patch_target_if_unique(
    source: str,
    target_path: Path,
    repo: Path,
) -> tuple[str, dict[str, Any]]:
    tree = ast.parse(source)

    candidates = [
        node
        for node in string_nodes(tree)
        if any(
            marker in node.value.lower()
            for marker in TARGET_MARKERS
        )
    ]

    current_hits = [
        node
        for node in candidates
        if (
            "v1314" in node.value
            or (
                "historical_physical_surface_"
                "forward_targets_canonical_v1314"
                in node.value
            )
        )
    ]

    if current_hits:
        return source, {
            "patch_required": False,
            "reason": "producer_already_references_v1314",
            "candidate_count": len(candidates),
        }

    if len(candidates) != 1:
        raise RuntimeError(
            "physical target input not uniquely patchable: "
            f"{len(candidates)} candidates"
        )

    node = candidates[0]
    old = node.value

    if re.match(r"^[A-Za-z]:[\\/]", old):
        new = str(target_path.resolve())
    else:
        new = str(
            target_path.relative_to(repo)
        ).replace("\\", "/")

    patched = replace_literal(source, node, new)

    return patched, {
        "patch_required": True,
        "literal_line": node.lineno,
        "original": old,
        "replacement": new,
    }


def find_parent_statement(
    tree: ast.AST,
    target: ast.AST,
) -> ast.stmt:
    """
    Return the outer statement containing target.
    This is the key v1378 fix: injection happens before the complete statement,
    never inside a multi-line expression containing the output literal.
    """
    parent: dict[ast.AST, ast.AST] = {}

    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parent[child] = node

    current: ast.AST = target

    while current in parent:
        current = parent[current]

        if isinstance(current, ast.stmt):
            return current

    raise RuntimeError(
        "could not bind enclosing output statement"
    )


def identify_output_row_variable(
    source: str,
    main_fn: ast.FunctionDef,
    output_statement_line: int,
) -> dict[str, Any]:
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

        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "append"
            and isinstance(node.func.value, ast.Name)
        ):
            append_vars.add(node.func.value.id)

    candidates = sorted(list_vars & append_vars)
    source_lines = source.splitlines()

    scored = []

    for name in candidates:
        score = 0
        refs = []

        for line_no, line in enumerate(source_lines, 1):
            if name not in line:
                continue

            refs.append(line_no)

            if abs(line_no - output_statement_line) <= 40:
                score += 3

            if ".append(" in line:
                score += 1

            if any(
                token in line.lower()
                for token in ("write", "json", "open(")
            ):
                score += 5

        scored.append(
            {
                "score": score,
                "name": name,
                "reference_lines": refs,
            }
        )

    scored.sort(
        key=lambda rec: (rec["score"], rec["name"]),
        reverse=True,
    )

    if not scored or scored[0]["score"] <= 0:
        raise RuntimeError(
            "could not prove output row-list variable; "
            f"candidates={candidates}"
        )

    if (
        len(scored) > 1
        and scored[0]["score"] == scored[1]["score"]
    ):
        raise RuntimeError(
            "ambiguous output row-list variable binding: "
            f"{scored[:5]}"
        )

    return {
        "row_variable": scored[0]["name"],
        "candidate_scores": scored[:10],
    }


def inject_output_filter(
    source: str,
    additive_dates: list[str],
) -> tuple[str, dict[str, Any]]:
    tree = ast.parse(source)

    main_fn = next(
        (
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "main"
        ),
        None,
    )

    if main_fn is None:
        raise RuntimeError("main() not found")

    output_nodes = [
        node
        for node in string_nodes(tree)
        if SIDECAR_NAME in node.value
    ]

    if len(output_nodes) != 1:
        raise RuntimeError(
            "patched sidecar output literal not unique: "
            f"{len(output_nodes)}"
        )

    output_literal = output_nodes[0]
    output_statement = find_parent_statement(
        tree,
        output_literal,
    )

    statement_line = output_statement.lineno

    row_binding = identify_output_row_variable(
        source,
        main_fn,
        statement_line,
    )
    row_var = row_binding["row_variable"]

    lines = source.splitlines()

    statement_source_line = lines[statement_line - 1]
    indent = statement_source_line[
        : len(statement_source_line)
        - len(statement_source_line.lstrip())
    ]

    injected = [
        (
            f"{indent}# v1378 exact additive-scope output guard "
            "(inserted before complete output statement)"
        ),
        (
            f"{indent}_v1378_allowed_dates = "
            f"set({repr(additive_dates)})"
        ),
        (
            f"{indent}{row_var} = ["
            f"_r for _r in {row_var} "
            "if _r.get('decision_date') "
            "in _v1378_allowed_dates]"
        ),
        f"{indent}if not {row_var}:",
        (
            f"{indent}    raise RuntimeError("
            "'v1378 sidecar filter produced zero rows')"
        ),
    ]

    # Insert before the enclosing statement, not before the literal line.
    lines[
        statement_line - 1:statement_line - 1
    ] = injected

    patched = "\n".join(lines)
    if source.endswith("\n"):
        patched += "\n"

    # Must parse here, before derivative is written or executed.
    ast.parse(patched)

    context_start = max(
        1,
        statement_line - 3,
    )
    context_end = min(
        len(patched.splitlines()),
        statement_line + len(injected) + 5,
    )
    patched_lines = patched.splitlines()

    patch_context = [
        {
            "line": line_no,
            "text": patched_lines[line_no - 1],
        }
        for line_no in range(
            context_start,
            context_end + 1,
        )
    ]

    return patched, {
        **row_binding,
        "output_literal_line_before_injection": (
            output_literal.lineno
        ),
        "enclosing_statement_type": type(
            output_statement
        ).__name__,
        "enclosing_statement_line_before_injection": (
            statement_line
        ),
        "injected_line_count": len(injected),
        "patched_context": patch_context,
    }


def summarize_sidecar(path: Path) -> dict[str, Any]:
    rows = 0
    dates = set()
    missing_join = 0
    missing_chronology = 0
    chronology_failures = 0
    keys = set()

    with path.open(
        "r",
        encoding="utf-8",
    ) as fh:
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
            realization = obj.get(
                "target_realization_date"
            )

            if isinstance(decision, str):
                dates.add(decision)

            if any(
                key not in obj
                for key in (
                    "symbol",
                    "decision_date",
                    "horizon",
                )
            ):
                missing_join += 1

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
        "key_union": sorted(keys),
        "join_keys_missing_row_count": missing_join,
        "chronology_missing_row_count": (
            missing_chronology
        ),
        "chronology_failure_row_count": (
            chronology_failures
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--repo",
        required=True,
    )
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
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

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
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    producer_sha = sha256_file(producer)

    if producer_sha != EXPECTED_PRODUCER_SHA:
        raise RuntimeError(
            "v1332 producer SHA mismatch"
        )

    v1375 = read_json(v1375_path)
    v1376 = read_json(v1376_path)

    if v1375.get("is_ready") is not True:
        raise RuntimeError("v1375 is not ready")

    if v1376.get("is_ready") is not True:
        raise RuntimeError("v1376 is not ready")

    old_dates = find_date_list(
        read_json(original_auth)
    )
    corrected_dates = find_date_list(
        read_json(corrected_auth)
    )

    if len(old_dates) != 1282:
        raise RuntimeError(
            f"old authority count is {len(old_dates)}, "
            "expected 1282"
        )

    if len(corrected_dates) != 1313:
        raise RuntimeError(
            f"corrected authority count is "
            f"{len(corrected_dates)}, expected 1313"
        )

    additions = sorted(
        set(corrected_dates) - set(old_dates)
    )

    if len(additions) != 31:
        raise RuntimeError(
            f"expected 31 additive dates, "
            f"found {len(additions)}"
        )

    if (
        additions[0] != "2022-01-20"
        or additions[-1] != "2026-08-21"
    ):
        raise RuntimeError(
            "additive-date edge mismatch"
        )

    producer_before = snapshot(producer)
    old_panel_before = snapshot(old_panel)
    target_before = snapshot(v1314_target)

    source = producer.read_text(
        encoding="utf-8-sig",
    )

    patched, target_patch = patch_target_if_unique(
        source,
        v1314_target,
        repo,
    )

    patched, output_patch = patch_output(
        patched,
        sidecar,
        repo,
    )

    patched, filter_binding = inject_output_filter(
        patched,
        additions,
    )

    # Final parse is redundant by design: fail before any execution.
    ast.parse(patched)

    ephemeral.write_text(
        patched,
        encoding="utf-8",
        newline="\n",
    )

    preflight = {
        "artifact_type":
            "signalforge_v1332_31_date_sidecar_preflight",
        "runtime_version": VERSION,
        "is_ready": True,
        "decision":
            "V1332_31_DATE_ADDITIVE_SIDECAR_"
            "EPHEMERAL_DERIVATIVE_READY",
        "frozen_producer": str(producer),
        "frozen_producer_sha256":
            producer_before["sha256"],
        "ephemeral_derivative": str(ephemeral),
        "ephemeral_derivative_sha256":
            sha256_file(ephemeral),
        "target_patch": target_patch,
        "output_patch": output_patch,
        "sidecar_filter_binding":
            filter_binding,
        "exact_additive_dates": additions,
        "sidecar_output": str(sidecar),
        "v1377_failure_reconciled_as":
            "filter_inserted_inside_multiline_"
            "output_expression_before_ast_parse",
        "v1378_fix":
            "insert_before_enclosing_ast_statement",
        "producer_source_mutation": False,
        "old_panel_mutation_authorized": False,
        "full_v1332_rebuild_authorized": False,
        "historical_forecast_replay_required": False,
        "workflow_mutation": False,
    }

    preflight_path = (
        out_dir
        / "v1332_31_date_sidecar_preflight_v1378.json"
    )
    write_json(
        preflight_path,
        preflight,
    )

    print(
        "--- v1332 31-date additive sidecar "
        "v1.0.378 preflight ---"
    )
    print(
        "is_ready:                         True"
    )
    print(
        "decision:                         "
        "V1332_31_DATE_ADDITIVE_SIDECAR_"
        "EPHEMERAL_DERIVATIVE_READY"
    )
    print(
        f"exact_additive_date_count:        "
        f"{len(additions)}"
    )
    print(
        f"first_additive_date:              "
        f"{additions[0]}"
    )
    print(
        f"last_additive_date:               "
        f"{additions[-1]}"
    )
    print(
        f"target_patch_required:            "
        f"{target_patch['patch_required']}"
    )
    print(
        f"output_literal_line:              "
        f"{output_patch['literal_line']}"
    )
    print(
        f"output_statement_type:            "
        f"{filter_binding['enclosing_statement_type']}"
    )
    print(
        f"output_statement_line:            "
        f"{filter_binding['enclosing_statement_line_before_injection']}"
    )
    print(
        f"sidecar_row_variable:             "
        f"{filter_binding['row_variable']}"
    )
    print(
        "v1377_failure_reconciled:         "
        "True"
    )
    print(
        "v1378_fix:                        "
        "INSERT_BEFORE_ENCLOSING_AST_STATEMENT"
    )
    print(
        f"ephemeral_derivative:             "
        f"{ephemeral}"
    )
    print(
        f"preflight_evidence:               "
        f"{preflight_path}"
    )

    if sidecar.exists():
        sidecar.unlink()

    proc = subprocess.run(
        [
            sys.executable,
            "-u",
            str(ephemeral),
        ],
        cwd=str(repo),
        text=True,
        capture_output=True,
    )

    stdout_path = (
        out_dir / "ephemeral_stdout_v1378.txt"
    )
    stderr_path = (
        out_dir / "ephemeral_stderr_v1378.txt"
    )

    stdout_path.write_text(
        proc.stdout,
        encoding="utf-8",
    )
    stderr_path.write_text(
        proc.stderr,
        encoding="utf-8",
    )

    if proc.returncode != 0:
        raise RuntimeError(
            "ephemeral derivative failed with exit "
            f"code {proc.returncode}; "
            f"stdout={stdout_path}; "
            f"stderr={stderr_path}"
        )

    if not sidecar.is_file():
        candidates = list(
            out_dir.rglob(SIDECAR_NAME)
        )

        if len(candidates) == 1:
            sidecar = candidates[0]

        else:
            raise RuntimeError(
                "sidecar output not found or ambiguous: "
                f"{candidates}"
            )

    summary = summarize_sidecar(sidecar)

    blockers = []

    if summary["decision_dates"] != additions:
        blockers.append(
            "sidecar_date_set_mismatch"
        )

    if summary["decision_date_count"] != 31:
        blockers.append(
            "sidecar_decision_date_count_not_31"
        )

    if summary["row_count"] <= 0:
        blockers.append(
            "sidecar_row_count_zero"
        )

    if (
        summary["join_keys_missing_row_count"]
        != 0
    ):
        blockers.append(
            "sidecar_join_keys_missing"
        )

    if (
        summary["chronology_missing_row_count"]
        != 0
    ):
        blockers.append(
            "sidecar_chronology_fields_missing"
        )

    if (
        summary["chronology_failure_row_count"]
        != 0
    ):
        blockers.append(
            "sidecar_chronology_failure"
        )

    producer_after = snapshot(producer)
    old_panel_after = snapshot(old_panel)
    target_after = snapshot(v1314_target)

    if producer_before != producer_after:
        blockers.append(
            "frozen_producer_changed"
        )

    if old_panel_before != old_panel_after:
        blockers.append(
            "old_panel_changed"
        )

    if target_before != target_after:
        blockers.append(
            "v1314_target_changed"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v1332_31_date_"
            "additive_calibration_panel_sidecar",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1332_31_DATE_ADDITIVE_"
            "CALIBRATION_PANEL_SIDECAR_READY"
            if ready
            else
            "V1332_31_DATE_ADDITIVE_"
            "CALIBRATION_PANEL_SIDECAR_BLOCKED"
        ),
        "sidecar": str(sidecar),
        "sidecar_sha256": sha256_file(sidecar),
        "sidecar_size_bytes":
            sidecar.stat().st_size,
        "sidecar_summary": summary,
        "exact_additive_dates": additions,
        "target_patch": target_patch,
        "output_patch": output_patch,
        "sidecar_filter_binding":
            filter_binding,
        "old_panel_unchanged":
            old_panel_before == old_panel_after,
        "producer_unchanged":
            producer_before == producer_after,
        "v1314_target_unchanged":
            target_before == target_after,
        "producer_source_mutation": False,
        "old_panel_mutation": False,
        "full_v1332_rebuild": False,
        "historical_forecast_replay": False,
        "workflow_mutation": False,
        "ephemeral_returncode":
            proc.returncode,
        "ephemeral_stdout":
            str(stdout_path),
        "ephemeral_stderr":
            str(stderr_path),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "VALIDATE_COMBINED_OLD_V1332_PLUS_"
            "31_DATE_SIDECAR_CALIBRATION_PANEL_CONTRACT"
            if ready
            else
            "RECONCILE_ONLY_REPORTED_V1378_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "v1332_31_date_additive_"
        "calibration_panel_sidecar_v1378.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print(
        "--- v1332 31-date additive sidecar "
        "v1.0.378 result ---"
    )
    print(
        f"is_ready:                         "
        f"{ready}"
    )
    print(
        f"decision:                         "
        f"{result['decision']}"
    )
    print(
        f"sidecar_size_mib:                 "
        f"{sidecar.stat().st_size/(1024**2):.3f}"
    )
    print(
        f"sidecar_row_count:                "
        f"{summary['row_count']}"
    )
    print(
        f"sidecar_decision_date_count:      "
        f"{summary['decision_date_count']}"
    )
    print(
        f"sidecar_first_date:               "
        f"{summary['decision_dates'][0] if summary['decision_dates'] else None}"
    )
    print(
        f"sidecar_last_date:                "
        f"{summary['decision_dates'][-1] if summary['decision_dates'] else None}"
    )
    print(
        f"join_keys_missing_rows:           "
        f"{summary['join_keys_missing_row_count']}"
    )
    print(
        f"chronology_missing_rows:          "
        f"{summary['chronology_missing_row_count']}"
    )
    print(
        f"chronology_failure_rows:          "
        f"{summary['chronology_failure_row_count']}"
    )
    print(
        f"old_panel_unchanged:              "
        f"{result['old_panel_unchanged']}"
    )
    print(
        f"producer_unchanged:               "
        f"{result['producer_unchanged']}"
    )
    print(
        f"v1314_target_unchanged:           "
        f"{result['v1314_target_unchanged']}"
    )
    print(
        "full_v1332_rebuild:               False"
    )
    print(
        "historical_forecast_replay:       False"
    )
    print(
        "workflow_mutation:                False"
    )
    print(
        f"blocker_count:                     "
        f"{len(blockers)}"
    )

    for blocker in blockers:
        print(
            f"  BLOCKER: {blocker}"
        )

    print(
        f"next_gate:                         "
        f"{result['next_gate']}"
    )
    print(
        f"evidence:                          "
        f"{result_path}"
    )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
