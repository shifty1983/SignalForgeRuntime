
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

VERSION = "1.0.340"

V1336_REL = Path(
    "artifacts/current_run/"
    "04_forecast_history_current_scope_gap_audit_v1336/"
    "forecast_history_current_scope_gap_audit_v1336.json"
)

V1269_REL = Path(
    "tools/workflow/forecasting/"
    "run_v148_native_horizon_ramp_full_materialization_v1269.py"
)

CANONICAL_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_full_materialization_v1268"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_target_eligible_manifest_runtime_probe_v1340"
)

OLD_TERMINAL = "2026-07-10"
NEW_TERMINAL = "2026-08-27"
OLD_COUNT = 1282

DATE_RE = re.compile(r"(20\d{2}-\d{2}-\d{2})")
REPLAY_NAME = "signalforge_calibrated_forecast_replay_v148.jsonl"

PROBE_BEGIN = "SF_V1340_TARGET_DATE_MANIFEST_BEGIN"
PROBE_END = "SF_V1340_TARGET_DATE_MANIFEST_END"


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


def accepted_partition_dates(root: Path) -> list[str]:
    dates = set()

    for path in root.rglob(REPLAY_NAME):
        if any(
            str(part).startswith(".tmp_decision_date=")
            for part in path.parts
        ):
            continue

        found = DATE_RE.findall(str(path))
        if found:
            dates.add(found[-1])

    return sorted(dates)


def line_start_offsets(text: str) -> list[int]:
    starts = [0]
    for match in re.finditer(r"\n", text):
        starts.append(match.end())
    return starts


def node_span(node: ast.AST, starts: list[int]) -> tuple[int, int]:
    if not hasattr(node, "end_lineno"):
        raise RuntimeError("Python AST end positions unavailable")
    return (
        starts[node.lineno - 1] + node.col_offset,
        starts[node.end_lineno - 1] + node.end_col_offset,
    )


def patch_terminal_dates(text: str) -> tuple[str, list[dict[str, Any]]]:
    tree = ast.parse(text)
    starts = line_start_offsets(text)
    edits = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == OLD_TERMINAL
        ):
            start, end = node_span(node, starts)
            literal = text[start:end]

            if (
                len(literal) < 2
                or literal[0] not in ("'", '"')
                or literal[-1] != literal[0]
            ):
                raise RuntimeError(
                    f"unsupported terminal-date literal: {literal!r}"
                )

            edits.append({
                "start": start,
                "end": end,
                "line": int(node.lineno),
                "old": literal,
                "new": literal[0] + NEW_TERMINAL + literal[-1],
            })

    if len(edits) != 2:
        raise RuntimeError(
            f"expected exactly two stale terminal-date literals; found {len(edits)}"
        )

    patched = text

    for edit in sorted(edits, key=lambda rec: rec["start"], reverse=True):
        patched = (
            patched[:edit["start"]]
            + edit["new"]
            + patched[edit["end"]:]
        )

    return patched, edits


def locate_manifest_guard(text: str) -> dict[str, Any]:
    pattern = re.compile(
        r"(?P<indent>^[ \t]*)if\s*\(\s*\n?"
        r"(?P<body>[\s\S]{0,1000}?"
        r"len\s*\(\s*dates\s*\)\s*!=\s*1282"
        r"[\s\S]{0,1000}?"
        r"dates\s*\[\s*-1\s*\]\s*!=\s*[\"']2026-08-27[\"']"
        r"[\s\S]{0,1000}?)"
        r"\n(?P=indent)\):",
        re.MULTILINE,
    )

    match = pattern.search(text)

    if match is None:
        # Simpler fallback: locate the exact len(dates) expression and use
        # the beginning of its containing source line as insertion point.
        simple = re.search(
            r"(?m)^(?P<indent>[ \t]*).*len\s*\(\s*dates\s*\)\s*!=\s*1282.*$",
            text,
        )

        if simple is None:
            raise RuntimeError(
                "could not locate frozen len(dates) != 1282 manifest guard"
            )

        return {
            "insertion_offset": simple.start(),
            "indent": simple.group("indent"),
            "guard_line":
                text.count("\n", 0, simple.start()) + 1,
            "guard_source":
                simple.group(0).strip(),
        }

    return {
        "insertion_offset": match.start(),
        "indent": match.group("indent"),
        "guard_line":
            text.count("\n", 0, match.start()) + 1,
        "guard_source":
            match.group(0).strip(),
    }


def instrument_probe(
    text: str,
    history_dates_after_july10: list[str],
) -> tuple[str, dict[str, Any]]:
    guard = locate_manifest_guard(text)
    indent = guard["indent"]

    expected_repr = repr(history_dates_after_july10)

    probe_lines = [
        f'{indent}print("{PROBE_BEGIN}")',
        f'{indent}print("count=" + str(len(dates)))',
        f'{indent}print("first=" + (str(dates[0]) if dates else "None"))',
        f'{indent}print("last=" + (str(dates[-1]) if dates else "None"))',
        f'{indent}_sf_v1340_expected = {expected_repr}',
        f'{indent}_sf_v1340_actual_after = [str(d) for d in dates if str(d) > "{OLD_TERMINAL}"]',
        f'{indent}print("after_count=" + str(len(_sf_v1340_actual_after)))',
        f'{indent}print("after_dates=" + json.dumps(_sf_v1340_actual_after, separators=(",", ":")))',
        f'{indent}print("expected_after_dates=" + json.dumps(_sf_v1340_expected, separators=(",", ":")))',
        f'{indent}print("missing_expected=" + json.dumps(sorted(set(_sf_v1340_expected) - set(_sf_v1340_actual_after)), separators=(",", ":")))',
        f'{indent}print("unexpected_after=" + json.dumps(sorted(set(_sf_v1340_actual_after) - set(_sf_v1340_expected)), separators=(",", ":")))',
        f'{indent}print("{PROBE_END}")',
        f'{indent}raise SystemExit(0)',
        "",
    ]

    probe = "\n".join(probe_lines)

    instrumented = (
        text[:guard["insertion_offset"]]
        + probe
        + text[guard["insertion_offset"]:]
    )

    if PROBE_BEGIN not in instrumented or PROBE_END not in instrumented:
        raise RuntimeError("probe instrumentation failed")

    return instrumented, guard


def parse_probe(stdout: str) -> dict[str, Any]:
    begin = stdout.find(PROBE_BEGIN)
    end = stdout.find(PROBE_END)

    if begin < 0 or end < 0 or end <= begin:
        raise RuntimeError(
            "instrumented runner did not emit the v1340 probe markers"
        )

    payload = stdout[
        begin + len(PROBE_BEGIN):
        end
    ]

    parsed: dict[str, Any] = {}

    for raw_line in payload.splitlines():
        line = raw_line.strip()
        if not line or "=" not in line:
            continue

        key, value = line.split("=", 1)

        if key in {
            "count",
            "after_count",
        }:
            parsed[key] = int(value)
        elif key in {
            "after_dates",
            "expected_after_dates",
            "missing_expected",
            "unexpected_after",
        }:
            parsed[key] = json.loads(value)
        else:
            parsed[key] = value

    required = {
        "count",
        "first",
        "last",
        "after_count",
        "after_dates",
        "expected_after_dates",
        "missing_expected",
        "unexpected_after",
    }

    missing = required - set(parsed)

    if missing:
        raise RuntimeError(
            f"probe output missing keys: {sorted(missing)}"
        )

    return parsed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    e1336_path = (repo / V1336_REL).resolve()
    runner_path = (repo / V1269_REL).resolve()
    canonical_root = (repo / CANONICAL_ROOT_REL).resolve()

    if not e1336_path.is_file():
        raise RuntimeError(f"missing v1336 evidence: {e1336_path}")

    if not runner_path.is_file():
        raise RuntimeError(f"missing frozen v1269 runner: {runner_path}")

    if not canonical_root.is_dir():
        raise RuntimeError(f"missing canonical root: {canonical_root}")

    e1336 = read_json(e1336_path)

    if (
        e1336.get("decision")
        != "V1269_ELIGIBLE_DATE_SCOPE_STALE_RECONCILE_RUNNER_DATE_UNIVERSE"
    ):
        raise RuntimeError(
            "v1336 does not authorize the target-date manifest probe"
        )

    history = e1336.get("forecast_history", {})
    expected_after = list(history.get("dates_after_july10") or [])

    if history.get("last_date") != NEW_TERMINAL:
        raise RuntimeError(
            f"history terminal changed: {history.get('last_date')}"
        )

    if len(expected_after) != 34:
        raise RuntimeError(
            f"expected 34 post-July-10 history dates; found {len(expected_after)}"
        )

    expected_runner_sha = (
        e1336.get("v1269_runner", {}).get("sha256")
    )
    runner_sha = sha256_file(runner_path)

    if expected_runner_sha and runner_sha != expected_runner_sha:
        raise RuntimeError(
            "frozen v1269 runner changed since v1336"
        )

    canonical_before = accepted_partition_dates(canonical_root)

    if (
        len(canonical_before) != 1282
        or not canonical_before
        or canonical_before[-1] != OLD_TERMINAL
    ):
        raise RuntimeError(
            "canonical root is no longer in the bound pre-extension state: "
            f"count={len(canonical_before)} "
            f"last={canonical_before[-1] if canonical_before else None}"
        )

    out_dir = (repo / OUT_REL).resolve()

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(parents=True, exist_ok=True)

    source = runner_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    terminal_patched, terminal_edits = patch_terminal_dates(source)

    instrumented, guard = instrument_probe(
        terminal_patched,
        expected_after,
    )

    probe_runner = (
        out_dir
        / "run_v148_native_horizon_ramp_full_materialization_v1269_target_manifest_probe_v1340.py"
    )

    probe_runner.write_text(
        instrumented,
        encoding="utf-8",
        newline="\n",
    )

    print(
        "--- v1.4.8 target-eligible manifest runtime probe v1.0.340 ---"
    )
    print(f"repository root:              {repo}")
    print(f"v1336 evidence:               {e1336_path}")
    print(f"frozen v1269 runner:          {runner_path}")
    print(f"canonical replay root:        {canonical_root}")
    print(f"history terminal:             {NEW_TERMINAL}")
    print(f"expected post-7/10 dates:     {len(expected_after)}")
    print(f"canonical accepted dates:     {len(canonical_before)}")
    print(f"canonical terminal:           {canonical_before[-1]}")
    print(f"manifest guard line:          {guard['guard_line']}")
    print(f"manifest guard source:        {guard['guard_source']}")
    print("Forecast replay materialization:NO")
    print("canonical mutation:           NO")
    print("frozen v1269 mutation:        NO")
    print()

    cmd = [
        sys.executable,
        "-u",
        str(probe_runner),
        "--repo",
        str(repo),
        "--max-dates",
        "34",
    ]

    completed = subprocess.run(
        cmd,
        cwd=str(repo),
        check=False,
        capture_output=True,
        text=True,
    )

    # Echo the instrumented runner's output so the console remains useful.
    if completed.stdout:
        print(completed.stdout, end="")
    if completed.stderr:
        print(completed.stderr, end="", file=sys.stderr)

    exit_code = int(completed.returncode)

    probe = parse_probe(completed.stdout)

    canonical_after = accepted_partition_dates(canonical_root)

    blockers = []

    if exit_code != 0:
        blockers.append(
            f"instrumented_runner_exit_code:{exit_code}"
        )

    if canonical_after != canonical_before:
        blockers.append(
            "canonical_partitions_changed_during_probe"
        )

    decision = None

    if not blockers:
        if (
            probe["count"] == 1316
            and probe["last"] == NEW_TERMINAL
            and not probe["missing_expected"]
            and not probe["unexpected_after"]
        ):
            decision = (
                "TARGET_ELIGIBLE_MANIFEST_IS_1316_PATCH_ONLY_VALIDATOR_GUARDS"
            )
        elif probe["count"] == 1282 and probe["last"] == OLD_TERMINAL:
            decision = (
                "TARGET_ELIGIBLE_MANIFEST_REMAINS_STALE_FIND_UPSTREAM_DATE_FILTER"
            )
        else:
            decision = (
                "TARGET_ELIGIBLE_MANIFEST_PARTIAL_EXTENSION_RECONCILE_EXACT_DATE_DELTA"
            )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v148_target_eligible_manifest_runtime_probe",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            decision
            if ready
            else "TARGET_ELIGIBLE_MANIFEST_RUNTIME_PROBE_BLOCKED"
        ),
        "source_gap_evidence":
            str(e1336_path),
        "frozen_v1269_runner":
            str(runner_path),
        "frozen_v1269_runner_sha256":
            runner_sha,
        "probe_runner":
            str(probe_runner),
        "probe_runner_sha256":
            sha256_file(probe_runner),
        "terminal_date_probe_edits":
            terminal_edits,
        "manifest_guard_binding":
            guard,
        "probe":
            probe,
        "canonical_before": {
            "partition_date_count":
                len(canonical_before),
            "first_partition_date":
                canonical_before[0],
            "last_partition_date":
                canonical_before[-1],
        },
        "canonical_after": {
            "partition_date_count":
                len(canonical_after),
            "first_partition_date":
                canonical_after[0] if canonical_after else None,
            "last_partition_date":
                canonical_after[-1] if canonical_after else None,
        },
        "forecast_replay_materialization":
            False,
        "canonical_mutation":
            False,
        "frozen_v1269_source_mutation":
            False,
        "physical_target_mutation":
            False,
        "workflow_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            {
                "TARGET_ELIGIBLE_MANIFEST_IS_1316_PATCH_ONLY_VALIDATOR_GUARDS":
                    "PATCH_ONLY_REMAINING_STALE_V1269_SCOPE_GUARDS_AND_MATERIALIZE_34_DATES",
                "TARGET_ELIGIBLE_MANIFEST_REMAINS_STALE_FIND_UPSTREAM_DATE_FILTER":
                    "BIND_EXACT_UPSTREAM_V1269_DATE_FILTER_CAUSING_JULY10_CUTOFF",
                "TARGET_ELIGIBLE_MANIFEST_PARTIAL_EXTENSION_RECONCILE_EXACT_DATE_DELTA":
                    "RECONCILE_EXACT_TARGET_ELIGIBLE_DATE_DELTA_BEFORE_MATERIALIZATION",
            }.get(
                decision,
                "RECONCILE_ONLY_REPORTED_TARGET_MANIFEST_PROBE_BLOCKER",
            )
            if ready
            else
            "RECONCILE_ONLY_REPORTED_TARGET_MANIFEST_PROBE_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "v148_target_eligible_manifest_runtime_probe_v1340.json"
    )

    write_json(result_path, result)

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {result['decision']}")
    print(f"computed_target_date_count:   {probe['count']}")
    print(f"computed_first_date:          {probe['first']}")
    print(f"computed_last_date:           {probe['last']}")
    print(f"computed_dates_after_july10:  {probe['after_count']}")
    print(f"missing_expected_after_july10:{len(probe['missing_expected'])}")
    print(f"unexpected_after_july10:      {len(probe['unexpected_after'])}")
    print(
        f"canonical_partition_dates:    "
        f"{len(canonical_after)}"
    )
    print(
        f"canonical_last_partition_date:"
        f" {canonical_after[-1] if canonical_after else None}"
    )
    print("forecast_replay_materialization: False")
    print("canonical_mutation:           False")
    print("frozen_v1269_source_mutation: False")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {result['next_gate']}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
