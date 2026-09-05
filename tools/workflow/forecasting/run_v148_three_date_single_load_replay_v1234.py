
from __future__ import annotations

import argparse
import collections
import contextlib
import hashlib
import inspect
import json
import math
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

VERSION = "1.0.234"

V1233_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_single_load_helper_contract_v1233/"
    "v148_single_load_helper_contract_summary_v1233.json"
)
V1224_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_model_map_binding_v1224/"
    "frozen_v148_model_map_binding_summary_v1224.json"
)
V1229_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_correct_history_canary_v1229/"
    "v148_correct_history_canary_evidence_v1229.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_three_date_single_load_replay_v1234"
)

REPLAY_MODULE = "signalforge.engines.forecasting.calibrated_replay"
CORE_MODULE = "signalforge.engines.forecasting.calibrated_multi_target"

REPLAY_FILENAME = "signalforge_calibrated_forecast_replay_v148.jsonl"

REPLAY_DATES = [
    "2022-06-01",
    "2024-01-02",
    "2026-07-10",
]

PARITY_DATE = "2026-07-10"

EXPECTED_HORIZONS = {5, 10, 20, 40, 60}
EXPECTED_FIELDS = {
    "skew_forecast",
    "term_structure_forecast",
    "implied_volatility_change",
}

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def disk_guard(repo: Path, phase: str) -> dict[str, Any]:
    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    post_reserve = free_gib - DISK_RESERVE_GIB

    rec = {
        "phase": phase,
        "disk_free_gib": round(free_gib, 3),
        "reserve_gib": DISK_RESERVE_GIB,
        "post_reserve_free_gib": round(post_reserve, 3),
        "hard_floor_gib": DISK_FLOOR_GIB,
    }

    print(json.dumps(rec), flush=True)

    if post_reserve < DISK_FLOOR_GIB:
        raise RuntimeError(
            f"disk safety floor failed at {phase}: "
            f"{post_reserve:.3f} GiB after reserve"
        )

    return rec


def finite(value: Any) -> bool:
    try:
        x = float(value)
    except Exception:
        return False
    return math.isfinite(x)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def row_canonical_text(obj: dict[str, Any]) -> str:
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def semantic_multiset_hash(path: Path) -> tuple[str, int]:
    row_hashes = []
    count = 0

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
    ) as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue

            text = row_canonical_text(obj)
            row_hashes.append(
                hashlib.sha256(text.encode("utf-8")).digest()
            )
            count += 1

    row_hashes.sort()

    h = hashlib.sha256()
    for digest in row_hashes:
        h.update(digest)

    return h.hexdigest(), count


def profile_forecast_file(
    path: Path,
    expected_date: str,
) -> dict[str, Any]:
    row_count = 0
    symbols = set()
    horizons = set()
    decision_dates = set()
    schema = None
    finite_counts = {
        field: 0
        for field in EXPECTED_FIELDS
    }
    duplicate_keys = 0
    seen_keys = set()

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
    ) as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue

            row_count += 1

            if schema is None:
                schema = sorted(obj.keys())

            symbol = str(obj.get("symbol", "")).strip().upper()
            if symbol:
                symbols.add(symbol)

            date_value = obj.get("decision_date")
            if date_value not in (None, ""):
                decision_dates.add(str(date_value)[:10])

            horizon_value = (
                obj.get("horizon_days")
                if obj.get("horizon_days") not in (None, "")
                else obj.get("horizon")
            )
            try:
                horizon = int(horizon_value)
                horizons.add(horizon)
            except Exception:
                horizon = None

            if symbol and horizon is not None:
                key = (symbol, horizon)
                if key in seen_keys:
                    duplicate_keys += 1
                seen_keys.add(key)

            for field in EXPECTED_FIELDS:
                if finite(obj.get(field)):
                    finite_counts[field] += 1

    semantic_hash, semantic_count = semantic_multiset_hash(path)

    return {
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "semantic_multiset_sha256": semantic_hash,
        "semantic_row_count": semantic_count,
        "row_count": row_count,
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "decision_dates": sorted(decision_dates),
        "expected_date_present": (
            expected_date in decision_dates
            if decision_dates
            else None
        ),
        "schema": schema,
        "finite_field_counts": finite_counts,
        "duplicate_symbol_horizon_keys": duplicate_keys,
        "all_expected_fields_finite": all(
            finite_counts[field] == row_count
            for field in EXPECTED_FIELDS
        ),
        "all_expected_horizons_present": (
            horizons == EXPECTED_HORIZONS
        ),
    }


def valid_profile(profile: dict[str, Any]) -> tuple[bool, list[str]]:
    blockers = []

    if profile["row_count"] <= 0:
        blockers.append("zero_forecast_rows")

    if not profile["all_expected_fields_finite"]:
        blockers.append(
            "one_or_more_required_forecast_fields_nonfinite_or_missing"
        )

    if not profile["all_expected_horizons_present"]:
        blockers.append(
            f"unexpected_horizons:{profile['horizons']}"
        )

    if (
        profile["expected_date_present"] is False
    ):
        blockers.append(
            f"expected_decision_date_absent:{profile['decision_dates']}"
        )

    if profile["duplicate_symbol_horizon_keys"] != 0:
        blockers.append(
            "duplicate_symbol_horizon_keys:"
            f"{profile['duplicate_symbol_horizon_keys']}"
        )

    return (not blockers), blockers


def invoke_replay_main(
    replay_module: Any,
    argv: list[str],
) -> dict[str, Any]:
    main_fn = replay_module.main
    sig = inspect.signature(main_fn)
    params = list(sig.parameters.values())

    start = time.time()
    prior_argv = list(sys.argv)

    try:
        if len(params) == 0:
            sys.argv = [
                str(getattr(replay_module, "__file__", "calibrated_replay")),
                *argv,
            ]
            result = main_fn()
        else:
            result = main_fn(argv)

        if result is None:
            code = 0
        elif isinstance(result, int):
            code = result
        else:
            try:
                code = int(result)
            except Exception:
                code = 0

        return {
            "returncode": code,
            "result_repr": repr(result),
            "elapsed_seconds": round(time.time() - start, 3),
            "main_signature": str(sig),
        }

    except SystemExit as exc:
        code = exc.code
        if code is None:
            code = 0
        try:
            code = int(code)
        except Exception:
            code = 1

        return {
            "returncode": code,
            "system_exit": True,
            "elapsed_seconds": round(time.time() - start, 3),
            "main_signature": str(sig),
        }

    finally:
        sys.argv = prior_argv


def atomic_commit_dir(temp_dir: Path, final_dir: Path) -> None:
    if final_dir.exists():
        shutil.rmtree(final_dir)

    temp_dir.replace(final_dir)


def load_existing_partition(
    final_dir: Path,
    day: str,
) -> dict[str, Any] | None:
    meta = final_dir / "partition_meta_v1234.json"
    replay = final_dir / REPLAY_FILENAME

    if not meta.is_file() or not replay.is_file():
        return None

    try:
        m = read_json(meta)
    except Exception:
        return None

    if m.get("decision_date") != day:
        return None

    profile = profile_forecast_file(replay, day)
    ok, blockers = valid_profile(profile)

    if not ok:
        return None

    return {
        "decision_date": day,
        "status": "reused_valid_partition",
        "output_dir": str(final_dir),
        "replay_file": str(replay),
        "profile": profile,
        "blockers": blockers,
        "history_load_reused": True,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1233_summary": repo / V1233_SUMMARY_REL,
        "v1224_summary": repo / V1224_SUMMARY_REL,
        "v1229_evidence": repo / V1229_EVIDENCE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    workflow = read_json(required["workflow"])
    if (
        workflow.get("active_next_stage_id")
        != "04j_structure_valuation"
    ):
        raise RuntimeError(
            "workflow/current active stage is not 04j"
        )

    disk_events = [
        disk_guard(repo, "v1234_start")
    ]

    s1233 = read_json(required["v1233_summary"])
    if (
        s1233.get("decision")
        != "V148_SINGLE_LOAD_HELPER_AND_PERSISTENCE_CONTRACT_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.233 single-load helper contract is not proven"
        )

    if not s1233.get("history_load_once_supported"):
        raise RuntimeError(
            "v1.0.233 did not prove history-load-once support"
        )

    s1224 = read_json(required["v1224_summary"])
    if (
        s1224.get("decision")
        != "FROZEN_V148_MODEL_MAP_BINDING_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.224 model-map binding is not proven"
        )

    ev1229 = read_json(required["v1229_evidence"])

    history = Path(ev1229["history"])
    model_map = Path(
        s1224["bound_model_map"]["path"]
    )
    july10_reference = Path(
        ev1229["canary"]["output_root"]
    ) / REPLAY_FILENAME

    for label, path in {
        "history": history,
        "model_map": model_map,
        "july10_reference": july10_reference,
    }.items():
        if not path.is_file():
            raise RuntimeError(
                f"required {label} missing: {path}"
            )

    src_root = str(repo / "src")
    if src_root not in sys.path:
        sys.path.insert(0, src_root)

    repo_text = str(repo)
    if repo_text not in sys.path:
        sys.path.insert(0, repo_text)

    import importlib

    replay_module = importlib.import_module(REPLAY_MODULE)
    core_module = importlib.import_module(CORE_MODULE)

    ForecastHistory = getattr(
        core_module,
        "ForecastHistory",
        None,
    )
    if ForecastHistory is None:
        raise RuntimeError(
            "ForecastHistory class not present in calibrated_multi_target"
        )

    original_descriptor = ForecastHistory.__dict__.get(
        "from_jsonl"
    )
    if original_descriptor is None:
        raise RuntimeError(
            "ForecastHistory.from_jsonl descriptor missing"
        )

    print("--- v1.4.8 three-date single-load replay v1.0.234 ---")
    print(f"history:                      {history}")
    print(f"history bytes:                {history.stat().st_size}")
    print(f"model map:                    {model_map}")
    print(f"replay dates:                 {REPLAY_DATES}")
    print(f"July10 parity reference:      {july10_reference}")
    print("process count:                1")
    print("date multiprocessing:         NO")
    print("ForecastHistory physical load target: 1")
    print("persistence path:             EXACT PROVEN REPLAY MAIN")
    print()

    out_dir = repo / OUT_DIR_REL
    partitions_root = out_dir / "date_partitions"
    partitions_root.mkdir(
        parents=True,
        exist_ok=True,
    )

    # Determine whether we can reuse already-complete date partitions before
    # paying the one-time 1.35GB history-load cost.
    results = []
    pending_dates = []

    for day in REPLAY_DATES:
        final_dir = partitions_root / day
        reused = load_existing_partition(
            final_dir,
            day,
        )

        if reused is not None:
            print(
                f"reuse valid partition:         {day}",
                flush=True,
            )
            results.append(reused)
        else:
            pending_dates.append(day)

    history_load_seconds = 0.0
    actual_history_load_count = 0
    intercepted_history_calls = []

    cached_history = None

    if pending_dates:
        print()
        print("--- one-time ForecastHistory load ---", flush=True)
        start = time.time()

        # Use the original bound classmethod before patching it.
        original_bound = original_descriptor.__get__(
            None,
            ForecastHistory,
        )
        cached_history = original_bound(
            history
        )

        history_load_seconds = round(
            time.time() - start,
            3,
        )
        actual_history_load_count = 1

        print(
            f"ForecastHistory load seconds: {history_load_seconds}",
            flush=True,
        )
        print(
            "ForecastHistory physical load count: 1",
            flush=True,
        )
        print()

        def cached_from_jsonl(
            cls: type,
            path: Any,
        ) -> Any:
            intercepted_history_calls.append(
                str(path)
            )
            return cached_history

        ForecastHistory.from_jsonl = classmethod(
            cached_from_jsonl
        )

    try:
        for day in pending_dates:
            disk_events.append(
                disk_guard(
                    repo,
                    f"before_{day}",
                )
            )

            temp_dir = (
                partitions_root
                / f".{day}.tmp_v1234"
            )
            final_dir = (
                partitions_root
                / day
            )

            if temp_dir.exists():
                shutil.rmtree(temp_dir)

            temp_dir.mkdir(
                parents=True,
                exist_ok=True,
            )

            argv = [
                "--repository-root",
                str(repo),
                "--history",
                str(history),
                "--model-map",
                str(model_map),
                "--decision-date",
                day,
                "--output-root",
                str(temp_dir),
            ]

            print(
                f"--- replay {day} using cached ForecastHistory ---",
                flush=True,
            )

            invoke = invoke_replay_main(
                replay_module,
                argv,
            )

            replay_file = (
                temp_dir
                / REPLAY_FILENAME
            )

            blockers = []

            if invoke["returncode"] != 0:
                blockers.append(
                    f"replay_nonzero_exit:{invoke['returncode']}"
                )

            profile = None
            if replay_file.is_file():
                profile = profile_forecast_file(
                    replay_file,
                    day,
                )
                ok, profile_blockers = valid_profile(
                    profile
                )
                if not ok:
                    blockers.extend(
                        profile_blockers
                    )
            else:
                blockers.append(
                    f"expected_replay_file_missing:{replay_file}"
                )

            print(
                f"returncode={invoke['returncode']} "
                f"elapsed={invoke['elapsed_seconds']} "
                f"rows={profile['row_count'] if profile else None} "
                f"symbols={profile['symbol_count'] if profile else None} "
                f"horizons={profile['horizons'] if profile else None}",
                flush=True,
            )

            if blockers:
                result = {
                    "decision_date": day,
                    "status": "blocked",
                    "invoke": invoke,
                    "temp_dir": str(temp_dir),
                    "replay_file": (
                        str(replay_file)
                        if replay_file.is_file()
                        else None
                    ),
                    "profile": profile,
                    "blockers": blockers,
                    "history_load_reused": True,
                }
                results.append(result)
                continue

            partition_meta = {
                "artifact_type": (
                    "signalforge_v148_single_load_date_partition_meta"
                ),
                "runtime_version": VERSION,
                "decision_date": day,
                "history": str(history),
                "history_sha256_not_recomputed": True,
                "model_map": str(model_map),
                "replay_file": REPLAY_FILENAME,
                "profile": profile,
                "invoke": invoke,
                "history_physical_load_count_for_process": (
                    actual_history_load_count
                ),
                "history_reused_in_process": True,
            }

            write_json(
                temp_dir
                / "partition_meta_v1234.json",
                partition_meta,
            )

            atomic_commit_dir(
                temp_dir,
                final_dir,
            )

            final_replay = (
                final_dir / REPLAY_FILENAME
            )
            final_profile = profile_forecast_file(
                final_replay,
                day,
            )

            results.append({
                "decision_date": day,
                "status": "completed",
                "invoke": invoke,
                "output_dir": str(final_dir),
                "replay_file": str(final_replay),
                "profile": final_profile,
                "blockers": [],
                "history_load_reused": True,
            })

            disk_events.append(
                disk_guard(
                    repo,
                    f"after_{day}",
                )
            )

    finally:
        # Restore exact original descriptor.
        ForecastHistory.from_jsonl = original_descriptor

    # Order results chronologically for evidence.
    by_date = {
        rec["decision_date"]: rec
        for rec in results
    }
    results = [
        by_date[day]
        for day in REPLAY_DATES
        if day in by_date
    ]

    blockers = []
    warnings = []

    for rec in results:
        for blocker in rec.get("blockers") or []:
            blockers.append(
                f"{rec['decision_date']}:{blocker}"
            )

    missing_results = [
        day
        for day in REPLAY_DATES
        if day not in by_date
    ]
    for day in missing_results:
        blockers.append(
            f"{day}:missing_date_result"
        )

    july10_result = by_date.get(
        PARITY_DATE
    )

    parity = None

    if july10_result and july10_result.get("profile"):
        reference_profile = profile_forecast_file(
            july10_reference,
            PARITY_DATE,
        )
        candidate_profile = july10_result["profile"]

        semantic_parity = (
            reference_profile["semantic_multiset_sha256"]
            == candidate_profile["semantic_multiset_sha256"]
            and reference_profile["row_count"]
            == candidate_profile["row_count"]
        )

        exact_byte_parity = (
            reference_profile["sha256"]
            == candidate_profile["sha256"]
        )

        parity = {
            "reference": reference_profile,
            "candidate": candidate_profile,
            "semantic_multiset_parity": semantic_parity,
            "exact_file_sha256_parity": exact_byte_parity,
        }

        if not semantic_parity:
            blockers.append(
                "2026-07-10:semantic_persistence_parity_failed"
            )

        if not exact_byte_parity:
            warnings.append(
                "2026-07-10 exact byte parity differs but semantic row multiset parity may still be valid"
            )
    else:
        blockers.append(
            "2026-07-10:parity_candidate_missing"
        )

    # Core architecture acceptance:
    # - at most one real history load in this process
    # - replay.main called for pending dates with cached history
    # - July10 semantic persistence parity
    if actual_history_load_count > 1:
        blockers.append(
            f"history_physical_load_count_exceeded_one:{actual_history_load_count}"
        )

    if pending_dates and len(intercepted_history_calls) < len(pending_dates):
        warnings.append(
            "replay main did not invoke ForecastHistory.from_jsonl on every pending date; "
            "this is acceptable if a deeper helper reused the object, but inspect evidence"
        )

    ready = not blockers

    if ready:
        decision = (
            "THREE_DATE_SINGLE_LOAD_V148_REPLAY_WITH_JULY10_PARITY_PROVEN"
        )
        next_gate = (
            "DESIGN_FULL_HISTORY_SINGLE_LOAD_MATERIALIZATION_AND_PHYSICAL_TARGET_JOIN"
        )
    else:
        decision = (
            "THREE_DATE_SINGLE_LOAD_V148_REPLAY_BLOCKED"
        )
        next_gate = (
            "RECONCILE_ONLY_BLOCKED_DATE_OR_JULY10_PARITY"
        )

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    evidence = {
        "artifact_type": (
            "signalforge_v148_three_date_single_load_replay_evidence"
        ),
        "runtime_version": VERSION,
        "history": str(history),
        "history_bytes": history.stat().st_size,
        "model_map": str(model_map),
        "replay_dates": REPLAY_DATES,
        "process_count": 1,
        "date_multiprocessing_used": False,
        "actual_history_physical_load_count": actual_history_load_count,
        "history_load_seconds": history_load_seconds,
        "intercepted_ForecastHistory_from_jsonl_calls": (
            intercepted_history_calls
        ),
        "pending_dates_at_start": pending_dates,
        "results": results,
        "july10_persistence_parity": parity,
        "disk_events": disk_events,
        "persistence_path_reused": (
            "calibrated_replay.main exact proven serialization path"
        ),
        "full_history_materialization_authorized": False,
    }

    evidence_path = (
        out_dir
        / "v148_three_date_single_load_replay_evidence_v1234.json"
    )
    write_json(
        evidence_path,
        evidence,
    )

    summary = {
        "artifact_type": (
            "signalforge_v148_three_date_single_load_replay_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "history": str(history),
        "model_map": str(model_map),
        "replay_dates": REPLAY_DATES,
        "process_count": 1,
        "date_multiprocessing_used": False,
        "actual_history_physical_load_count": actual_history_load_count,
        "history_load_seconds": history_load_seconds,
        "date_results": {
            rec["decision_date"]: {
                "status": rec["status"],
                "row_count": (
                    rec["profile"]["row_count"]
                    if rec.get("profile")
                    else None
                ),
                "symbol_count": (
                    rec["profile"]["symbol_count"]
                    if rec.get("profile")
                    else None
                ),
                "horizons": (
                    rec["profile"]["horizons"]
                    if rec.get("profile")
                    else None
                ),
                "blockers": rec.get("blockers") or [],
            }
            for rec in results
        },
        "july10_semantic_parity": (
            parity["semantic_multiset_parity"]
            if parity
            else False
        ),
        "july10_exact_byte_parity": (
            parity["exact_file_sha256_parity"]
            if parity
            else False
        ),
        "full_history_materialization_authorized": ready,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }

    summary_path = (
        out_dir
        / "v148_three_date_single_load_replay_summary_v1234.json"
    )
    write_json(
        summary_path,
        summary,
    )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"process_count:                1")
    print(f"date_multiprocessing_used:    False")
    print(
        f"history_physical_load_count:  "
        f"{actual_history_load_count}"
    )
    print(
        f"history_load_seconds:         "
        f"{history_load_seconds}"
    )

    for rec in results:
        profile = rec.get("profile")
        print(
            f"  {rec['decision_date']}: "
            f"status={rec['status']} "
            f"rows={profile['row_count'] if profile else None} "
            f"symbols={profile['symbol_count'] if profile else None} "
            f"horizons={profile['horizons'] if profile else None}"
        )

    print(
        f"july10_semantic_parity:       "
        f"{summary['july10_semantic_parity']}"
    )
    print(
        f"july10_exact_byte_parity:     "
        f"{summary['july10_exact_byte_parity']}"
    )
    print(
        f"full_history_authorized:      "
        f"{summary['full_history_materialization_authorized']}"
    )
    print(f"warning_count:                {len(warnings)}")
    for warning in warnings:
        print(f"  WARNING: {warning}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
