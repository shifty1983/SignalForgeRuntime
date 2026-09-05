
from __future__ import annotations

import argparse
import ast
import io
import json
import os
import re
import runpy
import shutil
import sys
import threading
import time
import traceback
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.318"

V1315_REL = Path(
    "artifacts/current_run/"
    "04_forecast_physical_surface_target_workflow_closure_v1315/"
    "forecast_physical_surface_target_workflow_closure_v1315.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_historical_v148_low_overhead_sampler_v1318"
)

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0
SAMPLE_INTERVAL_SECONDS = 5.0

TARGET_RUNNER_RE = re.compile(
    r"run_v148_native_horizon_ramp_full_materialization_v(\d+)\.py$",
    re.IGNORECASE,
)

START_RE = re.compile(
    r"\[(\d+)/(\d+)\]\s+(\d{4}-\d{2}-\d{2})\s+START\b",
    re.IGNORECASE,
)

DONE_RE = re.compile(
    r"\[(\d+)/(\d+)\]\s+(\d{4}-\d{2}-\d{2}).*"
    r"(?:DONE|COMPLETE|ACCEPTED)\b",
    re.IGNORECASE,
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(
            obj,
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )


def read_text(path: Path) -> str:
    return path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )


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

        flags = argparse_flags(path)
        if "--repo" not in flags or "--max-dates" not in flags:
            continue

        candidates.append({
            "path": path.resolve(),
            "version": int(m.group(1)),
            "flags": sorted(flags),
        })

    if not candidates:
        raise RuntimeError(
            "no accepted native-horizon-ramp runner with "
            "--repo and --max-dates found"
        )

    candidates.sort(
        key=lambda r: (
            -r["version"],
            str(r["path"]).lower(),
        )
    )

    return candidates[0]["path"], {
        "selected_version": candidates[0]["version"],
        "selected_flags": candidates[0]["flags"],
        "candidates": [
            {
                "path": str(r["path"]),
                "version": r["version"],
                "flags": r["flags"],
            }
            for r in candidates
        ],
    }


def classify_frame(filename: str, function: str) -> str:
    key = f"{filename}::{function}".lower()

    if "expected_return" in key:
        return "expected_return"

    if "_completed" in key:
        return "completed"

    if "_summarize" in key or "summarize" in function.lower():
        return "summarize"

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


class PhaseState:
    def __init__(self):
        self.lock = threading.Lock()
        self.phase = "startup"
        self.active_date = None
        self.date_start_monotonic = None
        self.date_end_monotonic = None
        self.total_index = None
        self.current_index = None

    def on_line(self, line: str) -> None:
        start = START_RE.search(line)
        if start:
            with self.lock:
                self.phase = "date_compute"
                self.current_index = int(start.group(1))
                self.total_index = int(start.group(2))
                self.active_date = start.group(3)
                self.date_start_monotonic = time.perf_counter()
            return

        done = DONE_RE.search(line)
        if done:
            with self.lock:
                if self.active_date == done.group(3):
                    self.phase = "date_done"
                    self.date_end_monotonic = time.perf_counter()

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return {
                "phase": self.phase,
                "active_date": self.active_date,
                "date_start_monotonic": self.date_start_monotonic,
                "date_end_monotonic": self.date_end_monotonic,
                "current_index": self.current_index,
                "total_index": self.total_index,
            }


class TeeWriter(io.TextIOBase):
    def __init__(
        self,
        original,
        capture_fh,
        phase_state: PhaseState,
    ):
        self.original = original
        self.capture_fh = capture_fh
        self.phase_state = phase_state
        self.buffer = ""

    def writable(self):
        return True

    def write(self, s):
        if not isinstance(s, str):
            s = str(s)

        self.original.write(s)
        self.original.flush()

        self.capture_fh.write(s)
        self.capture_fh.flush()

        self.buffer += s

        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            self.phase_state.on_line(line)

        return len(s)

    def flush(self):
        self.original.flush()
        self.capture_fh.flush()


class Sampler:
    def __init__(
        self,
        phase_state: PhaseState,
        sample_path: Path,
        interval: float,
    ):
        self.phase_state = phase_state
        self.sample_path = sample_path
        self.interval = interval
        self.stop_event = threading.Event()
        self.thread = threading.Thread(
            target=self._run,
            name="sf_v1318_sampler",
            daemon=True,
        )
        self.sample_count = 0

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.thread.join(timeout=self.interval * 2 + 2)

    def _run(self):
        with self.sample_path.open(
            "w",
            encoding="utf-8",
            newline="\n",
        ) as fh:
            while not self.stop_event.wait(self.interval):
                now = time.perf_counter()
                phase = self.phase_state.snapshot()
                frames = sys._current_frames()

                for thread in threading.enumerate():
                    if thread.ident is None:
                        continue
                    if thread.name == "sf_v1318_sampler":
                        continue

                    frame = frames.get(thread.ident)
                    if frame is None:
                        continue

                    stack = traceback.extract_stack(frame)
                    if not stack:
                        continue

                    serialized = [
                        {
                            "filename": item.filename,
                            "lineno": item.lineno,
                            "function": item.name,
                            "line": item.line,
                        }
                        for item in stack[-20:]
                    ]

                    top = serialized[-1]

                    rec = {
                        "sample_monotonic": now,
                        "phase": phase["phase"],
                        "active_date": phase["active_date"],
                        "thread_name": thread.name,
                        "thread_ident": thread.ident,
                        "top_frame": top,
                        "top_category": classify_frame(
                            top["filename"],
                            top["function"],
                        ),
                        "stack": serialized,
                    }

                    fh.write(
                        json.dumps(
                            rec,
                            separators=(",", ":"),
                        ) + "\n"
                    )
                    fh.flush()
                    self.sample_count += 1


def summarize_samples(
    sample_path: Path,
    main_thread_name: str,
) -> dict[str, Any]:
    all_samples = []
    with sample_path.open(
        "r",
        encoding="utf-8",
    ) as fh:
        for line in fh:
            s = line.strip()
            if s:
                all_samples.append(json.loads(s))

    main_samples = [
        rec
        for rec in all_samples
        if rec["thread_name"] == main_thread_name
    ]

    date_samples = [
        rec
        for rec in main_samples
        if rec["phase"] == "date_compute"
    ]

    top_functions = Counter()
    top_categories = Counter()
    stack_function_presence = Counter()
    stack_category_presence = Counter()

    for rec in date_samples:
        top = rec["top_frame"]
        top_key = (
            f"{Path(top['filename']).name}:"
            f"{top['lineno']}::{top['function']}"
        )
        top_functions[top_key] += 1
        top_categories[rec["top_category"]] += 1

        seen_functions = set()
        seen_categories = set()

        for frame in rec["stack"]:
            fkey = (
                f"{Path(frame['filename']).name}:"
                f"{frame['lineno']}::{frame['function']}"
            )
            seen_functions.add(fkey)
            seen_categories.add(
                classify_frame(
                    frame["filename"],
                    frame["function"],
                )
            )

        for key in seen_functions:
            stack_function_presence[key] += 1

        for key in seen_categories:
            stack_category_presence[key] += 1

    n = len(date_samples)

    def ranked(counter: Counter, limit: int = 50):
        return [
            {
                "key": key,
                "sample_count": count,
                "sample_fraction": (
                    count / n if n else 0.0
                ),
            }
            for key, count in counter.most_common(limit)
        ]

    return {
        "all_thread_sample_count": len(all_samples),
        "main_thread_sample_count": len(main_samples),
        "date_compute_main_thread_sample_count": n,
        "top_frame_functions": ranked(top_functions),
        "top_frame_categories": ranked(top_categories),
        "stack_presence_functions": ranked(
            stack_function_presence
        ),
        "stack_presence_categories": ranked(
            stack_category_presence
        ),
        "dominant_top_frame_function": (
            top_functions.most_common(1)[0][0]
            if top_functions else None
        ),
        "dominant_top_frame_category": (
            top_categories.most_common(1)[0][0]
            if top_categories else None
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    closure_path = repo / V1315_REL

    if not closure_path.is_file():
        raise RuntimeError(
            f"missing v1315 workflow closure: {closure_path}"
        )

    closure = read_json(closure_path)

    if (
        closure.get("decision")
        != "FORECAST_PHYSICAL_SURFACE_TARGET_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        raise RuntimeError(
            "physical-surface/target sublayer is not documented accepted"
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

    runner, binding = select_runner(repo)

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    samples_path = (
        out_dir
        / "historical_v148_low_overhead_samples_v1318.jsonl"
    )
    stdout_path = (
        out_dir
        / "historical_v148_low_overhead_stdout_v1318.txt"
    )
    result_path = (
        out_dir
        / "historical_v148_low_overhead_sampler_v1318.json"
    )

    print("--- historical v1.4.8 low-overhead sampler v1.0.318 ---")
    print(f"repository root:              {repo}")
    print(f"bound runner:                 {runner}")
    print(
        f"runner version number:        "
        f"{binding['selected_version']}"
    )
    print("bounded replay interface:     --max-dates 1")
    print(
        f"sampling interval seconds:    "
        f"{SAMPLE_INTERVAL_SECONDS:.1f}"
    )
    print("cProfile:                     NO")
    print("full historical replay:       NO")
    print("Forecast source mutation:     NO")
    print("Opportunity/Construction:     NO")
    print(f"free disk GiB:                {free:.3f}")
    print()

    phase_state = PhaseState()
    main_thread_name = threading.current_thread().name

    original_stdout = sys.stdout
    original_stderr = sys.stderr
    old_argv = sys.argv[:]
    old_cwd = Path.cwd()
    old_pythonpath = os.environ.get("PYTHONPATH")

    started = time.perf_counter()
    exit_code = 0
    interrupted = False
    exception_text = None

    with stdout_path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as capture:
        tee_out = TeeWriter(
            original_stdout,
            capture,
            phase_state,
        )
        tee_err = TeeWriter(
            original_stderr,
            capture,
            phase_state,
        )

        sampler = Sampler(
            phase_state,
            samples_path,
            SAMPLE_INTERVAL_SECONDS,
        )

        try:
            sys.stdout = tee_out
            sys.stderr = tee_err

            src_root = str(repo / "src")
            os.environ["PYTHONPATH"] = (
                src_root
                if not old_pythonpath
                else src_root + os.pathsep + old_pythonpath
            )

            os.chdir(repo)

            sys.argv = [
                str(runner),
                "--repo",
                str(repo),
                "--max-dates",
                "1",
            ]

            sampler.start()

            try:
                runpy.run_path(
                    str(runner),
                    run_name="__main__",
                )
            except SystemExit as exc:
                if exc.code in (None, 0):
                    exit_code = 0
                elif isinstance(exc.code, int):
                    exit_code = exc.code
                else:
                    exit_code = 1
                    exception_text = str(exc.code)

        except KeyboardInterrupt:
            interrupted = True
            exit_code = 130

        except BaseException:
            exit_code = 1
            exception_text = traceback.format_exc()
            print(exception_text)

        finally:
            sampler.stop()

            if tee_out.buffer:
                phase_state.on_line(tee_out.buffer)
            if tee_err.buffer:
                phase_state.on_line(tee_err.buffer)

            sys.stdout = original_stdout
            sys.stderr = original_stderr
            sys.argv = old_argv
            os.chdir(old_cwd)

            if old_pythonpath is None:
                os.environ.pop("PYTHONPATH", None)
            else:
                os.environ["PYTHONPATH"] = old_pythonpath

    wall_seconds = time.perf_counter() - started
    phase = phase_state.snapshot()

    summary = summarize_samples(
        samples_path,
        main_thread_name,
    )

    date_seconds = None
    if phase["date_start_monotonic"] is not None:
        end = (
            phase["date_end_monotonic"]
            if phase["date_end_monotonic"] is not None
            else time.perf_counter()
        )
        date_seconds = (
            end - phase["date_start_monotonic"]
        )

    blockers = []

    if interrupted:
        blockers.append("run_interrupted_by_user")

    if exit_code != 0:
        blockers.append(
            f"runner_exit_code:{exit_code}"
        )

    if phase["active_date"] is None:
        blockers.append(
            "no_date_start_marker_observed"
        )

    if (
        not interrupted
        and exit_code == 0
        and summary[
            "date_compute_main_thread_sample_count"
        ] <= 0
    ):
        blockers.append(
            "zero_date_compute_samples"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_historical_v148_low_overhead_sampler",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "HISTORICAL_V148_ONE_DATE_LOW_OVERHEAD_BOTTLENECK_BOUND"
            if ready
            else "HISTORICAL_V148_LOW_OVERHEAD_SAMPLER_BLOCKED"
        ),
        "runner": str(runner),
        "runner_binding": binding,
        "bounded_interface": "--max-dates 1",
        "sample_interval_seconds":
            SAMPLE_INTERVAL_SECONDS,
        "wall_seconds": wall_seconds,
        "active_date": phase["active_date"],
        "date_index": phase["current_index"],
        "target_date_count": phase["total_index"],
        "date_compute_seconds": date_seconds,
        "phase_final": phase["phase"],
        "exit_code": exit_code,
        "interrupted": interrupted,
        "exception_text": exception_text,
        "sample_summary": summary,
        "samples": str(samples_path),
        "stdout": str(stdout_path),
        "full_historical_replay": False,
        "forecast_source_mutation": False,
        "downstream_advance": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "BUILD_EXACT_PARITY_SHADOW_OPTIMIZATION_FOR_SAMPLED_V148_HOT_PATH"
            if ready
            else "RECONCILE_ONLY_REPORTED_LOW_OVERHEAD_SAMPLER_BLOCKER"
        ),
    }

    write_json(
        result_path,
        result,
    )

    print()
    print("--- low-overhead sample attribution ---")
    print(
        f"active date:                  "
        f"{phase['active_date']}"
    )
    print(
        f"date index:                   "
        f"{phase['current_index']}/{phase['total_index']}"
    )
    print(
        f"wall seconds:                 "
        f"{wall_seconds:.3f}"
    )
    print(
        f"date compute seconds:         "
        f"{date_seconds}"
    )
    print(
        "date-compute main samples:    "
        f"{summary['date_compute_main_thread_sample_count']}"
    )
    print(
        "dominant top-frame function:  "
        f"{summary['dominant_top_frame_function']}"
    )
    print(
        "dominant top-frame category:  "
        f"{summary['dominant_top_frame_category']}"
    )
    print()

    print("--- date-compute top-frame functions ---")
    for rec in summary[
        "top_frame_functions"
    ][:20]:
        print(
            f"{rec['sample_fraction']:.3f} "
            f"({rec['sample_count']} samples) "
            f"{rec['key']}"
        )
    print()

    print("--- date-compute stack-presence categories ---")
    for rec in summary[
        "stack_presence_categories"
    ]:
        print(
            f"{rec['sample_fraction']:.3f} "
            f"({rec['sample_count']} samples) "
            f"{rec['key']}"
        )
    print()

    print("--- compact result ---")
    print(
        f"is_ready:                     "
        f"{ready}"
    )
    print(
        f"decision:                     "
        f"{result['decision']}"
    )
    print(
        f"active_date:                  "
        f"{phase['active_date']}"
    )
    print(
        f"date_compute_seconds:         "
        f"{date_seconds}"
    )
    print(
        "date_compute_sample_count:    "
        f"{summary['date_compute_main_thread_sample_count']}"
    )
    print(
        "dominant_top_frame_function:  "
        f"{summary['dominant_top_frame_function']}"
    )
    print(
        "dominant_top_frame_category:  "
        f"{summary['dominant_top_frame_category']}"
    )
    print(
        f"blocker_count:                "
        f"{len(blockers)}"
    )
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(
        f"next_gate:                    "
        f"{result['next_gate']}"
    )
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
