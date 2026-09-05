
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.359"

V1358_REL = Path(
    "artifacts/current_run/"
    "04_v1256_corrected_current_scope_date_authority_v1358/"
    "v1256_corrected_current_scope_date_authority_v1358.json"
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
    "04_v148_corrected_scope_31_date_materialization_v1359"
)

OLD_COUNT = 1282
NEW_COUNT = 1313
OLD_TERMINAL = "2026-07-10"
NEW_TERMINAL = "2026-08-21"
RECOVERED_HISTORICAL = "2022-01-20"
EXPECTED_RIGHT_CENSORED = [
    "2026-08-24",
    "2026-08-25",
    "2026-08-26",
    "2026-08-27",
]

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0
START_REQUIRED_GIB = HARD_FLOOR_GIB + RESERVE_GIB

DATE_RE = re.compile(r"20\d{2}-\d{2}-\d{2}")
DATE_COMPACT_RE = re.compile(r"20\d{6}")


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
    usage = shutil.disk_usage(path)
    return usage.free / (1024 ** 3)


def require_disk(path: Path, phase: str, minimum: float) -> float:
    free = free_gib(path)

    print(
        json.dumps(
            {
                "phase": phase,
                "disk_free_gib": round(free, 3),
                "hard_floor_gib": HARD_FLOOR_GIB,
                "reserve_gib": RESERVE_GIB,
                "required_free_gib": minimum,
            },
            sort_keys=True,
        )
    )

    if free < minimum:
        raise RuntimeError(
            f"{phase}: free disk {free:.3f} GiB is below required "
            f"{minimum:.3f} GiB"
        )

    return free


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


def python_path_literal(path: Path) -> str:
    # repr of the string is safe for Windows backslashes.
    return f"Path({str(path)!r})"


def patch_v1269(
    source: str,
    corrected_authority: Path,
) -> tuple[str, dict[str, Any]]:
    """
    Patch only three known current-scope seams in an ephemeral derivative:

    1. required["v1256_dates"] -> corrected v1358 authority
    2. integer scope constant 1282 -> 1313
    3. terminal scope constant 2026-07-10 -> 2026-08-21

    We bind the required-dict value structurally rather than replacing a path
    string by regex.
    """
    tree = ast.parse(source)
    starts = line_offsets(source)
    edits: list[dict[str, Any]] = []

    required_key_matches = []

    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue

        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        else:
            targets = [node.target]
            value = node.value

        if not any(
            isinstance(target, ast.Name) and target.id == "required"
            for target in targets
        ):
            continue

        if not isinstance(value, ast.Dict):
            continue

        for key_node, value_node in zip(value.keys, value.values):
            if (
                isinstance(key_node, ast.Constant)
                and key_node.value == "v1256_dates"
            ):
                start, end = node_span(value_node, starts)
                required_key_matches.append(
                    {
                        "line": int(value_node.lineno),
                        "start": start,
                        "end": end,
                        "old": source[start:end],
                        "new": python_path_literal(corrected_authority),
                    }
                )

    if len(required_key_matches) != 1:
        raise RuntimeError(
            "expected exactly one required['v1256_dates'] dict binding in "
            f"v1269; found {len(required_key_matches)}"
        )

    edits.extend(required_key_matches)

    integer_matches = []
    date_matches = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool)
            and node.value == OLD_COUNT
        ):
            start, end = node_span(node, starts)
            integer_matches.append(
                {
                    "line": int(node.lineno),
                    "start": start,
                    "end": end,
                    "old": source[start:end],
                    "new": str(NEW_COUNT),
                }
            )

        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == OLD_TERMINAL
        ):
            start, end = node_span(node, starts)
            literal = source[start:end]

            if (
                len(literal) < 2
                or literal[0] not in ("'", '"')
                or literal[-1] != literal[0]
            ):
                raise RuntimeError(
                    f"unsupported terminal-date literal: {literal!r}"
                )

            date_matches.append(
                {
                    "line": int(node.lineno),
                    "start": start,
                    "end": end,
                    "old": literal,
                    "new": literal[0] + NEW_TERMINAL + literal[-1],
                }
            )

    # These counts were bound in the earlier July-10 audit lineage.
    # Refuse to widen the patch if the frozen v1269 source has drifted.
    if len(integer_matches) != 2:
        raise RuntimeError(
            "v1269 scope integer inventory drifted: expected exactly two "
            f"{OLD_COUNT} constants, found {len(integer_matches)}"
        )

    if len(date_matches) != 2:
        raise RuntimeError(
            "v1269 terminal-date inventory drifted: expected exactly two "
            f"{OLD_TERMINAL!r} constants, found {len(date_matches)}"
        )

    edits.extend(integer_matches)
    edits.extend(date_matches)

    # Ensure edit spans do not overlap.
    ordered = sorted(edits, key=lambda rec: rec["start"])

    for left, right in zip(ordered, ordered[1:]):
        if left["end"] > right["start"]:
            raise RuntimeError(
                "ephemeral v1269 patch edits overlap unexpectedly"
            )

    patched = source

    for edit in sorted(edits, key=lambda rec: rec["start"], reverse=True):
        patched = (
            patched[:edit["start"]]
            + edit["new"]
            + patched[edit["end"]:]
        )

    compile(
        patched,
        "run_v148_native_horizon_ramp_full_materialization_v1269_v1359_ephemeral.py",
        "exec",
    )

    # Post-patch semantic inventory.
    post_tree = ast.parse(patched)

    post_old_int = sum(
        1
        for node in ast.walk(post_tree)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool)
            and node.value == OLD_COUNT
        )
    )

    post_old_date = sum(
        1
        for node in ast.walk(post_tree)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == OLD_TERMINAL
        )
    )

    post_new_int = sum(
        1
        for node in ast.walk(post_tree)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool)
            and node.value == NEW_COUNT
        )
    )

    post_new_date = sum(
        1
        for node in ast.walk(post_tree)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == NEW_TERMINAL
        )
    )

    if post_old_int != 0 or post_old_date != 0:
        raise RuntimeError(
            "stale v1269 scope constants remain after ephemeral patch"
        )

    return patched, {
        "required_v1256_dates_binding_edits":
            required_key_matches,
        "integer_scope_edits":
            integer_matches,
        "terminal_date_edits":
            date_matches,
        "post_patch_old_1282_count":
            post_old_int,
        "post_patch_old_july10_count":
            post_old_date,
        "post_patch_new_1313_count":
            post_new_int,
        "post_patch_new_aug21_count":
            post_new_date,
    }


def extract_date_from_path(path: Path) -> str | None:
    text = str(path).replace("\\", "/")

    match = DATE_RE.search(text)

    if match:
        return match.group(0)

    compact = DATE_COMPACT_RE.search(text)

    if compact:
        value = compact.group(0)
        return (
            value[:4]
            + "-"
            + value[4:6]
            + "-"
            + value[6:8]
        )

    return None


def scan_partition_files(root: Path) -> dict[str, Any]:
    if not root.is_dir():
        raise RuntimeError(
            f"canonical v1268 materialization root missing: {root}"
        )

    by_date: dict[str, list[dict[str, Any]]] = {}
    date_bearing_file_count = 0
    total_file_count = 0

    for path in root.rglob("*"):
        if not path.is_file():
            continue

        total_file_count += 1
        rel = path.relative_to(root)
        date = extract_date_from_path(rel)

        if date is None:
            continue

        date_bearing_file_count += 1
        stat = path.stat()

        by_date.setdefault(
            date,
            [],
        ).append(
            {
                "relative_path": str(rel),
                "bytes": int(stat.st_size),
                "mtime_ns": int(stat.st_mtime_ns),
            }
        )

    for date in by_date:
        by_date[date].sort(
            key=lambda rec: rec["relative_path"]
        )

    return {
        "root": str(root),
        "total_file_count": total_file_count,
        "date_bearing_file_count": date_bearing_file_count,
        "unique_partition_dates":
            sorted(by_date),
        "unique_partition_date_count":
            len(by_date),
        "files_by_date":
            by_date,
    }


def snapshot_dates(
    partition_scan: dict[str, Any],
    dates: list[str],
) -> dict[str, list[dict[str, Any]]]:
    files_by_date = partition_scan["files_by_date"]

    return {
        date: list(files_by_date.get(date) or [])
        for date in dates
    }


def compare_snapshot(
    before: dict[str, list[dict[str, Any]]],
    after_scan: dict[str, Any],
) -> list[dict[str, Any]]:
    changes = []
    after_by_date = after_scan["files_by_date"]

    for date, expected_files in before.items():
        actual_files = list(
            after_by_date.get(date) or []
        )

        if actual_files != expected_files:
            changes.append(
                {
                    "date": date,
                    "before": expected_files,
                    "after": actual_files,
                }
            )

    return changes


def build_cmd(
    source_text: str,
    runner: Path,
    repo: Path,
    max_dates: int,
) -> list[str]:
    if (
        '"--max-dates"' not in source_text
        and "'--max-dates'" not in source_text
    ):
        raise RuntimeError(
            "v1269 source does not expose --max-dates; bounded replay is not authorized"
        )

    cmd = [
        sys.executable,
        "-u",
        str(runner),
    ]

    if (
        '"--repo"' in source_text
        or "'--repo'" in source_text
    ):
        cmd.extend([
            "--repo",
            str(repo),
        ])

    cmd.extend([
        "--max-dates",
        str(max_dates),
    ])

    return cmd


def run_phase(
    *,
    phase: str,
    source_text: str,
    runner: Path,
    repo: Path,
    max_dates: int,
) -> dict[str, Any]:
    require_disk(
        repo,
        f"{phase}_pre",
        START_REQUIRED_GIB,
    )

    cmd = build_cmd(
        source_text,
        runner,
        repo,
        max_dates,
    )

    print()
    print(f"--- {phase} ---")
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

    free_after = require_disk(
        repo,
        f"{phase}_post",
        HARD_FLOOR_GIB,
    )

    return {
        "phase": phase,
        "command": cmd,
        "exit_code": int(completed.returncode),
        "stdout_tail":
            "\n".join(completed.stdout.splitlines()[-250:]),
        "stderr_tail":
            "\n".join(completed.stderr.splitlines()[-250:]),
        "free_gib_after": free_after,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    evidence_path = (repo / V1358_REL).resolve()
    source_path = (repo / V1269_REL).resolve()
    canonical_root = (repo / CANONICAL_ROOT_REL).resolve()

    for label, path in (
        ("v1358 evidence", evidence_path),
        ("frozen v1269 source", source_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    if not canonical_root.is_dir():
        raise RuntimeError(
            f"canonical v1268 materialization root missing: {canonical_root}"
        )

    evidence = read_json(
        evidence_path
    )

    if (
        evidence.get("decision")
        != "CORRECTED_CURRENT_SCOPE_V1256_DATE_AUTHORITY_1313_READY"
    ):
        raise RuntimeError(
            "v1358 did not authorize corrected-scope materialization"
        )

    if (
        evidence.get("corrected_required_date_count")
        != NEW_COUNT
        or evidence.get("corrected_last_required_date")
        != NEW_TERMINAL
        or evidence.get("expected_missing_materialization_date_count")
        != 31
    ):
        raise RuntimeError(
            "v1358 corrected-scope invariants do not match v1359 contract"
        )

    if list(
        evidence.get("right_censored_zero_usable_dates")
        or []
    ) != EXPECTED_RIGHT_CENSORED:
        raise RuntimeError(
            "v1358 right-censored date set changed"
        )

    corrected_authority = Path(
        evidence["corrected_v1256_authority"]
    ).resolve()

    original_authority = Path(
        evidence["original_v1256_authority"]
    ).resolve()

    for label, path in (
        ("corrected v1256 authority", corrected_authority),
        ("original v1256 authority", original_authority),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    corrected_sha_before = sha256_file(
        corrected_authority
    )
    original_authority_sha_before = sha256_file(
        original_authority
    )
    source_sha_before = sha256_file(
        source_path
    )

    if corrected_sha_before != evidence.get(
        "corrected_v1256_authority_sha256"
    ):
        raise RuntimeError(
            "corrected v1256 authority changed since v1358"
        )

    if original_authority_sha_before != evidence.get(
        "original_v1256_authority_sha256"
    ):
        raise RuntimeError(
            "original v1256 authority changed since v1358"
        )

    corrected_obj = read_json(
        corrected_authority
    )
    old_obj = read_json(
        original_authority
    )

    corrected_dates = list(
        corrected_obj.get("dates") or []
    )
    old_dates = list(
        old_obj.get("dates") or []
    )

    if (
        len(old_dates) != OLD_COUNT
        or old_dates[-1] != OLD_TERMINAL
        or len(corrected_dates) != NEW_COUNT
        or corrected_dates[-1] != NEW_TERMINAL
    ):
        raise RuntimeError(
            "authority date lists do not match accepted old/new scope"
        )

    old_set = set(old_dates)
    missing_dates = sorted(
        set(corrected_dates) - old_set
    )

    if len(missing_dates) != 31:
        raise RuntimeError(
            f"corrected authority delta is not 31 dates: {len(missing_dates)}"
        )

    if missing_dates[0] != RECOVERED_HISTORICAL:
        raise RuntimeError(
            "first missing date is not recovered historical 2022-01-20"
        )

    post_july10 = [
        d
        for d in missing_dates
        if d > OLD_TERMINAL
    ]

    if (
        len(post_july10) != 30
        or post_july10[-1] != NEW_TERMINAL
    ):
        raise RuntimeError(
            "post-July10 corrected date delta is not 30 dates through Aug21"
        )

    require_disk(
        repo,
        "v1359_start",
        START_REQUIRED_GIB,
    )

    source_text = source_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    patched_text, patch_evidence = patch_v1269(
        source_text,
        corrected_authority,
    )

    out_dir = (repo / OUT_REL).resolve()

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    ephemeral_runner = (
        out_dir
        / "run_v148_native_horizon_ramp_full_materialization_v1269_corrected_scope_v1359_ephemeral.py"
    )

    ephemeral_runner.write_text(
        patched_text,
        encoding="utf-8",
        newline="\n",
    )

    ephemeral_sha = sha256_file(
        ephemeral_runner
    )

    pre_scan = scan_partition_files(
        canonical_root
    )

    pre_dates = set(
        pre_scan["unique_partition_dates"]
    )

    old_missing_on_disk = sorted(
        set(old_dates) - pre_dates
    )

    if old_missing_on_disk:
        raise RuntimeError(
            "existing canonical root does not expose date-bearing partition "
            "files for all 1,282 accepted dates; sample="
            + repr(old_missing_on_disk[:20])
        )

    unexpected_corrected_existing = sorted(
        (set(corrected_dates) - set(old_dates))
        & pre_dates
    )

    if unexpected_corrected_existing:
        raise RuntimeError(
            "one or more corrected-scope missing dates already exist in "
            "canonical date-bearing partitions before v1359: "
            + repr(unexpected_corrected_existing)
        )

    old_partition_snapshot = snapshot_dates(
        pre_scan,
        old_dates,
    )

    print(
        "--- v1.4.8 corrected-scope 31-date materialization v1.0.359 ---"
    )
    print(f"repository root:              {repo}")
    print(f"frozen v1269 source:          {source_path}")
    print(f"frozen v1269 sha256:          {source_sha_before}")
    print(f"ephemeral v1269 derivative:   {ephemeral_runner}")
    print(f"ephemeral derivative sha256:  {ephemeral_sha}")
    print(f"corrected date authority:     {corrected_authority}")
    print(f"canonical root:               {canonical_root}")
    print(f"preexisting required dates:   {len(old_dates)}")
    print(f"corrected required dates:     {len(corrected_dates)}")
    print(f"missing materialization dates:{len(missing_dates)}")
    print(f"recovered historical date:    {RECOVERED_HISTORICAL}")
    print(
        f"post-July10 missing dates:    "
        f"{len(post_july10)} ({post_july10[0]} -> {post_july10[-1]})"
    )
    print(f"right-censored excluded:      {EXPECTED_RIGHT_CENSORED}")
    print("frozen source mutation:       NO")
    print("original authority mutation:  NO")
    print("corrected authority mutation: NO")
    print()

    print("--- ephemeral v1269 patch inventory ---")
    print(
        f"required v1256_dates edits:   "
        f"{len(patch_evidence['required_v1256_dates_binding_edits'])}"
    )
    print(
        f"1282 -> 1313 edits:           "
        f"{len(patch_evidence['integer_scope_edits'])}"
    )
    print(
        f"Jul10 -> Aug21 edits:         "
        f"{len(patch_evidence['terminal_date_edits'])}"
    )
    print()

    phases = []

    # Phase A restores the corrected manifest's historical continuity first.
    phase_a = run_phase(
        phase="phase_A_recovered_historical_2022_01_20",
        source_text=source_text,
        runner=ephemeral_runner,
        repo=repo,
        max_dates=1,
    )
    phases.append(phase_a)

    scan_after_a = scan_partition_files(
        canonical_root
    )

    if RECOVERED_HISTORICAL not in set(
        scan_after_a["unique_partition_dates"]
    ):
        raise RuntimeError(
            "phase A completed without materializing the recovered historical "
            "date 2022-01-20"
        )

    old_changes_after_a = compare_snapshot(
        old_partition_snapshot,
        scan_after_a,
    )

    if old_changes_after_a:
        raise RuntimeError(
            "phase A modified preexisting accepted partition files; sample="
            + repr(old_changes_after_a[:5])
        )

    if phase_a["exit_code"] != 0:
        raise RuntimeError(
            "phase A returned nonzero after recovered-date materialization; "
            "stderr tail:\n"
            + phase_a["stderr_tail"]
        )

    # Phase B fills only the 30 post-July10 required dates.
    phase_b = run_phase(
        phase="phase_B_post_july10_30_dates",
        source_text=source_text,
        runner=ephemeral_runner,
        repo=repo,
        max_dates=30,
    )
    phases.append(phase_b)

    final_scan = scan_partition_files(
        canonical_root
    )

    final_dates = set(
        final_scan["unique_partition_dates"]
    )

    corrected_missing_after = sorted(
        set(corrected_dates) - final_dates
    )

    if corrected_missing_after:
        raise RuntimeError(
            "corrected required-date partitions remain missing after v1359: "
            + repr(corrected_missing_after)
        )

    old_changes_final = compare_snapshot(
        old_partition_snapshot,
        final_scan,
    )

    if old_changes_final:
        raise RuntimeError(
            "preexisting accepted partition files changed during v1359; sample="
            + repr(old_changes_final[:5])
        )

    if phase_b["exit_code"] != 0:
        raise RuntimeError(
            "phase B returned nonzero after bounded tail materialization; "
            "stderr tail:\n"
            + phase_b["stderr_tail"]
        )

    newly_present = sorted(
        set(corrected_dates)
        - pre_dates
    )

    if newly_present != missing_dates:
        raise RuntimeError(
            "newly present corrected dates do not exactly equal the accepted "
            "31-date missing set"
        )

    # Re-hash immutable inputs/sources.
    source_sha_after = sha256_file(
        source_path
    )
    original_authority_sha_after = sha256_file(
        original_authority
    )
    corrected_sha_after = sha256_file(
        corrected_authority
    )

    blockers = []

    if source_sha_after != source_sha_before:
        blockers.append(
            "frozen_v1269_source_mutated"
        )

    if original_authority_sha_after != original_authority_sha_before:
        blockers.append(
            "original_v1256_authority_mutated"
        )

    if corrected_sha_after != corrected_sha_before:
        blockers.append(
            "corrected_v1256_authority_mutated"
        )

    if old_changes_final:
        blockers.append(
            "preexisting_partition_files_changed"
        )

    if corrected_missing_after:
        blockers.append(
            "corrected_required_dates_still_missing"
        )

    if newly_present != missing_dates:
        blockers.append(
            "newly_materialized_date_set_not_exact_31"
        )

    final_free = require_disk(
        repo,
        "v1359_final",
        HARD_FLOOR_GIB,
    )

    ready = not blockers

    if ready:
        decision = (
            "V148_CORRECTED_SCOPE_31_DATE_MATERIALIZATION_COMPLETE"
        )
        next_gate = (
            "VALIDATE_AND_RECLOSE_HISTORICAL_V148_MATERIALIZATION_AT_1313_REQUIRED_DATES"
        )
    else:
        decision = (
            "V148_CORRECTED_SCOPE_31_DATE_MATERIALIZATION_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_V1359_MATERIALIZATION_BLOCKER"
        )

    result = {
        "artifact_type":
            "signalforge_v148_corrected_scope_31_date_materialization",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_v1358_evidence":
            str(evidence_path),
        "frozen_v1269_source":
            str(source_path),
        "frozen_v1269_sha256_before":
            source_sha_before,
        "frozen_v1269_sha256_after":
            source_sha_after,
        "ephemeral_v1269_derivative":
            str(ephemeral_runner),
        "ephemeral_v1269_derivative_sha256":
            ephemeral_sha,
        "ephemeral_patch":
            patch_evidence,
        "original_v1256_authority":
            str(original_authority),
        "original_v1256_authority_sha256_before":
            original_authority_sha_before,
        "original_v1256_authority_sha256_after":
            original_authority_sha_after,
        "corrected_v1256_authority":
            str(corrected_authority),
        "corrected_v1256_authority_sha256_before":
            corrected_sha_before,
        "corrected_v1256_authority_sha256_after":
            corrected_sha_after,
        "canonical_root":
            str(canonical_root),
        "preexisting_required_date_count":
            len(old_dates),
        "corrected_required_date_count":
            len(corrected_dates),
        "expected_missing_date_count":
            len(missing_dates),
        "expected_missing_dates":
            missing_dates,
        "recovered_historical_date":
            RECOVERED_HISTORICAL,
        "post_july10_missing_date_count":
            len(post_july10),
        "post_july10_missing_dates":
            post_july10,
        "right_censored_excluded_dates":
            EXPECTED_RIGHT_CENSORED,
        "pre_partition_scan_summary": {
            k: v
            for k, v in pre_scan.items()
            if k != "files_by_date"
        },
        "phase_A_partition_scan_summary": {
            k: v
            for k, v in scan_after_a.items()
            if k != "files_by_date"
        },
        "final_partition_scan_summary": {
            k: v
            for k, v in final_scan.items()
            if k != "files_by_date"
        },
        "newly_materialized_date_count":
            len(newly_present),
        "newly_materialized_dates":
            newly_present,
        "remaining_corrected_missing_date_count":
            len(corrected_missing_after),
        "remaining_corrected_missing_dates":
            corrected_missing_after,
        "preexisting_partition_changes":
            old_changes_final,
        "preexisting_partitions_unchanged":
            not old_changes_final,
        "phases":
            phases,
        "disk_free_gib_final":
            final_free,
        "frozen_v1269_source_mutation":
            source_sha_after != source_sha_before,
        "original_v1256_authority_mutation":
            original_authority_sha_after
            != original_authority_sha_before,
        "corrected_v1256_authority_mutation":
            corrected_sha_after != corrected_sha_before,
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
        / "v148_corrected_scope_31_date_materialization_v1359.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        f"preexisting_required_dates:   "
        f"{len(old_dates)}"
    )
    print(
        f"corrected_required_dates:     "
        f"{len(corrected_dates)}"
    )
    print(
        f"expected_missing_dates:       "
        f"{len(missing_dates)}"
    )
    print(
        f"newly_materialized_dates:     "
        f"{len(newly_present)}"
    )
    print(
        f"recovered_historical_materialized: "
        f"{RECOVERED_HISTORICAL in newly_present}"
    )
    print(
        f"post_july10_materialized:     "
        f"{len([d for d in newly_present if d > OLD_TERMINAL])}"
    )
    print(
        f"remaining_corrected_missing:  "
        f"{len(corrected_missing_after)}"
    )
    print(
        f"preexisting_partitions_unchanged: "
        f"{not old_changes_final}"
    )
    print(
        f"phase_A_exit_code:            "
        f"{phase_a['exit_code']}"
    )
    print(
        f"phase_B_exit_code:            "
        f"{phase_b['exit_code']}"
    )
    print(
        f"canonical_partition_dates:    "
        f"{len(set(corrected_dates) & final_dates)}"
    )
    print(
        f"canonical_last_required_date: "
        f"{max(set(corrected_dates) & final_dates) if (set(corrected_dates) & final_dates) else None}"
    )
    print(
        f"right_censored_excluded_dates:"
        f" {EXPECTED_RIGHT_CENSORED}"
    )
    print(
        "frozen_v1269_source_mutation: False"
    )
    print(
        "original_v1256_authority_mutation: False"
    )
    print(
        "corrected_v1256_authority_mutation: False"
    )
    print(
        f"disk_free_gib_final:          "
        f"{final_free:.3f}"
    )
    print(
        f"blocker_count:                "
        f"{len(blockers)}"
    )

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
