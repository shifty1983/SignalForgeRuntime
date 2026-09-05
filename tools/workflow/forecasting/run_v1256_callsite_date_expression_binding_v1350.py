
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

VERSION = "1.0.350"

V1349_REL = Path(
    "artifacts/current_run/"
    "04_v1256_stale_scope_runtime_caller_binding_v1349/"
    "v1256_stale_scope_runtime_caller_binding_v1349.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1256_callsite_date_expression_binding_v1350"
)

ACCEPTED_ROOT_TOKEN = (
    "04_v148_full_history_materialization_design_wide_v1256"
)

SHADOW_ROOT_TOKEN = (
    "04_v148_full_history_materialization_design_wide_shadow_v1350"
)

AUTHORITY_FILENAME = "required_forecast_decision_dates_v1256.json"

OLD_COUNT = 1282
OLD_TERMINAL = "2026-07-10"

PROBE_BEGIN = "SF_V1350_DATE_EXPRESSION_BEGIN"
PROBE_END = "SF_V1350_DATE_EXPRESSION_END"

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

        replacement_value = node.value.replace(
            ACCEPTED_ROOT_TOKEN,
            SHADOW_ROOT_TOKEN,
        )

        edits.append({
            "line": int(node.lineno),
            "start": start,
            "end": end,
            "old": literal,
            "new": literal[0] + replacement_value + literal[-1],
        })

    if not edits:
        raise RuntimeError(
            "could not bind accepted v1256 artifact-root literal"
        )

    patched = text

    for edit in sorted(edits, key=lambda r: r["start"], reverse=True):
        patched = (
            patched[:edit["start"]]
            + edit["new"]
            + patched[edit["end"]:]
        )

    return patched, edits


def find_runtime_callsite(
    text: str,
    runtime_line: int,
) -> dict[str, Any]:
    tree = ast.parse(text)
    starts = line_offsets(text)
    candidates = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        if not (
            int(node.lineno) <= runtime_line <= int(node.end_lineno)
        ):
            continue

        fn_name = None
        if isinstance(node.func, ast.Name):
            fn_name = node.func.id
        elif isinstance(node.func, ast.Attribute):
            fn_name = node.func.attr

        if fn_name != "write_json":
            continue

        if len(node.args) < 2:
            continue

        start, end = node_span(node, starts)

        candidates.append({
            "line": int(node.lineno),
            "end_line": int(node.end_lineno),
            "start": start,
            "end": end,
            "source": ast.get_source_segment(text, node),
            "path_arg_source": ast.get_source_segment(text, node.args[0]),
            "payload_arg_source": ast.get_source_segment(text, node.args[1]),
            "payload_node": node.args[1],
            "indent": " " * node.col_offset,
        })

    if len(candidates) != 1:
        raise RuntimeError(
            f"expected exactly one write_json call spanning runtime line "
            f"{runtime_line}; found {len(candidates)}"
        )

    return candidates[0]


def extract_dates_expression(
    text: str,
    payload_node: ast.AST,
) -> dict[str, Any]:
    if not isinstance(payload_node, ast.Dict):
        raise RuntimeError(
            "authority payload is not an inline dict at runtime callsite"
        )

    matches = []

    for key_node, value_node in zip(
        payload_node.keys,
        payload_node.values,
    ):
        key = None
        if isinstance(key_node, ast.Constant):
            key = key_node.value

        if key != "dates":
            continue

        matches.append({
            "expression": ast.get_source_segment(text, value_node),
            "loaded_names": sorted({
                child.id
                for child in ast.walk(value_node)
                if isinstance(child, ast.Name)
                and isinstance(child.ctx, ast.Load)
            }),
            "node": value_node,
            "line": int(value_node.lineno),
            "end_line": int(value_node.end_lineno),
        })

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one 'dates' payload key; found {len(matches)}"
        )

    return matches[0]


def nearest_assignments(
    text: str,
    names: list[str],
    before_line: int,
) -> dict[str, list[dict[str, Any]]]:
    tree = ast.parse(text)
    out = {name: [] for name in names}

    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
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
        out[name].sort(key=lambda rec: rec["line"])

    return out


def recursively_trace(
    text: str,
    seed_names: list[str],
    before_line: int,
    max_depth: int = 5,
) -> dict[str, Any]:
    traced: dict[str, Any] = {}
    frontier = list(seed_names)
    depth = 0

    while frontier and depth <= max_depth:
        current = sorted(set(frontier))
        frontier = []

        assignments = nearest_assignments(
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
                        "depth": depth,
                        "assignment": None,
                    },
                )
                continue

            rec = records[-1]

            traced.setdefault(
                name,
                {
                    "depth": depth,
                    "assignment": rec,
                },
            )

            for dep in rec["loaded_names"]:
                if dep not in traced:
                    frontier.append(dep)

        depth += 1

    return traced


def instrument_callsite(
    text: str,
    callsite: dict[str, Any],
    dates_expr: dict[str, Any],
) -> str:
    indent = callsite["indent"]
    expr = dates_expr["expression"]

    if not expr:
        raise RuntimeError(
            "dates expression source unavailable"
        )

    seed_names_literal = repr(dates_expr["loaded_names"])

    lines = [
        f'{indent}_sf_v1350_dates = {expr}',
        f'{indent}print("{PROBE_BEGIN}")',
        f'{indent}print("dates_expr=" + json.dumps({expr!r}))',
        f'{indent}print("seed_names=" + json.dumps({seed_names_literal}, separators=(",", ":")))',
        f'{indent}print("date_count=" + str(len(_sf_v1350_dates)))',
        f'{indent}print("first_date=" + (str(_sf_v1350_dates[0]) if _sf_v1350_dates else "None"))',
        f'{indent}print("last_date=" + (str(_sf_v1350_dates[-1]) if _sf_v1350_dates else "None"))',
        f'{indent}_sf_v1350_inputs = []',
        f'{indent}for _sf_v1350_name in {seed_names_literal}:',
        f'{indent}    if _sf_v1350_name not in locals():',
        f'{indent}        _sf_v1350_inputs.append({{"name":_sf_v1350_name,"present":False}})',
        f'{indent}        continue',
        f'{indent}    _sf_v1350_value = locals()[_sf_v1350_name]',
        f'{indent}    _sf_v1350_rec = {{"name":_sf_v1350_name,"present":True,"type":type(_sf_v1350_value).__name__}}',
        f'{indent}    if isinstance(_sf_v1350_value, (str,int,float,bool)) or _sf_v1350_value is None:',
        f'{indent}        _sf_v1350_rec["value"] = _sf_v1350_value',
        f'{indent}    elif isinstance(_sf_v1350_value, Path):',
        f'{indent}        _sf_v1350_rec["value"] = str(_sf_v1350_value)',
        f'{indent}    elif isinstance(_sf_v1350_value, (list,tuple,set)):',
        f'{indent}        _sf_v1350_seq = list(_sf_v1350_value)',
        f'{indent}        _sf_v1350_date_seq = [str(v) for v in _sf_v1350_seq if DATE_RE.match(str(v))]',
        f'{indent}        _sf_v1350_rec["length"] = len(_sf_v1350_seq)',
        f'{indent}        _sf_v1350_rec["date_count"] = len(_sf_v1350_date_seq)',
        f'{indent}        _sf_v1350_rec["first_date"] = (_sf_v1350_date_seq[0] if _sf_v1350_date_seq else None)',
        f'{indent}        _sf_v1350_rec["last_date"] = (_sf_v1350_date_seq[-1] if _sf_v1350_date_seq else None)',
        f'{indent}        _sf_v1350_rec["sample_first"] = [str(v) for v in _sf_v1350_seq[:5]]',
        f'{indent}        _sf_v1350_rec["sample_last"] = [str(v) for v in _sf_v1350_seq[-5:]]',
        f'{indent}    elif isinstance(_sf_v1350_value, dict):',
        f'{indent}        _sf_v1350_rec["keys"] = sorted(str(k) for k in _sf_v1350_value.keys())[:100]',
        f'{indent}        if "dates" in _sf_v1350_value:',
        f'{indent}            _sf_v1350_ds = list(_sf_v1350_value.get("dates") or [])',
        f'{indent}            _sf_v1350_rec["date_count"] = len(_sf_v1350_ds)',
        f'{indent}            _sf_v1350_rec["first_date"] = (str(_sf_v1350_ds[0]) if _sf_v1350_ds else None)',
        f'{indent}            _sf_v1350_rec["last_date"] = (str(_sf_v1350_ds[-1]) if _sf_v1350_ds else None)',
        f'{indent}        _sf_v1350_paths = []',
        f'{indent}        for _sf_v1350_k, _sf_v1350_v in _sf_v1350_value.items():',
        f'{indent}            if isinstance(_sf_v1350_v, str) and (',
        f'{indent}                "path" in str(_sf_v1350_k).lower()',
        f'{indent}                or "source" in str(_sf_v1350_k).lower()',
        f'{indent}                or "file" in str(_sf_v1350_k).lower()',
        f'{indent}                or "root" in str(_sf_v1350_k).lower()',
        f'{indent}                or "\\\\" in _sf_v1350_v',
        f'{indent}                or "/" in _sf_v1350_v',
        f'{indent}            ):',
        f'{indent}                _sf_v1350_paths.append({{"key":str(_sf_v1350_k),"value":_sf_v1350_v}})',
        f'{indent}        if _sf_v1350_paths:',
        f'{indent}            _sf_v1350_rec["paths"] = _sf_v1350_paths[:50]',
        f'{indent}    _sf_v1350_inputs.append(_sf_v1350_rec)',
        f'{indent}print("runtime_inputs=" + json.dumps(_sf_v1350_inputs, separators=(",", ":"), default=str))',
        f'{indent}print("{PROBE_END}")',
        f'{indent}raise SystemExit(0)',
        "",
    ]

    probe = "\n".join(lines)

    return (
        text[:callsite["start"]]
        + probe
        + text[callsite["start"]:]
    )


def parse_probe(stdout: str) -> dict[str, Any]:
    begin = stdout.find(PROBE_BEGIN)
    end = stdout.find(PROBE_END)

    if begin < 0 or end < 0 or end <= begin:
        raise RuntimeError(
            "instrumented callsite did not emit complete v1350 markers"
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
            "dates_expr",
            "seed_names",
            "runtime_inputs",
        }:
            parsed[key] = json.loads(value)
        elif key == "date_count":
            parsed[key] = int(value)
        else:
            parsed[key] = value

    required = {
        "dates_expr",
        "seed_names",
        "date_count",
        "first_date",
        "last_date",
        "runtime_inputs",
    }

    missing = required - set(parsed)

    if missing:
        raise RuntimeError(
            f"v1350 probe output missing keys: {sorted(missing)}"
        )

    return parsed


def resolve_runtime_paths(
    repo: Path,
    runtime_inputs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    out = []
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
        candidate = p if p.is_absolute() else repo / p

        try:
            resolved = candidate.resolve()
        except Exception:
            return

        identity = str(resolved).lower()

        if identity in seen:
            return

        seen.add(identity)

        if not resolved.exists():
            return

        out.append({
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
            consider(name, "value", rec["value"])

        for path_rec in rec.get("paths", []):
            consider(
                name,
                f"dict:{path_rec.get('key')}",
                path_rec.get("value"),
            )

    return out


def source_context(
    path: Path,
    line: int,
    radius: int = 18,
) -> list[dict[str, Any]]:
    lines = path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    ).splitlines()

    start = max(1, line - radius)
    end = min(len(lines), line + radius)

    return [
        {
            "line": idx,
            "text": lines[idx - 1],
        }
        for idx in range(start, end + 1)
    ]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    evidence_path = (repo / V1349_REL).resolve()

    if not evidence_path.is_file():
        raise RuntimeError(
            f"missing v1349 evidence: {evidence_path}"
        )

    evidence = read_json(evidence_path)

    if (
        evidence.get("decision")
        != "STALE_SCOPE_CONSTRUCTED_AT_CALLSITE_NO_PREBUILT_1282_LOCAL"
    ):
        raise RuntimeError(
            "v1349 does not authorize callsite expression binding"
        )

    probe1349 = evidence.get("runtime_probe") or {}

    runtime_line = probe1349.get("caller_line")

    if not isinstance(runtime_line, int) or runtime_line <= 0:
        raise RuntimeError(
            "v1349 did not provide a valid runtime caller line"
        )

    producer_path = Path(
        evidence["bound_producer"]
    ).resolve()

    accepted_authority_path = Path(
        evidence["accepted_v1256_authority"]
    ).resolve()

    if not producer_path.is_file():
        raise RuntimeError(
            f"bound producer missing: {producer_path}"
        )

    if not accepted_authority_path.is_file():
        raise RuntimeError(
            f"accepted authority missing: {accepted_authority_path}"
        )

    producer_sha = sha256_file(producer_path)
    authority_sha = sha256_file(accepted_authority_path)

    if producer_sha != evidence.get("bound_producer_sha256"):
        raise RuntimeError(
            "bound producer changed since v1349"
        )

    if authority_sha != evidence.get("accepted_v1256_authority_sha256"):
        raise RuntimeError(
            "accepted authority changed since v1349"
        )

    source = producer_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    callsite = find_runtime_callsite(
        source,
        runtime_line,
    )

    dates_expr = extract_dates_expression(
        source,
        callsite["payload_node"],
    )

    static_trace = recursively_trace(
        source,
        dates_expr["loaded_names"],
        callsite["line"],
        max_depth=5,
    )

    shadowed, redirect_edits = replace_shadow_root_literals(
        source
    )

    shadow_callsite = find_runtime_callsite(
        shadowed,
        runtime_line,
    )

    shadow_dates_expr = extract_dates_expression(
        shadowed,
        shadow_callsite["payload_node"],
    )

    instrumented = instrument_callsite(
        shadowed,
        shadow_callsite,
        shadow_dates_expr,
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
        / "run_v148_full_history_materialization_design_wide_v1256_callsite_date_expression_probe_v1350.py"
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
        "--- v1256 callsite date-expression binding v1.0.350 ---"
    )
    print(f"repository root:              {repo}")
    print(f"bound producer:               {producer_path}")
    print(f"producer sha256:              {producer_sha}")
    print(f"runtime caller line:          {runtime_line}")
    print(
        f"bound write_json span:        "
        f"{callsite['line']}->{callsite['end_line']}"
    )
    print(
        f"authority path expression:    "
        f"{callsite['path_arg_source']}"
    )
    print(
        f"dates expression line:        "
        f"{dates_expr['line']}->{dates_expr['end_line']}"
    )
    print(
        f"dates expression:             "
        f"{dates_expr['expression']}"
    )
    print(
        f"dates loaded names:           "
        f"{dates_expr['loaded_names']}"
    )
    print("accepted producer mutation:   NO")
    print("accepted authority mutation:  NO")
    print("canonical mutation:           NO")
    print()

    print("--- static dependency trace ---")

    for name in sorted(static_trace):
        rec = static_trace[name]
        assignment = rec.get("assignment")

        if assignment is None:
            print(
                f"{name}: depth={rec['depth']} <no prior assignment>"
            )
        else:
            print(
                f"{name}: depth={rec['depth']} "
                f"line={assignment['line']} "
                f"rhs={assignment['rhs_source']}"
            )

    print()
    print("--- execute exact callsite probe ---")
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
        print(completed.stdout, end="")

    if completed.stderr:
        print(
            completed.stderr,
            end="",
            file=sys.stderr,
        )

    exit_code = int(completed.returncode)
    blockers = []

    try:
        probe = parse_probe(
            completed.stdout
        )
    except Exception as exc:
        probe = None
        blockers.append(
            "callsite_probe_not_reached:"
            + str(exc)
        )

    producer_sha_after = sha256_file(
        producer_path
    )
    authority_sha_after = sha256_file(
        accepted_authority_path
    )

    if producer_sha_after != producer_sha:
        blockers.append(
            "accepted_producer_mutated"
        )

    if authority_sha_after != authority_sha:
        blockers.append(
            "accepted_authority_mutated"
        )

    runtime_paths = []
    stale_inputs = []

    if probe is not None:
        if probe["date_count"] != OLD_COUNT:
            blockers.append(
                f"callsite_date_count_changed:"
                f"{probe['date_count']}!={OLD_COUNT}"
            )

        if probe["last_date"] != OLD_TERMINAL:
            blockers.append(
                f"callsite_last_date_changed:"
                f"{probe['last_date']}!={OLD_TERMINAL}"
            )

        runtime_paths = resolve_runtime_paths(
            repo,
            probe["runtime_inputs"],
        )

        for rec in probe["runtime_inputs"]:
            if (
                rec.get("date_count") == OLD_COUNT
                and rec.get("last_date") == OLD_TERMINAL
            ):
                stale_inputs.append(rec)

    ready = not blockers

    expr = dates_expr["expression"] or ""

    if ready:
        if len(stale_inputs) == 1:
            decision = (
                "CALLSITE_DATE_EXPRESSION_BOUND_WITH_ONE_STALE_INPUT"
            )
            next_gate = (
                "TRACE_BOUND_DATE_EXPRESSION_INPUT_TO_CURRENT_SCOPE_SOURCE"
            )
        elif len(stale_inputs) > 1:
            decision = (
                "CALLSITE_DATE_EXPRESSION_BOUND_WITH_MULTIPLE_STALE_INPUTS"
            )
            next_gate = (
                "RECONCILE_ONLY_DATE_EXPRESSION_IMMEDIATE_INPUTS"
            )
        else:
            decision = (
                "CALLSITE_DATE_EXPRESSION_BOUND_DERIVES_STALE_SCOPE_FROM_NONPREBUILT_INPUTS"
            )
            next_gate = (
                "EVALUATE_IMMEDIATE_DATE_EXPRESSION_INPUT_DOMAINS_AND_CUTOFF"
            )
    else:
        decision = (
            "V1256_CALLSITE_DATE_EXPRESSION_BINDING_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_CALLSITE_EXPRESSION_BINDING_BLOCKER"
        )

    context = source_context(
        producer_path,
        callsite["line"],
        radius=18,
    )

    result = {
        "artifact_type":
            "signalforge_v1256_callsite_date_expression_binding",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_v1349_evidence":
            str(evidence_path),
        "bound_producer":
            str(producer_path),
        "bound_producer_sha256":
            producer_sha,
        "accepted_v1256_authority":
            str(accepted_authority_path),
        "accepted_v1256_authority_sha256":
            authority_sha,
        "runtime_caller_line":
            runtime_line,
        "authority_write_call": {
            k: v
            for k, v in callsite.items()
            if k != "payload_node"
        },
        "dates_expression": {
            k: v
            for k, v in dates_expr.items()
            if k != "node"
        },
        "static_dependency_trace":
            static_trace,
        "caller_source_context":
            context,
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
        "stale_input_count":
            len(stale_inputs),
        "stale_inputs":
            stale_inputs,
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
        / "v1256_callsite_date_expression_binding_v1350.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print("--- caller source context ---")

    for rec in context:
        marker = ">>" if rec["line"] == callsite["line"] else "  "
        print(
            f"{marker} {rec['line']}: {rec['text']}"
        )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        f"dates_expression:             "
        f"{dates_expr['expression']}"
    )
    print(
        f"dates_loaded_names:           "
        f"{dates_expr['loaded_names']}"
    )

    if probe is not None:
        print(
            f"date_count:                   "
            f"{probe['date_count']}"
        )
        print(
            f"last_date:                    "
            f"{probe['last_date']}"
        )
    else:
        print("date_count:                   None")
        print("last_date:                    None")

    print(
        f"stale_input_count:            "
        f"{len(stale_inputs)}"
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
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
