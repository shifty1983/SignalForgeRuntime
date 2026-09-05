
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

VERSION = "1.0.349"

V1347_REL = Path(
    "artifacts/current_run/"
    "04_v1256_date_producer_current_history_shadow_v1347/"
    "v1256_date_producer_current_history_shadow_v1347.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1256_stale_scope_runtime_caller_binding_v1349"
)

AUTHORITY_FILENAME = "required_forecast_decision_dates_v1256.json"

ACCEPTED_ROOT_TOKEN = (
    "04_v148_full_history_materialization_design_wide_v1256"
)

SHADOW_ROOT_TOKEN = (
    "04_v148_full_history_materialization_design_wide_shadow_v1349"
)

OLD_COUNT = 1282
OLD_TERMINAL = "2026-07-10"

DATE_RE = re.compile(r"^20\d{2}-\d{2}-\d{2}$")

PROBE_BEGIN = "SF_V1349_STALE_SCOPE_CALLER_BEGIN"
PROBE_END = "SF_V1349_STALE_SCOPE_CALLER_END"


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
    starts = line_offsets(text)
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

        start, end = node_span(node, starts)

        matches.append({
            "line": int(node.lineno),
            "end_line": int(node.end_lineno),
            "start": start,
            "end": end,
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


def instrument_write_json_caller(
    text: str,
    binding: dict[str, Any],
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

    probe_lines = [
        f'{indent}_sf_v1349_path = Path({path_arg})',
        f'{indent}if _sf_v1349_path.name == "{AUTHORITY_FILENAME}":',
        f'{indent}    _sf_v1349_obj = {obj_arg}',
        f'{indent}    _sf_v1349_dates = list(_sf_v1349_obj.get("dates") or []) if isinstance(_sf_v1349_obj, dict) else []',
        f'{indent}    _sf_v1349_frame = __import__("inspect").currentframe()',
        f'{indent}    _sf_v1349_caller = _sf_v1349_frame.f_back if _sf_v1349_frame is not None else None',
        f'{indent}    _sf_v1349_locals = dict(_sf_v1349_caller.f_locals) if _sf_v1349_caller is not None else {{}}',
        f'{indent}    print("{PROBE_BEGIN}")',
        f'{indent}    print("write_path=" + json.dumps(str(_sf_v1349_path)))',
        f'{indent}    print("payload_date_count=" + str(len(_sf_v1349_dates)))',
        f'{indent}    print("payload_first_date=" + (str(_sf_v1349_dates[0]) if _sf_v1349_dates else "None"))',
        f'{indent}    print("payload_last_date=" + (str(_sf_v1349_dates[-1]) if _sf_v1349_dates else "None"))',
        f'{indent}    print("caller_function=" + json.dumps(_sf_v1349_caller.f_code.co_name if _sf_v1349_caller is not None else None))',
        f'{indent}    print("caller_filename=" + json.dumps(_sf_v1349_caller.f_code.co_filename if _sf_v1349_caller is not None else None))',
        f'{indent}    print("caller_line=" + str(_sf_v1349_caller.f_lineno if _sf_v1349_caller is not None else -1))',
        f'{indent}    print("caller_local_names=" + json.dumps(sorted(str(k) for k in _sf_v1349_locals.keys()), separators=(",", ":")))',
        f'{indent}    _sf_v1349_records = []',
        f'{indent}    for _sf_v1349_name, _sf_v1349_value in sorted(_sf_v1349_locals.items()):',
        f'{indent}        if _sf_v1349_name.startswith("_sf_v1349_"):',
        f'{indent}            continue',
        f'{indent}        _sf_v1349_rec = {{"name":_sf_v1349_name,"type":type(_sf_v1349_value).__name__}}',
        f'{indent}        _sf_v1349_add = False',
        f'{indent}        if isinstance(_sf_v1349_value, (str,int,float,bool)) or _sf_v1349_value is None:',
        f'{indent}            _sf_v1349_text = str(_sf_v1349_value)',
        f'{indent}            if (',
        f'{indent}                "date" in _sf_v1349_name.lower()',
        f'{indent}                or "path" in _sf_v1349_name.lower()',
        f'{indent}                or "source" in _sf_v1349_name.lower()',
        f'{indent}                or "manifest" in _sf_v1349_name.lower()',
        f'{indent}                or "history" in _sf_v1349_name.lower()',
        f'{indent}                or "forecast" in _sf_v1349_name.lower()',
        f'{indent}                or "\\\\" in _sf_v1349_text',
        f'{indent}                or "/" in _sf_v1349_text',
        f'{indent}                or DATE_RE.match(_sf_v1349_text)',
        f'{indent}            ):',
        f'{indent}                _sf_v1349_rec["value"] = _sf_v1349_value',
        f'{indent}                _sf_v1349_add = True',
        f'{indent}        elif isinstance(_sf_v1349_value, Path):',
        f'{indent}            _sf_v1349_rec["value"] = str(_sf_v1349_value)',
        f'{indent}            _sf_v1349_add = True',
        f'{indent}        elif isinstance(_sf_v1349_value, (list, tuple, set)):',
        f'{indent}            _sf_v1349_seq = list(_sf_v1349_value)',
        f'{indent}            _sf_v1349_date_seq = [str(v) for v in _sf_v1349_seq if DATE_RE.match(str(v))]',
        f'{indent}            if _sf_v1349_date_seq or "date" in _sf_v1349_name.lower():',
        f'{indent}                _sf_v1349_rec["length"] = len(_sf_v1349_seq)',
        f'{indent}                _sf_v1349_rec["date_count"] = len(_sf_v1349_date_seq)',
        f'{indent}                _sf_v1349_rec["first_date"] = (_sf_v1349_date_seq[0] if _sf_v1349_date_seq else None)',
        f'{indent}                _sf_v1349_rec["last_date"] = (_sf_v1349_date_seq[-1] if _sf_v1349_date_seq else None)',
        f'{indent}                _sf_v1349_rec["sample_first"] = [str(v) for v in _sf_v1349_seq[:5]]',
        f'{indent}                _sf_v1349_rec["sample_last"] = [str(v) for v in _sf_v1349_seq[-5:]]',
        f'{indent}                _sf_v1349_add = True',
        f'{indent}        elif isinstance(_sf_v1349_value, dict):',
        f'{indent}            _sf_v1349_keys = sorted(str(k) for k in _sf_v1349_value.keys())',
        f'{indent}            _sf_v1349_dates2 = list(_sf_v1349_value.get("dates") or []) if "dates" in _sf_v1349_value else []',
        f'{indent}            _sf_v1349_paths = []',
        f'{indent}            for _sf_v1349_k, _sf_v1349_v in _sf_v1349_value.items():',
        f'{indent}                if isinstance(_sf_v1349_v, str) and (',
        f'{indent}                    "path" in str(_sf_v1349_k).lower()',
        f'{indent}                    or "source" in str(_sf_v1349_k).lower()',
        f'{indent}                    or "file" in str(_sf_v1349_k).lower()',
        f'{indent}                    or "root" in str(_sf_v1349_k).lower()',
        f'{indent}                    or "\\\\" in _sf_v1349_v',
        f'{indent}                    or "/" in _sf_v1349_v',
        f'{indent}                ):',
        f'{indent}                    _sf_v1349_paths.append({{"key":str(_sf_v1349_k),"value":_sf_v1349_v}})',
        f'{indent}            if (',
        f'{indent}                _sf_v1349_dates2',
        f'{indent}                or _sf_v1349_paths',
        f'{indent}                or "date" in _sf_v1349_name.lower()',
        f'{indent}                or "manifest" in _sf_v1349_name.lower()',
        f'{indent}            ):',
        f'{indent}                _sf_v1349_rec["keys"] = _sf_v1349_keys[:100]',
        f'{indent}                if _sf_v1349_dates2:',
        f'{indent}                    _sf_v1349_rec["date_count"] = len(_sf_v1349_dates2)',
        f'{indent}                    _sf_v1349_rec["first_date"] = str(_sf_v1349_dates2[0])',
        f'{indent}                    _sf_v1349_rec["last_date"] = str(_sf_v1349_dates2[-1])',
        f'{indent}                if _sf_v1349_paths:',
        f'{indent}                    _sf_v1349_rec["paths"] = _sf_v1349_paths[:50]',
        f'{indent}                _sf_v1349_add = True',
        f'{indent}        if _sf_v1349_add:',
        f'{indent}            _sf_v1349_records.append(_sf_v1349_rec)',
        f'{indent}    print("caller_inputs=" + json.dumps(_sf_v1349_records, separators=(",", ":"), default=str))',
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
            "instrumented producer did not emit complete v1349 markers"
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
            "write_path",
            "caller_function",
            "caller_filename",
            "caller_local_names",
            "caller_inputs",
        }:
            parsed[key] = json.loads(value)
        elif key in {
            "payload_date_count",
            "caller_line",
        }:
            parsed[key] = int(value)
        else:
            parsed[key] = value

    required = {
        "write_path",
        "payload_date_count",
        "payload_first_date",
        "payload_last_date",
        "caller_function",
        "caller_filename",
        "caller_line",
        "caller_local_names",
        "caller_inputs",
    }

    missing = required - set(parsed)

    if missing:
        raise RuntimeError(
            f"v1349 probe output missing keys: {sorted(missing)}"
        )

    return parsed


def source_context(
    path: Path,
    line: int,
    radius: int = 20,
) -> list[dict[str, Any]]:
    text_lines = path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    ).splitlines()

    start = max(1, line - radius)
    end = min(len(text_lines), line + radius)

    return [
        {
            "line": idx,
            "text": text_lines[idx - 1],
        }
        for idx in range(start, end + 1)
    ]


def resolve_paths(
    repo: Path,
    caller_inputs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    out = []
    seen = set()

    def add(name: str, origin: str, value: Any):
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

        key = str(resolved).lower()

        if key in seen:
            return

        seen.add(key)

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

    for rec in caller_inputs:
        name = rec.get("name", "")

        if "value" in rec:
            add(name, "value", rec["value"])

        for path_rec in rec.get("paths", []):
            add(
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

    e1347_path = (repo / V1347_REL).resolve()

    if not e1347_path.is_file():
        raise RuntimeError(
            f"missing v1347 evidence: {e1347_path}"
        )

    e1347 = read_json(e1347_path)

    if (
        e1347.get("decision")
        != "V1256_PRODUCER_SHADOW_REMAINS_STALE_1282_JULY10"
    ):
        raise RuntimeError(
            "v1347 does not authorize runtime caller binding"
        )

    producer_path = Path(
        e1347["bound_producer"]
    ).resolve()

    accepted_authority_path = Path(
        e1347["accepted_v1256_authority"]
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

    if producer_sha != e1347.get("bound_producer_sha256"):
        raise RuntimeError(
            "bound producer changed since v1347"
        )

    if authority_sha != e1347.get("accepted_v1256_authority_sha256"):
        raise RuntimeError(
            "accepted authority changed since v1347"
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

    instrumented = instrument_write_json_caller(
        shadowed,
        binding,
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
        / "run_v148_full_history_materialization_design_wide_v1256_runtime_caller_probe_v1349.py"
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
        "--- v1256 stale-scope runtime caller binding v1.0.349 ---"
    )
    print(f"repository root:              {repo}")
    print(f"bound producer:               {producer_path}")
    print(f"producer sha256:              {producer_sha}")
    print(f"accepted authority:           {accepted_authority_path}")
    print(f"accepted authority sha256:    {authority_sha}")
    print(f"write_json helper line:       {binding['line']}")
    print(f"shadow redirect edits:        {len(redirect_edits)}")
    print("static write-call assumption: REMOVED")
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
            "runtime_caller_probe_not_reached:"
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

    caller_context = []
    runtime_paths = []
    stale_sequences = []

    if probe is not None:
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

        if probe["caller_line"] > 0:
            caller_context = source_context(
                producer_path,
                probe["caller_line"],
                radius=25,
            )

        runtime_paths = resolve_paths(
            repo,
            probe["caller_inputs"],
        )

        for rec in probe["caller_inputs"]:
            if (
                rec.get("date_count") == OLD_COUNT
                and rec.get("last_date") == OLD_TERMINAL
            ):
                stale_sequences.append(rec)

    ready = not blockers

    if ready:
        if len(stale_sequences) == 1:
            decision = (
                "EXACT_STALE_1282_CALLER_INPUT_BOUND"
            )
            next_gate = (
                "TRACE_BOUND_CALLER_INPUT_TO_ITS_SOURCE_AND_RECOMPUTE_CURRENT_SCOPE"
            )
        elif len(stale_sequences) > 1:
            decision = (
                "MULTIPLE_STALE_1282_CALLER_INPUTS_BOUND"
            )
            next_gate = (
                "RECONCILE_ONLY_IMMEDIATE_CALLER_DEPENDENCY_CHAIN"
            )
        else:
            decision = (
                "STALE_SCOPE_CONSTRUCTED_AT_CALLSITE_NO_PREBUILT_1282_LOCAL"
            )
            next_gate = (
                "BIND_EXACT_CALLSITE_DATE_EXPRESSION_FROM_RUNTIME_CALLER_LINE"
            )
    else:
        decision = (
            "V1256_STALE_SCOPE_RUNTIME_CALLER_BINDING_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_RUNTIME_CALLER_BINDING_BLOCKER"
        )

    result = {
        "artifact_type":
            "signalforge_v1256_stale_scope_runtime_caller_binding",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_v1347_evidence":
            str(e1347_path),
        "bound_producer":
            str(producer_path),
        "bound_producer_sha256":
            producer_sha,
        "accepted_v1256_authority":
            str(accepted_authority_path),
        "accepted_v1256_authority_sha256":
            authority_sha,
        "shadow_redirect_edits":
            redirect_edits,
        "write_json_binding":
            binding,
        "shadow_runner":
            str(shadow_runner),
        "shadow_runner_sha256":
            sha256_file(shadow_runner),
        "shadow_exit_code":
            exit_code,
        "runtime_probe":
            probe,
        "caller_source_context":
            caller_context,
        "runtime_existing_paths":
            runtime_paths,
        "stale_date_sequence_count":
            len(stale_sequences),
        "stale_date_sequences":
            stale_sequences,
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
        / "v1256_stale_scope_runtime_caller_binding_v1349.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print("--- runtime authority caller ---")

    if probe is not None:
        print(
            f"caller function:              "
            f"{probe['caller_function']}"
        )
        print(
            f"caller line:                  "
            f"{probe['caller_line']}"
        )
        print(
            f"caller local count:           "
            f"{len(probe['caller_local_names'])}"
        )
        print(
            f"interesting caller inputs:    "
            f"{len(probe['caller_inputs'])}"
        )
        print(
            f"stale 1282-date sequences:    "
            f"{len(stale_sequences)}"
        )

        for rec in stale_sequences:
            print(
                f"  {rec.get('name')}: "
                f"{rec.get('date_count')} "
                f"{rec.get('first_date')} -> {rec.get('last_date')}"
            )

        print()
        print("--- caller source context ---")

        for rec in caller_context:
            marker = ">>" if rec["line"] == probe["caller_line"] else "  "
            print(
                f"{marker} {rec['line']}: {rec['text']}"
            )

        print()
        print("--- resolved runtime paths ---")

        for rec in runtime_paths[:50]:
            print(
                f"  {rec['name']} {rec['origin']} -> "
                f"{rec['resolved_path']}"
            )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"shadow_exit_code:             {exit_code}")

    if probe is not None:
        print(
            f"payload_date_count:           "
            f"{probe['payload_date_count']}"
        )
        print(
            f"payload_last_date:            "
            f"{probe['payload_last_date']}"
        )
        print(
            f"caller_function:              "
            f"{probe['caller_function']}"
        )
        print(
            f"caller_line:                  "
            f"{probe['caller_line']}"
        )
    else:
        print("payload_date_count:           None")
        print("payload_last_date:            None")
        print("caller_function:              None")
        print("caller_line:                  None")

    print(
        f"stale_date_sequence_count:    "
        f"{len(stale_sequences)}"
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
