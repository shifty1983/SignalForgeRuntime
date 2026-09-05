
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.348"

V1346_REL = Path(
    "artifacts/current_run/"
    "04_v1256_date_producer_logic_trace_v1346/"
    "v1256_date_producer_logic_trace_v1346.json"
)

V1347_REL = Path(
    "artifacts/current_run/"
    "04_v1256_date_producer_current_history_shadow_v1347/"
    "v1256_date_producer_current_history_shadow_v1347.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1256_stale_scope_input_binding_v1348"
)

AUTHORITY_FILENAME = "required_forecast_decision_dates_v1256.json"

ACCEPTED_ROOT_TOKEN = (
    "04_v148_full_history_materialization_design_wide_v1256"
)

SHADOW_ROOT_TOKEN = (
    "04_v148_full_history_materialization_design_wide_shadow_v1348"
)

OLD_TERMINAL = "2026-07-10"
OLD_COUNT = 1282

PROBE_BEGIN = "SF_V1348_STALE_SCOPE_INPUT_BEGIN"
PROBE_END = "SF_V1348_STALE_SCOPE_INPUT_END"

DATE_RE = re.compile(r"^20\d{2}-\d{2}-\d{2}$")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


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


def line_offsets(text: str) -> list[int]:
    starts = [0]
    for m in re.finditer(r"\n", text):
        starts.append(m.end())
    return starts


def node_span(node: ast.AST, starts: list[int]) -> tuple[int, int]:
    if not hasattr(node, "end_lineno"):
        raise RuntimeError("AST end positions unavailable")

    return (
        starts[node.lineno - 1] + node.col_offset,
        starts[node.end_lineno - 1] + node.end_col_offset,
    )


def replace_shadow_root_literals(
    text: str,
) -> tuple[str, list[dict[str, Any]]]:
    tree = ast.parse(text)
    starts = line_offsets(text)
    edits = []

    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and ACCEPTED_ROOT_TOKEN in node.value
        ):
            continue

        start, end = node_span(node, starts)
        literal = text[start:end]

        if (
            len(literal) < 2
            or literal[0] not in ("'", '"')
            or literal[-1] != literal[0]
        ):
            raise RuntimeError(
                f"unsupported artifact-root literal: {literal!r}"
            )

        new_value = node.value.replace(
            ACCEPTED_ROOT_TOKEN,
            SHADOW_ROOT_TOKEN,
        )

        edits.append({
            "line": int(node.lineno),
            "start": start,
            "end": end,
            "old": literal,
            "new": literal[0] + new_value + literal[-1],
        })

    if not edits:
        raise RuntimeError(
            "could not bind accepted v1256 artifact-root literal"
        )

    patched = text

    for edit in sorted(
        edits,
        key=lambda rec: rec["start"],
        reverse=True,
    ):
        patched = (
            patched[:edit["start"]]
            + edit["new"]
            + patched[edit["end"]:]
        )

    return patched, edits


def find_authority_write_calls(
    text: str,
) -> list[dict[str, Any]]:
    tree = ast.parse(text)
    starts = line_offsets(text)
    calls = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        fn_name = None

        if isinstance(node.func, ast.Name):
            fn_name = node.func.id
        elif isinstance(node.func, ast.Attribute):
            fn_name = node.func.attr

        if fn_name != "write_json":
            continue

        src = ast.get_source_segment(text, node) or ""

        if AUTHORITY_FILENAME not in src:
            continue

        if len(node.args) < 2:
            raise RuntimeError(
                "authority write_json call has fewer than two positional args"
            )

        path_arg = node.args[0]
        payload_arg = node.args[1]
        start, end = node_span(node, starts)

        calls.append({
            "line": int(node.lineno),
            "end_line": int(node.end_lineno),
            "start": start,
            "end": end,
            "source": src,
            "path_arg_source":
                ast.get_source_segment(text, path_arg),
            "payload_arg_source":
                ast.get_source_segment(text, payload_arg),
            "payload_loaded_names": sorted({
                child.id
                for child in ast.walk(payload_arg)
                if isinstance(child, ast.Name)
                and isinstance(child.ctx, ast.Load)
            }),
            "indent": " " * node.col_offset,
        })

    return calls


def find_nearest_assignments(
    text: str,
    names: list[str],
    before_line: int,
) -> dict[str, list[dict[str, Any]]]:
    tree = ast.parse(text)
    out = {name: [] for name in names}

    for node in ast.walk(tree):
        if not isinstance(
            node,
            (ast.Assign, ast.AnnAssign),
        ):
            continue

        if int(node.lineno) >= before_line:
            continue

        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        else:
            targets = [node.target]
            value = node.value

        target_names = []

        for target in targets:
            if isinstance(target, ast.Name):
                target_names.append(target.id)

        for name in names:
            if name not in target_names:
                continue

            out[name].append({
                "line": int(node.lineno),
                "source": ast.get_source_segment(text, node),
                "rhs_source": (
                    ast.get_source_segment(text, value)
                    if value is not None
                    else None
                ),
                "loaded_names": sorted({
                    child.id
                    for child in ast.walk(value)
                    if isinstance(child, ast.Name)
                    and isinstance(child.ctx, ast.Load)
                }) if value is not None else [],
            })

    for name in out:
        out[name].sort(
            key=lambda rec: rec["line"]
        )

    return out


def recursively_trace_names(
    text: str,
    seed_names: list[str],
    before_line: int,
    max_depth: int = 4,
) -> dict[str, Any]:
    traced: dict[str, Any] = {}
    frontier = list(seed_names)
    depth = 0

    while frontier and depth <= max_depth:
        current = sorted(set(frontier))
        frontier = []

        assignments = find_nearest_assignments(
            text,
            current,
            before_line,
        )

        for name in current:
            records = assignments.get(name, [])

            if not records:
                traced.setdefault(
                    name,
                    {
                        "assignment": None,
                        "depth": depth,
                    },
                )
                continue

            rec = records[-1]

            if name not in traced:
                traced[name] = {
                    "assignment": rec,
                    "depth": depth,
                }

            for dep in rec["loaded_names"]:
                if dep not in traced:
                    frontier.append(dep)

        depth += 1

    return traced


def instrument_authority_call(
    text: str,
    call: dict[str, Any],
) -> str:
    indent = call["indent"]
    payload_expr = call["payload_arg_source"]

    if not payload_expr:
        raise RuntimeError(
            "authority payload source expression is unavailable"
        )

    # Probe at the exact call site. Evaluate the same payload expression once
    # into a temporary variable, inspect the surrounding caller locals, then
    # exit before write_json executes.
    lines = [
        f'{indent}_sf_v1348_payload = {payload_expr}',
        f'{indent}print("{PROBE_BEGIN}")',
        f'{indent}print("authority_write_line=" + str({call["line"]}))',
        f'{indent}print("payload_expr=" + json.dumps({payload_expr!r}))',
        f'{indent}print("payload_type=" + type(_sf_v1348_payload).__name__)',
        f'{indent}_sf_v1348_dates = list(_sf_v1348_payload.get("dates") or []) if isinstance(_sf_v1348_payload, dict) else []',
        f'{indent}print("payload_date_count=" + str(len(_sf_v1348_dates)))',
        f'{indent}print("payload_first_date=" + (str(_sf_v1348_dates[0]) if _sf_v1348_dates else "None"))',
        f'{indent}print("payload_last_date=" + (str(_sf_v1348_dates[-1]) if _sf_v1348_dates else "None"))',
        f'{indent}_sf_v1348_records = []',
        f'{indent}for _sf_v1348_name, _sf_v1348_value in sorted(locals().items()):',
        f'{indent}    if _sf_v1348_name.startswith("_sf_v1348_"):',
        f'{indent}        continue',
        f'{indent}    _sf_v1348_rec = {{"name":_sf_v1348_name,"type":type(_sf_v1348_value).__name__}}',
        f'{indent}    if isinstance(_sf_v1348_value, (str,int,float,bool)) or _sf_v1348_value is None:',
        f'{indent}        _sf_v1348_text = str(_sf_v1348_value)',
        f'{indent}        if (',
        f'{indent}            "date" in _sf_v1348_name.lower()',
        f'{indent}            or "path" in _sf_v1348_name.lower()',
        f'{indent}            or "source" in _sf_v1348_name.lower()',
        f'{indent}            or "manifest" in _sf_v1348_name.lower()',
        f'{indent}            or "history" in _sf_v1348_name.lower()',
        f'{indent}            or "forecast" in _sf_v1348_name.lower()',
        f'{indent}            or "\\\\" in _sf_v1348_text',
        f'{indent}            or "/" in _sf_v1348_text',
        f'{indent}            or DATE_RE.match(_sf_v1348_text)',
        f'{indent}        ):',
        f'{indent}            _sf_v1348_rec["value"] = _sf_v1348_value',
        f'{indent}            _sf_v1348_records.append(_sf_v1348_rec)',
        f'{indent}    elif isinstance(_sf_v1348_value, (list, tuple, set)):',
        f'{indent}        _sf_v1348_seq = list(_sf_v1348_value)',
        f'{indent}        _sf_v1348_date_seq = [str(v) for v in _sf_v1348_seq if DATE_RE.match(str(v))]',
        f'{indent}        if _sf_v1348_date_seq or "date" in _sf_v1348_name.lower():',
        f'{indent}            _sf_v1348_rec["length"] = len(_sf_v1348_seq)',
        f'{indent}            _sf_v1348_rec["date_count"] = len(_sf_v1348_date_seq)',
        f'{indent}            _sf_v1348_rec["first_date"] = (_sf_v1348_date_seq[0] if _sf_v1348_date_seq else None)',
        f'{indent}            _sf_v1348_rec["last_date"] = (_sf_v1348_date_seq[-1] if _sf_v1348_date_seq else None)',
        f'{indent}            _sf_v1348_rec["sample"] = [str(v) for v in _sf_v1348_seq[:10]]',
        f'{indent}            _sf_v1348_records.append(_sf_v1348_rec)',
        f'{indent}    elif isinstance(_sf_v1348_value, dict):',
        f'{indent}        _sf_v1348_keys = sorted(str(k) for k in _sf_v1348_value.keys())',
        f'{indent}        _sf_v1348_interesting = (',
        f'{indent}            "date" in _sf_v1348_name.lower()',
        f'{indent}            or "manifest" in _sf_v1348_name.lower()',
        f'{indent}            or any("date" in k.lower() for k in _sf_v1348_keys)',
        f'{indent}            or any("path" in k.lower() for k in _sf_v1348_keys)',
        f'{indent}            or any("source" in k.lower() for k in _sf_v1348_keys)',
        f'{indent}        )',
        f'{indent}        if _sf_v1348_interesting:',
        f'{indent}            _sf_v1348_rec["keys"] = _sf_v1348_keys[:100]',
        f'{indent}            _sf_v1348_dates2 = list(_sf_v1348_value.get("dates") or []) if "dates" in _sf_v1348_value else []',
        f'{indent}            if _sf_v1348_dates2:',
        f'{indent}                _sf_v1348_rec["date_count"] = len(_sf_v1348_dates2)',
        f'{indent}                _sf_v1348_rec["first_date"] = str(_sf_v1348_dates2[0])',
        f'{indent}                _sf_v1348_rec["last_date"] = str(_sf_v1348_dates2[-1])',
        f'{indent}            _sf_v1348_paths = []',
        f'{indent}            for _sf_v1348_k, _sf_v1348_v in _sf_v1348_value.items():',
        f'{indent}                if isinstance(_sf_v1348_v, str) and (',
        f'{indent}                    "path" in str(_sf_v1348_k).lower()',
        f'{indent}                    or "source" in str(_sf_v1348_k).lower()',
        f'{indent}                    or "file" in str(_sf_v1348_k).lower()',
        f'{indent}                    or "root" in str(_sf_v1348_k).lower()',
        f'{indent}                    or "\\\\" in _sf_v1348_v',
        f'{indent}                    or "/" in _sf_v1348_v',
        f'{indent}                ):',
        f'{indent}                    _sf_v1348_paths.append({{"key":str(_sf_v1348_k),"value":_sf_v1348_v}})',
        f'{indent}            if _sf_v1348_paths:',
        f'{indent}                _sf_v1348_rec["paths"] = _sf_v1348_paths[:50]',
        f'{indent}            _sf_v1348_records.append(_sf_v1348_rec)',
        f'{indent}print("runtime_inputs=" + json.dumps(_sf_v1348_records, separators=(",", ":"), default=str))',
        f'{indent}print("{PROBE_END}")',
        f'{indent}raise SystemExit(0)',
        "",
    ]

    probe = "\n".join(lines)

    return (
        text[:call["start"]]
        + probe
        + text[call["start"]:]
    )


def parse_probe(stdout: str) -> dict[str, Any]:
    begin = stdout.find(PROBE_BEGIN)
    end = stdout.find(PROBE_END)

    if begin < 0 or end < 0 or end <= begin:
        raise RuntimeError(
            "instrumented producer did not emit complete v1348 probe markers"
        )

    payload = stdout[
        begin + len(PROBE_BEGIN):
        end
    ]

    parsed: dict[str, Any] = {}

    for raw in payload.splitlines():
        line = raw.strip()

        if not line or "=" not in line:
            continue

        key, value = line.split("=", 1)

        if key in {
            "payload_expr",
            "runtime_inputs",
        }:
            parsed[key] = json.loads(value)
        elif key in {
            "authority_write_line",
            "payload_date_count",
        }:
            parsed[key] = int(value)
        else:
            parsed[key] = value

    required = {
        "authority_write_line",
        "payload_expr",
        "payload_type",
        "payload_date_count",
        "payload_first_date",
        "payload_last_date",
        "runtime_inputs",
    }

    missing = required - set(parsed)

    if missing:
        raise RuntimeError(
            f"v1348 probe missing keys: {sorted(missing)}"
        )

    return parsed


def resolve_runtime_paths(
    repo: Path,
    runtime_inputs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    found = []
    seen = set()

    def consider(
        name: str,
        origin: str,
        value: Any,
    ):
        if not isinstance(value, str):
            return

        raw = value.strip()

        if not raw:
            return

        p = Path(raw)

        test = (
            p
            if p.is_absolute()
            else repo / p
        )

        try:
            resolved = test.resolve()
        except Exception:
            return

        key = str(resolved).lower()

        if key in seen:
            return

        seen.add(key)

        if not resolved.exists():
            return

        found.append({
            "name": name,
            "origin": origin,
            "raw_value": value,
            "resolved_path": str(resolved),
            "is_file": resolved.is_file(),
            "is_dir": resolved.is_dir(),
            "bytes": (
                resolved.stat().st_size
                if resolved.is_file()
                else None
            ),
            "sha256": (
                sha256_file(resolved)
                if resolved.is_file()
                and resolved.stat().st_size <= 512 * 1024 * 1024
                else None
            ),
        })

    for rec in runtime_inputs:
        name = rec.get("name", "")

        if "value" in rec:
            consider(
                name,
                "value",
                rec["value"],
            )

        for path_rec in rec.get("paths", []):
            consider(
                name,
                f"dict:{path_rec.get('key')}",
                path_rec.get("value"),
            )

    return found


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    e1346_path = (repo / V1346_REL).resolve()
    e1347_path = (repo / V1347_REL).resolve()

    for label, path in (
        ("v1346 evidence", e1346_path),
        ("v1347 evidence", e1347_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    e1346 = read_json(e1346_path)
    e1347 = read_json(e1347_path)

    if (
        e1346.get("decision")
        != "V1256_DATE_PRODUCER_LOGIC_BOUND"
    ):
        raise RuntimeError(
            "v1346 did not bind the producer"
        )

    if (
        e1347.get("decision")
        != "V1256_PRODUCER_SHADOW_REMAINS_STALE_1282_JULY10"
    ):
        raise RuntimeError(
            "v1347 did not prove the producer shadow remains stale"
        )

    if (
        e1347.get("static_scope_inventory", {}).get(
            "july10_string_literal_count"
        ) != 0
        or e1347.get("static_scope_inventory", {}).get(
            "integer_1282_literal_count"
        ) != 0
    ):
        raise RuntimeError(
            "v1347 scope inventory changed; expected zero direct stale literals"
        )

    producer = e1346.get("bound_producer")

    if not producer:
        raise RuntimeError(
            "v1346 has no bound producer record"
        )

    producer_path = Path(
        producer["path"]
    ).resolve()

    if not producer_path.is_file():
        raise RuntimeError(
            f"bound producer missing: {producer_path}"
        )

    producer_sha = sha256_file(
        producer_path
    )

    if producer_sha != producer.get("sha256"):
        raise RuntimeError(
            "bound producer changed since v1346"
        )

    source = producer_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    calls = find_authority_write_calls(
        source
    )

    if len(calls) != 1:
        raise RuntimeError(
            f"expected exactly one authority write call; found {len(calls)}"
        )

    call = calls[0]

    traced = recursively_trace_names(
        source,
        call["payload_loaded_names"],
        call["line"],
        max_depth=5,
    )

    shadowed, redirect_edits = replace_shadow_root_literals(
        source
    )

    # Rebind the authority call after source offsets changed.
    shadow_calls = find_authority_write_calls(
        shadowed
    )

    if len(shadow_calls) != 1:
        raise RuntimeError(
            "shadowed producer no longer has exactly one authority write call"
        )

    shadow_call = shadow_calls[0]

    instrumented = instrument_authority_call(
        shadowed,
        shadow_call,
    )

    compile(
        instrumented,
        str(producer_path),
        "exec",
    )

    out_dir = (repo / OUT_REL).resolve()

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    shadow_runner = (
        out_dir
        / "run_v148_full_history_materialization_design_wide_v1256_stale_scope_input_probe_v1348.py"
    )

    shadow_runner.write_text(
        instrumented,
        encoding="utf-8",
        newline="\n",
    )

    cmd = [
        sys.executable,
        "-u",
        str(shadow_runner),
    ]

    if (
        '"--repo"' in source
        or "'--repo'" in source
    ):
        cmd.extend([
            "--repo",
            str(repo),
        ])

    print(
        "--- v1256 stale-scope input binding v1.0.348 ---"
    )
    print(f"repository root:              {repo}")
    print(f"bound producer:               {producer_path}")
    print(f"producer sha256:              {producer_sha}")
    print(f"authority write line:         {call['line']}")
    print(f"authority path expression:    {call['path_arg_source']}")
    print(f"authority payload expression: {call['payload_arg_source']}")
    print(f"payload loaded names:         {call['payload_loaded_names']}")
    print(f"shadow redirect edits:        {len(redirect_edits)}")
    print("accepted producer mutation:   NO")
    print("accepted authority mutation:  NO")
    print("canonical mutation:           NO")
    print()

    print("--- static dependency trace from authority payload ---")

    for name in sorted(traced):
        rec = traced[name]
        assignment = rec.get("assignment")

        if assignment is None:
            print(
                f"{name}: depth={rec['depth']} <no prior local assignment>"
            )
        else:
            print(
                f"{name}: depth={rec['depth']} "
                f"line={assignment['line']} "
                f"rhs={assignment['rhs_source']}"
            )

    print()
    print("--- execute exact producer shadow probe ---")
    print("command: " + " ".join(cmd))
    print()

    completed = subprocess.run(
        cmd,
        cwd=str(repo),
        check=False,
        capture_output=True,
        text=True,
    )

    if completed.stdout:
        print(
            completed.stdout,
            end="",
        )

    if completed.stderr:
        print(
            completed.stderr,
            end="",
            file=sys.stderr,
        )

    exit_code = int(
        completed.returncode
    )

    blockers = []

    try:
        probe = parse_probe(
            completed.stdout
        )
    except Exception as exc:
        probe = None
        blockers.append(
            "runtime_input_probe_not_reached:"
            + str(exc)
        )

    producer_sha_after = sha256_file(
        producer_path
    )

    if producer_sha_after != producer_sha:
        blockers.append(
            "accepted_producer_mutated"
        )

    runtime_paths = (
        resolve_runtime_paths(
            repo,
            probe["runtime_inputs"],
        )
        if probe is not None
        else []
    )

    stale_date_sequences = []

    if probe is not None:
        for rec in probe["runtime_inputs"]:
            if (
                rec.get("date_count") == OLD_COUNT
                and rec.get("last_date") == OLD_TERMINAL
            ):
                stale_date_sequences.append(rec)

        if probe["payload_date_count"] != OLD_COUNT:
            blockers.append(
                f"payload_date_count_changed:"
                f"{probe['payload_date_count']}!={OLD_COUNT}"
            )

        if probe["payload_last_date"] != OLD_TERMINAL:
            blockers.append(
                f"payload_last_date_changed:"
                f"{probe['payload_last_date']}!={OLD_TERMINAL}"
            )

    ready = not blockers

    if ready:
        if len(stale_date_sequences) == 1:
            decision = (
                "EXACT_STALE_1282_DATE_INPUT_BOUND_IN_V1256_PRODUCER"
            )
            next_gate = (
                "TRACE_BOUND_STALE_DATE_INPUT_TO_ITS_SOURCE_AND_CURRENT_SCOPE_RECOMPUTE"
            )
        elif len(stale_date_sequences) > 1:
            decision = (
                "MULTIPLE_STALE_1282_DATE_INPUTS_BOUND_RECONCILE_DEPENDENCY_CHAIN"
            )
            next_gate = (
                "RECONCILE_ONLY_MULTIPLE_STALE_DATE_INPUT_DEPENDENCIES"
            )
        else:
            decision = (
                "STALE_SCOPE_DERIVED_INSIDE_PAYLOAD_EXPRESSION_NO_1282_RUNTIME_INPUT"
            )
            next_gate = (
                "BIND_EXACT_DATE_DERIVATION_EXPRESSION_FROM_STATIC_DEPENDENCY_TRACE"
            )
    else:
        decision = (
            "V1256_STALE_SCOPE_INPUT_BINDING_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_V1256_STALE_INPUT_BINDING_BLOCKER"
        )

    result = {
        "artifact_type":
            "signalforge_v1256_stale_scope_input_binding",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_v1346_evidence":
            str(e1346_path),
        "source_v1347_evidence":
            str(e1347_path),
        "bound_producer":
            str(producer_path),
        "bound_producer_sha256":
            producer_sha,
        "authority_write_call":
            call,
        "static_dependency_trace":
            traced,
        "shadow_redirect_edits":
            redirect_edits,
        "shadow_runner":
            str(shadow_runner),
        "shadow_runner_sha256":
            sha256_file(shadow_runner),
        "shadow_exit_code":
            exit_code,
        "runtime_probe":
            probe,
        "runtime_existing_paths":
            runtime_paths,
        "stale_date_sequence_count":
            len(stale_date_sequences),
        "stale_date_sequences":
            stale_date_sequences,
        "accepted_producer_mutation":
            False,
        "accepted_authority_mutation":
            False,
        "canonical_mutation":
            False,
        "workflow_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate":
            next_gate,
    }

    result_path = (
        out_dir
        / "v1256_stale_scope_input_binding_v1348.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print("--- runtime stale-scope candidates ---")
    print(
        f"runtime input record count:   "
        f"{len(probe['runtime_inputs']) if probe else 0}"
    )
    print(
        f"existing path count:          "
        f"{len(runtime_paths)}"
    )
    print(
        f"stale 1282-date sequences:    "
        f"{len(stale_date_sequences)}"
    )

    for rec in stale_date_sequences:
        print(
            f"  {rec.get('name')}: "
            f"length={rec.get('length')} "
            f"date_count={rec.get('date_count')} "
            f"{rec.get('first_date')}->{rec.get('last_date')}"
        )

    for rec in runtime_paths[:50]:
        print(
            f"  PATH {rec['name']} {rec['origin']} -> "
            f"{rec['resolved_path']}"
        )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        f"authority_payload_expr:       "
        f"{call['payload_arg_source']}"
    )
    print(
        f"payload_loaded_names:         "
        f"{call['payload_loaded_names']}"
    )

    if probe is not None:
        print(
            f"payload_date_count:           "
            f"{probe['payload_date_count']}"
        )
        print(
            f"payload_last_date:            "
            f"{probe['payload_last_date']}"
        )
    else:
        print("payload_date_count:           None")
        print("payload_last_date:            None")

    print(
        f"stale_date_sequence_count:    "
        f"{len(stale_date_sequences)}"
    )
    print(
        f"runtime_existing_path_count:  "
        f"{len(runtime_paths)}"
    )
    print("accepted_producer_mutation:   False")
    print("accepted_authority_mutation:  False")
    print("canonical_mutation:           False")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(
            f"  BLOCKER: {blocker}"
        )

    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
