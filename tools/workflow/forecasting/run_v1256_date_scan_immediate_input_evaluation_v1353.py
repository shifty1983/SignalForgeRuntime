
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

VERSION = "1.0.353"

V1352_REL = Path(
    "artifacts/current_run/"
    "04_v1256_exact_shadow_date_expression_static_binding_v1352/"
    "v1256_exact_shadow_date_expression_static_binding_v1352.json"
)

V1349_REL = Path(
    "artifacts/current_run/"
    "04_v1256_stale_scope_runtime_caller_binding_v1349/"
    "v1256_stale_scope_runtime_caller_binding_v1349.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1256_date_scan_immediate_input_evaluation_v1353"
)

AUTHORITY_FILENAME = "required_forecast_decision_dates_v1256.json"

ACCEPTED_ROOT_TOKEN = (
    "04_v148_full_history_materialization_design_wide_v1256"
)

SHADOW_ROOT_TOKEN = (
    "04_v148_full_history_materialization_design_wide_shadow_v1353"
)

OLD_COUNT = 1282
OLD_TERMINAL = "2026-07-10"
CURRENT_TERMINAL = "2026-08-27"

DATE_RE = re.compile(r"^20\d{2}-\d{2}-\d{2}$")

PROBE_BEGIN = "SF_V1353_DATE_SCAN_BEGIN"
PROBE_END = "SF_V1353_DATE_SCAN_END"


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


def bind_write_json_function(
    text: str,
) -> dict[str, Any]:
    tree = ast.parse(text)
    matches = []

    for node in ast.walk(tree):
        if not isinstance(
            node,
            (ast.FunctionDef, ast.AsyncFunctionDef),
        ):
            continue

        if node.name != "write_json":
            continue

        if len(node.args.args) < 2:
            raise RuntimeError(
                "write_json helper has fewer than two positional arguments"
            )

        matches.append({
            "line": int(node.lineno),
            "path_arg": node.args.args[0].arg,
            "obj_arg": node.args.args[1].arg,
            "body_first_line": (
                int(node.body[0].lineno)
                if node.body
                else int(node.lineno) + 1
            ),
            "indent": " " * (node.col_offset + 4),
        })

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one write_json helper; found {len(matches)}"
        )

    return matches[0]


def nearest_date_scan_assignment_from_v1352(
    evidence: dict[str, Any],
) -> dict[str, Any]:
    trace = evidence.get("dependency_trace") or {}

    rec = trace.get("date_scan")

    if not rec:
        raise RuntimeError(
            "v1352 dependency trace does not contain date_scan"
        )

    assignment = rec.get("assignment")

    if not assignment:
        raise RuntimeError(
            "v1352 did not bind a prior date_scan assignment"
        )

    return assignment


def instrument_write_json(
    text: str,
    binding: dict[str, Any],
    immediate_names: list[str],
) -> str:
    lines = text.splitlines(keepends=True)

    insertion_line_index = binding["body_first_line"] - 1
    insertion_offset = sum(
        len(line)
        for line in lines[:insertion_line_index]
    )

    indent = binding["indent"]
    path_arg = binding["path_arg"]
    obj_arg = binding["obj_arg"]
    names_literal = repr(sorted(set(immediate_names)))

    probe_lines = [
        f'{indent}_sf_v1353_path = Path({path_arg})',
        f'{indent}if _sf_v1353_path.name == "{AUTHORITY_FILENAME}":',
        f'{indent}    _sf_v1353_payload = {obj_arg}',
        f'{indent}    _sf_v1353_frame = __import__("inspect").currentframe()',
        f'{indent}    _sf_v1353_caller = _sf_v1353_frame.f_back if _sf_v1353_frame is not None else None',
        f'{indent}    _sf_v1353_locals = dict(_sf_v1353_caller.f_locals) if _sf_v1353_caller is not None else {{}}',
        f'{indent}    _sf_v1353_globals = dict(_sf_v1353_caller.f_globals) if _sf_v1353_caller is not None else {{}}',
        f'{indent}    def _sf_v1353_is_date(v):',
        f'{indent}        s = str(v)',
        f'{indent}        return bool(DATE_RE.match(s))',
        f'{indent}    def _sf_v1353_summarize(value, depth=0):',
        f'{indent}        if depth > 4:',
        f'{indent}            return {{"type":type(value).__name__,"truncated":True}}',
        f'{indent}        rec = {{"type":type(value).__name__}}',
        f'{indent}        if isinstance(value, Path):',
        f'{indent}            rec["value"] = str(value)',
        f'{indent}            return rec',
        f'{indent}        if isinstance(value, (str,int,float,bool)) or value is None:',
        f'{indent}            rec["value"] = value',
        f'{indent}            return rec',
        f'{indent}        if isinstance(value, (list,tuple,set)):',
        f'{indent}            seq = list(value)',
        f'{indent}            ds = [str(v) for v in seq if _sf_v1353_is_date(v)]',
        f'{indent}            rec["length"] = len(seq)',
        f'{indent}            rec["date_count"] = len(ds)',
        f'{indent}            rec["first_date"] = (ds[0] if ds else None)',
        f'{indent}            rec["last_date"] = (ds[-1] if ds else None)',
        f'{indent}            rec["sample_first"] = [str(v) for v in seq[:5]]',
        f'{indent}            rec["sample_last"] = [str(v) for v in seq[-5:]]',
        f'{indent}            return rec',
        f'{indent}        if isinstance(value, dict):',
        f'{indent}            rec["keys"] = sorted(str(k) for k in value.keys())[:200]',
        f'{indent}            children = {{}}',
        f'{indent}            for k, v in value.items():',
        f'{indent}                kl = str(k).lower()',
        f'{indent}                keep = (',
        f'{indent}                    "date" in kl',
        f'{indent}                    or "path" in kl',
        f'{indent}                    or "source" in kl',
        f'{indent}                    or "history" in kl',
        f'{indent}                    or "forecast" in kl',
        f'{indent}                    or "eligible" in kl',
        f'{indent}                    or "required" in kl',
        f'{indent}                    or "available" in kl',
        f'{indent}                    or "target" in kl',
        f'{indent}                )',
        f'{indent}                if keep:',
        f'{indent}                    children[str(k)] = _sf_v1353_summarize(v, depth + 1)',
        f'{indent}            rec["selected_children"] = children',
        f'{indent}            return rec',
        f'{indent}        rec["repr"] = repr(value)[:500]',
        f'{indent}        return rec',
        f'{indent}    print("{PROBE_BEGIN}")',
        f'{indent}    print("caller_function=" + json.dumps(_sf_v1353_caller.f_code.co_name if _sf_v1353_caller is not None else None))',
        f'{indent}    print("caller_line=" + str(_sf_v1353_caller.f_lineno if _sf_v1353_caller is not None else -1))',
        f'{indent}    _sf_v1353_date_scan = _sf_v1353_locals.get("date_scan", _sf_v1353_globals.get("date_scan"))',
        f'{indent}    print("date_scan=" + json.dumps(_sf_v1353_summarize(_sf_v1353_date_scan), separators=(",", ":"), default=str))',
        f'{indent}    _sf_v1353_required = None',
        f'{indent}    if isinstance(_sf_v1353_date_scan, dict):',
        f'{indent}        _sf_v1353_required = list(_sf_v1353_date_scan.get("required_dates") or [])',
        f'{indent}    print("required_date_count=" + str(len(_sf_v1353_required or [])))',
        f'{indent}    print("required_first_date=" + (str(_sf_v1353_required[0]) if _sf_v1353_required else "None"))',
        f'{indent}    print("required_last_date=" + (str(_sf_v1353_required[-1]) if _sf_v1353_required else "None"))',
        f'{indent}    _sf_v1353_inputs = []',
        f'{indent}    for _sf_v1353_name in {names_literal}:',
        f'{indent}        if _sf_v1353_name in _sf_v1353_locals:',
        f'{indent}            _sf_v1353_value = _sf_v1353_locals[_sf_v1353_name]',
        f'{indent}            _sf_v1353_scope = "local"',
        f'{indent}        elif _sf_v1353_name in _sf_v1353_globals:',
        f'{indent}            _sf_v1353_value = _sf_v1353_globals[_sf_v1353_name]',
        f'{indent}            _sf_v1353_scope = "global"',
        f'{indent}        else:',
        f'{indent}            _sf_v1353_inputs.append({{"name":_sf_v1353_name,"present":False}})',
        f'{indent}            continue',
        f'{indent}        _sf_v1353_inputs.append({{"name":_sf_v1353_name,"present":True,"scope":_sf_v1353_scope,"summary":_sf_v1353_summarize(_sf_v1353_value)}})',
        f'{indent}    print("immediate_inputs=" + json.dumps(_sf_v1353_inputs, separators=(",", ":"), default=str))',
        f'{indent}    print("{PROBE_END}")',
        f'{indent}    raise SystemExit(0)',
        "",
    ]

    probe = "\n".join(probe_lines)

    return (
        text[:insertion_offset]
        + probe
        + "\n"
        + text[insertion_offset:]
    )


def parse_probe(stdout: str) -> dict[str, Any]:
    begin = stdout.find(PROBE_BEGIN)
    end = stdout.find(PROBE_END)

    if begin < 0 or end < 0 or end <= begin:
        raise RuntimeError(
            "instrumented producer did not emit complete v1353 markers"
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
            "caller_function",
            "date_scan",
            "immediate_inputs",
        }:
            parsed[key] = json.loads(value)
        elif key in {
            "caller_line",
            "required_date_count",
        }:
            parsed[key] = int(value)
        else:
            parsed[key] = value

    required = {
        "caller_function",
        "caller_line",
        "date_scan",
        "required_date_count",
        "required_first_date",
        "required_last_date",
        "immediate_inputs",
    }

    missing = required - set(parsed)

    if missing:
        raise RuntimeError(
            f"v1353 probe output missing keys: {sorted(missing)}"
        )

    return parsed


def collect_date_domains(
    obj: Any,
    path: str = "",
    out: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if out is None:
        out = []

    if not isinstance(obj, dict):
        return out

    if (
        "date_count" in obj
        and obj.get("date_count")
        and obj.get("last_date")
    ):
        out.append({
            "path": path,
            "date_count": obj.get("date_count"),
            "first_date": obj.get("first_date"),
            "last_date": obj.get("last_date"),
            "length": obj.get("length"),
        })

    children = obj.get("selected_children")

    if isinstance(children, dict):
        for key, child in children.items():
            child_path = (
                f"{path}.{key}"
                if path
                else key
            )
            collect_date_domains(
                child,
                child_path,
                out,
            )

    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    e1352_path = (repo / V1352_REL).resolve()
    e1349_path = (repo / V1349_REL).resolve()

    for label, path in (
        ("v1352 evidence", e1352_path),
        ("v1349 evidence", e1349_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    e1352 = read_json(e1352_path)
    e1349 = read_json(e1349_path)

    if (
        e1352.get("decision")
        != "EXACT_V1256_DATE_EXPRESSION_STATICALLY_BOUND"
    ):
        raise RuntimeError(
            "v1352 did not bind the exact date expression"
        )

    if (
        e1352.get("dates_expression", {}).get("expression")
        != 'date_scan[\n                    "required_dates"\n                ]'
        and "date_scan" not in str(
            e1352.get("dates_expression", {}).get("expression")
        )
    ):
        raise RuntimeError(
            "v1352 date expression no longer resolves through date_scan"
        )

    date_scan_assignment = nearest_date_scan_assignment_from_v1352(
        e1352
    )

    immediate_names = list(
        date_scan_assignment.get("loaded_names") or []
    )

    producer_path = Path(
        e1349["bound_producer"]
    ).resolve()

    authority_path = Path(
        e1349["accepted_v1256_authority"]
    ).resolve()

    if not producer_path.is_file():
        raise RuntimeError(
            f"bound producer missing: {producer_path}"
        )

    if not authority_path.is_file():
        raise RuntimeError(
            f"accepted authority missing: {authority_path}"
        )

    producer_sha = sha256_file(producer_path)
    authority_sha = sha256_file(authority_path)

    if producer_sha != e1349.get("bound_producer_sha256"):
        raise RuntimeError(
            "accepted producer changed since v1349"
        )

    if authority_sha != e1349.get("accepted_v1256_authority_sha256"):
        raise RuntimeError(
            "accepted authority changed since v1349"
        )

    source = producer_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    shadowed, redirect_edits = replace_shadow_root_literals(
        source
    )

    binding = bind_write_json_function(
        shadowed
    )

    instrumented = instrument_write_json(
        shadowed,
        binding,
        immediate_names,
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
        / "run_v148_full_history_materialization_design_wide_v1256_date_scan_probe_v1353.py"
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
        "--- v1256 date_scan immediate-input evaluation v1.0.353 ---"
    )
    print(f"repository root:              {repo}")
    print(f"v1352 evidence:               {e1352_path}")
    print(f"bound producer:               {producer_path}")
    print(f"producer sha256:              {producer_sha}")
    print(
        f"date_scan assignment line:    "
        f"{date_scan_assignment.get('line')}"
    )
    print(
        f"date_scan assignment rhs:     "
        f"{date_scan_assignment.get('rhs_source')}"
    )
    print(
        f"date_scan immediate names:    "
        f"{immediate_names}"
    )
    print(
        f"shadow redirect edits:        "
        f"{len(redirect_edits)}"
    )
    print("accepted producer mutation:   NO")
    print("accepted authority mutation:  NO")
    print("canonical mutation:           NO")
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
            "date_scan_probe_not_reached:"
            + str(exc)
        )

    producer_sha_after = sha256_file(
        producer_path
    )
    authority_sha_after = sha256_file(
        authority_path
    )

    if producer_sha_after != producer_sha:
        blockers.append(
            "accepted_producer_mutated"
        )

    if authority_sha_after != authority_sha:
        blockers.append(
            "accepted_authority_mutated"
        )

    date_domains = []
    limiting_domains = []
    current_domains = []

    if probe is not None:
        if probe["required_date_count"] != OLD_COUNT:
            blockers.append(
                f"required_date_count_changed:"
                f"{probe['required_date_count']}!={OLD_COUNT}"
            )

        if probe["required_last_date"] != OLD_TERMINAL:
            blockers.append(
                f"required_last_date_changed:"
                f"{probe['required_last_date']}!={OLD_TERMINAL}"
            )

        date_domains.extend(
            collect_date_domains(
                probe["date_scan"],
                path="date_scan",
            )
        )

        for rec in probe["immediate_inputs"]:
            summary = rec.get("summary")
            if isinstance(summary, dict):
                date_domains.extend(
                    collect_date_domains(
                        summary,
                        path=f"input:{rec.get('name')}",
                    )
                )

        # De-duplicate exact domain summaries.
        unique = []
        seen = set()

        for rec in date_domains:
            key = (
                rec["path"],
                rec.get("date_count"),
                rec.get("first_date"),
                rec.get("last_date"),
            )

            if key in seen:
                continue

            seen.add(key)
            unique.append(rec)

        date_domains = unique

        limiting_domains = [
            rec
            for rec in date_domains
            if rec.get("last_date") == OLD_TERMINAL
        ]

        current_domains = [
            rec
            for rec in date_domains
            if rec.get("last_date") == CURRENT_TERMINAL
        ]

    ready = not blockers

    if ready:
        if len(limiting_domains) == 1:
            decision = (
                "DATE_SCAN_SINGLE_JULY10_LIMITING_DOMAIN_BOUND"
            )
            next_gate = (
                "TRACE_SINGLE_DATE_SCAN_LIMITING_DOMAIN_TO_SOURCE_AND_RECOMPUTE_CURRENT_SCOPE"
            )
        elif len(limiting_domains) > 1:
            decision = (
                "DATE_SCAN_MULTIPLE_JULY10_DOMAINS_BOUND"
            )
            next_gate = (
                "RECONCILE_DATE_SCAN_INTERSECTION_OR_FILTER_LOGIC_ACROSS_BOUND_DOMAINS"
            )
        else:
            decision = (
                "DATE_SCAN_REQUIRED_DATES_STALE_WITHOUT_EXPOSED_JULY10_INPUT_DOMAIN"
            )
            next_gate = (
                "BIND_DATE_SCAN_FUNCTION_OR_COMPREHENSION_INTERNAL_FILTER_LOGIC"
            )
    else:
        decision = (
            "V1256_DATE_SCAN_IMMEDIATE_INPUT_EVALUATION_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_DATE_SCAN_EVALUATION_BLOCKER"
        )

    result = {
        "artifact_type":
            "signalforge_v1256_date_scan_immediate_input_evaluation",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_v1352_evidence":
            str(e1352_path),
        "source_v1349_evidence":
            str(e1349_path),
        "bound_producer":
            str(producer_path),
        "bound_producer_sha256":
            producer_sha,
        "accepted_v1256_authority":
            str(authority_path),
        "accepted_v1256_authority_sha256":
            authority_sha,
        "date_scan_assignment":
            date_scan_assignment,
        "date_scan_immediate_names":
            immediate_names,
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
        "date_domains":
            date_domains,
        "july10_limiting_domains":
            limiting_domains,
        "current_aug27_domains":
            current_domains,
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
        / "v1256_date_scan_immediate_input_evaluation_v1353.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print("--- bound date domains ---")
    print(
        f"date domain count:            "
        f"{len(date_domains)}"
    )

    for rec in date_domains:
        print(
            f"  {rec['path']}: "
            f"count={rec.get('date_count')} "
            f"{rec.get('first_date')}->{rec.get('last_date')}"
        )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        f"date_scan_assignment_rhs:     "
        f"{date_scan_assignment.get('rhs_source')}"
    )
    print(
        f"date_scan_immediate_names:    "
        f"{immediate_names}"
    )

    if probe is not None:
        print(
            f"required_date_count:          "
            f"{probe['required_date_count']}"
        )
        print(
            f"required_last_date:           "
            f"{probe['required_last_date']}"
        )
    else:
        print("required_date_count:          None")
        print("required_last_date:           None")

    print(
        f"date_domain_count:            "
        f"{len(date_domains)}"
    )
    print(
        f"july10_limiting_domain_count: "
        f"{len(limiting_domains)}"
    )
    print(
        f"aug27_domain_count:           "
        f"{len(current_domains)}"
    )

    for rec in limiting_domains:
        print(
            f"  JULY10_DOMAIN: {rec['path']} "
            f"count={rec.get('date_count')}"
        )

    for rec in current_domains:
        print(
            f"  AUG27_DOMAIN: {rec['path']} "
            f"count={rec.get('date_count')}"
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
