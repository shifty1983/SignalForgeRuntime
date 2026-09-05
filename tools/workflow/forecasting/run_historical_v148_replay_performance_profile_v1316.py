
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

VERSION = "1.0.316"

V1315_REL = Path(
    "artifacts/current_run/"
    "04_forecast_physical_surface_target_workflow_closure_v1315/"
    "forecast_physical_surface_target_workflow_closure_v1315.json"
)

V1268_ARTIFACT_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_full_materialization_v1268"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_historical_v148_replay_performance_profile_v1316"
)

PROFILE_DATE = "2026-07-10"

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0

DATE_FLAGS = (
    "--decision-date",
    "--date",
    "--as-of-date",
)
START_FLAGS = (
    "--start-date",
    "--date-start",
    "--from-date",
)
END_FLAGS = (
    "--end-date",
    "--date-end",
    "--through-date",
    "--to-date",
)
REPO_FLAGS = (
    "--repo",
    "--repository-root",
    "--repo-root",
)
OUTPUT_FLAGS = (
    "--output-root",
    "--output-dir",
    "--out-dir",
    "--artifact-root",
    "--artifact-dir",
)
WORKER_FLAGS = (
    "--workers",
    "--max-workers",
    "--worker-count",
    "--jobs",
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


def candidate_runners(repo: Path) -> list[tuple[int, Path]]:
    root = repo / "tools/workflow/forecasting"
    candidates = []

    if not root.exists():
        return []

    for path in root.rglob("*.py"):
        try:
            text = read_text(path)
        except Exception:
            continue

        low = (path.name + "\n" + text[:30000]).lower()
        score = 0

        if "v148" in low:
            score += 10
        if "native_horizon_ramp" in low:
            score += 20
        if "full_materialization" in low:
            score += 20
        if "1268" in low:
            score += 40
        if "forecast_history_rows_v144_current" in low:
            score += 20
        if "argparse" in low:
            score += 5

        if score >= 40:
            candidates.append((score, path.resolve()))

    candidates.sort(key=lambda r: (-r[0], str(r[1]).lower()))
    return candidates


def argparse_contract(path: Path) -> dict[str, Any]:
    text = read_text(path)
    tree = ast.parse(text, filename=str(path))

    options = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        try:
            func = ast.unparse(node.func)
        except Exception:
            func = ""

        if not func.endswith(".add_argument"):
            continue

        option_strings = []
        positional = []

        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                if arg.value.startswith("-"):
                    option_strings.append(arg.value)
                else:
                    positional.append(arg.value)

        kwargs = {}
        for kw in node.keywords:
            if kw.arg is None:
                continue
            try:
                kwargs[kw.arg] = ast.literal_eval(kw.value)
            except Exception:
                try:
                    kwargs[kw.arg] = ast.unparse(kw.value)
                except Exception:
                    kwargs[kw.arg] = None

        options.append({
            "option_strings": option_strings,
            "positional": positional,
            "kwargs": kwargs,
            "lineno": node.lineno,
        })

    return {
        "runner": str(path),
        "options": options,
    }


def available_flags(contract: dict[str, Any]) -> set[str]:
    flags = set()
    for rec in contract["options"]:
        flags.update(rec["option_strings"])
    return flags


def first_available(flags: set[str], candidates: tuple[str, ...]) -> str | None:
    for flag in candidates:
        if flag in flags:
            return flag
    return None


def required_unhandled(contract: dict[str, Any], handled_flags: set[str]) -> list[dict[str, Any]]:
    blockers = []

    for rec in contract["options"]:
        if rec["kwargs"].get("required") is not True:
            continue

        opts = set(rec["option_strings"])
        if opts and opts & handled_flags:
            continue

        blockers.append(rec)

    return blockers


def choose_runner(repo: Path) -> tuple[Path, dict[str, Any]]:
    candidates = candidate_runners(repo)
    if not candidates:
        raise RuntimeError(
            "no v1268/v1.4.8 historical materialization runner candidate found"
        )

    attempts = []

    for score, path in candidates:
        contract = argparse_contract(path)
        flags = available_flags(contract)

        date_flag = first_available(flags, DATE_FLAGS)
        start_flag = first_available(flags, START_FLAGS)
        end_flag = first_available(flags, END_FLAGS)

        has_date_scope = (
            date_flag is not None
            or (
                start_flag is not None
                and end_flag is not None
            )
        )

        attempts.append({
            "score": score,
            "path": str(path),
            "date_flag": date_flag,
            "start_flag": start_flag,
            "end_flag": end_flag,
            "flags": sorted(flags),
        })

        if has_date_scope:
            return path, {
                **contract,
                "score": score,
                "date_flag": date_flag,
                "start_flag": start_flag,
                "end_flag": end_flag,
                "candidate_attempts": attempts,
            }

    raise RuntimeError(
        "candidate v1.4.8 runners were found but none expose a bounded "
        "single-date or start/end date CLI; attempts="
        + json.dumps(attempts, default=str)
    )


def build_profile_command(
    repo: Path,
    runner: Path,
    contract: dict[str, Any],
    shadow_output: Path,
    profile_path: Path,
) -> tuple[list[str], dict[str, Any]]:
    flags = available_flags(contract)

    args = []

    handled_flags = set()

    repo_flag = first_available(flags, REPO_FLAGS)
    if repo_flag:
        args.extend([repo_flag, str(repo)])
        handled_flags.add(repo_flag)

    date_flag = contract.get("date_flag")
    start_flag = contract.get("start_flag")
    end_flag = contract.get("end_flag")

    if date_flag:
        args.extend([date_flag, PROFILE_DATE])
        handled_flags.add(date_flag)
    else:
        args.extend([start_flag, PROFILE_DATE])
        args.extend([end_flag, PROFILE_DATE])
        handled_flags.add(start_flag)
        handled_flags.add(end_flag)

    output_flag = first_available(flags, OUTPUT_FLAGS)
    if output_flag:
        args.extend([output_flag, str(shadow_output)])
        handled_flags.add(output_flag)

    worker_flag = first_available(flags, WORKER_FLAGS)
    if worker_flag:
        args.extend([worker_flag, "1"])
        handled_flags.add(worker_flag)

    # Common boolean switches that make a bounded profile safer if exposed.
    for flag in (
        "--no-resume",
        "--force",
    ):
        if flag in flags:
            args.append(flag)
            handled_flags.add(flag)

    unhandled = required_unhandled(
        contract,
        handled_flags,
    )

    if unhandled:
        raise RuntimeError(
            "bounded profile runner has required CLI arguments that the "
            "profiler cannot safely infer: "
            + json.dumps(unhandled, default=str)
        )

    cmd = [
        sys.executable,
        "-m",
        "cProfile",
        "-o",
        str(profile_path),
        str(runner),
        *args,
    ]

    binding = {
        "profile_date": PROFILE_DATE,
        "repo_flag": repo_flag,
        "date_flag": date_flag,
        "start_flag": start_flag,
        "end_flag": end_flag,
        "output_flag": output_flag,
        "worker_flag": worker_flag,
        "runner_args": args,
        "shadow_output": str(shadow_output),
        "profile_path": str(profile_path),
    }

    return cmd, binding


def classify_function(filename: str, funcname: str) -> str:
    key = f"{filename}::{funcname}".lower()

    if "_completed" in key or funcname.lower() == "completed":
        return "completed"
    if "_summarize" in key or "summarize" in funcname.lower():
        return "summarize"
    if "expected_return" in key:
        return "expected_return"
    if any(token in key for token in (
        "scaler",
        "predict",
        "inference",
        "model",
        "transform",
    )):
        return "model_scaler_inference"
    if any(token in key for token in (
        "feature",
        "assemble",
        "candidate",
        "build_row",
        "make_row",
    )):
        return "feature_candidate_assembly"
    if any(token in key for token in (
        "history",
        "state",
        "lookup",
        "rolling",
        "cache",
    )):
        return "history_state_lookup"
    if any(token in key for token in (
        "json",
        "serialize",
        "dumps",
        "dump",
        "write",
        "writer",
    )):
        return "serialization"
    return "other"


def profile_summary(profile_path: Path) -> dict[str, Any]:
    stats = pstats.Stats(str(profile_path))

    rows = []
    categories: dict[str, dict[str, float | int]] = {}

    for (filename, lineno, funcname), stat in stats.stats.items():
        cc, nc, tt, ct, callers = stat
        category = classify_function(filename, funcname)

        rows.append({
            "filename": filename,
            "lineno": lineno,
            "function": funcname,
            "primitive_calls": cc,
            "total_calls": nc,
            "self_seconds": tt,
            "cumulative_seconds": ct,
            "category": category,
        })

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

    rows.sort(
        key=lambda r: (
            -r["cumulative_seconds"],
            -r["self_seconds"],
        )
    )

    hot = rows[:100]

    named_counts = {}
    for target in (
        "expected_return",
        "_completed",
        "_summarize",
    ):
        matches = [
            r for r in rows
            if target in r["function"]
            or target in f"{r['filename']}::{r['function']}"
        ]
        named_counts[target] = {
            "matched_function_count": len(matches),
            "primitive_calls": sum(
                r["primitive_calls"]
                for r in matches
            ),
            "total_calls": sum(
                r["total_calls"]
                for r in matches
            ),
            "self_seconds": sum(
                r["self_seconds"]
                for r in matches
            ),
            "cumulative_seconds": sum(
                r["cumulative_seconds"]
                for r in matches
            ),
            "matches": matches[:20],
        }

    return {
        "total_profile_seconds": stats.total_tt,
        "function_rows": len(rows),
        "categories": categories,
        "named_counts": named_counts,
        "top_100_by_cumulative_time": hot,
    }


def infer_dominant_bottleneck(summary: dict[str, Any]) -> dict[str, Any]:
    cats = summary["categories"]

    ranked_self = sorted(
        (
            {
                "category": category,
                **metrics,
            }
            for category, metrics in cats.items()
            if category != "other"
        ),
        key=lambda r: -float(r["self_seconds"]),
    )

    ranked_cumulative = sorted(
        (
            {
                "category": category,
                **metrics,
            }
            for category, metrics in cats.items()
            if category != "other"
        ),
        key=lambda r: -float(r["cumulative_seconds"]),
    )

    named = summary["named_counts"]

    recommendation = (
        "Use the top self-time and cumulative-time categories to build an "
        "exact-parity shadow adapter; do not modify frozen v1.4.8."
    )

    return {
        "ranked_by_self_seconds": ranked_self,
        "ranked_by_cumulative_seconds": ranked_cumulative,
        "expected_return_calls":
            named["expected_return"]["total_calls"],
        "completed_calls":
            named["_completed"]["total_calls"],
        "summarize_calls":
            named["_summarize"]["total_calls"],
        "recommended_next_action": recommendation,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    closure_path = repo / V1315_REL
    if not closure_path.is_file():
        raise RuntimeError(
            f"missing v1315 workflow closure evidence: {closure_path}"
        )

    closure = read_json(closure_path)

    if (
        closure.get("decision")
        != "FORECAST_PHYSICAL_SURFACE_TARGET_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        raise RuntimeError(
            "physical-surface sublayer is not documented COMPLETE_ACCEPTED"
        )

    if closure.get("forecast_overall_status") != "ACTIVE_UPDATE":
        raise RuntimeError(
            "Forecast overall status is not ACTIVE_UPDATE"
        )

    free = free_gib(repo)
    if free - RESERVE_GIB < HARD_FLOOR_GIB:
        raise RuntimeError(
            f"disk floor failed: free={free:.3f} GiB "
            f"reserve={RESERVE_GIB:.1f} "
            f"hard_floor={HARD_FLOOR_GIB:.1f}"
        )

    runner, contract = choose_runner(repo)

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    shadow_output = out_dir / "single_date_shadow_output"
    shadow_output.mkdir(parents=True, exist_ok=True)

    profile_path = out_dir / "v148_single_date_profile_v1316.pstats"
    stdout_path = out_dir / "v148_single_date_profile_stdout_v1316.txt"
    stderr_path = out_dir / "v148_single_date_profile_stderr_v1316.txt"

    cmd, binding = build_profile_command(
        repo,
        runner,
        contract,
        shadow_output,
        profile_path,
    )

    print("--- historical v1.4.8 replay performance profile v1.0.316 ---")
    print(f"repository root:              {repo}")
    print(f"profile date:                 {PROFILE_DATE}")
    print(f"bound runner:                 {runner}")
    print(f"shadow output:                {shadow_output}")
    print(f"free disk GiB:                {free:.3f}")
    print("full historical replay:       NO")
    print("Forecast source mutation:     NO")
    print("Opportunity/Construction:     NO")
    print()
    print("--- bounded profile command ---")
    print(" ".join(f'"{x}"' if " " in x else x for x in cmd))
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
        stdout_path.open("w", encoding="utf-8", newline="\n") as out,
        stderr_path.open("w", encoding="utf-8", newline="\n") as err,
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

    if completed.returncode != 0:
        result = {
            "artifact_type":
                "signalforge_historical_v148_replay_performance_profile",
            "runtime_version": VERSION,
            "is_ready": False,
            "decision":
                "HISTORICAL_V148_SINGLE_DATE_PROFILE_EXECUTION_BLOCKED",
            "runner": str(runner),
            "argparse_contract": contract,
            "binding": binding,
            "profile_date": PROFILE_DATE,
            "wall_seconds": wall_seconds,
            "returncode": completed.returncode,
            "stdout": str(stdout_path),
            "stderr": str(stderr_path),
            "blocker_count": 1,
            "blockers": [
                f"single_date_profile_returncode:{completed.returncode}"
            ],
            "next_gate":
                "RECONCILE_ONLY_REPORTED_V148_PROFILE_EXECUTION_BLOCKER",
        }

        result_path = out_dir / "historical_v148_replay_performance_profile_v1316.json"
        write_json(result_path, result)

        print("--- compact result ---")
        print("is_ready:                     False")
        print(
            "decision:                     "
            "HISTORICAL_V148_SINGLE_DATE_PROFILE_EXECUTION_BLOCKED"
        )
        print(f"wall_seconds:                 {wall_seconds:.3f}")
        print(
            f"returncode:                   "
            f"{completed.returncode}"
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
            f"cProfile output missing after successful runner: {profile_path}"
        )

    summary = profile_summary(profile_path)
    bottleneck = infer_dominant_bottleneck(summary)

    result = {
        "artifact_type":
            "signalforge_historical_v148_replay_performance_profile",
        "runtime_version": VERSION,
        "is_ready": True,
        "decision":
            "HISTORICAL_V148_SINGLE_DATE_PERFORMANCE_PROFILE_BOUND",
        "profile_date": PROFILE_DATE,
        "runner": str(runner),
        "argparse_contract": contract,
        "binding": binding,
        "wall_seconds": wall_seconds,
        "profile_summary": summary,
        "bottleneck_attribution": bottleneck,
        "stdout": str(stdout_path),
        "stderr": str(stderr_path),
        "profile_file": str(profile_path),
        "full_historical_replay": False,
        "forecast_source_mutation": False,
        "downstream_advance": False,
        "blocker_count": 0,
        "blockers": [],
        "next_gate":
            "BUILD_EXACT_PARITY_SHADOW_OPTIMIZATION_FOR_DOMINANT_V148_REPLAY_BOTTLENECK",
    }

    result_path = out_dir / "historical_v148_replay_performance_profile_v1316.json"
    write_json(result_path, result)

    print("--- profile attribution ---")
    print(f"wall_seconds:                 {wall_seconds:.3f}")
    print(
        f"cProfile_self_seconds:        "
        f"{summary['total_profile_seconds']:.3f}"
    )
    print(
        "expected_return calls:        "
        f"{bottleneck['expected_return_calls']}"
    )
    print(
        "_completed calls:             "
        f"{bottleneck['completed_calls']}"
    )
    print(
        "_summarize calls:             "
        f"{bottleneck['summarize_calls']}"
    )
    print()

    print("--- ranked categories by self time ---")
    for rec in bottleneck["ranked_by_self_seconds"]:
        print(
            f"{rec['category']}: "
            f"self={float(rec['self_seconds']):.3f}s "
            f"cum={float(rec['cumulative_seconds']):.3f}s "
            f"calls={int(rec['total_calls'])}"
        )
    print()

    print("--- top functions by cumulative time ---")
    for rec in summary["top_100_by_cumulative_time"][:25]:
        print(
            f"{rec['cumulative_seconds']:.3f}s cum | "
            f"{rec['self_seconds']:.3f}s self | "
            f"{rec['total_calls']} calls | "
            f"{rec['filename']}:{rec['lineno']}::{rec['function']} "
            f"[{rec['category']}]"
        )
    print()

    print("--- compact result ---")
    print("is_ready:                     True")
    print(
        "decision:                     "
        "HISTORICAL_V148_SINGLE_DATE_PERFORMANCE_PROFILE_BOUND"
    )
    print(f"profile_date:                 {PROFILE_DATE}")
    print(f"wall_seconds:                 {wall_seconds:.3f}")
    if bottleneck["ranked_by_self_seconds"]:
        print(
            "dominant_self_time_category: "
            f"{bottleneck['ranked_by_self_seconds'][0]['category']}"
        )
    if bottleneck["ranked_by_cumulative_seconds"]:
        print(
            "dominant_cumulative_category:"
            f" {bottleneck['ranked_by_cumulative_seconds'][0]['category']}"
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
