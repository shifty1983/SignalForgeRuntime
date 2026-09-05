
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

VERSION = "1.0.327"

V1326_REL = Path(
    "artifacts/current_run/"
    "04_v148_quantile_batched_resumable_adapter_canary_v1326/"
    "v148_quantile_batched_resumable_adapter_canary_v1326.json"
)

CANONICAL_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_full_materialization_v1268"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_optimized_full_materialization_completion_v1327"
)

ADAPTER_REL = Path(
    "tools/workflow/forecasting/"
    "run_v148_quantile_batched_resumable_materialization_v1326.py"
)

HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0

TARGET_TOTAL = 1282
TARGET_LAST_DATE = "2026-07-10"

ACCEPTED_RE = re.compile(
    r"\[(\d+)/(\d+)\]\s+(\d{4}-\d{2}-\d{2})\s+"
    r"ACCEPTED\b.*?rows=(\d+)\s+horizons=\[([^\]]+)\]\s+"
    r"elapsed=([0-9.]+)s\s+completed=(\d+)\s+remaining=(\d+)",
    re.IGNORECASE,
)

CONTROL_COMPLETED_RE = re.compile(
    r"completed_target_dates:\s*(\d+)",
    re.IGNORECASE,
)

CONTROL_REMAINING_RE = re.compile(
    r"remaining_target_dates:\s*(\d+)",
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


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024 ** 3)


def parse_accepted(text: str) -> list[dict[str, Any]]:
    rows = []
    for m in ACCEPTED_RE.finditer(text):
        rows.append({
            "index": int(m.group(1)),
            "total": int(m.group(2)),
            "decision_date": m.group(3),
            "rows": int(m.group(4)),
            "horizons": [
                int(x.strip())
                for x in m.group(5).split(",")
                if x.strip()
            ],
            "elapsed_seconds": float(m.group(6)),
            "completed": int(m.group(7)),
            "remaining": int(m.group(8)),
        })
    return rows


def run_tee(
    cmd: list[str],
    cwd: Path,
    env: dict[str, str],
    stdout_path: Path,
) -> tuple[int, float, str]:
    started = time.perf_counter()
    chunks = []

    with stdout_path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as fh:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )

        assert proc.stdout is not None

        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            fh.write(line)
            fh.flush()
            chunks.append(line)

        code = proc.wait()

    return code, time.perf_counter() - started, "".join(chunks)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    evidence_path = repo / V1326_REL

    if not evidence_path.is_file():
        raise RuntimeError(
            f"missing v1326 canary evidence: {evidence_path}"
        )

    e1326 = read_json(evidence_path)

    if (
        e1326.get("decision")
        != "V148_QUANTILE_BATCHED_RESUMABLE_ADAPTER_CANONICAL_CANARY_ACCEPTED"
    ):
        raise RuntimeError(
            "v1326 canonical canary is not accepted"
        )

    if e1326.get("blocker_count") != 0:
        raise RuntimeError(
            "v1326 canonical canary has blockers"
        )

    accepted_canary = e1326.get("accepted") or []
    if len(accepted_canary) != 2:
        raise RuntimeError(
            f"v1326 accepted canary record count is {len(accepted_canary)}, expected 2"
        )

    canary_last = accepted_canary[-1]
    remaining = int(canary_last.get("remaining"))

    if remaining <= 0:
        raise RuntimeError(
            f"v1326 reports nonpositive remaining date count: {remaining}"
        )

    completed_before = int(canary_last.get("completed"))

    if completed_before + remaining != TARGET_TOTAL:
        raise RuntimeError(
            "v1326 completed+remaining does not equal target total: "
            f"{completed_before}+{remaining}!={TARGET_TOTAL}"
        )

    canonical_root = (repo / CANONICAL_ROOT_REL).resolve()
    progress_path = (
        canonical_root
        / "full_materialization_progress_v1268.json"
    )

    if not progress_path.is_file():
        raise RuntimeError(
            f"canonical progress missing: {progress_path}"
        )

    proven_progress_after = e1326.get("progress_after") or {}
    proven_sha = proven_progress_after.get("sha256")

    if not proven_sha:
        raise RuntimeError(
            "v1326 evidence lacks progress_after SHA-256"
        )

    current_sha = sha256_file(progress_path)

    if current_sha != proven_sha:
        raise RuntimeError(
            "canonical progress changed since accepted v1326 canary; "
            f"current={current_sha} proven={proven_sha}"
        )

    free = free_gib(repo)

    if free - RESERVE_GIB < HARD_FLOOR_GIB:
        raise RuntimeError(
            f"disk floor failed before completion run: "
            f"free={free:.3f} GiB reserve={RESERVE_GIB:.1f} "
            f"hard_floor={HARD_FLOOR_GIB:.1f}"
        )

    adapter = (repo / ADAPTER_REL).resolve()

    if not adapter.is_file():
        raise RuntimeError(
            f"proven v1326 adapter missing: {adapter}"
        )

    out_dir = (repo / OUT_REL).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    stdout_path = (
        out_dir
        / "optimized_full_materialization_stdout_v1327.txt"
    )

    before = {
        "sha256": current_sha,
        "bytes": progress_path.stat().st_size,
        "mtime_ns": progress_path.stat().st_mtime_ns,
        "completed": completed_before,
        "remaining": remaining,
    }

    print(
        "--- v1.4.8 optimized full historical materialization completion v1.0.327 ---"
    )
    print(f"repository root:              {repo}")
    print(f"canonical root:               {canonical_root}")
    print(f"proven adapter:               {adapter}")
    print(f"completed before:             {completed_before}")
    print(f"remaining before:             {remaining}")
    print(f"target total dates:           {TARGET_TOTAL}")
    print(f"target last date:             {TARGET_LAST_DATE}")
    print(f"max new dates this run:       {remaining}")
    print(f"free disk GiB:                {free:.3f}")
    print("frozen Forecast source mutation: NO")
    print("canonical materialization:    YES")
    print()

    cmd = [
        sys.executable,
        "-u",
        str(adapter),
        "--repo",
        str(repo),
        "--max-dates",
        str(remaining),
    ]

    env = os.environ.copy()

    code, wall_seconds, stdout_text = run_tee(
        cmd,
        repo,
        env,
        stdout_path,
    )

    blockers = []

    if code != 0:
        blockers.append(
            f"adapter_exit_code:{code}"
        )

    accepted = parse_accepted(stdout_text)

    if len(accepted) != remaining:
        blockers.append(
            f"accepted_new_date_count:{len(accepted)}!={remaining}"
        )

    if accepted:
        first = accepted[0]
        last = accepted[-1]

        if first["completed"] != completed_before + 1:
            blockers.append(
                f"first_completed_counter:{first['completed']}!="
                f"{completed_before + 1}"
            )

        if last["completed"] != TARGET_TOTAL:
            blockers.append(
                f"final_completed_counter:{last['completed']}!={TARGET_TOTAL}"
            )

        if last["remaining"] != 0:
            blockers.append(
                f"final_remaining_counter:{last['remaining']}!=0"
            )

        if last["decision_date"] != TARGET_LAST_DATE:
            blockers.append(
                f"final_decision_date:{last['decision_date']}!="
                f"{TARGET_LAST_DATE}"
            )

        for idx, rec in enumerate(accepted):
            if rec["rows"] != 965:
                blockers.append(
                    f"{rec['decision_date']}:rows:{rec['rows']}!=965"
                )
                break

            if rec["horizons"] != [5, 10, 20, 40, 60]:
                blockers.append(
                    f"{rec['decision_date']}:horizons:{rec['horizons']}"
                )
                break

            if idx > 0:
                prev = accepted[idx - 1]

                if rec["completed"] != prev["completed"] + 1:
                    blockers.append(
                        f"{rec['decision_date']}:completed_counter_not_sequential"
                    )
                    break

                if rec["remaining"] != prev["remaining"] - 1:
                    blockers.append(
                        f"{rec['decision_date']}:remaining_counter_not_sequential"
                    )
                    break
    else:
        blockers.append(
            "no_accepted_dates_emitted"
        )

    control_completed_matches = list(
        CONTROL_COMPLETED_RE.finditer(stdout_text)
    )
    control_remaining_matches = list(
        CONTROL_REMAINING_RE.finditer(stdout_text)
    )

    final_control_completed = (
        int(control_completed_matches[-1].group(1))
        if control_completed_matches
        else None
    )

    final_control_remaining = (
        int(control_remaining_matches[-1].group(1))
        if control_remaining_matches
        else None
    )

    if final_control_completed != TARGET_TOTAL:
        blockers.append(
            f"controlled_stop_completed:{final_control_completed}!="
            f"{TARGET_TOTAL}"
        )

    if final_control_remaining != 0:
        blockers.append(
            f"controlled_stop_remaining:{final_control_remaining}!=0"
        )

    if not progress_path.is_file():
        blockers.append(
            "canonical_progress_missing_after_run"
        )
        after = None
    else:
        after = {
            "sha256": sha256_file(progress_path),
            "bytes": progress_path.stat().st_size,
            "mtime_ns": progress_path.stat().st_mtime_ns,
        }

        if after["sha256"] == before["sha256"]:
            blockers.append(
                "canonical_progress_did_not_advance"
            )

    free_after = free_gib(repo)

    if free_after < HARD_FLOOR_GIB:
        blockers.append(
            f"disk_below_hard_floor_after_run:{free_after:.3f}"
        )

    ready = not blockers

    total_compute_seconds = sum(
        rec["elapsed_seconds"]
        for rec in accepted
    )

    result = {
        "artifact_type":
            "signalforge_v148_optimized_full_materialization_completion",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "V148_OPTIMIZED_FULL_HISTORICAL_MATERIALIZATION_COMPLETE"
            if ready
            else
            "V148_OPTIMIZED_FULL_HISTORICAL_MATERIALIZATION_BLOCKED"
        ),
        "source_evidence":
            str(evidence_path),
        "adapter":
            str(adapter),
        "canonical_root":
            str(canonical_root),
        "progress_before":
            before,
        "progress_after":
            after,
        "completed_before":
            completed_before,
        "remaining_before":
            remaining,
        "new_accepted_date_count":
            len(accepted),
        "first_new_accepted":
            accepted[0] if accepted else None,
        "last_new_accepted":
            accepted[-1] if accepted else None,
        "final_control_completed":
            final_control_completed,
        "final_control_remaining":
            final_control_remaining,
        "target_total":
            TARGET_TOTAL,
        "target_last_date":
            TARGET_LAST_DATE,
        "total_new_date_compute_seconds":
            total_compute_seconds,
        "wall_seconds":
            wall_seconds,
        "free_disk_before_gib":
            free,
        "free_disk_after_gib":
            free_after,
        "stdout":
            str(stdout_path),
        "frozen_forecast_source_mutation":
            False,
        "canonical_materialization_complete":
            ready,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "DOCUMENT_AND_MARK_HISTORICAL_V148_MATERIALIZATION_SUBLAYER_COMPLETE_ACCEPTED"
            if ready
            else
            "RECONCILE_ONLY_REPORTED_FULL_MATERIALIZATION_COMPLETION_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "v148_optimized_full_materialization_completion_v1327.json"
    )

    write_json(result_path, result)

    print()
    print("--- full materialization compact ---")
    print(f"new accepted dates:           {len(accepted)}")
    if accepted:
        print(
            f"first new date:               "
            f"{accepted[0]['decision_date']}"
        )
        print(
            f"last new date:                "
            f"{accepted[-1]['decision_date']}"
        )
        print(
            f"final completed:              "
            f"{accepted[-1]['completed']}"
        )
        print(
            f"final remaining:              "
            f"{accepted[-1]['remaining']}"
        )
    print(
        f"controlled stop completed:    "
        f"{final_control_completed}"
    )
    print(
        f"controlled stop remaining:    "
        f"{final_control_remaining}"
    )
    print(
        f"free disk after GiB:          "
        f"{free_after:.3f}"
    )
    print()

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {result['decision']}")
    print(f"completed_target_dates:       {final_control_completed}")
    print(f"remaining_target_dates:       {final_control_remaining}")
    print(
        f"last_decision_date:           "
        f"{accepted[-1]['decision_date'] if accepted else None}"
    )
    print(
        f"canonical_materialization_complete: "
        f"{ready}"
    )
    print("frozen_forecast_source_mutation: False")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {result['next_gate']}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
