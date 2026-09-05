
from __future__ import annotations

import argparse
import ast
import json
import os
import pstats
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

VERSION = "1.0.317"

V1315_REL = Path(
    "artifacts/current_run/"
    "04_forecast_physical_surface_target_workflow_closure_v1315/"
    "forecast_physical_surface_target_workflow_closure_v1315.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_historical_v148_replay_performance_profile_v1317"
)

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0

TARGET_RUNNER_RE = re.compile(
    r"run_v148_native_horizon_ramp_full_materialization_v(\d+)\.py$",
    re.IGNORECASE,
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024 ** 3)


def argparse_flags(path: Path) -> set[str]:
    text = read_text(path)
    tree = ast.parse(text, filename=str(path))
    flags = set()

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        try:
            func = ast.unparse(node.func)
        except Exception:
            func = ""

        if not func.endswith(".add_argument"):
            continue

        for arg in node.args:
            if (
                isinstance(arg, ast.Constant)
                and isinstance(arg.value, str)
                and arg.value.startswith("-")
            ):
                flags.add(arg.value)

    return flags


def select_runner(repo: Path) -> tuple[Path, dict[str, Any]]:
    root = repo / "tools/workflow/forecasting"
    candidates = []

    for path in root.glob(
        "run_v148_native_horizon_ramp_full_materialization_v*.py"
    ):
        m = TARGET_RUNNER_RE.search(path.name)
        if not m:
            continue

        version_num = int(m.group(1))
        flags = argparse_flags(path)

        if "--max-dates" not in flags:
            continue
        if "--repo" not in flags:
            continue

        candidates.append(
            {
                "path": path.resolve(),
                "version_num": version_num,
                "flags": sorted(flags),
            }
        )

    if not candidates:
        raise RuntimeError(
            "no v148 native-horizon-ramp materialization runner exposes "
            "both --repo and --max-dates"
        )

    candidates.sort(
        key=lambda rec: (
            -rec["version_num"],
            str(rec["path"]).lower(),
        )
    )

    selected = candidates[0]

    return selected["path"], {
        "selected_version_num": selected["version_num"],
        "selected_flags": selected["flags"],
        "candidate_count": len(candidates),
        "candidates": [
            {
                "path": str(rec["path"]),
                "version_num": rec["version_num"],
                "flags": rec["flags"],
            }
            for rec in candidates
        ],
    }


def discover_artifact_refs(repo: Path, runner: Path) -> list[Path]:
    text = read_text(runner)

    refs = set()

    # Capture explicit artifacts/current_run/... strings.
    for m in re.finditer(
        r"""["'](artifacts[\\/]+current_run[\\/]+[^"']+)["']""",
        text,
        re.IGNORECASE,
    ):
        raw = m.group(1).replace("\\", "/")
        path = (repo / Path(raw)).resolve()
        refs.add(path)

    # Capture Path("artifacts") / "current_run" style only when the final
    # directory name is still visible in nearby source.
    for token in (
        "04_v148_native_horizon_ramp_full_materialization_v1268",
        "04_v148_native_horizon_ramp_full_materialization_v1269",
    ):
        if token in text:
            refs.add(
                (
                    repo
                    / "artifacts/current_run"
                    / token
                ).resolve()
            )

    return sorted(refs)


def snapshot_tree(paths: list[Path]) -> dict[str, Any]:
    snap = {}

    for root in paths:
        rec = {
            "exists": root.exists(),
            "files": {},
        }

        if root.is_file():
            stat = root.stat()
            rec["files"][str(root)] = {
                "bytes": stat.st_size,
                "mtime_ns": stat.st_mtime_ns,
            }

        elif root.is_dir():
            for path in root.rglob("*"):
                if not path.is_file():
                    continue
                try:
                    stat = path.stat()
                except FileNotFoundError:
                    continue
                rec["files"][str(path)] = {
                    "bytes": stat.st_size,
                    "mtime_ns": stat.st_mtime_ns,
                }

        snap[str(root)] = rec

    return snap


def diff_snapshots(
    before: dict[str, Any],
    after: dict[str, Any],
) -> dict[str, Any]:
    created = []
    changed = []
    removed = []

    roots = sorted(set(before) | set(after))

    for root in roots:
        bfiles = before.get(root, {}).get("files", {})
        afiles = after.get(root, {}).get("files", {})

        for path in sorted(set(afiles) - set(bfiles)):
            created.append({
                "path": path,
                **afiles[path],
            })

        for path in sorted(set(bfiles) - set(afiles)):
            removed.append({
                "path": path,
                **bfiles[path],
            })

        for path in sorted(set(bfiles) & set(afiles)):
            if bfiles[path] != afiles[path]:
                changed.append({
                    "path": path,
                    "before": bfiles[path],
                    "after": afiles[path],
                })

    return {
        "created_file_count": len(created),
        "changed_file_count": len(changed),
        "removed_file_count": len(removed),
        "created_files": created[:500],
        "changed_files": changed[:500],
        "removed_files": removed[:500],
    }


def classify(filename: str, funcname: str) -> str:
    key = f"{filename}::{funcname}".lower()

    if "_completed" in key:
        return "completed"
    if "_summarize" in key or "summarize" in funcname.lower():
        return "summarize"
    if "expected_return" in key:
        return "expected_return"
    if any(
        token in key
        for token in (
            "predict",
            "scaler",
            "inference",
            "model",
            "transform",
        )
    ):
        return "model_scaler_inference"
    if any(
        token in key
        for token in (
            "feature",
            "candidate",
            "assemble",
            "build_row",
            "make_row",
        )
    ):
        return "feature_candidate_assembly"
    if any(
        token in key
        for token in (
            "history",
            "rolling",
            "lookup",
            "state",
            "cache",
        )
    ):
        return "history_state_lookup"
    if any(
        token in key
        for token in (
            "json",
            "serialize",
            "dumps",
            "dump",
            "write",
            "writer",
        )
    ):
        return "serialization"

    return "other"


def profile_summary(path: Path) -> dict[str, Any]:
    stats = pstats.Stats(str(path))

    functions = []
    categories: dict[str, dict[str, Any]] = {}

    for (
        filename,
        lineno,
        funcname,
    ), stat in stats.stats.items():
        cc, nc, tt, ct, callers = stat
        category = classify(filename, funcname)

        rec = {
            "filename": filename,
            "lineno": lineno,
            "function": funcname,
            "primitive_calls": cc,
            "total_calls": nc,
            "self_seconds": tt,
            "cumulative_seconds": ct,
            "category": category,
        }
        functions.append(rec)

        agg = categories.setdefault(
            category,
            {
                "function_count": 0,
                "primitive_calls": 0,
                "total_calls": 0,
                "self_seconds": 0.0,
                "cumulative_seconds": 0.0,
            },
        )
        agg["function_count"] += 1
        agg["primitive_calls"] += cc
        agg["total_calls"] += nc
        agg["self_seconds"] += tt
        agg["cumulative_seconds"] += ct

    functions.sort(
        key=lambda r: (
            -r["cumulative_seconds"],
            -r["self_seconds"],
        )
    )

    named = {}
    for token in (
        "expected_return",
        "_completed",
        "_summarize",
    ):
        matches = [
            rec
            for rec in functions
            if token.lower()
            in (
                f"{rec['filename']}::{rec['function']}"
            ).lower()
        ]

        named[token] = {
            "matched_function_count": len(matches),
            "primitive_calls": sum(
                rec["primitive_calls"]
                for rec in matches
            ),
            "total_calls": sum(
                rec["total_calls"]
                for rec in matches
            ),
            "self_seconds": sum(
                rec["self_seconds"]
                for rec in matches
            ),
            "cumulative_seconds": sum(
                rec["cumulative_seconds"]
                for rec in matches
            ),
            "matches": matches[:30],
        }

    ranked_self = sorted(
        (
            {
                "category": category,
                **metrics,
            }
            for category, metrics
            in categories.items()
            if category != "other"
        ),
        key=lambda r: -float(r["self_seconds"]),
    )

    ranked_cum = sorted(
        (
            {
                "category": category,
                **metrics,
            }
            for category, metrics
            in categories.items()
            if category != "other"
        ),
        key=lambda r: -float(r["cumulative_seconds"]),
    )

    return {
        "total_profile_seconds": stats.total_tt,
        "function_count": len(functions),
        "categories": categories,
        "named": named,
        "ranked_categories_by_self_seconds": ranked_self,
        "ranked_categories_by_cumulative_seconds": ranked_cum,
        "top_100_by_cumulative_seconds": functions[:100],
    }


def extract_profiled_date(stdout_text: str) -> str | None:
    patterns = [
        r"\bdecision date:\s*(\d{4}-\d{2}-\d{2})",
        r"\bdate:\s*(\d{4}-\d{2}-\d{2})",
        r"\bprocessing\s+(\d{4}-\d{2}-\d{2})",
        r"\breplay(?:ing)?\s+(\d{4}-\d{2}-\d{2})",
    ]

    for pattern in patterns:
        m = re.search(
            pattern,
            stdout_text,
            re.IGNORECASE,
        )
        if m:
            return m.group(1)

    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    closure_path = repo / V1315_REL

    if not closure_path.is_file():
        raise RuntimeError(
            f"missing v1315 closure evidence: {closure_path}"
        )

    closure = read_json(closure_path)

    if (
        closure.get("decision")
        != "FORECAST_PHYSICAL_SURFACE_TARGET_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        raise RuntimeError(
            "Forecast physical surface/target sublayer is not documented accepted"
        )

    if closure.get("forecast_overall_status") != "ACTIVE_UPDATE":
        raise RuntimeError(
            "Forecast overall stage is not ACTIVE_UPDATE"
        )

    free = free_gib(repo)
    if free - RESERVE_GIB < HARD_FLOOR_GIB:
        raise RuntimeError(
            f"disk floor failed: free={free:.3f} GiB "
            f"reserve={RESERVE_GIB:.1f} "
            f"hard_floor={HARD_FLOOR_GIB:.1f}"
        )

    runner, runner_binding = select_runner(repo)

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    profile_path = (
        out_dir
        / "historical_v148_one_date_profile_v1317.pstats"
    )
    stdout_path = (
        out_dir
        / "historical_v148_one_date_profile_stdout_v1317.txt"
    )
    stderr_path = (
        out_dir
        / "historical_v148_one_date_profile_stderr_v1317.txt"
    )

    artifact_refs = discover_artifact_refs(
        repo,
        runner,
    )
    before = snapshot_tree(
        artifact_refs,
    )

    cmd = [
        sys.executable,
        "-m",
        "cProfile",
        "-o",
        str(profile_path),
        str(runner),
        "--repo",
        str(repo),
        "--max-dates",
        "1",
    ]

    print("--- historical v1.4.8 replay performance profile v1.0.317 ---")
    print(f"repository root:              {repo}")
    print(f"bound runner:                 {runner}")
    print(f"runner version number:        {runner_binding['selected_version_num']}")
    print("bounded replay interface:     --max-dates 1")
    print("full historical replay:       NO")
    print("Forecast source mutation:     NO")
    print("Opportunity/Construction:     NO")
    print(f"free disk GiB:                {free:.3f}")
    print()
    print("--- profile command ---")
    print(
        " ".join(
            f'"{arg}"' if " " in arg else arg
            for arg in cmd
        )
    )
    print()

    env = os.environ.copy()
    src_root = str(repo / "src")
    env["PYTHONPATH"] = (
        src_root
        if not env.get("PYTHONPATH")
        else src_root + os.pathsep + env["PYTHONPATH"]
    )

    started = time.perf_counter()

    with (
        stdout_path.open(
            "w",
            encoding="utf-8",
            newline="\n",
        ) as out,
        stderr_path.open(
            "w",
            encoding="utf-8",
            newline="\n",
        ) as err,
    ):
        completed = subprocess.run(
            cmd,
            cwd=str(repo),
            env=env,
            stdout=out,
            stderr=err,
            check=False,
        )

    wall_seconds = time.perf_counter() - started

    after = snapshot_tree(
        artifact_refs,
    )
    mutation = diff_snapshots(
        before,
        after,
    )

    stdout_text = stdout_path.read_text(
        encoding="utf-8",
        errors="ignore",
    )
    stderr_text = stderr_path.read_text(
        encoding="utf-8",
        errors="ignore",
    )

    if completed.returncode != 0:
        result = {
            "artifact_type":
                "signalforge_historical_v148_replay_performance_profile",
            "runtime_version": VERSION,
            "is_ready": False,
            "decision":
                "HISTORICAL_V148_ONE_DATE_PROFILE_EXECUTION_BLOCKED",
            "runner": str(runner),
            "runner_binding": runner_binding,
            "command": cmd,
            "wall_seconds": wall_seconds,
            "returncode": completed.returncode,
            "artifact_refs": [str(p) for p in artifact_refs],
            "artifact_mutation": mutation,
            "stdout": str(stdout_path),
            "stderr": str(stderr_path),
            "blocker_count": 1,
            "blockers": [
                f"profile_returncode:{completed.returncode}"
            ],
            "next_gate":
                "RECONCILE_ONLY_REPORTED_V148_PROFILE_EXECUTION_BLOCKER",
        }

        result_path = (
            out_dir
            / "historical_v148_replay_performance_profile_v1317.json"
        )
        write_json(
            result_path,
            result,
        )

        print("--- compact result ---")
        print("is_ready:                     False")
        print(
            "decision:                     "
            "HISTORICAL_V148_ONE_DATE_PROFILE_EXECUTION_BLOCKED"
        )
        print(f"wall_seconds:                 {wall_seconds:.3f}")
        print(f"returncode:                   {completed.returncode}")
        print(
            f"artifact_created_files:       "
            f"{mutation['created_file_count']}"
        )
        print(
            f"artifact_changed_files:       "
            f"{mutation['changed_file_count']}"
        )
        print(
            "next_gate:                    "
            "RECONCILE_ONLY_REPORTED_V148_PROFILE_EXECUTION_BLOCKER"
        )
        print(f"stderr:                       {stderr_path}")
        print(f"evidence:                     {result_path}")
        return 1

    if not profile_path.is_file():
        raise RuntimeError(
            f"profile file missing: {profile_path}"
        )

    summary = profile_summary(
        profile_path,
    )
    profiled_date = extract_profiled_date(
        stdout_text
    )

    dominant_self = (
        summary[
            "ranked_categories_by_self_seconds"
        ][0]["category"]
        if summary[
            "ranked_categories_by_self_seconds"
        ]
        else None
    )
    dominant_cum = (
        summary[
            "ranked_categories_by_cumulative_seconds"
        ][0]["category"]
        if summary[
            "ranked_categories_by_cumulative_seconds"
        ]
        else None
    )

    result = {
        "artifact_type":
            "signalforge_historical_v148_replay_performance_profile",
        "runtime_version": VERSION,
        "is_ready": True,
        "decision":
            "HISTORICAL_V148_ONE_DATE_PERFORMANCE_PROFILE_BOUND",
        "runner": str(runner),
        "runner_binding": runner_binding,
        "bounded_interface": "--max-dates 1",
        "profiled_date_from_stdout": profiled_date,
        "command": cmd,
        "wall_seconds": wall_seconds,
        "profile_file": str(profile_path),
        "profile_summary": summary,
        "dominant_self_time_category": dominant_self,
        "dominant_cumulative_category": dominant_cum,
        "artifact_refs": [str(p) for p in artifact_refs],
        "artifact_mutation": mutation,
        "full_historical_replay": False,
        "forecast_source_mutation": False,
        "downstream_advance": False,
        "stdout": str(stdout_path),
        "stderr": str(stderr_path),
        "blocker_count": 0,
        "blockers": [],
        "next_gate":
            "BUILD_EXACT_PARITY_SHADOW_OPTIMIZATION_FOR_DOMINANT_V148_REPLAY_BOTTLENECK",
    }

    result_path = (
        out_dir
        / "historical_v148_replay_performance_profile_v1317.json"
    )
    write_json(
        result_path,
        result,
    )

    print("--- one-date profile attribution ---")
    print(f"profiled_date:                {profiled_date}")
    print(f"wall_seconds:                 {wall_seconds:.3f}")
    print(
        f"cProfile total self seconds:  "
        f"{summary['total_profile_seconds']:.3f}"
    )
    print(
        f"expected_return calls:        "
        f"{summary['named']['expected_return']['total_calls']}"
    )
    print(
        f"_completed calls:             "
        f"{summary['named']['_completed']['total_calls']}"
    )
    print(
        f"_summarize calls:             "
        f"{summary['named']['_summarize']['total_calls']}"
    )
    print(
        f"artifact created files:       "
        f"{mutation['created_file_count']}"
    )
    print(
        f"artifact changed files:       "
        f"{mutation['changed_file_count']}"
    )
    print()

    print("--- ranked categories by self time ---")
    for rec in summary[
        "ranked_categories_by_self_seconds"
    ]:
        print(
            f"{rec['category']}: "
            f"self={float(rec['self_seconds']):.3f}s "
            f"cum={float(rec['cumulative_seconds']):.3f}s "
            f"calls={int(rec['total_calls'])}"
        )
    print()

    print("--- top cumulative functions ---")
    for rec in summary[
        "top_100_by_cumulative_seconds"
    ][:30]:
        print(
            f"{rec['cumulative_seconds']:.3f}s cum | "
            f"{rec['self_seconds']:.3f}s self | "
            f"{rec['total_calls']} calls | "
            f"{Path(rec['filename']).name}:{rec['lineno']}::"
            f"{rec['function']} [{rec['category']}]"
        )
    print()

    print("--- compact result ---")
    print("is_ready:                     True")
    print(
        "decision:                     "
        "HISTORICAL_V148_ONE_DATE_PERFORMANCE_PROFILE_BOUND"
    )
    print(f"profiled_date:                {profiled_date}")
    print(f"wall_seconds:                 {wall_seconds:.3f}")
    print(
        f"dominant_self_time_category:  "
        f"{dominant_self}"
    )
    print(
        f"dominant_cumulative_category: "
        f"{dominant_cum}"
    )
    print("blocker_count:                0")
    print(
        "next_gate:                    "
        "BUILD_EXACT_PARITY_SHADOW_OPTIMIZATION_FOR_DOMINANT_V148_REPLAY_BOTTLENECK"
    )
    print(f"evidence:                     {result_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
