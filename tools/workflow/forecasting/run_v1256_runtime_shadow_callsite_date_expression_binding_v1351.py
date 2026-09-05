
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.351"

V1349_REL = Path(
    "artifacts/current_run/"
    "04_v1256_stale_scope_runtime_caller_binding_v1349/"
    "v1256_stale_scope_runtime_caller_binding_v1349.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1256_runtime_shadow_callsite_date_expression_binding_v1351"
)

OLD_COUNT = 1282
OLD_TERMINAL = "2026-07-10"

PROBE_BEGIN = "SF_V1351_DATE_EXPRESSION_BEGIN"
PROBE_END = "SF_V1351_DATE_EXPRESSION_END"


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
    for idx, ch in enumerate(text):
        if ch == "\n":
            starts.append(idx + 1)
    return starts


def node_span(node: ast.AST, starts: list[int]) -> tuple[int, int]:
    if not hasattr(node, "end_lineno"):
        raise RuntimeError("AST end positions unavailable")

    return (
        starts[node.lineno - 1] + node.col_offset,
        starts[node.end_lineno - 1] + node.end_col_offset,
    )


def call_function_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def find_runtime_write_call(
    text: str,
    runtime_line: int,
) -> dict[str, Any]:
    tree = ast.parse(text)
    starts = line_offsets(text)
    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        if call_function_name(node) != "write_json":
            continue

        if not (
            int(node.lineno)
            <= runtime_line
            <= int(node.end_lineno)
        ):
            continue

        if len(node.args) < 2:
            continue

        start, end = node_span(node, starts)

        matches.append({
            "node": node,
            "line": int(node.lineno),
            "end_line": int(node.end_lineno),
            "start": start,
            "end": end,
            "indent": " " * node.col_offset,
            "source": ast.get_source_segment(text, node),
            "path_arg_source":
                ast.get_source_segment(text, node.args[0]),
            "payload_arg_source":
                ast.get_source_segment(text, node.args[1]),
            "payload_node":
                node.args[1],
        })

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one write_json call spanning runtime shadow "
            f"line {runtime_line}; found {len(matches)}"
        )

    return matches[0]


def nearest_name_assignment(
    tree: ast.AST,
    text: str,
    name: str,
    before_line: int,
) -> ast.AST | None:
    matches = []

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

        found = False

        for target in targets:
            if (
                isinstance(target, ast.Name)
                and target.id == name
            ):
                found = True
                break

        if found and value is not None:
            matches.append(node)

    if not matches:
        return None

    matches.sort(key=lambda n: int(n.lineno))

    last = matches[-1]

    if isinstance(last, ast.Assign):
        return last.value

    return last.value


def resolve_payload_dict_node(
    text: str,
    payload_node: ast.AST,
    before_line: int,
) -> tuple[ast.Dict, list[dict[str, Any]]]:
    tree = ast.parse(text)
    trace = []
    node = payload_node
    seen_names = set()

    for _depth in range(6):
        if isinstance(node, ast.Dict):
            return node, trace

        if isinstance(node, ast.Name):
            if node.id in seen_names:
                raise RuntimeError(
                    f"payload resolution cycle at name {node.id}"
                )

            seen_names.add(node.id)

            value = nearest_name_assignment(
                tree,
                text,
                node.id,
                before_line,
            )

            trace.append({
                "kind": "name_assignment",
                "name": node.id,
                "value_source": (
                    ast.get_source_segment(text, value)
                    if value is not None
                    else None
                ),
            })

            if value is None:
                break

            node = value
            continue

        trace.append({
            "kind": "unsupported_payload_node",
            "node_type": type(node).__name__,
            "source": ast.get_source_segment(text, node),
        })
        break

    raise RuntimeError(
        "could not resolve authority payload to an inline dict "
        "from the exact runtime callsite"
    )


def extract_dates_expression(
    text: str,
    payload_dict: ast.Dict,
) -> dict[str, Any]:
    matches = []

    for key_node, value_node in zip(
        payload_dict.keys,
        payload_dict.values,
    ):
        if not (
            isinstance(key_node, ast.Constant)
            and key_node.value == "dates"
        ):
            continue

        matches.append({
            "node": value_node,
            "expression":
                ast.get_source_segment(text, value_node),
            "line": int(value_node.lineno),
            "end_line": int(value_node.end_lineno),
            "loaded_names": sorted({
                child.id
                for child in ast.walk(value_node)
                if isinstance(child, ast.Name)
                and isinstance(child.ctx, ast.Load)
            }),
        })

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one 'dates' payload entry; found {len(matches)}"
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

        target_names = [
            target.id
            for target in targets
            if isinstance(target, ast.Name)
        ]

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

    seed_literal = repr(
        dates_expr["loaded_names"]
    )

    lines = [
        f'{indent}_sf_v1351_dates = {expr}',
        f'{indent}print("{PROBE_BEGIN}")',
        f'{indent}print("dates_expr=" + json.dumps({expr!r}))',
        f'{indent}print("seed_names=" + json.dumps({seed_literal}, separators=(",", ":")))',
        f'{indent}print("date_count=" + str(len(_sf_v1351_dates)))',
        f'{indent}print("first_date=" + (str(_sf_v1351_dates[0]) if _sf_v1351_dates else "None"))',
        f'{indent}print("last_date=" + (str(_sf_v1351_dates[-1]) if _sf_v1351_dates else "None"))',
        f'{indent}def _sf_v1351_is_date(v):',
        f'{indent}    s = str(v)',
        f'{indent}    return len(s) == 10 and s[4:5] == "-" and s[7:8] == "-" and s[:4].isdigit() and s[5:7].isdigit() and s[8:10].isdigit()',
        f'{indent}_sf_v1351_inputs = []',
        f'{indent}for _sf_v1351_name in {seed_literal}:',
        f'{indent}    if _sf_v1351_name not in locals():',
        f'{indent}        _sf_v1351_inputs.append({{"name":_sf_v1351_name,"present":False}})',
        f'{indent}        continue',
        f'{indent}    _sf_v1351_value = locals()[_sf_v1351_name]',
        f'{indent}    _sf_v1351_rec = {{"name":_sf_v1351_name,"present":True,"type":type(_sf_v1351_value).__name__}}',
        f'{indent}    if isinstance(_sf_v1351_value, (str,int,float,bool)) or _sf_v1351_value is None:',
        f'{indent}        _sf_v1351_rec["value"] = _sf_v1351_value',
        f'{indent}    elif isinstance(_sf_v1351_value, Path):',
        f'{indent}        _sf_v1351_rec["value"] = str(_sf_v1351_value)',
        f'{indent}    elif isinstance(_sf_v1351_value, (list,tuple,set)):',
        f'{indent}        _sf_v1351_seq = list(_sf_v1351_value)',
        f'{indent}        _sf_v1351_ds = [str(v) for v in _sf_v1351_seq if _sf_v1351_is_date(v)]',
        f'{indent}        _sf_v1351_rec["length"] = len(_sf_v1351_seq)',
        f'{indent}        _sf_v1351_rec["date_count"] = len(_sf_v1351_ds)',
        f'{indent}        _sf_v1351_rec["first_date"] = (_sf_v1351_ds[0] if _sf_v1351_ds else None)',
        f'{indent}        _sf_v1351_rec["last_date"] = (_sf_v1351_ds[-1] if _sf_v1351_ds else None)',
        f'{indent}        _sf_v1351_rec["sample_first"] = [str(v) for v in _sf_v1351_seq[:5]]',
        f'{indent}        _sf_v1351_rec["sample_last"] = [str(v) for v in _sf_v1351_seq[-5:]]',
        f'{indent}    elif isinstance(_sf_v1351_value, dict):',
        f'{indent}        _sf_v1351_rec["keys"] = sorted(str(k) for k in _sf_v1351_value.keys())[:100]',
        f'{indent}        if "dates" in _sf_v1351_value:',
        f'{indent}            _sf_v1351_ds2 = list(_sf_v1351_value.get("dates") or [])',
        f'{indent}            _sf_v1351_rec["date_count"] = len(_sf_v1351_ds2)',
        f'{indent}            _sf_v1351_rec["first_date"] = (str(_sf_v1351_ds2[0]) if _sf_v1351_ds2 else None)',
        f'{indent}            _sf_v1351_rec["last_date"] = (str(_sf_v1351_ds2[-1]) if _sf_v1351_ds2 else None)',
        f'{indent}        _sf_v1351_paths = []',
        f'{indent}        for _sf_v1351_k, _sf_v1351_v in _sf_v1351_value.items():',
        f'{indent}            if isinstance(_sf_v1351_v, str) and (',
        f'{indent}                "path" in str(_sf_v1351_k).lower()',
        f'{indent}                or "source" in str(_sf_v1351_k).lower()',
        f'{indent}                or "file" in str(_sf_v1351_k).lower()',
        f'{indent}                or "root" in str(_sf_v1351_k).lower()',
        f'{indent}                or "\\\\" in _sf_v1351_v',
        f'{indent}                or "/" in _sf_v1351_v',
        f'{indent}            ):',
        f'{indent}                _sf_v1351_paths.append({{"key":str(_sf_v1351_k),"value":_sf_v1351_v}})',
        f'{indent}        if _sf_v1351_paths:',
        f'{indent}            _sf_v1351_rec["paths"] = _sf_v1351_paths[:50]',
        f'{indent}    _sf_v1351_inputs.append(_sf_v1351_rec)',
        f'{indent}print("runtime_inputs=" + json.dumps(_sf_v1351_inputs, separators=(",", ":"), default=str))',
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
            "instrumented exact shadow callsite did not emit v1351 markers"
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
            f"v1351 probe output missing keys: {sorted(missing)}"
        )

    return parsed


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


def resolve_runtime_paths(
    repo: Path,
    runtime_inputs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    out = []
    seen = set()

    def consider(name: str, origin: str, value: Any):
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

    return out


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
            "v1349 does not authorize exact shadow callsite binding"
        )

    probe1349 = evidence.get("runtime_probe") or {}

    runtime_line = probe1349.get("caller_line")
    runtime_file_raw = probe1349.get("caller_filename")

    if not isinstance(runtime_line, int) or runtime_line <= 0:
        raise RuntimeError(
            "v1349 runtime caller line is unavailable"
        )

    if not runtime_file_raw:
        runtime_file_raw = evidence.get("shadow_runner")

    if not runtime_file_raw:
        raise RuntimeError(
            "v1349 runtime caller filename/shadow runner is unavailable"
        )

    runtime_file = Path(runtime_file_raw).resolve()

    if not runtime_file.is_file():
        raise RuntimeError(
            f"exact v1349 runtime shadow file missing: {runtime_file}"
        )

    expected_shadow_sha = evidence.get(
        "shadow_runner_sha256"
    )

    runtime_sha = sha256_file(runtime_file)

    if (
        expected_shadow_sha
        and runtime_sha != expected_shadow_sha
    ):
        raise RuntimeError(
            "v1349 exact runtime shadow file changed"
        )

    accepted_producer = Path(
        evidence["bound_producer"]
    ).resolve()

    accepted_authority = Path(
        evidence["accepted_v1256_authority"]
    ).resolve()

    producer_sha = sha256_file(
        accepted_producer
    )
    authority_sha = sha256_file(
        accepted_authority
    )

    if producer_sha != evidence.get(
        "bound_producer_sha256"
    ):
        raise RuntimeError(
            "accepted producer changed since v1349"
        )

    if authority_sha != evidence.get(
        "accepted_v1256_authority_sha256"
    ):
        raise RuntimeError(
            "accepted authority changed since v1349"
        )

    text = runtime_file.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    callsite = find_runtime_write_call(
        text,
        runtime_line,
    )

    payload_dict, payload_resolution_trace = (
        resolve_payload_dict_node(
            text,
            callsite["payload_node"],
            callsite["line"],
        )
    )

    dates_expr = extract_dates_expression(
        text,
        payload_dict,
    )

    static_trace = recursively_trace(
        text,
        dates_expr["loaded_names"],
        callsite["line"],
        max_depth=5,
    )

    instrumented = instrument_callsite(
        text,
        callsite,
        dates_expr,
    )

    compile(
        instrumented,
        str(runtime_file),
        "exec",
    )

    out_dir = (repo / OUT_REL).resolve()

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    probe_runner = (
        out_dir
        / "run_v148_full_history_materialization_design_wide_v1256_exact_shadow_callsite_probe_v1351.py"
    )

    probe_runner.write_text(
        instrumented,
        encoding="utf-8",
        newline="\n",
    )

    cmd = [
        sys.executable,
        "-u",
        str(probe_runner),
    ]

    original_text = accepted_producer.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    if (
        '"--repo"' in original_text
        or "'--repo'" in original_text
    ):
        cmd.extend([
            "--repo",
            str(repo),
        ])

    print(
        "--- v1256 runtime-shadow callsite date-expression binding v1.0.351 ---"
    )
    print(f"repository root:              {repo}")
    print(f"v1349 evidence:               {evidence_path}")
    print(f"exact runtime shadow file:    {runtime_file}")
    print(f"runtime shadow sha256:        {runtime_sha}")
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
        f"authority payload expression: "
        f"{callsite['payload_arg_source']}"
    )
    print(
        f"dates expression:             "
        f"{dates_expr['expression']}"
    )
    print(
        f"dates loaded names:           "
        f"{dates_expr['loaded_names']}"
    )
    print("original-line remapping:      REMOVED")
    print("accepted producer mutation:   NO")
    print("accepted authority mutation:  NO")
    print()

    print("--- payload resolution trace ---")
    for rec in payload_resolution_trace:
        print(
            f"  {rec}"
        )

    print()
    print("--- static immediate dependency trace ---")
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
    print("--- execute exact runtime-shadow callsite probe ---")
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
            "exact_shadow_callsite_probe_not_reached:"
            + str(exc)
        )

    producer_sha_after = sha256_file(
        accepted_producer
    )
    authority_sha_after = sha256_file(
        accepted_authority
    )

    if producer_sha_after != producer_sha:
        blockers.append(
            "accepted_producer_mutated"
        )

    if authority_sha_after != authority_sha:
        blockers.append(
            "accepted_authority_mutated"
        )

    stale_inputs = []
    runtime_paths = []

    if probe is not None:
        if probe["date_count"] != OLD_COUNT:
            blockers.append(
                f"date_count_changed:{probe['date_count']}!={OLD_COUNT}"
            )

        if probe["last_date"] != OLD_TERMINAL:
            blockers.append(
                f"last_date_changed:{probe['last_date']}!={OLD_TERMINAL}"
            )

        for rec in probe["runtime_inputs"]:
            if (
                rec.get("date_count") == OLD_COUNT
                and rec.get("last_date") == OLD_TERMINAL
            ):
                stale_inputs.append(rec)

        runtime_paths = resolve_runtime_paths(
            repo,
            probe["runtime_inputs"],
        )

    ready = not blockers

    if ready:
        if len(stale_inputs) == 1:
            decision = (
                "EXACT_RUNTIME_SHADOW_DATE_EXPRESSION_BOUND_WITH_ONE_STALE_INPUT"
            )
            next_gate = (
                "TRACE_EXACT_STALE_DATE_EXPRESSION_INPUT_TO_CURRENT_SCOPE_SOURCE"
            )
        elif len(stale_inputs) > 1:
            decision = (
                "EXACT_RUNTIME_SHADOW_DATE_EXPRESSION_BOUND_WITH_MULTIPLE_STALE_INPUTS"
            )
            next_gate = (
                "RECONCILE_ONLY_EXACT_DATE_EXPRESSION_IMMEDIATE_INPUTS"
            )
        else:
            decision = (
                "EXACT_RUNTIME_SHADOW_DATE_EXPRESSION_BOUND_DERIVED_FROM_NONPREBUILT_INPUTS"
            )
            next_gate = (
                "EVALUATE_EXACT_DATE_EXPRESSION_INPUT_DOMAINS_AND_CUTOFF"
            )
    else:
        decision = (
            "V1256_RUNTIME_SHADOW_CALLSITE_DATE_EXPRESSION_BINDING_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_EXACT_SHADOW_CALLSITE_BLOCKER"
        )

    context = source_context(
        runtime_file,
        callsite["line"],
        radius=18,
    )

    result = {
        "artifact_type":
            "signalforge_v1256_runtime_shadow_callsite_date_expression_binding",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_v1349_evidence":
            str(evidence_path),
        "exact_runtime_shadow_file":
            str(runtime_file),
        "exact_runtime_shadow_sha256":
            runtime_sha,
        "runtime_caller_line":
            runtime_line,
        "authority_write_call": {
            k: v
            for k, v in callsite.items()
            if k not in {
                "node",
                "payload_node",
            }
        },
        "payload_resolution_trace":
            payload_resolution_trace,
        "dates_expression": {
            k: v
            for k, v in dates_expr.items()
            if k != "node"
        },
        "static_dependency_trace":
            static_trace,
        "runtime_probe":
            probe,
        "runtime_existing_paths":
            runtime_paths,
        "stale_input_count":
            len(stale_inputs),
        "stale_inputs":
            stale_inputs,
        "caller_source_context":
            context,
        "probe_runner":
            str(probe_runner),
        "probe_runner_sha256":
            sha256_file(probe_runner),
        "probe_exit_code":
            exit_code,
        "accepted_producer":
            str(accepted_producer),
        "accepted_producer_sha256":
            producer_sha,
        "accepted_authority":
            str(accepted_authority),
        "accepted_authority_sha256":
            authority_sha,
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
        / "v1256_runtime_shadow_callsite_date_expression_binding_v1351.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print("--- exact runtime-shadow source context ---")
    for rec in context:
        marker = (
            ">>"
            if rec["line"] == callsite["line"]
            else "  "
        )
        print(
            f"{marker} {rec['line']}: {rec['text']}"
        )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        f"exact_runtime_shadow_file:    "
        f"{runtime_file}"
    )
    print(
        f"write_json_call_line:         "
        f"{callsite['line']}"
    )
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
