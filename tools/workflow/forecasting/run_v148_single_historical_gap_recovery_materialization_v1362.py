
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

VERSION = "1.0.362"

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
    "04_v148_single_historical_gap_recovery_materialization_v1362"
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
EXPECTED_LATER_PARTITION = "2022-01-21"

RIGHT_CENSORED = [
    "2026-08-24",
    "2026-08-25",
    "2026-08-26",
    "2026-08-27",
]

PREFIX_ERROR_TEXT = (
    "existing partitions are not a contiguous target-date prefix"
)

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
            f"{phase}: free disk {free:.3f} GiB below {threshold:.3f} GiB"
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


def patch_current_scope(
    source: str,
    corrected_authority: Path,
) -> tuple[str, dict[str, Any]]:
    """
    Same exact frozen-source binding proven in v1361:
      line 90 July10 preserved as accepted control anchor
      line 1194 July10 patched to Aug21
      two 1282 counts patched to 1313
      required['v1256_dates'] patched to v1358 authority
    """
    tree = ast.parse(source)
    starts = line_offsets(source)
    edits = []

    authority_matches = []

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
            isinstance(target, ast.Name)
            and target.id == "required"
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
                authority_matches.append(
                    {
                        "kind": "corrected_v1256_dates_binding",
                        "line": int(value_node.lineno),
                        "start": start,
                        "end": end,
                        "old": source[start:end],
                        "new": f"Path({str(corrected_authority)!r})",
                    }
                )

    if len(authority_matches) != 1:
        raise RuntimeError(
            "expected exactly one required['v1256_dates'] binding; "
            f"found {len(authority_matches)}"
        )

    edits.extend(authority_matches)

    count_matches = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool)
            and node.value == OLD_COUNT
        ):
            start, end = node_span(node, starts)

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

    edits.extend(count_matches)

    july_matches = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == OLD_TERMINAL
        ):
            start, end = node_span(node, starts)
            july_matches.append(
                {
                    "line": int(node.lineno),
                    "start": start,
                    "end": end,
                    "old": source[start:end],
                    "source_line": source_line(
                        source,
                        int(node.lineno),
                    ),
                }
            )

    july_matches.sort(key=lambda rec: rec["line"])

    expected_lines = [
        CONTROL_LITERAL_LINE,
        SCOPE_LITERAL_LINE,
    ]

    actual_lines = [
        rec["line"]
        for rec in july_matches
    ]

    if actual_lines != expected_lines:
        raise RuntimeError(
            "frozen v1269 July10 literal lines drifted: "
            f"expected={expected_lines} actual={actual_lines}"
        )

    control = july_matches[0]
    scope = july_matches[1]

    quote = scope["old"][0]

    if quote not in ("'", '"') or scope["old"][-1] != quote:
        raise RuntimeError(
            f"unsupported scope literal spelling: {scope['old']!r}"
        )

    edits.append(
        {
            "kind": "scope_terminal_only",
            "line": scope["line"],
            "start": scope["start"],
            "end": scope["end"],
            "old": scope["old"],
            "new": quote + NEW_TERMINAL + quote,
        }
    )

    ordered = sorted(edits, key=lambda rec: rec["start"])

    for left, right in zip(ordered, ordered[1:]):
        if left["end"] > right["start"]:
            raise RuntimeError(
                "current-scope patch edits overlap"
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
        "v1269_current_scope_v1362_ephemeral.py",
        "exec",
    )

    post_tree = ast.parse(patched)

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

    if remaining_july10 != [CONTROL_LITERAL_LINE]:
        raise RuntimeError(
            "accepted control anchor not preserved uniquely at line 90"
        )

    if aug21_lines != [SCOPE_LITERAL_LINE]:
        raise RuntimeError(
            "scope terminal not patched uniquely at line 1194"
        )

    return patched, {
        "control_anchor_line": CONTROL_LITERAL_LINE,
        "control_anchor_action": "PRESERVE_2026_07_10",
        "scope_terminal_line": SCOPE_LITERAL_LINE,
        "scope_terminal_action": "PATCH_TO_2026_08_21",
        "authority_binding_line": authority_matches[0]["line"],
        "scope_count_lines": [
            rec["line"]
            for rec in count_matches
        ],
        "remaining_july10_lines": remaining_july10,
        "aug21_lines": aug21_lines,
    }


def parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    out = {}

    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            out[child] = parent

    return out


def nearest_ancestor(
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
    types: tuple[type, ...],
) -> ast.AST | None:
    current = parents.get(node)

    while current is not None:
        if isinstance(current, types):
            return current

        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return None

        current = parents.get(current)

    return None


def patch_single_gap_prefix_guard(
    source: str,
) -> tuple[str, dict[str, Any]]:
    """
    Phase-A-only patch.

    Bind the unique RuntimeError in scan_completed_prefix whose message contains:
      "existing partitions are not a contiguous target-date prefix"

    Replace only that Raise statement with `continue`.

    This means:
      - before the proven gap, normal completed-prefix accumulation is unchanged
      - after the gap, already-existing later partitions are ignored for this
        one prefix scan instead of causing a hard block
      - --max-dates 1 then selects exactly the first missing date
        (2022-01-20)
    """
    tree = ast.parse(source)
    starts = line_offsets(source)
    parents = parent_map(tree)

    function_matches = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "scan_completed_prefix"
    ]

    if len(function_matches) != 1:
        raise RuntimeError(
            "expected exactly one scan_completed_prefix function; "
            f"found {len(function_matches)}"
        )

    fn = function_matches[0]
    raise_matches = []

    for node in ast.walk(fn):
        if not isinstance(node, ast.Raise):
            continue

        segment = ast.get_source_segment(source, node) or ""

        if PREFIX_ERROR_TEXT not in segment:
            continue

        loop_ancestor = nearest_ancestor(
            node,
            parents,
            (ast.For, ast.While),
        )

        if loop_ancestor is None:
            raise RuntimeError(
                "bound prefix-contiguity raise is not inside a loop; "
                "cannot safely replace with continue"
            )

        start, end = node_span(node, starts)

        raise_matches.append(
            {
                "node": node,
                "line": int(node.lineno),
                "end_line": int(node.end_lineno),
                "start": start,
                "end": end,
                "old": source[start:end],
                "indent": " " * node.col_offset,
                "loop_line": int(loop_ancestor.lineno),
            }
        )

    if len(raise_matches) != 1:
        raise RuntimeError(
            "expected exactly one prefix-contiguity RuntimeError inside "
            f"scan_completed_prefix; found {len(raise_matches)}"
        )

    rec = raise_matches[0]

    replacement = "continue"

    patched = (
        source[:rec["start"]]
        + replacement
        + source[rec["end"]:]
    )

    compile(
        patched,
        "v1269_single_gap_recovery_v1362_ephemeral.py",
        "exec",
    )

    if PREFIX_ERROR_TEXT in ast.get_source_segment(
        ast.parse(patched),
        next(
            node
            for node in ast.walk(ast.parse(patched))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == "scan_completed_prefix"
        ),
    ):
        # The literal can remain elsewhere in comments/string tables; the
        # stronger proof below checks that no Raise in the function carries it.
        pass

    patched_tree = ast.parse(patched)
    patched_fn = next(
        node
        for node in ast.walk(patched_tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "scan_completed_prefix"
    )

    remaining_matching_raises = []

    for node in ast.walk(patched_fn):
        if isinstance(node, ast.Raise):
            segment = ast.get_source_segment(patched, node) or ""
            if PREFIX_ERROR_TEXT in segment:
                remaining_matching_raises.append(
                    int(node.lineno)
                )

    if remaining_matching_raises:
        raise RuntimeError(
            "prefix-contiguity hard block remains in phase-A runner at lines "
            + repr(remaining_matching_raises)
        )

    return patched, {
        "function_line": int(fn.lineno),
        "function_end_line": int(fn.end_lineno),
        "replaced_raise_line": rec["line"],
        "replaced_raise_end_line": rec["end_line"],
        "enclosing_loop_line": rec["loop_line"],
        "old_raise_source": rec["old"],
        "replacement": replacement,
        "scope": (
            "PHASE_A_ONLY_SINGLE_PROVEN_HISTORICAL_GAP_2022_01_20"
        ),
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
    by_date: dict[str, list[dict[str, Any]]] = {}

    for path in root.rglob("*"):
        if not path.is_file():
            continue

        rel = path.relative_to(root)
        date = extract_date_from_path(rel)

        if date is None:
            continue

        stat = path.stat()

        by_date.setdefault(date, []).append(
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
        "unique_partition_dates": sorted(by_date),
        "unique_partition_date_count": len(by_date),
        "files_by_date": by_date,
    }


def snapshot_dates(
    scan: dict[str, Any],
    dates: list[str],
) -> dict[str, list[dict[str, Any]]]:
    by_date = scan["files_by_date"]

    return {
        date: list(by_date.get(date) or [])
        for date in dates
    }


def compare_snapshot(
    before: dict[str, list[dict[str, Any]]],
    after: dict[str, Any],
) -> list[dict[str, Any]]:
    changes = []
    by_date = after["files_by_date"]

    for date, expected in before.items():
        actual = list(by_date.get(date) or [])

        if actual != expected:
            changes.append(
                {
                    "date": date,
                    "before": expected,
                    "after": actual,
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
            "v1269 no longer exposes --max-dates"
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
        print(completed.stdout, end="")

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
            "\n".join(completed.stdout.splitlines()[-350:]),
        "stderr_tail":
            "\n".join(completed.stderr.splitlines()[-350:]),
        "free_gib_after":
            free_after,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    e1358_path = (repo / V1358_REL).resolve()
    source_path = (repo / V1269_REL).resolve()
    canonical_root = (repo / CANONICAL_ROOT_REL).resolve()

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

    e1358 = read_json(e1358_path)

    if (
        e1358.get("decision")
        != "CORRECTED_CURRENT_SCOPE_V1256_DATE_AUTHORITY_1313_READY"
    ):
        raise RuntimeError(
            "v1358 does not authorize corrected-scope replay"
        )

    corrected_authority = Path(
        e1358["corrected_v1256_authority"]
    ).resolve()

    original_authority = Path(
        e1358["original_v1256_authority"]
    ).resolve()

    for label, path in (
        ("corrected authority", corrected_authority),
        ("original authority", original_authority),
    ):
        if not path.is_file():
            raise RuntimeError(
                f"{label} missing: {path}"
            )

    source_sha_before = sha256_file(source_path)

    if source_sha_before != EXPECTED_V1269_SHA256:
        raise RuntimeError(
            "frozen v1269 source SHA drifted: "
            f"{source_sha_before}"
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

    corrected = read_json(corrected_authority)
    original = read_json(original_authority)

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
            "accepted old/corrected authority shape changed"
        )

    missing_dates = sorted(
        set(corrected_dates) - set(old_dates)
    )

    if len(missing_dates) != 31:
        raise RuntimeError(
            f"expected 31 corrected additions; found {len(missing_dates)}"
        )

    if missing_dates[0] != RECOVERED_HISTORICAL:
        raise RuntimeError(
            "first corrected addition is not 2022-01-20"
        )

    post_july10 = [
        d
        for d in missing_dates
        if d > OLD_TERMINAL
    ]

    if len(post_july10) != 30 or post_july10[-1] != NEW_TERMINAL:
        raise RuntimeError(
            "corrected post-July10 suffix changed"
        )

    # Exact adjacency proof for the inserted historical gap.
    historical_index = corrected_dates.index(
        RECOVERED_HISTORICAL
    )

    if (
        historical_index <= 0
        or historical_index >= len(corrected_dates) - 1
    ):
        raise RuntimeError(
            "recovered historical date is not internal to corrected authority"
        )

    previous_date = corrected_dates[
        historical_index - 1
    ]
    next_date = corrected_dates[
        historical_index + 1
    ]

    if next_date != EXPECTED_LATER_PARTITION:
        raise RuntimeError(
            "date immediately after recovered gap is not 2022-01-21: "
            f"{next_date}"
        )

    require_disk(
        repo,
        "v1362_start",
        START_REQUIRED_GIB,
    )

    frozen_text = source_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    base_text, base_patch = patch_current_scope(
        frozen_text,
        corrected_authority,
    )

    gap_text, gap_patch = patch_single_gap_prefix_guard(
        base_text,
    )

    out_dir = (repo / OUT_REL).resolve()

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    gap_runner = (
        out_dir
        / "run_v148_v1269_single_gap_recovery_phaseA_v1362_ephemeral.py"
    )

    normal_runner = (
        out_dir
        / "run_v148_v1269_corrected_scope_phaseB_v1362_ephemeral.py"
    )

    gap_runner.write_text(
        gap_text,
        encoding="utf-8",
        newline="\n",
    )

    normal_runner.write_text(
        base_text,
        encoding="utf-8",
        newline="\n",
    )

    gap_runner_sha = sha256_file(
        gap_runner
    )
    normal_runner_sha = sha256_file(
        normal_runner
    )

    pre_scan = scan_partition_files(
        canonical_root
    )
    pre_dates = set(
        pre_scan["unique_partition_dates"]
    )

    old_missing = sorted(
        set(old_dates) - pre_dates
    )

    if old_missing:
        raise RuntimeError(
            "canonical root lacks old accepted partitions; sample="
            + repr(old_missing[:20])
        )

    if RECOVERED_HISTORICAL in pre_dates:
        raise RuntimeError(
            "recovered historical date already exists before v1362"
        )

    if EXPECTED_LATER_PARTITION not in pre_dates:
        raise RuntimeError(
            "expected later partition 2022-01-21 is not present before gap recovery"
        )

    already_present_additions = sorted(
        set(missing_dates) & pre_dates
    )

    if already_present_additions:
        raise RuntimeError(
            "corrected additions unexpectedly already present: "
            + repr(already_present_additions)
        )

    old_snapshot = snapshot_dates(
        pre_scan,
        old_dates,
    )

    print(
        "--- v1.4.8 single historical-gap recovery + corrected tail v1.0.362 ---"
    )
    print(f"repository root:              {repo}")
    print(f"frozen v1269 source:          {source_path}")
    print(f"frozen v1269 sha256:          {source_sha_before}")
    print(f"corrected authority:          {corrected_authority}")
    print(f"canonical root:               {canonical_root}")
    print(f"recovered historical gap:     {RECOVERED_HISTORICAL}")
    print(f"previous corrected date:      {previous_date}")
    print(f"later existing partition:     {next_date}")
    print(f"gap-phase runner:              {gap_runner}")
    print(f"gap-phase runner sha256:       {gap_runner_sha}")
    print(f"normal-tail runner:            {normal_runner}")
    print(f"normal-tail runner sha256:     {normal_runner_sha}")
    print("frozen source mutation:        NO")
    print("authority mutation:            NO")
    print()

    print("--- phase-A-only prefix guard patch ---")
    print(
        f"scan_completed_prefix line:    "
        f"{gap_patch['function_line']}->{gap_patch['function_end_line']}"
    )
    print(
        f"replaced raise line:           "
        f"{gap_patch['replaced_raise_line']}"
    )
    print(
        f"enclosing loop line:           "
        f"{gap_patch['enclosing_loop_line']}"
    )
    print(
        f"replacement:                   "
        f"{gap_patch['replacement']}"
    )
    print(
        f"patch scope:                   "
        f"{gap_patch['scope']}"
    )
    print()

    phase_a = run_phase(
        phase="phase_A_single_historical_gap_2022_01_20",
        source_text=frozen_text,
        runner=gap_runner,
        repo=repo,
        max_dates=1,
    )

    scan_a = scan_partition_files(
        canonical_root
    )
    dates_a = set(
        scan_a["unique_partition_dates"]
    )

    if RECOVERED_HISTORICAL not in dates_a:
        raise RuntimeError(
            "phase A did not materialize 2022-01-20. stderr tail:\n"
            + phase_a["stderr_tail"]
        )

    changes_a = compare_snapshot(
        old_snapshot,
        scan_a,
    )

    # 2022-01-20 was not part of old snapshot. Any snapshot change therefore
    # means an old accepted file was rewritten.
    if changes_a:
        raise RuntimeError(
            "phase A rewrote old accepted partition files; sample="
            + repr(changes_a[:5])
        )

    if phase_a["exit_code"] != 0:
        raise RuntimeError(
            "phase A returned nonzero after historical-gap materialization; "
            "stderr tail:\n"
            + phase_a["stderr_tail"]
        )

    # Critical proof: after the one gap is filled, the normal unmodified
    # scan_completed_prefix logic must accept the corrected prefix. We prove
    # this by using the normal runner for Phase B; no prefix bypass exists there.
    phase_b = run_phase(
        phase="phase_B_normal_prefix_post_july10_30_dates",
        source_text=frozen_text,
        runner=normal_runner,
        repo=repo,
        max_dates=30,
    )

    final_scan = scan_partition_files(
        canonical_root
    )
    final_dates = set(
        final_scan["unique_partition_dates"]
    )

    corrected_missing = sorted(
        set(corrected_dates) - final_dates
    )

    newly_present = sorted(
        set(missing_dates) & final_dates
    )

    final_old_changes = compare_snapshot(
        old_snapshot,
        final_scan,
    )

    if corrected_missing:
        raise RuntimeError(
            "corrected required dates remain missing after v1362: "
            + repr(corrected_missing)
        )

    if newly_present != missing_dates:
        raise RuntimeError(
            "new materialized date set is not exactly the 31 accepted additions"
        )

    if final_old_changes:
        raise RuntimeError(
            "old accepted partitions changed during v1362; sample="
            + repr(final_old_changes[:5])
        )

    if phase_b["exit_code"] != 0:
        raise RuntimeError(
            "phase B returned nonzero after tail materialization; stderr tail:\n"
            + phase_b["stderr_tail"]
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

    if corrected_missing:
        blockers.append(
            "corrected_dates_remaining_missing"
        )

    if final_old_changes:
        blockers.append(
            "old_partition_files_changed"
        )

    if newly_present != missing_dates:
        blockers.append(
            "new_materialized_set_not_exact_31"
        )

    final_free = require_disk(
        repo,
        "v1362_final",
        HARD_FLOOR_GIB,
    )

    ready = not blockers

    if ready:
        decision = (
            "V148_CORRECTED_SCOPE_31_DATE_MATERIALIZATION_COMPLETE_SINGLE_GAP_RECOVERED"
        )
        next_gate = (
            "VALIDATE_AND_RECLOSE_HISTORICAL_V148_MATERIALIZATION_AT_1313_REQUIRED_DATES"
        )
    else:
        decision = (
            "V148_SINGLE_HISTORICAL_GAP_RECOVERY_MATERIALIZATION_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_V1362_BLOCKER"
        )

    result = {
        "artifact_type":
            "signalforge_v148_single_historical_gap_recovery_materialization",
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
        "base_current_scope_patch":
            base_patch,
        "phase_A_gap_patch":
            gap_patch,
        "phase_A_gap_runner":
            str(gap_runner),
        "phase_A_gap_runner_sha256":
            gap_runner_sha,
        "phase_B_normal_runner":
            str(normal_runner),
        "phase_B_normal_runner_sha256":
            normal_runner_sha,
        "recovered_historical_date":
            RECOVERED_HISTORICAL,
        "recovered_historical_previous_date":
            previous_date,
        "recovered_historical_next_existing_date":
            next_date,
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
        "post_july10_materialized_count":
            len([
                d
                for d in newly_present
                if d > OLD_TERMINAL
            ]),
        "old_partition_changes":
            final_old_changes,
        "preexisting_partitions_unchanged":
            not final_old_changes,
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
        "right_censored_excluded_dates":
            RIGHT_CENSORED,
        "phase_A":
            phase_a,
        "phase_B":
            phase_b,
        "disk_free_gib_final":
            final_free,
        "frozen_source_mutation":
            source_sha_after != source_sha_before,
        "authority_mutation":
            (
                corrected_sha_after != corrected_sha_before
                or original_sha_after != original_sha_before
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
        / "v148_single_historical_gap_recovery_materialization_v1362.json"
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
        f"recovered_historical_date:    "
        f"{RECOVERED_HISTORICAL}"
    )
    print(
        f"gap_recovery_patch_phase_A_only: True"
    )
    print(
        f"phase_B_normal_prefix_logic:  True"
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
    print("frozen_v1269_source_mutation: False")
    print("authority_mutation:           False")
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
