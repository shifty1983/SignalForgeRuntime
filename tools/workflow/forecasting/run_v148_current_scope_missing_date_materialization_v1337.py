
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

VERSION = "1.0.337"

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
    "04_v148_current_scope_missing_date_materialization_v1337"
)

STALE_DATE = "2026-07-10"
CURRENT_DATE = "2026-08-27"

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


def string_literal_occurrences(
    text: str,
    value: str,
) -> list[dict[str, Any]]:
    tree = ast.parse(text)

    lines = text.splitlines()

    out = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == value
        ):
            out.append({
                "line": int(node.lineno),
                "col": int(node.col_offset),
                "end_line": int(
                    getattr(node, "end_lineno", node.lineno)
                ),
                "end_col": int(
                    getattr(node, "end_col_offset", node.col_offset)
                ),
                "source_line": (
                    lines[node.lineno - 1].strip()
                    if 0 < node.lineno <= len(lines)
                    else None
                ),
            })

    out.sort(key=lambda rec: (rec["line"], rec["col"]))

    return out


def mechanically_replace_string_literals(
    text: str,
    old: str,
    new: str,
) -> tuple[str, list[dict[str, Any]]]:
    """
    Replace only AST string literal nodes whose semantic value equals OLD.
    Preserve the original quote style by replacing the literal's interior.
    This avoids broad textual edits to comments or unrelated content.
    """
    tree = ast.parse(text)
    lines = text.splitlines(keepends=True)

    # Build absolute byte/character offsets in Python source text.
    starts = []
    total = 0

    for line in lines:
        starts.append(total)
        total += len(line)

    edits = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == old
        ):
            if not hasattr(node, "end_lineno"):
                raise RuntimeError(
                    "Python AST does not expose end positions; cannot patch safely"
                )

            start = starts[node.lineno - 1] + node.col_offset
            end = starts[node.end_lineno - 1] + node.end_col_offset
            literal = text[start:end]

            # Support ordinary single/double quoted literals. A date control
            # should not require f-string/triple-string handling.
            if (
                len(literal) < 2
                or literal[0] not in ("'", '"')
                or literal[-1] != literal[0]
            ):
                raise RuntimeError(
                    f"stale date literal uses unsupported source form: {literal!r}"
                )

            replacement = (
                literal[0]
                + new
                + literal[-1]
            )

            edits.append(
                (
                    start,
                    end,
                    replacement,
                    {
                        "line": int(node.lineno),
                        "source_literal": literal,
                        "replacement_literal": replacement,
                    },
                )
            )

    if not edits:
        raise RuntimeError(
            f"no AST string literal equal to stale date {old} found"
        )

    # Apply from right to left.
    patched = text

    for start, end, replacement, _rec in sorted(
        edits,
        key=lambda item: item[0],
        reverse=True,
    ):
        patched = (
            patched[:start]
            + replacement
            + patched[end:]
        )

    # Structural guardrail: stale literal must be absent from AST afterward;
    # current literal must be present.
    post = string_literal_occurrences(
        patched,
        old,
    )

    if post:
        raise RuntimeError(
            f"mechanical patch left stale date literals: {post}"
        )

    current = string_literal_occurrences(
        patched,
        new,
    )

    if not current:
        raise RuntimeError(
            "mechanical patch did not produce current-date literal"
        )

    return patched, [
        rec
        for *_prefix, rec in edits
    ]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    evidence_path = (repo / V1336_REL).resolve()
    runner_path = (repo / V1269_REL).resolve()
    canonical_root = (repo / CANONICAL_ROOT_REL).resolve()

    if not evidence_path.is_file():
        raise RuntimeError(
            f"missing v1336 evidence: {evidence_path}"
        )

    if not runner_path.is_file():
        raise RuntimeError(
            f"missing v1269 runner: {runner_path}"
        )

    if not canonical_root.is_dir():
        raise RuntimeError(
            f"missing canonical v1268 root: {canonical_root}"
        )

    e1336 = read_json(evidence_path)

    if (
        e1336.get("decision")
        != "V1269_ELIGIBLE_DATE_SCOPE_STALE_RECONCILE_RUNNER_DATE_UNIVERSE"
    ):
        raise RuntimeError(
            "v1336 did not classify the boundary as a stale v1269 date universe"
        )

    history = e1336["forecast_history"]

    if history.get("last_date") != CURRENT_DATE:
        raise RuntimeError(
            f"Forecast-history terminal date changed: "
            f"{history.get('last_date')} != {CURRENT_DATE}"
        )

    missing_dates = list(
        history.get("dates_after_july10") or []
    )

    if len(missing_dates) != 34:
        raise RuntimeError(
            f"expected 34 history dates after {STALE_DATE}; "
            f"found {len(missing_dates)}"
        )

    if missing_dates[-1] != CURRENT_DATE:
        raise RuntimeError(
            f"post-July-10 history dates do not terminate at {CURRENT_DATE}"
        )

    expected_runner_sha = (
        e1336
        .get("v1269_runner", {})
        .get("sha256")
    )

    runner_sha = sha256_file(runner_path)

    if expected_runner_sha and runner_sha != expected_runner_sha:
        raise RuntimeError(
            "v1269 runner changed since v1336 audit"
        )

    existing_dates_before = accepted_partition_dates(
        canonical_root
    )

    if not existing_dates_before:
        raise RuntimeError(
            "canonical v1268 root contains zero accepted partitions"
        )

    if existing_dates_before[-1] != STALE_DATE:
        raise RuntimeError(
            f"canonical terminal date changed since v1336: "
            f"{existing_dates_before[-1]}"
        )

    existing_post_stale = [
        d for d in existing_dates_before
        if d > STALE_DATE
    ]

    if existing_post_stale:
        raise RuntimeError(
            "canonical root unexpectedly already has post-July-10 partitions: "
            f"{existing_post_stale}"
        )

    free_before = free_gib(repo)

    if free_before < HARD_FLOOR_GIB + RESERVE_GIB:
        raise RuntimeError(
            f"disk governance failed before missing-date materialization: "
            f"free={free_before:.3f} GiB"
        )

    out_dir = (repo / OUT_REL).resolve()

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(parents=True, exist_ok=True)

    print(
        "--- v1.4.8 current-scope missing-date materialization v1.0.337 ---"
    )
    print(f"repository root:              {repo}")
    print(f"v1336 evidence:               {evidence_path}")
    print(f"frozen v1269 runner:          {runner_path}")
    print(f"canonical replay root:        {canonical_root}")
    print(f"history terminal date:        {CURRENT_DATE}")
    print(f"stale canonical terminal:     {STALE_DATE}")
    print(f"missing history dates:        {len(missing_dates)}")
    print(f"missing first date:           {missing_dates[0]}")
    print(f"missing last date:            {missing_dates[-1]}")
    print(f"existing accepted dates:      {len(existing_dates_before)}")
    print(f"free disk GiB:                {free_before:.3f}")
    print("v1269 source mutation:        NO")
    print("Forecast model source mutation:NO")
    print("physical target mutation:     NO")
    print()

    source_text = runner_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    stale_occurrences = string_literal_occurrences(
        source_text,
        STALE_DATE,
    )

    if not stale_occurrences:
        raise RuntimeError(
            f"v1269 no longer contains AST date literal {STALE_DATE}"
        )

    print("--- stale v1269 terminal-date literals ---")

    for rec in stale_occurrences:
        print(
            f"line {rec['line']}: {rec['source_line']}"
        )

    patched_text, edits = mechanically_replace_string_literals(
        source_text,
        STALE_DATE,
        CURRENT_DATE,
    )

    patched_runner = (
        out_dir
        / "run_v148_native_horizon_ramp_full_materialization_v1269_current_scope_patch_v1337.py"
    )

    patched_runner.write_text(
        patched_text,
        encoding="utf-8",
        newline="\n",
    )

    print()
    print("--- mechanical current-scope runner patch ---")
    print(f"patched literal count:        {len(edits)}")
    print(f"patched runner:               {patched_runner}")
    print(f"patched runner sha256:        {sha256_file(patched_runner)}")
    print("patch semantic:               terminal-date literal only")
    print()

    # Execute the exact frozen runner logic with only the terminal-date literal
    # changed. --max-dates bounds this continuation to the 34 newly eligible
    # history dates. v1269's resumable logic is responsible for reusing
    # already accepted canonical partitions.
    cmd = [
        sys.executable,
        "-u",
        str(patched_runner),
        "--repo",
        str(repo),
        "--max-dates",
        str(len(missing_dates)),
    ]

    print("--- invoke patched resumable v1269 continuation ---")
    print("command: " + " ".join(cmd))
    print()

    completed = subprocess.run(
        cmd,
        cwd=str(repo),
        check=False,
    )

    exit_code = int(completed.returncode)

    existing_dates_after = accepted_partition_dates(
        canonical_root
    )

    newly_materialized = sorted(
        set(existing_dates_after)
        - set(existing_dates_before)
    )

    expected_missing_set = set(missing_dates)
    newly_set = set(newly_materialized)

    missing_after = sorted(
        expected_missing_set
        - set(existing_dates_after)
    )

    unexpected_new_dates = sorted(
        newly_set
        - expected_missing_set
    )

    free_after = free_gib(repo)

    blockers = []

    if exit_code != 0:
        blockers.append(
            f"patched_v1269_exit_code:{exit_code}"
        )

    if unexpected_new_dates:
        blockers.append(
            "unexpected_new_partition_dates:"
            + ",".join(unexpected_new_dates)
        )

    if missing_after:
        blockers.append(
            "expected_post_july10_dates_still_missing:"
            + ",".join(missing_after)
        )

    if (
        existing_dates_after
        and existing_dates_after[-1] != CURRENT_DATE
    ):
        blockers.append(
            f"canonical_terminal_date_not_current:"
            f"{existing_dates_after[-1]}"
        )

    # Existing accepted partitions must remain present.
    lost_old_dates = sorted(
        set(existing_dates_before)
        - set(existing_dates_after)
    )

    if lost_old_dates:
        blockers.append(
            "previously_accepted_partitions_lost:"
            + ",".join(lost_old_dates)
        )

    if free_after < HARD_FLOOR_GIB:
        blockers.append(
            f"disk_below_hard_floor_after_materialization:"
            f"{free_after:.3f}"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v148_current_scope_missing_date_materialization",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "V148_CURRENT_SCOPE_MISSING_DATES_MATERIALIZED"
            if ready
            else
            "V148_CURRENT_SCOPE_MISSING_DATE_MATERIALIZATION_BLOCKED"
        ),
        "source_gap_evidence":
            str(evidence_path),
        "frozen_v1269_runner":
            str(runner_path),
        "frozen_v1269_runner_sha256":
            runner_sha,
        "patched_runner":
            str(patched_runner),
        "patched_runner_sha256":
            sha256_file(patched_runner),
        "patch_contract": {
            "old_terminal_date":
                STALE_DATE,
            "new_terminal_date":
                CURRENT_DATE,
            "ast_string_literal_occurrence_count":
                len(stale_occurrences),
            "literal_occurrences":
                stale_occurrences,
            "mechanical_edits":
                edits,
            "all_other_runner_logic":
                "preserved mechanically from v1269",
            "frozen_v1269_source_mutation":
                False,
        },
        "forecast_history_terminal_date":
            CURRENT_DATE,
        "expected_missing_dates":
            missing_dates,
        "expected_missing_date_count":
            len(missing_dates),
        "canonical_before": {
            "partition_date_count":
                len(existing_dates_before),
            "first_partition_date":
                existing_dates_before[0],
            "last_partition_date":
                existing_dates_before[-1],
        },
        "patched_runner_exit_code":
            exit_code,
        "newly_materialized_dates":
            newly_materialized,
        "newly_materialized_date_count":
            len(newly_materialized),
        "missing_dates_after_run":
            missing_after,
        "unexpected_new_dates":
            unexpected_new_dates,
        "lost_preexisting_dates":
            lost_old_dates,
        "canonical_after": {
            "partition_date_count":
                len(existing_dates_after),
            "first_partition_date": (
                existing_dates_after[0]
                if existing_dates_after
                else None
            ),
            "last_partition_date": (
                existing_dates_after[-1]
                if existing_dates_after
                else None
            ),
        },
        "historical_replay_scope":
            "missing_post_2026_07_10_dates_only",
        "preexisting_partition_reuse_required":
            True,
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
            "RECONCILE_ONLY_REPORTED_CURRENT_SCOPE_MATERIALIZATION_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "v148_current_scope_missing_date_materialization_v1337.json"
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
        f"{len(existing_dates_before)}"
    )
    print(
        f"expected_missing_dates:       "
        f"{len(missing_dates)}"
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
        f"{len(existing_dates_after)}"
    )
    print(
        f"canonical_last_partition_date:"
        f" {existing_dates_after[-1] if existing_dates_after else None}"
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
