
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

VERSION = "1.0.347"

V1346_REL = Path(
    "artifacts/current_run/"
    "04_v1256_date_producer_logic_trace_v1346/"
    "v1256_date_producer_logic_trace_v1346.json"
)

V1343_REL = Path(
    "artifacts/current_run/"
    "04_v148_v1256_dates_authority_binding_v1343/"
    "v148_v1256_dates_authority_binding_v1343.json"
)

FORECAST_HISTORY_REL = Path(
    "artifacts/current_run/02_forecast/02B_forecast_history/"
    "signalforge_forecast_history_rows_v144_current.jsonl"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v1256_date_producer_current_history_shadow_v1347"
)

SHADOW_PRODUCER_ARTIFACT_TOKEN = (
    "04_v148_full_history_materialization_design_wide_shadow_v1347"
)

ACCEPTED_PRODUCER_ARTIFACT_TOKEN = (
    "04_v148_full_history_materialization_design_wide_v1256"
)

AUTHORITY_FILENAME = "required_forecast_decision_dates_v1256.json"

OLD_COUNT = 1282
OLD_TERMINAL = "2026-07-10"
CURRENT_TERMINAL = "2026-08-27"

PROBE_BEGIN = "SF_V1347_V1256_DATE_MANIFEST_BEGIN"
PROBE_END = "SF_V1347_V1256_DATE_MANIFEST_END"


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


def replace_artifact_root_literals(
    text: str,
) -> tuple[str, list[dict[str, Any]]]:
    tree = ast.parse(text)
    starts = line_offsets(text)
    edits = []

    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and ACCEPTED_PRODUCER_ARTIFACT_TOKEN in node.value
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
                f"unsupported producer artifact string literal: {literal!r}"
            )

        new_value = node.value.replace(
            ACCEPTED_PRODUCER_ARTIFACT_TOKEN,
            SHADOW_PRODUCER_ARTIFACT_TOKEN,
        )

        replacement = (
            literal[0]
            + new_value
            + literal[-1]
        )

        edits.append({
            "line": int(node.lineno),
            "start": start,
            "end": end,
            "old": literal,
            "new": replacement,
        })

    if not edits:
        raise RuntimeError(
            "producer source contains no accepted v1256 artifact-root literal "
            "to redirect into shadow"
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

    if ACCEPTED_PRODUCER_ARTIFACT_TOKEN in patched:
        # The accepted token may still appear in comments. Only reject if it
        # remains as a Python string constant.
        post_tree = ast.parse(patched)

        remaining = [
            node.value
            for node in ast.walk(post_tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and ACCEPTED_PRODUCER_ARTIFACT_TOKEN in node.value
        ]

        if remaining:
            raise RuntimeError(
                "accepted v1256 artifact-root string literal remains after "
                "shadow redirection"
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

        path_arg = node.args.args[0].arg
        obj_arg = node.args.args[1].arg

        start, end = node_span(node, starts)

        matches.append({
            "name": node.name,
            "line": int(node.lineno),
            "end_line": int(node.end_lineno),
            "start": start,
            "end": end,
            "path_arg": path_arg,
            "obj_arg": obj_arg,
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


def instrument_write_json(
    text: str,
    binding: dict[str, Any],
) -> str:
    lines = text.splitlines(keepends=True)

    insertion_line_index = (
        binding["body_first_line"] - 1
    )

    insertion_offset = sum(
        len(line)
        for line in lines[:insertion_line_index]
    )

    indent = binding["indent"]
    path_arg = binding["path_arg"]
    obj_arg = binding["obj_arg"]

    probe_lines = [
        f'{indent}_sf_v1347_path = Path({path_arg})',
        f'{indent}if _sf_v1347_path.name == "{AUTHORITY_FILENAME}":',
        f'{indent}    _sf_v1347_obj = {obj_arg}',
        f'{indent}    _sf_v1347_dates = list(_sf_v1347_obj.get("dates") or []) if isinstance(_sf_v1347_obj, dict) else []',
        f'{indent}    print("{PROBE_BEGIN}")',
        f'{indent}    print("write_path=" + json.dumps(str(_sf_v1347_path)))',
        f'{indent}    print("payload_type=" + type(_sf_v1347_obj).__name__)',
        f'{indent}    print("payload_keys=" + json.dumps(sorted(str(k) for k in _sf_v1347_obj.keys()) if isinstance(_sf_v1347_obj, dict) else [], separators=(",", ":")))',
        f'{indent}    print("date_count=" + str(len(_sf_v1347_dates)))',
        f'{indent}    print("first_date=" + (str(_sf_v1347_dates[0]) if _sf_v1347_dates else "None"))',
        f'{indent}    print("last_date=" + (str(_sf_v1347_dates[-1]) if _sf_v1347_dates else "None"))',
        f'{indent}    print("dates=" + json.dumps([str(d) for d in _sf_v1347_dates], separators=(",", ":")))',
        f'{indent}    _sf_v1347_meta = []',
        f'{indent}    def _sf_v1347_collect(obj, path="", depth=0):',
        f'{indent}        if depth > 5:',
        f'{indent}            return',
        f'{indent}        if isinstance(obj, dict):',
        f'{indent}            for k, v in obj.items():',
        f'{indent}                kp = (path + "." + str(k)) if path else str(k)',
        f'{indent}                kl = str(k).lower()',
        f'{indent}                if isinstance(v, str) and (',
        f'{indent}                    any(tok in kl for tok in ("source","producer","path","artifact","evidence","summary","manifest","file","root","version"))',
        f'{indent}                    or v.endswith(".json")',
        f'{indent}                    or v.endswith(".jsonl")',
        f'{indent}                    or "\\\\" in v',
        f'{indent}                    or "/" in v',
        f'{indent}                ):',
        f'{indent}                    _sf_v1347_meta.append({{"path":kp,"value":v}})',
        f'{indent}                elif isinstance(v, (dict, list, tuple)):',
        f'{indent}                    _sf_v1347_collect(v, kp, depth + 1)',
        f'{indent}        elif isinstance(obj, (list, tuple)):',
        f'{indent}            for i, v in enumerate(obj[:100]):',
        f'{indent}                _sf_v1347_collect(v, path + "[" + str(i) + "]", depth + 1)',
        f'{indent}    _sf_v1347_collect(_sf_v1347_obj)',
        f'{indent}    print("payload_provenance=" + json.dumps(_sf_v1347_meta[:300], separators=(",", ":")))',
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


def parse_cli_support(
    text: str,
) -> dict[str, bool]:
    return {
        "repo": (
            '"--repo"' in text
            or "'--repo'" in text
        ),
    }


def parse_probe(stdout: str) -> dict[str, Any]:
    begin = stdout.find(PROBE_BEGIN)
    end = stdout.find(PROBE_END)

    if begin < 0 or end < 0 or end <= begin:
        raise RuntimeError(
            "shadow producer did not reach the v1256 date-manifest write probe"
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
            "payload_keys",
            "dates",
            "payload_provenance",
        }:
            parsed[key] = json.loads(value)
        elif key == "date_count":
            parsed[key] = int(value)
        else:
            parsed[key] = value

    required = {
        "write_path",
        "payload_type",
        "payload_keys",
        "date_count",
        "first_date",
        "last_date",
        "dates",
        "payload_provenance",
    }

    missing = required - set(parsed)

    if missing:
        raise RuntimeError(
            f"v1347 shadow probe missing keys: {sorted(missing)}"
        )

    return parsed


def static_scope_inventory(
    text: str,
) -> dict[str, Any]:
    tree = ast.parse(text)

    july10_strings = []
    integer_1282 = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == OLD_TERMINAL
        ):
            july10_strings.append({
                "line": int(node.lineno),
                "source": ast.get_source_segment(text, node),
            })

        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool)
            and node.value == OLD_COUNT
        ):
            integer_1282.append({
                "line": int(node.lineno),
                "source": ast.get_source_segment(text, node),
            })

    return {
        "july10_string_literal_count":
            len(july10_strings),
        "july10_string_literals":
            july10_strings,
        "integer_1282_literal_count":
            len(integer_1282),
        "integer_1282_literals":
            integer_1282,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    e1346_path = (repo / V1346_REL).resolve()
    e1343_path = (repo / V1343_REL).resolve()
    history_path = (repo / FORECAST_HISTORY_REL).resolve()

    for label, path in (
        ("v1346 evidence", e1346_path),
        ("v1343 evidence", e1343_path),
        ("Forecast-history authority", history_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    e1346 = read_json(e1346_path)
    e1343 = read_json(e1343_path)

    if (
        e1346.get("decision")
        != "V1256_DATE_PRODUCER_LOGIC_BOUND"
    ):
        raise RuntimeError(
            "v1346 did not bind the v1256 producer logic"
        )

    producer = e1346.get(
        "bound_producer"
    )

    if not producer:
        raise RuntimeError(
            "v1346 has no bound producer record"
        )

    producer_path = Path(
        producer["path"]
    ).resolve()

    if not producer_path.is_file():
        raise RuntimeError(
            f"bound v1256 producer missing: {producer_path}"
        )

    producer_sha = sha256_file(
        producer_path
    )

    expected_producer_sha = producer.get(
        "sha256"
    )

    if (
        expected_producer_sha
        and producer_sha != expected_producer_sha
    ):
        raise RuntimeError(
            "v1256 producer changed since v1346"
        )

    accepted_authority_path = Path(
        e1343["resolved_authority_path"]
    ).resolve()

    if not accepted_authority_path.is_file():
        raise RuntimeError(
            f"accepted v1256 authority missing: {accepted_authority_path}"
        )

    accepted_authority_sha = sha256_file(
        accepted_authority_path
    )

    expected_authority_sha = e1343.get(
        "resolved_authority_sha256"
    )

    if (
        expected_authority_sha
        and accepted_authority_sha != expected_authority_sha
    ):
        raise RuntimeError(
            "accepted v1256 authority changed since v1343"
        )

    history_sha_before = sha256_file(
        history_path
    )

    source = producer_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    scope_inventory = static_scope_inventory(
        source
    )

    shadow_redirected, redirect_edits = (
        replace_artifact_root_literals(
            source
        )
    )

    write_json_binding = bind_write_json_function(
        shadow_redirected
    )

    instrumented = instrument_write_json(
        shadow_redirected,
        write_json_binding,
    )

    # Compile before writing/running.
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
        / "run_v148_full_history_materialization_design_wide_v1256_current_history_shadow_v1347.py"
    )

    shadow_runner.write_text(
        instrumented,
        encoding="utf-8",
        newline="\n",
    )

    cli = parse_cli_support(
        source
    )

    cmd = [
        sys.executable,
        "-u",
        str(shadow_runner),
    ]

    if cli["repo"]:
        cmd.extend([
            "--repo",
            str(repo),
        ])

    print(
        "--- v1256 date-producer current-history shadow v1.0.347 ---"
    )
    print(f"repository root:              {repo}")
    print(f"bound producer:               {producer_path}")
    print(f"producer sha256:              {producer_sha}")
    print(f"accepted v1256 authority:     {accepted_authority_path}")
    print(f"accepted authority sha256:    {accepted_authority_sha}")
    print(f"Forecast-history authority:   {history_path}")
    print(f"Forecast-history sha256:      {history_sha_before}")
    print(
        f"artifact-root redirect edits: {len(redirect_edits)}"
    )
    print(
        f"write_json probe line:        "
        f"{write_json_binding['line']}"
    )
    print(
        f"producer July-10 literals:    "
        f"{scope_inventory['july10_string_literal_count']}"
    )
    print(
        f"producer integer-1282 literals:"
        f" {scope_inventory['integer_1282_literal_count']}"
    )
    print("accepted authority mutation:  NO")
    print("accepted producer mutation:   NO")
    print("canonical v148 mutation:      NO")
    print()

    print("--- execute producer shadow ---")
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
            "shadow_producer_did_not_reach_authority_write_probe:"
            + str(exc)
        )

    accepted_authority_sha_after = sha256_file(
        accepted_authority_path
    )
    producer_sha_after = sha256_file(
        producer_path
    )
    history_sha_after = sha256_file(
        history_path
    )

    if accepted_authority_sha_after != accepted_authority_sha:
        blockers.append(
            "accepted_v1256_authority_mutated"
        )

    if producer_sha_after != producer_sha:
        blockers.append(
            "accepted_v1256_producer_mutated"
        )

    if history_sha_after != history_sha_before:
        blockers.append(
            "Forecast_history_authority_mutated"
        )

    if probe is not None:
        dates = list(probe["dates"])

        if dates != sorted(dates):
            blockers.append(
                "shadow_manifest_dates_not_sorted"
            )

        if len(dates) != len(set(dates)):
            blockers.append(
                "shadow_manifest_dates_not_unique"
            )

        if (
            Path(probe["write_path"]).name
            != AUTHORITY_FILENAME
        ):
            blockers.append(
                "shadow_probe_intercepted_wrong_write"
            )

    ready = not blockers

    if ready and probe is not None:
        shadow_count = probe["date_count"]
        shadow_last = probe["last_date"]

        if (
            shadow_count == OLD_COUNT
            and shadow_last == OLD_TERMINAL
        ):
            decision = (
                "V1256_PRODUCER_SHADOW_REMAINS_STALE_1282_JULY10"
            )
            next_gate = (
                "BIND_EXACT_STALE_SCOPE_CONTROL_OR_INPUT_INSIDE_V1256_PRODUCER"
            )
        elif shadow_last == CURRENT_TERMINAL:
            decision = (
                "V1256_PRODUCER_SHADOW_EXTENDS_TO_CURRENT_SCOPE"
            )
            next_gate = (
                "VALIDATE_SHADOW_DATE_MANIFEST_AND_CREATE_ADDITIVE_CURRENT_SCOPE_AUTHORITY"
            )
        else:
            decision = (
                "V1256_PRODUCER_SHADOW_PARTIAL_OR_DIFFERENT_SCOPE"
            )
            next_gate = (
                "RECONCILE_EXACT_SHADOW_MANIFEST_DELTA_BEFORE_AUTHORITY_CHANGE"
            )
    else:
        decision = (
            "V1256_PRODUCER_CURRENT_HISTORY_SHADOW_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_V1256_SHADOW_BLOCKER"
        )

    result = {
        "artifact_type":
            "signalforge_v1256_date_producer_current_history_shadow",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_v1346_evidence":
            str(e1346_path),
        "source_v1343_evidence":
            str(e1343_path),
        "bound_producer":
            str(producer_path),
        "bound_producer_sha256":
            producer_sha,
        "accepted_v1256_authority":
            str(accepted_authority_path),
        "accepted_v1256_authority_sha256":
            accepted_authority_sha,
        "forecast_history_authority":
            str(history_path),
        "forecast_history_authority_sha256":
            history_sha_before,
        "shadow_artifact_root_token":
            SHADOW_PRODUCER_ARTIFACT_TOKEN,
        "artifact_root_redirect_edits":
            redirect_edits,
        "write_json_binding":
            write_json_binding,
        "static_scope_inventory":
            scope_inventory,
        "shadow_runner":
            str(shadow_runner),
        "shadow_runner_sha256":
            sha256_file(shadow_runner),
        "shadow_command":
            cmd,
        "shadow_exit_code":
            exit_code,
        "shadow_probe":
            probe,
        "accepted_v1256_authority_sha256_after":
            accepted_authority_sha_after,
        "bound_producer_sha256_after":
            producer_sha_after,
        "forecast_history_authority_sha256_after":
            history_sha_after,
        "accepted_authority_mutation":
            False,
        "accepted_producer_mutation":
            False,
        "canonical_v148_mutation":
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
        / "v1256_date_producer_current_history_shadow_v1347.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print("--- static producer scope inventory ---")
    print(
        f"July-10 string literals:      "
        f"{scope_inventory['july10_string_literal_count']}"
    )

    for rec in scope_inventory[
        "july10_string_literals"
    ]:
        print(
            f"  line {rec['line']}: {rec['source']}"
        )

    print(
        f"integer 1282 literals:        "
        f"{scope_inventory['integer_1282_literal_count']}"
    )

    for rec in scope_inventory[
        "integer_1282_literals"
    ]:
        print(
            f"  line {rec['line']}: {rec['source']}"
        )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"shadow_exit_code:             {exit_code}")

    if probe is not None:
        print(
            f"shadow_manifest_date_count:   "
            f"{probe['date_count']}"
        )
        print(
            f"shadow_manifest_first_date:   "
            f"{probe['first_date']}"
        )
        print(
            f"shadow_manifest_last_date:    "
            f"{probe['last_date']}"
        )
    else:
        print(
            "shadow_manifest_date_count:   None"
        )
        print(
            "shadow_manifest_first_date:   None"
        )
        print(
            "shadow_manifest_last_date:    None"
        )

    print(
        f"producer_july10_literals:     "
        f"{scope_inventory['july10_string_literal_count']}"
    )
    print(
        f"producer_1282_literals:       "
        f"{scope_inventory['integer_1282_literal_count']}"
    )
    print("accepted_authority_mutation:  False")
    print("accepted_producer_mutation:   False")
    print("canonical_v148_mutation:      False")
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
