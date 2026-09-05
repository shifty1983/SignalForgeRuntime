
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.352"

V1349_REL = Path(
    "artifacts/current_run/"
    "04_v1256_stale_scope_runtime_caller_binding_v1349/"
    "v1256_stale_scope_runtime_caller_binding_v1349.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1256_exact_shadow_date_expression_static_binding_v1352"
)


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


def call_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def find_write_call_spanning_line(
    text: str,
    runtime_line: int,
) -> dict[str, Any]:
    tree = ast.parse(text)
    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        if call_name(node) != "write_json":
            continue

        if not (
            int(node.lineno)
            <= runtime_line
            <= int(node.end_lineno)
        ):
            continue

        if len(node.args) < 2:
            continue

        matches.append({
            "node": node,
            "line": int(node.lineno),
            "end_line": int(node.end_lineno),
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
            f"expected exactly one write_json call spanning exact runtime "
            f"shadow line {runtime_line}; found {len(matches)}"
        )

    return matches[0]


def nearest_assignment_value(
    tree: ast.AST,
    text: str,
    name: str,
    before_line: int,
) -> tuple[ast.AST | None, dict[str, Any] | None]:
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

        if value is None:
            continue

        if any(
            isinstance(target, ast.Name)
            and target.id == name
            for target in targets
        ):
            matches.append(
                (
                    int(node.lineno),
                    node,
                    value,
                )
            )

    if not matches:
        return None, None

    matches.sort(key=lambda item: item[0])
    _, node, value = matches[-1]

    return value, {
        "line": int(node.lineno),
        "source": ast.get_source_segment(text, node),
        "rhs_source": ast.get_source_segment(text, value),
        "loaded_names": sorted({
            child.id
            for child in ast.walk(value)
            if isinstance(child, ast.Name)
            and isinstance(child.ctx, ast.Load)
        }),
    }


def resolve_payload_to_dict(
    text: str,
    payload_node: ast.AST,
    before_line: int,
) -> tuple[ast.Dict, list[dict[str, Any]]]:
    tree = ast.parse(text)
    node = payload_node
    trace = []
    seen = set()

    for depth in range(8):
        if isinstance(node, ast.Dict):
            trace.append({
                "depth": depth,
                "kind": "inline_dict",
                "source": ast.get_source_segment(text, node),
            })
            return node, trace

        if isinstance(node, ast.Name):
            if node.id in seen:
                raise RuntimeError(
                    f"payload resolution cycle at {node.id}"
                )

            seen.add(node.id)

            value, binding = nearest_assignment_value(
                tree,
                text,
                node.id,
                before_line,
            )

            trace.append({
                "depth": depth,
                "kind": "name",
                "name": node.id,
                "binding": binding,
            })

            if value is None:
                break

            node = value
            continue

        trace.append({
            "depth": depth,
            "kind": "unsupported_node",
            "node_type": type(node).__name__,
            "source": ast.get_source_segment(text, node),
        })
        break

    raise RuntimeError(
        "could not resolve exact authority payload to an inline dict"
    )


def extract_dates_entry(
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
            "line": int(value_node.lineno),
            "end_line": int(value_node.end_lineno),
            "expression":
                ast.get_source_segment(text, value_node),
            "loaded_names": sorted({
                child.id
                for child in ast.walk(value_node)
                if isinstance(child, ast.Name)
                and isinstance(child.ctx, ast.Load)
            }),
            "called_functions": sorted({
                (
                    child.func.id
                    if isinstance(child.func, ast.Name)
                    else child.func.attr
                    if isinstance(child.func, ast.Attribute)
                    else "<dynamic>"
                )
                for child in ast.walk(value_node)
                if isinstance(child, ast.Call)
            }),
        })

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one dates entry; found {len(matches)}"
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

        if value is None:
            continue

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
                "rhs_source":
                    ast.get_source_segment(text, value),
                "loaded_names": sorted({
                    child.id
                    for child in ast.walk(value)
                    if isinstance(child, ast.Name)
                    and isinstance(child.ctx, ast.Load)
                }),
                "called_functions": sorted({
                    (
                        child.func.id
                        if isinstance(child.func, ast.Name)
                        else child.func.attr
                        if isinstance(child.func, ast.Attribute)
                        else "<dynamic>"
                    )
                    for child in ast.walk(value)
                    if isinstance(child, ast.Call)
                }),
            })

    for name in out:
        out[name].sort(
            key=lambda rec: rec["line"]
        )

    return out


def recursive_trace(
    text: str,
    seed_names: list[str],
    before_line: int,
    max_depth: int = 6,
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

            if name not in traced:
                traced[name] = {
                    "depth": depth,
                    "assignment": rec,
                }

            for dep in rec["loaded_names"]:
                if dep not in traced:
                    frontier.append(dep)

        depth += 1

    return traced


def source_context(
    path: Path,
    line: int,
    radius: int = 24,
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
            "v1349 does not authorize exact shadow static binding"
        )

    runtime_probe = evidence.get("runtime_probe") or {}
    runtime_line = runtime_probe.get("caller_line")
    runtime_file_raw = runtime_probe.get("caller_filename")

    if not isinstance(runtime_line, int) or runtime_line <= 0:
        raise RuntimeError(
            "v1349 runtime caller line is unavailable"
        )

    if not runtime_file_raw:
        runtime_file_raw = evidence.get("shadow_runner")

    if not runtime_file_raw:
        raise RuntimeError(
            "v1349 exact runtime shadow file is unavailable"
        )

    runtime_file = Path(runtime_file_raw).resolve()

    if not runtime_file.is_file():
        raise RuntimeError(
            f"exact v1349 runtime shadow file missing: {runtime_file}"
        )

    runtime_sha = sha256_file(runtime_file)

    expected_sha = evidence.get("shadow_runner_sha256")

    if (
        expected_sha
        and runtime_sha != expected_sha
    ):
        raise RuntimeError(
            "v1349 runtime shadow file changed"
        )

    text = runtime_file.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    callsite = find_write_call_spanning_line(
        text,
        runtime_line,
    )

    payload_dict, payload_trace = resolve_payload_to_dict(
        text,
        callsite["payload_node"],
        callsite["line"],
    )

    dates_entry = extract_dates_entry(
        text,
        payload_dict,
    )

    dep_trace = recursive_trace(
        text,
        dates_entry["loaded_names"],
        callsite["line"],
        max_depth=6,
    )

    context = source_context(
        runtime_file,
        callsite["line"],
        radius=24,
    )

    blockers = []

    if runtime_probe.get("payload_date_count") != 1282:
        blockers.append(
            "v1349_payload_count_is_not_1282"
        )

    if runtime_probe.get("payload_last_date") != "2026-07-10":
        blockers.append(
            "v1349_payload_terminal_is_not_2026_07_10"
        )

    ready = not blockers

    if ready:
        decision = (
            "EXACT_V1256_DATE_EXPRESSION_STATICALLY_BOUND"
        )
        next_gate = (
            "EVALUATE_ONLY_BOUND_DATE_EXPRESSION_IMMEDIATE_INPUTS_FOR_CURRENT_SCOPE"
        )
    else:
        decision = (
            "V1256_EXACT_SHADOW_DATE_EXPRESSION_STATIC_BINDING_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_STATIC_BINDING_BLOCKER"
        )

    out_dir = (repo / OUT_REL).resolve()
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    result = {
        "artifact_type":
            "signalforge_v1256_exact_shadow_date_expression_static_binding",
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
        "v1349_runtime_payload_date_count":
            runtime_probe.get("payload_date_count"),
        "v1349_runtime_payload_last_date":
            runtime_probe.get("payload_last_date"),
        "authority_write_call": {
            k: v
            for k, v in callsite.items()
            if k not in {"node", "payload_node"}
        },
        "payload_resolution_trace":
            payload_trace,
        "dates_expression": {
            k: v
            for k, v in dates_entry.items()
            if k != "node"
        },
        "dependency_trace":
            dep_trace,
        "source_context":
            context,
        "execution_performed":
            False,
        "source_mutation":
            False,
        "authority_mutation":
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
        / "v1256_exact_shadow_date_expression_static_binding_v1352.json"
    )

    write_json(
        result_path,
        result,
    )

    print(
        "--- v1256 exact-shadow date-expression static binding v1.0.352 ---"
    )
    print(f"repository root:              {repo}")
    print(f"v1349 evidence:               {evidence_path}")
    print(f"exact runtime shadow file:    {runtime_file}")
    print(f"runtime shadow sha256:        {runtime_sha}")
    print(f"runtime caller line:          {runtime_line}")
    print(
        f"write_json span:              "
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
        f"dates expression line:        "
        f"{dates_entry['line']}->{dates_entry['end_line']}"
    )
    print(
        f"dates expression:             "
        f"{dates_entry['expression']}"
    )
    print(
        f"dates loaded names:           "
        f"{dates_entry['loaded_names']}"
    )
    print(
        f"dates called functions:       "
        f"{dates_entry['called_functions']}"
    )
    print("execution performed:          NO")
    print("source mutation:              NO")
    print("authority mutation:           NO")
    print()

    print("--- payload resolution trace ---")
    for rec in payload_trace:
        print(f"  {rec}")

    print()
    print("--- date-expression dependency trace ---")
    for name in sorted(dep_trace):
        rec = dep_trace[name]
        assignment = rec.get("assignment")

        if assignment is None:
            print(
                f"{name}: depth={rec['depth']} <no prior assignment>"
            )
        else:
            print(
                f"{name}: depth={rec['depth']} "
                f"line={assignment['line']} "
                f"rhs={assignment['rhs_source']} "
                f"calls={assignment['called_functions']}"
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
        f"write_json_call_line:         "
        f"{callsite['line']}"
    )
    print(
        f"dates_expression:             "
        f"{dates_entry['expression']}"
    )
    print(
        f"dates_loaded_names:           "
        f"{dates_entry['loaded_names']}"
    )
    print(
        f"dates_called_functions:       "
        f"{dates_entry['called_functions']}"
    )
    print(
        f"dependency_trace_name_count:  "
        f"{len(dep_trace)}"
    )
    print(
        f"v1349_payload_date_count:     "
        f"{runtime_probe.get('payload_date_count')}"
    )
    print(
        f"v1349_payload_last_date:      "
        f"{runtime_probe.get('payload_last_date')}"
    )
    print("execution_performed:          False")
    print("source_mutation:              False")
    print("authority_mutation:           False")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
