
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

VERSION = "1.0.360"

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
    "04_v148_corrected_scope_materialization_control_anchor_fix_v1360"
)

OLD_COUNT = 1282
NEW_COUNT = 1313
OLD_TERMINAL = "2026-07-10"
NEW_TERMINAL = "2026-08-21"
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


def require_disk(path: Path, phase: str, threshold: float) -> float:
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


def node_span(node: ast.AST, starts: list[int]) -> tuple[int, int]:
    return (
        starts[node.lineno - 1] + node.col_offset,
        starts[node.end_lineno - 1] + node.end_col_offset,
    )


def context(text: str, start: int, end: int, radius: int = 700) -> str:
    return text[max(0, start - radius):min(len(text), end + radius)]


def classify_july10_literal(ctx: str) -> str:
    low = ctx.lower()

    control_tokens = (
        "accepted control",
        "accepted_control",
        "v1260",
        "pre_full_history_canary",
        "chronological_",
        "control missing",
    )

    if any(token in low for token in control_tokens):
        return "accepted_control_anchor"

    scope_tokens = (
        "dates[-1]",
        "last_decision_date",
        "last_required_date",
        "terminal",
        "required_dates",
        "completed_count",
        "dates_manifest",
    )

    if any(token in low for token in scope_tokens):
        return "current_scope_terminal"

    return "unclassified"


def patch_source(
    source: str,
    corrected_authority: Path,
) -> tuple[str, dict[str, Any]]:
    tree = ast.parse(source)
    starts = line_offsets(source)
    edits = []

    # 1) Bind corrected date authority structurally.
    required_edits = []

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
            isinstance(t, ast.Name) and t.id == "required"
            for t in targets
        ):
            continue

        if not isinstance(value, ast.Dict):
            continue

        for key_node, value_node in zip(value.keys, value.values):
            if (
                isinstance(key_node, ast.Constant)
                and key_node.value == "v1256_dates"
            ):
                s, e = node_span(value_node, starts)
                required_edits.append(
                    {
                        "kind": "v1256_dates_binding",
                        "line": int(value_node.lineno),
                        "start": s,
                        "end": e,
                        "old": source[s:e],
                        "new": f"Path({str(corrected_authority)!r})",
                    }
                )

    if len(required_edits) != 1:
        raise RuntimeError(
            f"expected one required['v1256_dates'] binding; found {len(required_edits)}"
        )

    edits.extend(required_edits)

    # 2) Both 1282 scope constants are current-scope counts.
    count_edits = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool)
            and node.value == OLD_COUNT
        ):
            s, e = node_span(node, starts)
            count_edits.append(
                {
                    "kind": "scope_count",
                    "line": int(node.lineno),
                    "start": s,
                    "end": e,
                    "old": source[s:e],
                    "new": str(NEW_COUNT),
                    "context": context(source, s, e),
                }
            )

    if len(count_edits) != 2:
        raise RuntimeError(
            f"expected exactly two {OLD_COUNT} scope constants; found {len(count_edits)}"
        )

    edits.extend(count_edits)

    # 3) Classify the two July-10 literals. Keep the frozen canary-control
    # anchor unchanged. Patch only the actual scope terminal.
    july_nodes = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == OLD_TERMINAL
        ):
            s, e = node_span(node, starts)
            ctx = context(source, s, e)
            july_nodes.append(
                {
                    "line": int(node.lineno),
                    "start": s,
                    "end": e,
                    "old": source[s:e],
                    "classification": classify_july10_literal(ctx),
                    "context": ctx,
                }
            )

    if len(july_nodes) != 2:
        raise RuntimeError(
            f"expected exactly two {OLD_TERMINAL} literals; found {len(july_nodes)}"
        )

    control_nodes = [
        rec for rec in july_nodes
        if rec["classification"] == "accepted_control_anchor"
    ]

    scope_nodes = [
        rec for rec in july_nodes
        if rec["classification"] == "current_scope_terminal"
    ]

    # Context windows can overlap. If both classify as control, choose the
    # literal whose immediate line neighborhood contains the explicit control
    # path/error tokens and require the other to have scope language.
    if len(control_nodes) != 1 or len(scope_nodes) != 1:
        refined = []

        lines = source.splitlines()

        for rec in july_nodes:
            line = rec["line"]
            local = "\n".join(
                lines[max(0, line - 6):min(len(lines), line + 5)]
            ).lower()

            if any(
                token in local
                for token in (
                    "v1260",
                    "pre_full_history_canary",
                    "chronological_",
                    "accepted control",
                    "control missing",
                )
            ):
                cls = "accepted_control_anchor"
            elif any(
                token in local
                for token in (
                    "dates[-1]",
                    "last_decision_date",
                    "last_required_date",
                    "required_dates",
                    "dates_manifest",
                )
            ):
                cls = "current_scope_terminal"
            else:
                cls = rec["classification"]

            rec = dict(rec)
            rec["classification"] = cls
            rec["local_context"] = local
            refined.append(rec)

        july_nodes = refined
        control_nodes = [
            rec for rec in july_nodes
            if rec["classification"] == "accepted_control_anchor"
        ]
        scope_nodes = [
            rec for rec in july_nodes
            if rec["classification"] == "current_scope_terminal"
        ]

    if len(control_nodes) != 1 or len(scope_nodes) != 1:
        raise RuntimeError(
            "could not uniquely classify the two July-10 literals as one "
            "accepted-control anchor and one current-scope terminal. "
            f"classifications={[(r['line'], r['classification']) for r in july_nodes]}"
        )

    scope = scope_nodes[0]
    quote = scope["old"][0]

    if quote not in ("'", '"') or scope["old"][-1] != quote:
        raise RuntimeError(
            f"unsupported scope-terminal literal spelling: {scope['old']!r}"
        )

    scope_edit = {
        "kind": "scope_terminal",
        "line": scope["line"],
        "start": scope["start"],
        "end": scope["end"],
        "old": scope["old"],
        "new": quote + NEW_TERMINAL + quote,
        "context": scope["context"],
    }

    edits.append(scope_edit)

    ordered = sorted(edits, key=lambda r: r["start"])

    for left, right in zip(ordered, ordered[1:]):
        if left["end"] > right["start"]:
            raise RuntimeError("ephemeral patch edits overlap")

    patched = source

    for edit in sorted(edits, key=lambda r: r["start"], reverse=True):
        patched = (
            patched[:edit["start"]]
            + edit["new"]
            + patched[edit["end"]:]
        )

    compile(
        patched,
        "run_v148_native_horizon_ramp_full_materialization_v1269_v1360_ephemeral.py",
        "exec",
    )

    post_tree = ast.parse(patched)

    remaining_old_counts = sum(
        1
        for node in ast.walk(post_tree)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool)
            and node.value == OLD_COUNT
        )
    )

    new_count_literals = sum(
        1
        for node in ast.walk(post_tree)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool)
            and node.value == NEW_COUNT
        )
    )

    remaining_july10 = [
        int(node.lineno)
        for node in ast.walk(post_tree)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == OLD_TERMINAL
        )
    ]

    new_aug21 = [
        int(node.lineno)
        for node in ast.walk(post_tree)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value == NEW_TERMINAL
        )
    ]

    if remaining_old_counts != 0:
        raise RuntimeError("old 1282 constants remain after v1360 patch")

    if len(remaining_july10) != 1:
        raise RuntimeError(
            "v1360 must preserve exactly one July-10 literal as the frozen "
            f"accepted-control anchor; found lines {remaining_july10}"
        )

    if len(new_aug21) != 1:
        raise RuntimeError(
            "v1360 must patch exactly one scope terminal to Aug21; "
            f"found lines {new_aug21}"
        )

    return patched, {
        "required_v1256_dates_binding":
            required_edits[0],
        "scope_count_edits":
            count_edits,
        "july10_literal_classification":
            [
                {
                    "line": rec["line"],
                    "classification": rec["classification"],
                    "old": rec["old"],
                }
                for rec in july_nodes
            ],
        "preserved_control_anchor_line":
            control_nodes[0]["line"],
        "patched_scope_terminal_line":
            scope_nodes[0]["line"],
        "post_patch_remaining_july10_lines":
            remaining_july10,
        "post_patch_aug21_lines":
            new_aug21,
        "post_patch_new_1313_literal_count":
            new_count_literals,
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
    total_files = 0

    for path in root.rglob("*"):
        if not path.is_file():
            continue

        total_files += 1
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
        "total_file_count": total_files,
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
    changed = []
    by_date = after["files_by_date"]

    for date, expected in before.items():
        actual = list(by_date.get(date) or [])

        if actual != expected:
            changed.append(
                {
                    "date": date,
                    "before": expected,
                    "after": actual,
                }
            )

    return changed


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
            "\n".join(completed.stdout.splitlines()[-300:]),
        "stderr_tail":
            "\n".join(completed.stderr.splitlines()[-300:]),
        "free_gib_after": free_after,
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

    source_sha_before = sha256_file(source_path)
    corrected_sha_before = sha256_file(corrected_authority)
    original_sha_before = sha256_file(original_authority)

    if corrected_sha_before != e1358.get(
        "corrected_v1256_authority_sha256"
    ):
        raise RuntimeError(
            "corrected v1256 authority changed since v1358"
        )

    if original_sha_before != e1358.get(
        "original_v1256_authority_sha256"
    ):
        raise RuntimeError(
            "original v1256 authority changed since v1358"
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
            "accepted old/new authority shape changed"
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
            "corrected missing set no longer begins at recovered 2022-01-20"
        )

    post_july10 = [
        d for d in missing_dates
        if d > OLD_TERMINAL
    ]

    if len(post_july10) != 30 or post_july10[-1] != NEW_TERMINAL:
        raise RuntimeError(
            "post-July10 corrected suffix changed"
        )

    require_disk(
        repo,
        "v1360_start",
        START_REQUIRED_GIB,
    )

    source_text = source_path.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )

    patched, patch_evidence = patch_source(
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

    runner = (
        out_dir
        / "run_v148_native_horizon_ramp_full_materialization_v1269_corrected_scope_control_anchor_fixed_v1360_ephemeral.py"
    )

    runner.write_text(
        patched,
        encoding="utf-8",
        newline="\n",
    )

    runner_sha = sha256_file(runner)

    pre_scan = scan_partition_files(canonical_root)
    pre_dates = set(pre_scan["unique_partition_dates"])

    if not set(old_dates) <= pre_dates:
        missing_old = sorted(
            set(old_dates) - pre_dates
        )
        raise RuntimeError(
            "canonical root is missing accepted old partition dates; sample="
            + repr(missing_old[:20])
        )

    already_present_additions = sorted(
        set(missing_dates) & pre_dates
    )

    if already_present_additions:
        raise RuntimeError(
            "one or more 31 corrected additions already exist before v1360: "
            + repr(already_present_additions)
        )

    old_snapshot = snapshot_dates(
        pre_scan,
        old_dates,
    )

    print(
        "--- v1.4.8 corrected-scope materialization control-anchor fix v1.0.360 ---"
    )
    print(f"repository root:              {repo}")
    print(f"frozen v1269 source:          {source_path}")
    print(f"frozen v1269 sha256:          {source_sha_before}")
    print(f"ephemeral runner:             {runner}")
    print(f"ephemeral runner sha256:      {runner_sha}")
    print(f"corrected authority:          {corrected_authority}")
    print(f"canonical root:               {canonical_root}")
    print(f"expected missing dates:       {len(missing_dates)}")
    print(
        f"preserved canary anchor line: "
        f"{patch_evidence['preserved_control_anchor_line']}"
    )
    print(
        f"patched scope terminal line:  "
        f"{patch_evidence['patched_scope_terminal_line']}"
    )
    print(
        f"remaining July10 literals:    "
        f"{patch_evidence['post_patch_remaining_july10_lines']}"
    )
    print(
        f"Aug21 scope literals:         "
        f"{patch_evidence['post_patch_aug21_lines']}"
    )
    print("frozen source mutation:       NO")
    print("authority mutation:           NO")
    print()

    print("--- July-10 literal classification ---")
    for rec in patch_evidence["july10_literal_classification"]:
        print(
            f"line={rec['line']} "
            f"classification={rec['classification']}"
        )

    # Phase A: only the recovered historical date.
    phase_a = run_phase(
        phase="phase_A_recovered_historical_2022_01_20",
        source_text=source_text,
        runner=runner,
        repo=repo,
        max_dates=1,
    )

    scan_a = scan_partition_files(canonical_root)

    if RECOVERED_HISTORICAL not in set(
        scan_a["unique_partition_dates"]
    ):
        raise RuntimeError(
            "phase A did not materialize recovered historical 2022-01-20. "
            "phase A stderr tail:\n"
            + phase_a["stderr_tail"]
        )

    changes_a = compare_snapshot(
        old_snapshot,
        scan_a,
    )

    if changes_a:
        raise RuntimeError(
            "phase A changed old accepted partitions; sample="
            + repr(changes_a[:5])
        )

    if phase_a["exit_code"] != 0:
        raise RuntimeError(
            "phase A returned nonzero after materialization; stderr tail:\n"
            + phase_a["stderr_tail"]
        )

    # Phase B: only the 30 post-July10 required dates.
    phase_b = run_phase(
        phase="phase_B_post_july10_30_dates",
        source_text=source_text,
        runner=runner,
        repo=repo,
        max_dates=30,
    )

    final_scan = scan_partition_files(canonical_root)
    final_dates = set(final_scan["unique_partition_dates"])

    corrected_missing = sorted(
        set(corrected_dates) - final_dates
    )

    final_old_changes = compare_snapshot(
        old_snapshot,
        final_scan,
    )

    newly_present = sorted(
        set(missing_dates) & final_dates
    )

    if corrected_missing:
        raise RuntimeError(
            "corrected required dates remain missing: "
            + repr(corrected_missing)
        )

    if newly_present != missing_dates:
        raise RuntimeError(
            "newly materialized set is not exactly the 31 accepted additions"
        )

    if final_old_changes:
        raise RuntimeError(
            "old accepted partitions changed; sample="
            + repr(final_old_changes[:5])
        )

    if phase_b["exit_code"] != 0:
        raise RuntimeError(
            "phase B returned nonzero after materialization; stderr tail:\n"
            + phase_b["stderr_tail"]
        )

    source_sha_after = sha256_file(source_path)
    corrected_sha_after = sha256_file(corrected_authority)
    original_sha_after = sha256_file(original_authority)

    blockers = []

    if source_sha_after != source_sha_before:
        blockers.append("frozen_v1269_source_mutated")

    if corrected_sha_after != corrected_sha_before:
        blockers.append("corrected_v1256_authority_mutated")

    if original_sha_after != original_sha_before:
        blockers.append("original_v1256_authority_mutated")

    if final_old_changes:
        blockers.append("old_partitions_changed")

    if corrected_missing:
        blockers.append("corrected_dates_remaining_missing")

    if newly_present != missing_dates:
        blockers.append("new_materialized_set_not_exact_31")

    final_free = require_disk(
        repo,
        "v1360_final",
        HARD_FLOOR_GIB,
    )

    ready = not blockers

    if ready:
        decision = (
            "V148_CORRECTED_SCOPE_31_DATE_MATERIALIZATION_COMPLETE_CONTROL_ANCHOR_PRESERVED"
        )
        next_gate = (
            "VALIDATE_AND_RECLOSE_HISTORICAL_V148_MATERIALIZATION_AT_1313_REQUIRED_DATES"
        )
    else:
        decision = (
            "V148_CORRECTED_SCOPE_MATERIALIZATION_CONTROL_ANCHOR_FIX_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_V1360_BLOCKER"
        )

    result = {
        "artifact_type":
            "signalforge_v148_corrected_scope_materialization_control_anchor_fix",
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
        "frozen_v1269_sha256_before":
            source_sha_before,
        "frozen_v1269_sha256_after":
            source_sha_after,
        "ephemeral_runner":
            str(runner),
        "ephemeral_runner_sha256":
            runner_sha,
        "patch_evidence":
            patch_evidence,
        "corrected_authority":
            str(corrected_authority),
        "corrected_authority_sha256_before":
            corrected_sha_before,
        "corrected_authority_sha256_after":
            corrected_sha_after,
        "original_authority":
            str(original_authority),
        "original_authority_sha256_before":
            original_sha_before,
        "original_authority_sha256_after":
            original_sha_after,
        "canonical_root":
            str(canonical_root),
        "expected_missing_date_count":
            len(missing_dates),
        "expected_missing_dates":
            missing_dates,
        "newly_materialized_date_count":
            len(newly_present),
        "newly_materialized_dates":
            newly_present,
        "remaining_missing_date_count":
            len(corrected_missing),
        "remaining_missing_dates":
            corrected_missing,
        "old_partition_changes":
            final_old_changes,
        "old_partitions_unchanged":
            not final_old_changes,
        "right_censored_excluded_dates":
            RIGHT_CENSORED,
        "phase_A":
            phase_a,
        "phase_B":
            phase_b,
        "final_free_gib":
            final_free,
        "source_mutation":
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
        / "v148_corrected_scope_materialization_control_anchor_fix_v1360.json"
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
        f"preserved_control_anchor_line:"
        f" {patch_evidence['preserved_control_anchor_line']}"
    )
    print(
        f"patched_scope_terminal_line:  "
        f"{patch_evidence['patched_scope_terminal_line']}"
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
    print("frozen_v1269_source_mutation: False")
    print("authority_mutation:           False")
    print(f"disk_free_gib_final:          {final_free:.3f}")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
