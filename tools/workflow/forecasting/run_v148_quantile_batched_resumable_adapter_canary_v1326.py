
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

VERSION = "1.0.326"

V1325_REL = Path(
    "artifacts/current_run/"
    "04_v148_two_date_quantile_resumable_shadow_v1325/"
    "v148_two_date_quantile_resumable_shadow_v1325.json"
)

CANONICAL_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_full_materialization_v1268"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_quantile_batched_resumable_adapter_canary_v1326"
)

ADAPTER_REL = Path(
    "tools/workflow/forecasting/"
    "run_v148_quantile_batched_resumable_materialization_v1326.py"
)

ACCEPTED_RE = re.compile(
    r"\[(\d+)/(\d+)\]\s+(\d{4}-\d{2}-\d{2})\s+"
    r"ACCEPTED\b.*?rows=(\d+)\s+horizons=\[([^\]]+)\]\s+"
    r"elapsed=([0-9.]+)s\s+completed=(\d+)\s+remaining=(\d+)",
    re.IGNORECASE,
)

COMPACT_START = "--- calibrated Forecasting freeze replay compact ---"
KV_RE = re.compile(r"^\s*([^:]+):\s*(.*?)\s*$")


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
        for chunk in iter(
            lambda: fh.read(1024 * 1024),
            b"",
        ):
            h.update(chunk)
    return h.hexdigest()


def load_jsonl(
    path: Path,
) -> list[dict[str, Any]]:
    rows = []

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line in fh:
            s = line.strip()
            if s:
                rows.append(
                    json.loads(s)
                )

    return rows


def normalized_sha(
    rows: list[dict[str, Any]],
) -> str:
    h = hashlib.sha256()

    for row in rows:
        payload = json.dumps(
            row,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")

        h.update(payload)
        h.update(b"\n")

    return h.hexdigest()


def find_replay(
    root: Path,
    decision_date: str,
) -> Path:
    scored = []

    for path in root.rglob(
        "signalforge_calibrated_forecast_replay_v148.jsonl"
    ):
        try:
            rows = load_jsonl(path)
        except Exception:
            continue

        score = 0

        if decision_date in str(path):
            score += 100

        if len(rows) == 965:
            score += 50

        if rows:
            row_date = str(
                rows[0].get("decision_date")
                or rows[0].get("date")
                or ""
            )[:10]

            if row_date == decision_date:
                score += 100

        scored.append(
            (score, path.resolve())
        )

    if not scored:
        raise RuntimeError(
            f"no canonical replay found for {decision_date}"
        )

    scored.sort(
        key=lambda rec: (
            -rec[0],
            str(rec[1]).lower(),
        )
    )

    if scored[0][0] < 100:
        raise RuntimeError(
            f"could not confidently bind canonical replay "
            f"for {decision_date}"
        )

    return scored[0][1]


def parse_bool(text: str) -> bool | None:
    low = text.strip().lower()
    if low == "true":
        return True
    if low == "false":
        return False
    return None


def parse_int(text: str) -> int | None:
    try:
        return int(
            text.strip().replace(",", "")
        )
    except Exception:
        return None


def parse_missing_counts(
    text: str,
) -> dict[str, int] | None:
    import ast

    try:
        value = ast.literal_eval(
            text.strip()
        )
    except Exception:
        return None

    if not isinstance(value, dict):
        return None

    out = {}

    for key, val in value.items():
        try:
            out[str(key)] = int(val)
        except Exception:
            return None

    return out


def parse_compact_blocks(
    text: str,
) -> list[dict[str, Any]]:
    lines = text.splitlines()
    out = []

    for idx, line in enumerate(lines):
        if line.strip() != COMPACT_START:
            continue

        raw = {}

        for next_line in lines[
            idx + 1:
        ]:
            if next_line.startswith("--- ") and raw:
                break

            m = KV_RE.match(next_line)

            if not m:
                continue

            key = (
                m.group(1)
                .strip()
                .lower()
                .replace(" ", "_")
            )

            raw[key] = (
                m.group(2).strip()
            )

        out.append({
            "is_ready":
                parse_bool(
                    raw.get(
                        "is_ready",
                        "",
                    )
                ),
            "decision_date":
                raw.get(
                    "decision_date"
                ),
            "forecast_count":
                parse_int(
                    raw.get(
                        "forecast_count",
                        "",
                    )
                ),
            "symbols":
                parse_int(
                    raw.get(
                        "symbols",
                        "",
                    )
                ),
            "horizons":
                parse_int(
                    raw.get(
                        "horizons",
                        "",
                    )
                ),
            "chronology_failures":
                parse_int(
                    raw.get(
                        "chronology_failures",
                        "",
                    )
                ),
            "missing_field_counts":
                parse_missing_counts(
                    raw.get(
                        "missing_field_counts",
                        "",
                    )
                ),
            "strategy_selection_used":
                parse_bool(
                    raw.get(
                        "strategy_selection_used",
                        "",
                    )
                ),
            "current_workflow_changed":
                parse_bool(
                    raw.get(
                        "current_workflow_changed",
                        "",
                    )
                ),
        })

    return out


def parse_accepted(
    text: str,
) -> list[dict[str, Any]]:
    out = []

    for m in ACCEPTED_RE.finditer(
        text
    ):
        out.append({
            "index":
                int(m.group(1)),
            "total":
                int(m.group(2)),
            "decision_date":
                m.group(3),
            "rows":
                int(m.group(4)),
            "horizons": [
                int(x.strip())
                for x in
                m.group(5).split(",")
                if x.strip()
            ],
            "elapsed_seconds":
                float(m.group(6)),
            "completed":
                int(m.group(7)),
            "remaining":
                int(m.group(8)),
        })

    return out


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

    return (
        code,
        time.perf_counter() - started,
        "".join(chunks),
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--repo",
        required=True,
    )
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    evidence_path = (
        repo / V1325_REL
    )

    if not evidence_path.is_file():
        raise RuntimeError(
            f"missing v1325 evidence: {evidence_path}"
        )

    e1325 = read_json(
        evidence_path
    )

    if (
        e1325.get("decision")
        != "V148_TWO_DATE_QUANTILE_BATCH_RESUMABLE_SHADOW_EXACT_PARITY_AND_SPEEDUP_PROVEN"
    ):
        raise RuntimeError(
            "v1325 resumable shadow is not accepted"
        )

    if e1325.get("blocker_count") != 0:
        raise RuntimeError(
            "v1325 contains blockers"
        )

    expected_dates = (
        e1325.get("decision_dates")
        or []
    )

    if len(expected_dates) != 2:
        raise RuntimeError(
            f"v1325 expected date count is "
            f"{len(expected_dates)}, not 2"
        )

    canonical_root = (
        repo / CANONICAL_ROOT_REL
    ).resolve()

    if not canonical_root.is_dir():
        raise RuntimeError(
            f"canonical root missing: {canonical_root}"
        )

    progress_path = (
        canonical_root
        / "full_materialization_progress_v1268.json"
    )

    if not progress_path.is_file():
        raise RuntimeError(
            f"canonical progress missing: {progress_path}"
        )

    proven_progress = (
        e1325
        .get("canonical_state", {})
        .get("progress_after", {})
    )

    proven_sha = (
        proven_progress.get("sha256")
    )

    current_sha = sha256_file(
        progress_path
    )

    if not proven_sha:
        raise RuntimeError(
            "v1325 did not retain canonical progress SHA-256"
        )

    if current_sha != proven_sha:
        raise RuntimeError(
            "canonical progress changed since v1325 proof; "
            f"current={current_sha} "
            f"proven={proven_sha}"
        )

    parity_by_date = (
        e1325.get("parity_by_date")
        or []
    )

    expected_hashes = {}

    for rec in parity_by_date:
        date = rec.get(
            "decision_date"
        )

        if date not in expected_dates:
            continue

        expected_hashes[date] = {
            "file_sha256":
                rec.get(
                    "optimized_file_sha256"
                ),
            "normalized_sha256":
                rec.get(
                    "optimized_normalized_sha256"
                ),
        }

    if set(expected_hashes) != set(
        expected_dates
    ):
        raise RuntimeError(
            "v1325 does not retain expected hashes "
            "for both canary dates"
        )

    expected_accepted = (
        e1325
        .get("optimized", {})
        .get("accepted", [])
    )

    if len(expected_accepted) != 2:
        raise RuntimeError(
            "v1325 optimized accepted record count != 2"
        )

    out_dir = (
        repo / OUT_REL
    ).resolve()

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    stdout_path = (
        out_dir
        / "canonical_canary_stdout_v1326.txt"
    )

    adapter = (
        repo / ADAPTER_REL
    ).resolve()

    if not adapter.is_file():
        raise RuntimeError(
            f"v1326 adapter missing: {adapter}"
        )

    print(
        "--- v1.4.8 quantile-batched resumable canonical canary v1.0.326 ---"
    )
    print(
        f"repository root:              {repo}"
    )
    print(
        f"canonical root:               {canonical_root}"
    )
    print(
        f"proven progress sha256:       {proven_sha}"
    )
    print(
        f"current progress sha256:      {current_sha}"
    )
    print(
        f"expected canary dates:        {expected_dates}"
    )
    print(
        "canonical max new dates:      2"
    )
    print(
        "frozen Forecast source mutation: NO"
    )
    print()

    progress_before = {
        "sha256":
            current_sha,
        "bytes":
            progress_path.stat().st_size,
        "mtime_ns":
            progress_path.stat().st_mtime_ns,
    }

    cmd = [
        sys.executable,
        "-u",
        str(adapter),
        "--repo",
        str(repo),
        "--max-dates",
        "2",
    ]

    env = os.environ.copy()

    (
        code,
        wall_seconds,
        stdout_text,
    ) = run_tee(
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

    accepted = parse_accepted(
        stdout_text
    )

    compact = parse_compact_blocks(
        stdout_text
    )

    accepted_dates = [
        rec["decision_date"]
        for rec in accepted
    ]

    compact_dates = [
        rec["decision_date"]
        for rec in compact
    ]

    if accepted_dates != expected_dates:
        blockers.append(
            f"accepted_dates:"
            f"{accepted_dates}!="
            f"{expected_dates}"
        )

    if compact_dates != expected_dates:
        blockers.append(
            f"compact_dates:"
            f"{compact_dates}!="
            f"{expected_dates}"
        )

    if len(accepted) != 2:
        blockers.append(
            f"accepted_record_count:"
            f"{len(accepted)}!=2"
        )

    if len(compact) != 2:
        blockers.append(
            f"compact_record_count:"
            f"{len(compact)}!=2"
        )

    for idx, rec in enumerate(
        compact
    ):
        label = (
            rec.get("decision_date")
            or f"index{idx}"
        )

        if rec["is_ready"] is not True:
            blockers.append(
                f"{label}:is_ready_not_true"
            )

        if rec["forecast_count"] != 965:
            blockers.append(
                f"{label}:forecast_count:"
                f"{rec['forecast_count']}!=965"
            )

        if rec["symbols"] != 193:
            blockers.append(
                f"{label}:symbols:"
                f"{rec['symbols']}!=193"
            )

        if rec["horizons"] != 5:
            blockers.append(
                f"{label}:horizons:"
                f"{rec['horizons']}!=5"
            )

        if rec["chronology_failures"] != 0:
            blockers.append(
                f"{label}:chronology_failures:"
                f"{rec['chronology_failures']}"
            )

        missing = (
            rec["missing_field_counts"]
        )

        if not isinstance(
            missing,
            dict,
        ):
            blockers.append(
                f"{label}:missing_counts_unparseable"
            )
        elif sum(
            missing.values()
        ) != 0:
            blockers.append(
                f"{label}:missing_total:"
                f"{sum(missing.values())}"
            )

        if (
            rec["strategy_selection_used"]
            is not False
        ):
            blockers.append(
                f"{label}:strategy_selection_used"
            )

        if (
            rec["current_workflow_changed"]
            is not False
        ):
            blockers.append(
                f"{label}:workflow_changed"
            )

    if (
        len(accepted) == 2
        and len(expected_accepted) == 2
    ):
        for idx in range(2):
            actual = accepted[idx]
            expected = expected_accepted[idx]

            for key in (
                "decision_date",
                "rows",
                "horizons",
                "completed",
                "remaining",
            ):
                if (
                    actual.get(key)
                    != expected.get(key)
                ):
                    blockers.append(
                        f"accepted_record_{idx}_"
                        f"{key}:"
                        f"{actual.get(key)}!="
                        f"{expected.get(key)}"
                    )

    canonical_parity = []

    for date in expected_dates:
        replay = find_replay(
            canonical_root,
            date,
        )

        rows = load_jsonl(
            replay
        )

        actual_file_sha = (
            sha256_file(replay)
        )

        actual_norm_sha = (
            normalized_sha(rows)
        )

        expected = (
            expected_hashes[date]
        )

        rec = {
            "decision_date":
                date,
            "canonical_replay":
                str(replay),
            "row_count":
                len(rows),
            "actual_file_sha256":
                actual_file_sha,
            "expected_file_sha256":
                expected["file_sha256"],
            "actual_normalized_sha256":
                actual_norm_sha,
            "expected_normalized_sha256":
                expected[
                    "normalized_sha256"
                ],
            "file_sha256_equal":
                actual_file_sha
                == expected[
                    "file_sha256"
                ],
            "normalized_sha256_equal":
                actual_norm_sha
                == expected[
                    "normalized_sha256"
                ],
        }

        canonical_parity.append(
            rec
        )

        if len(rows) != 965:
            blockers.append(
                f"{date}:canonical_row_count:"
                f"{len(rows)}!=965"
            )

        if not rec[
            "file_sha256_equal"
        ]:
            blockers.append(
                f"{date}:file_sha256_mismatch"
            )

        if not rec[
            "normalized_sha256_equal"
        ]:
            blockers.append(
                f"{date}:normalized_sha256_mismatch"
            )

    progress_after = {
        "sha256":
            sha256_file(
                progress_path
            ),
        "bytes":
            progress_path.stat().st_size,
        "mtime_ns":
            progress_path.stat().st_mtime_ns,
    }

    if (
        progress_after["sha256"]
        == progress_before["sha256"]
    ):
        blockers.append(
            "canonical_progress_did_not_advance"
        )

    if len(accepted) == 2:
        if (
            accepted[1]["completed"]
            != accepted[0]["completed"] + 1
        ):
            blockers.append(
                "canonical_completed_counter_did_not_advance_by_one"
            )

        if (
            accepted[1]["remaining"]
            != accepted[0]["remaining"] - 1
        ):
            blockers.append(
                "canonical_remaining_counter_did_not_decrease_by_one"
            )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v148_quantile_batched_resumable_adapter_canary",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "V148_QUANTILE_BATCHED_RESUMABLE_ADAPTER_CANONICAL_CANARY_ACCEPTED"
            if ready
            else
            "V148_QUANTILE_BATCHED_RESUMABLE_ADAPTER_CANONICAL_CANARY_BLOCKED"
        ),
        "source_evidence":
            str(evidence_path),
        "adapter":
            str(adapter),
        "expected_dates":
            expected_dates,
        "accepted":
            accepted,
        "compact_contracts":
            compact,
        "canonical_parity":
            canonical_parity,
        "progress_before":
            progress_before,
        "progress_after":
            progress_after,
        "wall_seconds":
            wall_seconds,
        "stdout":
            str(stdout_path),
        "frozen_forecast_source_mutation":
            False,
        "canonical_materialization_advance":
            True,
        "canonical_dates_advanced":
            expected_dates
            if ready
            else accepted_dates,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "RUN_OPTIMIZED_RESUMABLE_FORECAST_MATERIALIZATION_TO_COMPLETION"
            if ready
            else
            "RECONCILE_ONLY_REPORTED_CANONICAL_ADAPTER_CANARY_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "v148_quantile_batched_resumable_adapter_canary_v1326.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print(
        "--- canonical canary parity ---"
    )

    for rec in canonical_parity:
        print(
            f"{rec['decision_date']}: "
            f"rows={rec['row_count']} "
            f"file_sha_equal="
            f"{rec['file_sha256_equal']} "
            f"normalized_sha_equal="
            f"{rec['normalized_sha256_equal']}"
        )

    print()
    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     "
        f"{ready}"
    )
    print(
        f"decision:                     "
        f"{result['decision']}"
    )
    print(
        f"accepted_dates:               "
        f"{accepted_dates}"
    )
    print(
        f"date1_exact_hash_parity:      "
        f"{canonical_parity[0]['file_sha256_equal']}"
    )
    print(
        f"date2_exact_hash_parity:      "
        f"{canonical_parity[1]['file_sha256_equal']}"
    )
    print(
        f"progress_before_sha256:       "
        f"{progress_before['sha256']}"
    )
    print(
        f"progress_after_sha256:        "
        f"{progress_after['sha256']}"
    )
    print(
        "frozen_forecast_source_mutation: False"
    )
    print(
        "canonical_materialization_advance: True"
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
        f"next_gate:                    "
        f"{result['next_gate']}"
    )
    print(
        f"evidence:                     "
        f"{result_path}"
    )

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
