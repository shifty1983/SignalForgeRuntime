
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

VERSION = "1.0.338"

V1336_REL = Path(
    "artifacts/current_run/"
    "04_forecast_history_current_scope_gap_audit_v1336/"
    "forecast_history_current_scope_gap_audit_v1336.json"
)

V1337_REL = Path(
    "artifacts/current_run/"
    "04_v148_current_scope_missing_date_materialization_v1337/"
    "v148_current_scope_missing_date_materialization_v1337.json"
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
    "04_v148_current_scope_manifest_guard_reconciliation_v1338"
)

OLD_TERMINAL = "2026-07-10"
NEW_TERMINAL = "2026-08-27"

OLD_COUNT = 1282
ADDED_COUNT = 34
NEW_COUNT = OLD_COUNT + ADDED_COUNT

DATE_RE = re.compile(r"(20\d{2}-\d{2}-\d{2})")
REPLAY_NAME = "signalforge_calibrated_forecast_replay_v148.jsonl"

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0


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


def free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024 ** 3)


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


def node_span(
    node: ast.AST,
    starts: list[int],
) -> tuple[int, int]:
    if not hasattr(node, "end_lineno"):
        raise RuntimeError(
            "Python AST end positions unavailable"
        )

    start = starts[node.lineno - 1] + node.col_offset
    end = starts[node.end_lineno - 1] + node.end_col_offset
    return start, end


def collect_scope_controls(
    text: str,
) -> dict[str, Any]:
    tree = ast.parse(text)
    starts = line_start_offsets(text)
    lines = text.splitlines()

    stale_date_nodes = []
    manifest_count_nodes = []
    all_1282_nodes = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == OLD_TERMINAL
        ):
            start, end = node_span(node, starts)
            stale_date_nodes.append({
                "line": int(node.lineno),
                "col": int(node.col_offset),
                "start": start,
                "end": end,
                "literal": text[start:end],
                "source_line": lines[node.lineno - 1].strip(),
            })

        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool)
            and node.value == OLD_COUNT
        ):
            start, end = node_span(node, starts)

            rec = {
                "line": int(node.lineno),
                "col": int(node.col_offset),
                "start": start,
                "end": end,
                "literal": text[start:end],
                "source_line": lines[node.lineno - 1].strip(),
            }

            all_1282_nodes.append(rec)

    # Bind the exact semantic count guard using source shape rather than line.
    #
    # Expected frozen contract:
    #     len(dates) != 1282
    #
    # Whitespace/newlines are allowed.
    count_pattern = re.compile(
        r"len\s*\(\s*dates\s*\)\s*!=\s*(?P<count>1282)\b",
        re.MULTILINE,
    )

    matches = list(count_pattern.finditer(text))

    for match in matches:
        count_start = match.start("count")
        count_end = match.end("count")

        line = text.count("\n", 0, count_start) + 1

        manifest_count_nodes.append({
            "line": line,
            "start": count_start,
            "end": count_end,
            "literal": text[count_start:count_end],
            "expression": match.group(0),
        })

    return {
        "stale_date_nodes": stale_date_nodes,
        "manifest_count_nodes": manifest_count_nodes,
        "all_1282_nodes": all_1282_nodes,
    }


def patch_scope_controls(
    text: str,
    controls: dict[str, Any],
) -> tuple[str, list[dict[str, Any]]]:
    date_nodes = controls["stale_date_nodes"]
    count_nodes = controls["manifest_count_nodes"]

    if len(date_nodes) != 2:
        raise RuntimeError(
            f"expected exactly 2 stale terminal-date literals; "
            f"found {len(date_nodes)}"
        )

    if len(count_nodes) != 1:
        raise RuntimeError(
            f"expected exactly one len(dates) != {OLD_COUNT} manifest guard; "
            f"found {len(count_nodes)}"
        )

    edits = []

    for rec in date_nodes:
        literal = rec["literal"]

        if (
            len(literal) < 2
            or literal[0] not in ("'", '"')
            or literal[-1] != literal[0]
        ):
            raise RuntimeError(
                f"unsupported date-literal source form: {literal!r}"
            )

        replacement = (
            literal[0]
            + NEW_TERMINAL
            + literal[-1]
        )

        edits.append({
            "kind": "terminal_date",
            "start": rec["start"],
            "end": rec["end"],
            "old": literal,
            "new": replacement,
            "line": rec["line"],
        })

    count_rec = count_nodes[0]

    edits.append({
        "kind": "target_eligible_manifest_count",
        "start": count_rec["start"],
        "end": count_rec["end"],
        "old": str(OLD_COUNT),
        "new": str(NEW_COUNT),
        "line": count_rec["line"],
    })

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

    # Post-patch structural verification.
    post_controls = collect_scope_controls(patched)

    if post_controls["stale_date_nodes"]:
        raise RuntimeError(
            "patched runner still contains stale terminal-date AST literals"
        )

    if post_controls["manifest_count_nodes"]:
        raise RuntimeError(
            "patched runner still contains stale len(dates) != 1282 guard"
        )

    new_count_pattern = re.compile(
        rf"len\s*\(\s*dates\s*\)\s*!=\s*{NEW_COUNT}\b",
        re.MULTILINE,
    )

    if len(list(new_count_pattern.finditer(patched))) != 1:
        raise RuntimeError(
            f"patched runner does not contain exactly one "
            f"len(dates) != {NEW_COUNT} guard"
        )

    new_date_occurrences = [
        node
        for node in ast.walk(ast.parse(patched))
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == NEW_TERMINAL
        )
    ]

    if len(new_date_occurrences) < 2:
        raise RuntimeError(
            "patched runner did not produce expected current-terminal literals"
        )

    return patched, edits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    e1336_path = (repo / V1336_REL).resolve()
    e1337_path = (repo / V1337_REL).resolve()
    runner_path = (repo / V1269_REL).resolve()
    canonical_root = (repo / CANONICAL_ROOT_REL).resolve()

    for label, path in (
        ("v1336 evidence", e1336_path),
        ("v1337 evidence", e1337_path),
        ("frozen v1269 runner", runner_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    if not canonical_root.is_dir():
        raise RuntimeError(
            f"canonical root missing: {canonical_root}"
        )

    e1336 = read_json(e1336_path)
    e1337 = read_json(e1337_path)

    if (
        e1336.get("decision")
        != "V1269_ELIGIBLE_DATE_SCOPE_STALE_RECONCILE_RUNNER_DATE_UNIVERSE"
    ):
        raise RuntimeError(
            "v1336 did not bind stale v1269 date scope"
        )

    if (
        e1337.get("decision")
        != "V148_CURRENT_SCOPE_MISSING_DATE_MATERIALIZATION_BLOCKED"
    ):
        raise RuntimeError(
            "v1337 is not the expected blocked continuation"
        )

    if (
        e1337.get("patched_v1269_exit_code") != 1
        or e1337.get("newly_materialized_date_count") != 0
        or len(e1337.get("missing_dates_after_run") or []) != ADDED_COUNT
    ):
        raise RuntimeError(
            "v1337 blocker shape changed; refusing manifest-guard patch"
        )

    expected_runner_sha = (
        e1336
        .get("v1269_runner", {})
        .get("sha256")
    )

    runner_sha = sha256_file(runner_path)

    if expected_runner_sha and runner_sha != expected_runner_sha:
        raise RuntimeError(
            "frozen v1269 runner changed since v1336"
        )

    history_dates = list(
        e1336
        .get("forecast_history", {})
        .get("dates_after_july10")
        or []
    )

    if len(history_dates) != ADDED_COUNT:
        raise RuntimeError(
            f"expected {ADDED_COUNT} post-July-10 history dates; "
            f"found {len(history_dates)}"
        )

    if history_dates[-1] != NEW_TERMINAL:
        raise RuntimeError(
            "history current-scope terminal date changed"
        )

    dates_before = accepted_partition_dates(
        canonical_root
    )

    if (
        len(dates_before) != OLD_COUNT
        or dates_before[-1] != OLD_TERMINAL
    ):
        raise RuntimeError(
            f"canonical precondition changed: count={len(dates_before)} "
            f"last={dates_before[-1] if dates_before else None}"
        )

    free_before = free_gib(repo)

    if free_before < HARD_FLOOR_GIB + RESERVE_GIB:
        raise RuntimeError(
            f"disk governance failed before v1338: "
            f"free={free_before:.3f} GiB"
        )

    out_dir = (repo / OUT_REL).resolve()

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(parents=True, exist_ok=True)

    source_text = runner_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    controls = collect_scope_controls(
        source_text
    )

    print(
        "--- v1.4.8 current-scope manifest-guard reconciliation v1.0.338 ---"
    )
    print(f"repository root:              {repo}")
    print(f"v1336 evidence:               {e1336_path}")
    print(f"v1337 evidence:               {e1337_path}")
    print(f"frozen v1269 runner:          {runner_path}")
    print(f"canonical replay root:        {canonical_root}")
    print(f"preexisting partition dates:  {len(dates_before)}")
    print(f"history dates to add:         {len(history_dates)}")
    print(f"expected final date count:    {NEW_COUNT}")
    print(f"expected final terminal:      {NEW_TERMINAL}")
    print(f"free disk GiB:                {free_before:.3f}")
    print("frozen v1269 source mutation: NO")
    print("Forecast source mutation:     NO")
    print("physical target mutation:     NO")
    print()

    print("--- bound stale scope controls ---")
    print(
        f"stale terminal-date literals: "
        f"{len(controls['stale_date_nodes'])}"
    )

    for rec in controls["stale_date_nodes"]:
        print(
            f"  line {rec['line']}: {rec['source_line']}"
        )

    print(
        f"manifest count guards:        "
        f"{len(controls['manifest_count_nodes'])}"
    )

    for rec in controls["manifest_count_nodes"]:
        print(
            f"  line {rec['line']}: {rec['expression']}"
        )

    print(
        f"all integer-1282 literals:    "
        f"{len(controls['all_1282_nodes'])}"
    )

    for rec in controls["all_1282_nodes"][:20]:
        print(
            f"  line {rec['line']}: {rec['source_line']}"
        )

    patched_text, edits = patch_scope_controls(
        source_text,
        controls,
    )

    patched_runner = (
        out_dir
        / "run_v148_native_horizon_ramp_full_materialization_v1269_current_scope_manifest_patch_v1338.py"
    )

    patched_runner.write_text(
        patched_text,
        encoding="utf-8",
        newline="\n",
    )

    print()
    print("--- mechanical patch ---")

    for edit in edits:
        print(
            f"{edit['kind']}: line={edit['line']} "
            f"{edit['old']} -> {edit['new']}"
        )

    print(f"patched runner:               {patched_runner}")
    print(f"patched runner sha256:        {sha256_file(patched_runner)}")
    print()

    cmd = [
        sys.executable,
        "-u",
        str(patched_runner),
        "--repo",
        str(repo),
        "--max-dates",
        str(ADDED_COUNT),
    ]

    print("--- invoke patched resumable v1269 continuation ---")
    print("command: " + " ".join(cmd))
    print()

    completed = subprocess.run(
        cmd,
        cwd=str(repo),
        check=False,
    )

    exit_code = int(
        completed.returncode
    )

    dates_after = accepted_partition_dates(
        canonical_root
    )

    newly_materialized = sorted(
        set(dates_after)
        - set(dates_before)
    )

    missing_after = sorted(
        set(history_dates)
        - set(dates_after)
    )

    unexpected_new = sorted(
        set(newly_materialized)
        - set(history_dates)
    )

    lost_old = sorted(
        set(dates_before)
        - set(dates_after)
    )

    free_after = free_gib(repo)

    blockers = []

    if exit_code != 0:
        blockers.append(
            f"patched_v1269_exit_code:{exit_code}"
        )

    if len(newly_materialized) != ADDED_COUNT:
        blockers.append(
            f"newly_materialized_date_count:"
            f"{len(newly_materialized)}!={ADDED_COUNT}"
        )

    if missing_after:
        blockers.append(
            "expected_current_scope_dates_still_missing:"
            + ",".join(missing_after)
        )

    if unexpected_new:
        blockers.append(
            "unexpected_new_dates:"
            + ",".join(unexpected_new)
        )

    if lost_old:
        blockers.append(
            "preexisting_dates_lost:"
            + ",".join(lost_old)
        )

    if len(dates_after) != NEW_COUNT:
        blockers.append(
            f"canonical_partition_date_count:"
            f"{len(dates_after)}!={NEW_COUNT}"
        )

    if (
        not dates_after
        or dates_after[-1] != NEW_TERMINAL
    ):
        blockers.append(
            f"canonical_terminal_date:"
            f"{dates_after[-1] if dates_after else None}"
            f"!={NEW_TERMINAL}"
        )

    if free_after < HARD_FLOOR_GIB:
        blockers.append(
            f"disk_below_hard_floor_after_run:"
            f"{free_after:.3f}"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v148_current_scope_manifest_guard_reconciliation",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "V148_CURRENT_SCOPE_1316_DATE_MATERIALIZATION_COMPLETE"
            if ready
            else
            "V148_CURRENT_SCOPE_MANIFEST_GUARD_RECONCILIATION_BLOCKED"
        ),
        "source_gap_evidence":
            str(e1336_path),
        "source_failed_continuation_evidence":
            str(e1337_path),
        "frozen_v1269_runner":
            str(runner_path),
        "frozen_v1269_runner_sha256":
            runner_sha,
        "bound_scope_controls":
            controls,
        "mechanical_patch": {
            "edits":
                edits,
            "old_terminal_date":
                OLD_TERMINAL,
            "new_terminal_date":
                NEW_TERMINAL,
            "old_target_eligible_manifest_count":
                OLD_COUNT,
            "new_target_eligible_manifest_count":
                NEW_COUNT,
            "all_other_runner_logic":
                "preserved",
            "frozen_v1269_source_mutation":
                False,
        },
        "patched_runner":
            str(patched_runner),
        "patched_runner_sha256":
            sha256_file(patched_runner),
        "patched_runner_exit_code":
            exit_code,
        "canonical_before": {
            "partition_date_count":
                len(dates_before),
            "first_partition_date":
                dates_before[0],
            "last_partition_date":
                dates_before[-1],
        },
        "expected_added_dates":
            history_dates,
        "newly_materialized_dates":
            newly_materialized,
        "newly_materialized_date_count":
            len(newly_materialized),
        "missing_dates_after_run":
            missing_after,
        "unexpected_new_dates":
            unexpected_new,
        "lost_preexisting_dates":
            lost_old,
        "canonical_after": {
            "partition_date_count":
                len(dates_after),
            "first_partition_date": (
                dates_after[0]
                if dates_after else None
            ),
            "last_partition_date": (
                dates_after[-1]
                if dates_after else None
            ),
        },
        "forecast_model_source_mutation":
            False,
        "physical_target_mutation":
            False,
        "workflow_mutation":
            False,
        "free_disk_before_gib":
            free_before,
        "free_disk_after_gib":
            free_after,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "VALIDATE_AND_RECLOSE_HISTORICAL_V148_MATERIALIZATION_THROUGH_2026_08_27"
            if ready
            else
            "RECONCILE_ONLY_REPORTED_CURRENT_SCOPE_MANIFEST_GUARD_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "v148_current_scope_manifest_guard_reconciliation_v1338.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {result['decision']}")
    print(f"patched_v1269_exit_code:      {exit_code}")
    print(
        f"preexisting_partition_dates:  "
        f"{len(dates_before)}"
    )
    print(
        f"expected_added_dates:         "
        f"{len(history_dates)}"
    )
    print(
        f"newly_materialized_dates:     "
        f"{len(newly_materialized)}"
    )
    print(
        f"remaining_missing_dates:      "
        f"{len(missing_after)}"
    )
    print(
        f"canonical_partition_dates:    "
        f"{len(dates_after)}"
    )
    print(
        f"canonical_last_partition_date:"
        f" {dates_after[-1] if dates_after else None}"
    )
    print("frozen_v1269_source_mutation: False")
    print("forecast_model_source_mutation: False")
    print("physical_target_mutation:     False")
    print("workflow_mutation:            False")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {result['next_gate']}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
