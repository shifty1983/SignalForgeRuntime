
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

VERSION = "1.0.361"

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
    "04_v148_corrected_scope_materialization_exact_literal_binding_v1361"
)

EXPECTED_V1269_SHA256 = (
    "7b78a39cff87fddc159a4fb560bc866be6317d5aa57e9c0e41abca1d03aef29f"
)

OLD_COUNT = 1282
NEW_COUNT = 1313

OLD_TERMINAL = "2026-07-10"
NEW_TERMINAL = "2026-08-21"

CONTROL_LITERAL_LINE = 90
SCOPE_LITERAL_LINE = 1194

RECOVERED_HISTORICAL = "2022-01-20"

RIGHT_CENSORED = [
    "2026-08-24",
    "2026-08-25",
    "2026-08-26",
    "2026-08-27",
]

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0
START_REQUIRED_GIB = 75.0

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
    return shutil.disk_usage(path).free / (1024 ** 3)


def require_disk(
    path: Path,
    phase: str,
    threshold: float,
) -> float:
    free = free_gib(path)

    print(
        json.dumps(
            {
                "phase": phase,
                "disk_free_gib": round(free, 3),
                "hard_floor_gib": HARD_FLOOR_GIB,
                "reserve_gib": RESERVE_GIB,
                "required_free_gib": threshold,
            },
            sort_keys=True,
        )
    )

    if free < threshold:
        raise RuntimeError(
            f"{phase}: free disk {free:.3f} GiB below "
            f"{threshold:.3f} GiB"
        )

    return free


def line_offsets(text: str) -> list[int]:
    starts = [0]

    for idx, ch in enumerate(text):
        if ch == "\n":
            starts.append(idx + 1)

    return starts


def node_span(
    node: ast.AST,
    starts: list[int],
) -> tuple[int, int]:
    return (
        starts[node.lineno - 1] + node.col_offset,
        starts[node.end_lineno - 1] + node.end_col_offset,
    )


def source_line(
    text: str,
    line: int,
) -> str:
    lines = text.splitlines()

    if line < 1 or line > len(lines):
        return ""

    return lines[line - 1]


def source_context(
    text: str,
    line: int,
    radius: int = 5,
) -> list[dict[str, Any]]:
    lines = text.splitlines()
    start = max(1, line - radius)
    end = min(len(lines), line + radius)

    return [
        {
            "line": idx,
            "text": lines[idx - 1],
        }
        for idx in range(start, end + 1)
    ]


def patch_source(
    source: str,
    corrected_authority: Path,
) -> tuple[str, dict[str, Any]]:
    tree = ast.parse(source)
    starts = line_offsets(source)
    edits = []

    # Corrected authority binding.
    authority_matches = []

    for node in ast.walk(tree):
        if not isinstance(
            node,
            (ast.Assign, ast.AnnAssign),
        ):
            continue

        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        else:
            targets = [node.target]
            value = node.value

        if not any(
            isinstance(target, ast.Name)
            and target.id == "required"
            for target in targets
        ):
            continue

        if not isinstance(value, ast.Dict):
            continue

        for key_node, value_node in zip(
            value.keys,
            value.values,
        ):
            if (
                isinstance(key_node, ast.Constant)
                and key_node.value == "v1256_dates"
            ):
                start, end = node_span(
                    value_node,
                    starts,
                )

                authority_matches.append(
                    {
                        "kind":
                            "corrected_v1256_dates_binding",
                        "line":
                            int(value_node.lineno),
                        "start":
                            start,
                        "end":
                            end,
                        "old":
                            source[start:end],
                        "new":
                            f"Path({str(corrected_authority)!r})",
                    }
                )

    if len(authority_matches) != 1:
        raise RuntimeError(
            "expected exactly one required['v1256_dates'] binding; "
            f"found {len(authority_matches)}"
        )

    edits.extend(
        authority_matches
    )

    # Both old count constants were previously proven to be current-scope
    # count guards.
    count_matches = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool)
            and node.value == OLD_COUNT
        ):
            start, end = node_span(
                node,
                starts,
            )

            count_matches.append(
                {
                    "kind": "scope_count",
                    "line": int(node.lineno),
                    "start": start,
                    "end": end,
                    "old": source[start:end],
                    "new": str(NEW_COUNT),
                }
            )

    if len(count_matches) != 2:
        raise RuntimeError(
            f"expected exactly two {OLD_COUNT} constants; "
            f"found {len(count_matches)}"
        )

    edits.extend(
        count_matches
    )

    # Bind the two July-10 literals by exact frozen-source line number.
    july_matches = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == OLD_TERMINAL
        ):
            start, end = node_span(
                node,
                starts,
            )

            july_matches.append(
                {
                    "line": int(node.lineno),
                    "start": start,
                    "end": end,
                    "old": source[start:end],
                    "source_line":
                        source_line(
                            source,
                            int(node.lineno),
                        ),
                    "context":
                        source_context(
                            source,
                            int(node.lineno),
                            radius=5,
                        ),
                }
            )

    july_matches.sort(
        key=lambda rec: rec["line"]
    )

    actual_lines = [
        rec["line"]
        for rec in july_matches
    ]

    expected_lines = [
        CONTROL_LITERAL_LINE,
        SCOPE_LITERAL_LINE,
    ]

    if actual_lines != expected_lines:
        raise RuntimeError(
            "frozen v1269 July-10 literal lines drifted. "
            f"expected={expected_lines} actual={actual_lines}"
        )

    control = july_matches[0]
    scope = july_matches[1]

    if control["line"] != CONTROL_LITERAL_LINE:
        raise RuntimeError(
            "accepted-control literal is not on bound line 90"
        )

    if scope["line"] != SCOPE_LITERAL_LINE:
        raise RuntimeError(
            "scope-terminal literal is not on bound line 1194"
        )

    quote = scope["old"][0]

    if (
        quote not in ("'", '"')
        or scope["old"][-1] != quote
    ):
        raise RuntimeError(
            f"unsupported scope literal: {scope['old']!r}"
        )

    scope_edit = {
        "kind":
            "scope_terminal_only",
        "line":
            scope["line"],
        "start":
            scope["start"],
        "end":
            scope["end"],
        "old":
            scope["old"],
        "new":
            quote + NEW_TERMINAL + quote,
    }

    edits.append(
        scope_edit
    )

    ordered = sorted(
        edits,
        key=lambda rec: rec["start"],
    )

    for left, right in zip(
        ordered,
        ordered[1:],
    ):
        if left["end"] > right["start"]:
            raise RuntimeError(
                "ephemeral patch edits overlap"
            )

    patched = source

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

    compile(
        patched,
        "run_v148_native_horizon_ramp_full_materialization_v1269_v1361_ephemeral.py",
        "exec",
    )

    post_tree = ast.parse(
        patched
    )

    remaining_july10 = sorted(
        int(node.lineno)
        for node in ast.walk(post_tree)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == OLD_TERMINAL
        )
    )

    aug21_lines = sorted(
        int(node.lineno)
        for node in ast.walk(post_tree)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == NEW_TERMINAL
        )
    )

    remaining_1282 = sum(
        1
        for node in ast.walk(post_tree)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool)
            and node.value == OLD_COUNT
        )
    )

    count_1313 = sum(
        1
        for node in ast.walk(post_tree)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool)
            and node.value == NEW_COUNT
        )
    )

    if remaining_july10 != [
        CONTROL_LITERAL_LINE
    ]:
        raise RuntimeError(
            "post-patch accepted-control anchor not uniquely preserved "
            f"at line {CONTROL_LITERAL_LINE}: {remaining_july10}"
        )

    if aug21_lines != [
        SCOPE_LITERAL_LINE
    ]:
        raise RuntimeError(
            "post-patch scope terminal not uniquely bound "
            f"at line {SCOPE_LITERAL_LINE}: {aug21_lines}"
        )

    if remaining_1282 != 0:
        raise RuntimeError(
            "old 1282 scope constants remain after patch"
        )

    return patched, {
        "frozen_source_sha256":
            EXPECTED_V1269_SHA256,
        "authority_binding_edit":
            authority_matches[0],
        "scope_count_edits":
            count_matches,
        "control_anchor": {
            "line":
                control["line"],
            "literal":
                OLD_TERMINAL,
            "action":
                "PRESERVED",
            "source_line":
                control["source_line"],
            "context":
                control["context"],
        },
        "scope_terminal": {
            "line":
                scope["line"],
            "old":
                OLD_TERMINAL,
            "new":
                NEW_TERMINAL,
            "action":
                "PATCHED",
            "source_line":
                scope["source_line"],
            "context":
                scope["context"],
        },
        "post_patch_remaining_july10_lines":
            remaining_july10,
        "post_patch_aug21_lines":
            aug21_lines,
        "post_patch_remaining_1282_count":
            remaining_1282,
        "post_patch_1313_literal_count":
            count_1313,
    }


def extract_date_from_path(
    path: Path,
) -> str | None:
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


def scan_partition_files(
    root: Path,
) -> dict[str, Any]:
    by_date: dict[
        str,
        list[dict[str, Any]],
    ] = {}

    total_file_count = 0

    for path in root.rglob("*"):
        if not path.is_file():
            continue

        total_file_count += 1

        rel = path.relative_to(root)
        date = extract_date_from_path(rel)

        if date is None:
            continue

        stat = path.stat()

        by_date.setdefault(
            date,
            [],
        ).append(
            {
                "relative_path":
                    str(rel),
                "bytes":
                    int(stat.st_size),
                "mtime_ns":
                    int(stat.st_mtime_ns),
            }
        )

    for date in by_date:
        by_date[date].sort(
            key=lambda rec:
                rec["relative_path"]
        )

    return {
        "root":
            str(root),
        "total_file_count":
            total_file_count,
        "unique_partition_dates":
            sorted(by_date),
        "unique_partition_date_count":
            len(by_date),
        "files_by_date":
            by_date,
    }


def snapshot_dates(
    scan: dict[str, Any],
    dates: list[str],
) -> dict[str, list[dict[str, Any]]]:
    by_date = scan["files_by_date"]

    return {
        date:
            list(
                by_date.get(date)
                or []
            )
        for date in dates
    }


def compare_snapshot(
    before: dict[
        str,
        list[dict[str, Any]],
    ],
    after: dict[str, Any],
) -> list[dict[str, Any]]:
    changes = []
    by_date = after["files_by_date"]

    for date, expected in before.items():
        actual = list(
            by_date.get(date)
            or []
        )

        if actual != expected:
            changes.append(
                {
                    "date":
                        date,
                    "before":
                        expected,
                    "after":
                        actual,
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
            "v1269 source no longer exposes --max-dates"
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
        cmd.extend(
            [
                "--repo",
                str(repo),
            ]
        )

    cmd.extend(
        [
            "--max-dates",
            str(max_dates),
        ]
    )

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
    print(
        "command: "
        + " ".join(cmd)
    )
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
        "phase":
            phase,
        "command":
            cmd,
        "exit_code":
            int(
                completed.returncode
            ),
        "stdout_tail":
            "\n".join(
                completed.stdout
                .splitlines()[-300:]
            ),
        "stderr_tail":
            "\n".join(
                completed.stderr
                .splitlines()[-300:]
            ),
        "free_gib_after":
            free_after,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--repo",
        required=True,
    )
    args = ap.parse_args()

    repo = Path(
        args.repo
    ).resolve()

    e1358_path = (
        repo / V1358_REL
    ).resolve()

    source_path = (
        repo / V1269_REL
    ).resolve()

    canonical_root = (
        repo / CANONICAL_ROOT_REL
    ).resolve()

    for label, path in (
        ("v1358 evidence", e1358_path),
        ("frozen v1269 source", source_path),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    if not canonical_root.is_dir():
        raise RuntimeError(
            f"canonical root missing: {canonical_root}"
        )

    e1358 = read_json(
        e1358_path
    )

    if (
        e1358.get("decision")
        != "CORRECTED_CURRENT_SCOPE_V1256_DATE_AUTHORITY_1313_READY"
    ):
        raise RuntimeError(
            "v1358 does not authorize corrected-scope replay"
        )

    corrected_authority = Path(
        e1358[
            "corrected_v1256_authority"
        ]
    ).resolve()

    original_authority = Path(
        e1358[
            "original_v1256_authority"
        ]
    ).resolve()

    for label, path in (
        ("corrected authority", corrected_authority),
        ("original authority", original_authority),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    source_sha_before = sha256_file(
        source_path
    )

    if (
        source_sha_before
        != EXPECTED_V1269_SHA256
    ):
        raise RuntimeError(
            "frozen v1269 source SHA drifted. "
            f"expected={EXPECTED_V1269_SHA256} "
            f"actual={source_sha_before}"
        )

    corrected_sha_before = sha256_file(
        corrected_authority
    )
    original_sha_before = sha256_file(
        original_authority
    )

    if (
        corrected_sha_before
        != e1358.get(
            "corrected_v1256_authority_sha256"
        )
    ):
        raise RuntimeError(
            "corrected authority changed since v1358"
        )

    if (
        original_sha_before
        != e1358.get(
            "original_v1256_authority_sha256"
        )
    ):
        raise RuntimeError(
            "original authority changed since v1358"
        )

    corrected = read_json(
        corrected_authority
    )
    original = read_json(
        original_authority
    )

    corrected_dates = list(
        corrected.get("dates") or []
    )
    old_dates = list(
        original.get("dates") or []
    )

    if (
        len(old_dates) != OLD_COUNT
        or old_dates[-1] != OLD_TERMINAL
        or len(corrected_dates) != NEW_COUNT
        or corrected_dates[-1] != NEW_TERMINAL
    ):
        raise RuntimeError(
            "old/corrected authority shape changed"
        )

    missing_dates = sorted(
        set(corrected_dates)
        - set(old_dates)
    )

    if len(missing_dates) != 31:
        raise RuntimeError(
            f"expected 31 corrected additions; found {len(missing_dates)}"
        )

    if missing_dates[0] != RECOVERED_HISTORICAL:
        raise RuntimeError(
            "first corrected missing date is not 2022-01-20"
        )

    post_july10 = [
        date
        for date in missing_dates
        if date > OLD_TERMINAL
    ]

    if (
        len(post_july10) != 30
        or post_july10[-1] != NEW_TERMINAL
    ):
        raise RuntimeError(
            "corrected post-July10 suffix changed"
        )

    require_disk(
        repo,
        "v1361_start",
        START_REQUIRED_GIB,
    )

    source_text = source_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    patched_text, patch_evidence = patch_source(
        source_text,
        corrected_authority,
    )

    out_dir = (
        repo / OUT_REL
    ).resolve()

    if out_dir.exists():
        shutil.rmtree(
            out_dir
        )

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    runner = (
        out_dir
        / "run_v148_native_horizon_ramp_full_materialization_v1269_exact_literal_bound_v1361_ephemeral.py"
    )

    runner.write_text(
        patched_text,
        encoding="utf-8",
        newline="\n",
    )

    runner_sha = sha256_file(
        runner
    )

    pre_scan = scan_partition_files(
        canonical_root
    )

    pre_dates = set(
        pre_scan[
            "unique_partition_dates"
        ]
    )

    missing_old = sorted(
        set(old_dates)
        - pre_dates
    )

    if missing_old:
        raise RuntimeError(
            "canonical root lacks old accepted partition dates; sample="
            + repr(
                missing_old[:20]
            )
        )

    already_present = sorted(
        set(missing_dates)
        & pre_dates
    )

    if already_present:
        raise RuntimeError(
            "one or more corrected additions already exist before v1361: "
            + repr(
                already_present
            )
        )

    old_snapshot = snapshot_dates(
        pre_scan,
        old_dates,
    )

    print(
        "--- v1.4.8 corrected-scope exact-literal materialization v1.0.361 ---"
    )
    print(
        f"repository root:              {repo}"
    )
    print(
        f"frozen v1269 source:          {source_path}"
    )
    print(
        f"frozen v1269 sha256:          {source_sha_before}"
    )
    print(
        f"ephemeral runner:             {runner}"
    )
    print(
        f"ephemeral runner sha256:      {runner_sha}"
    )
    print(
        f"corrected authority:          {corrected_authority}"
    )
    print(
        f"canonical root:               {canonical_root}"
    )
    print(
        f"expected missing dates:       {len(missing_dates)}"
    )
    print(
        f"preserved control line:       {CONTROL_LITERAL_LINE}"
    )
    print(
        f"patched scope line:           {SCOPE_LITERAL_LINE}"
    )
    print(
        "frozen source mutation:       NO"
    )
    print(
        "authority mutation:           NO"
    )
    print()

    print(
        "--- bound frozen literal contexts ---"
    )

    print(
        f"CONTROL line {CONTROL_LITERAL_LINE}: "
        f"{source_line(source_text, CONTROL_LITERAL_LINE)}"
    )

    print(
        f"SCOPE   line {SCOPE_LITERAL_LINE}: "
        f"{source_line(source_text, SCOPE_LITERAL_LINE)}"
    )

    print()

    phase_a = run_phase(
        phase=
            "phase_A_recovered_historical_2022_01_20",
        source_text=
            source_text,
        runner=
            runner,
        repo=
            repo,
        max_dates=
            1,
    )

    scan_a = scan_partition_files(
        canonical_root
    )

    recovered_present = (
        RECOVERED_HISTORICAL
        in set(
            scan_a[
                "unique_partition_dates"
            ]
        )
    )

    if not recovered_present:
        raise RuntimeError(
            "phase A did not materialize recovered historical date. "
            "stderr tail:\n"
            + phase_a[
                "stderr_tail"
            ]
        )

    changes_a = compare_snapshot(
        old_snapshot,
        scan_a,
    )

    if changes_a:
        raise RuntimeError(
            "phase A changed old accepted partition files; sample="
            + repr(
                changes_a[:5]
            )
        )

    if phase_a["exit_code"] != 0:
        raise RuntimeError(
            "phase A returned nonzero after materialization; stderr tail:\n"
            + phase_a[
                "stderr_tail"
            ]
        )

    phase_b = run_phase(
        phase=
            "phase_B_post_july10_30_dates",
        source_text=
            source_text,
        runner=
            runner,
        repo=
            repo,
        max_dates=
            30,
    )

    final_scan = scan_partition_files(
        canonical_root
    )

    final_dates = set(
        final_scan[
            "unique_partition_dates"
        ]
    )

    corrected_missing = sorted(
        set(corrected_dates)
        - final_dates
    )

    newly_present = sorted(
        set(missing_dates)
        & final_dates
    )

    final_old_changes = compare_snapshot(
        old_snapshot,
        final_scan,
    )

    if corrected_missing:
        raise RuntimeError(
            "corrected required dates remain missing after v1361: "
            + repr(
                corrected_missing
            )
        )

    if newly_present != missing_dates:
        raise RuntimeError(
            "newly materialized dates are not exactly the accepted 31"
        )

    if final_old_changes:
        raise RuntimeError(
            "old accepted partition files changed; sample="
            + repr(
                final_old_changes[:5]
            )
        )

    if phase_b["exit_code"] != 0:
        raise RuntimeError(
            "phase B returned nonzero after materialization; stderr tail:\n"
            + phase_b[
                "stderr_tail"
            ]
        )

    source_sha_after = sha256_file(
        source_path
    )
    corrected_sha_after = sha256_file(
        corrected_authority
    )
    original_sha_after = sha256_file(
        original_authority
    )

    blockers = []

    if source_sha_after != source_sha_before:
        blockers.append(
            "frozen_v1269_source_mutated"
        )

    if corrected_sha_after != corrected_sha_before:
        blockers.append(
            "corrected_authority_mutated"
        )

    if original_sha_after != original_sha_before:
        blockers.append(
            "original_authority_mutated"
        )

    if final_old_changes:
        blockers.append(
            "old_partition_files_changed"
        )

    if corrected_missing:
        blockers.append(
            "corrected_required_dates_missing"
        )

    final_free = require_disk(
        repo,
        "v1361_final",
        HARD_FLOOR_GIB,
    )

    ready = not blockers

    if ready:
        decision = (
            "V148_CORRECTED_SCOPE_31_DATE_MATERIALIZATION_COMPLETE_EXACT_LITERAL_BINDING"
        )
        next_gate = (
            "VALIDATE_AND_RECLOSE_HISTORICAL_V148_MATERIALIZATION_AT_1313_REQUIRED_DATES"
        )
    else:
        decision = (
            "V148_CORRECTED_SCOPE_EXACT_LITERAL_MATERIALIZATION_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_V1361_BLOCKER"
        )

    result = {
        "artifact_type":
            "signalforge_v148_corrected_scope_materialization_exact_literal_binding",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            decision,
        "source_v1358_evidence":
            str(e1358_path),
        "frozen_v1269_source":
            str(source_path),
        "frozen_v1269_sha256":
            source_sha_before,
        "ephemeral_runner":
            str(runner),
        "ephemeral_runner_sha256":
            runner_sha,
        "patch_evidence":
            patch_evidence,
        "expected_missing_date_count":
            len(missing_dates),
        "expected_missing_dates":
            missing_dates,
        "newly_materialized_date_count":
            len(newly_present),
        "newly_materialized_dates":
            newly_present,
        "remaining_corrected_missing_count":
            len(corrected_missing),
        "remaining_corrected_missing_dates":
            corrected_missing,
        "recovered_historical_materialized":
            RECOVERED_HISTORICAL
            in newly_present,
        "post_july10_materialized_count":
            len(
                [
                    d
                    for d in newly_present
                    if d > OLD_TERMINAL
                ]
            ),
        "old_partition_changes":
            final_old_changes,
        "preexisting_partitions_unchanged":
            not final_old_changes,
        "right_censored_excluded_dates":
            RIGHT_CENSORED,
        "canonical_required_dates_present":
            len(
                set(corrected_dates)
                & final_dates
            ),
        "canonical_last_required_date":
            max(
                set(corrected_dates)
                & final_dates
            ),
        "phase_A":
            phase_a,
        "phase_B":
            phase_b,
        "disk_free_gib_final":
            final_free,
        "frozen_v1269_source_mutation":
            source_sha_after
            != source_sha_before,
        "authority_mutation":
            (
                corrected_sha_after
                != corrected_sha_before
                or original_sha_after
                != original_sha_before
            ),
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
        / "v148_corrected_scope_materialization_exact_literal_binding_v1361.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     {ready}"
    )
    print(
        f"decision:                     {decision}"
    )
    print(
        f"preserved_control_anchor_line: {CONTROL_LITERAL_LINE}"
    )
    print(
        f"patched_scope_terminal_line:  {SCOPE_LITERAL_LINE}"
    )
    print(
        f"expected_missing_dates:       {len(missing_dates)}"
    )
    print(
        f"newly_materialized_dates:     {len(newly_present)}"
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
        f"{len(corrected_missing)}"
    )
    print(
        f"preexisting_partitions_unchanged: "
        f"{not final_old_changes}"
    )
    print(
        f"canonical_required_dates_present: "
        f"{len(set(corrected_dates) & final_dates)}"
    )
    print(
        f"canonical_last_required_date: "
        f"{max(set(corrected_dates) & final_dates)}"
    )
    print(
        f"right_censored_excluded_dates: "
        f"{RIGHT_CENSORED}"
    )
    print(
        "frozen_v1269_source_mutation: False"
    )
    print(
        "authority_mutation:           False"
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
        print(
            f"  BLOCKER: {blocker}"
        )

    print(
        f"next_gate:                    {next_gate}"
    )
    print(
        f"evidence:                     {result_path}"
    )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
