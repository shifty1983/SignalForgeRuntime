
from __future__ import annotations

import argparse
import ast
import gc
import hashlib
import importlib
import importlib.util
import json
import math
import os
import shutil
import sys
import time
import types
from pathlib import Path
from typing import Any

VERSION = "1.0.265"

REPLAY_FILENAME = "signalforge_calibrated_forecast_replay_v148.jsonl"
REPLAY_SUMMARY_FILENAME = "calibrated_multi_target_forecast_replay_summary.json"
PARTITION_ACCEPTANCE_FILENAME = "partition_acceptance_v1265.json"

V1262_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_restart_timezone_boundary_repair_v1262/"
    "v148_restart_timezone_safe_eager_state_priming_summary_v1262.json"
)
V1260_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_final_pre_full_history_canary_v1260/"
    "v148_final_pre_full_history_canary_summary_v1260.json"
)
V1257_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_sparse_wide_materialization_contract_reconciliation_v1257/"
    "v148_sparse_wide_materialization_contract_reconciliation_summary_v1257.json"
)
V1264_DATES_REL = Path(
    "artifacts/current_run/04_v148_forecast_warmup_frontier_v1264/"
    "forecast_eligible_required_dates_v1264.json"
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
V1262_RUNNER_REL = Path(
    "tools/workflow/forecasting/"
    "run_v148_restart_timezone_boundary_repair_v1262.py"
)

CONTROL_ROOT_REL = Path(
    "artifacts/current_run/04_v148_final_pre_full_history_canary_v1260"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_full_forecast_eligible_materialization_v1265"
)

CORE_MODULE = "signalforge.engines.forecasting.calibrated_multi_target"
REPLAY_MODULE = "signalforge.engines.forecasting.calibrated_replay"
HISTORY_CLASS_NAME = "ChronologySafeForecastHistoryStore"

TARGET = "expected_return"

EXPECTED_ROWS = 965
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = {5, 10, 20, 40, 60}
EXPECTED_FIELDS = (
    "implied_volatility_change",
    "skew_forecast",
    "term_structure_forecast",
)

CONTROL_DATES = (
    "2022-06-01",
    "2024-01-02",
    "2026-07-10",
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

PROGRESS_FILENAME = "full_materialization_progress_v1265.json"
FINAL_SUMMARY_FILENAME = "full_materialization_summary_v1265.json"
FINAL_EVIDENCE_FILENAME = "full_materialization_evidence_v1265.json"


def read_json(path: Path) -> Any:
    return json.loads(
        path.read_text(
            encoding="utf-8-sig",
            errors="ignore",
        )
    )


def atomic_write_json(
    path: Path,
    obj: Any,
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    tmp = path.with_name(
        path.name
        + f".tmp.{os.getpid()}"
    )

    tmp.write_text(
        json.dumps(
            obj,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )

    tmp.replace(
        path
    )


def disk_status(
    repo: Path,
) -> dict[str, Any]:
    free_gib = (
        shutil.disk_usage(
            repo
        ).free
        / (1024 ** 3)
    )

    post_reserve = (
        free_gib
        - DISK_RESERVE_GIB
    )

    return {
        "disk_free_gib": round(
            free_gib,
            3,
        ),
        "reserve_gib": (
            DISK_RESERVE_GIB
        ),
        "post_reserve_free_gib": round(
            post_reserve,
            3,
        ),
        "hard_floor_gib": (
            DISK_FLOOR_GIB
        ),
        "is_safe": (
            post_reserve
            >= DISK_FLOOR_GIB
        ),
    }


def require_disk_safe(
    repo: Path,
    phase: str,
) -> dict[str, Any]:
    rec = {
        "phase": phase,
        **disk_status(
            repo
        ),
    }

    if not rec[
        "is_safe"
    ]:
        raise RuntimeError(
            "disk safety floor failed at "
            f"{phase}: "
            f"{rec['post_reserve_free_gib']} GiB "
            "after reserve"
        )

    return rec


def sha256_file(
    path: Path,
) -> str:
    h = hashlib.sha256()

    with path.open(
        "rb"
    ) as fh:
        while True:
            block = fh.read(
                1024
                * 1024
            )

            if not block:
                break

            h.update(
                block
            )

    return h.hexdigest()


def finite(
    value: Any,
) -> bool:
    try:
        return math.isfinite(
            float(
                value
            )
        )
    except Exception:
        return False


def profile_forecast_file(
    path: Path,
    expected_date: str,
    *,
    with_hash: bool = True,
) -> dict[str, Any]:
    rows = 0
    symbols = set()
    horizons = set()
    dates = set()
    keys = set()
    duplicates = 0

    missing = {
        field: 0
        for field
        in EXPECTED_FIELDS
    }

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
    ) as fh:
        for line in fh:
            s = line.strip()

            if not s:
                continue

            obj = json.loads(
                s
            )

            if not isinstance(
                obj,
                dict,
            ):
                continue

            rows += 1

            symbol = str(
                obj.get(
                    "symbol",
                    "",
                )
            ).strip().upper()

            if symbol:
                symbols.add(
                    symbol
                )

            raw_date = obj.get(
                "decision_date"
            )

            if raw_date not in (
                None,
                "",
            ):
                dates.add(
                    str(
                        raw_date
                    )[:10]
                )

            raw_horizon = (
                obj.get(
                    "horizon_days"
                )
                if obj.get(
                    "horizon_days"
                )
                not in (
                    None,
                    "",
                )
                else obj.get(
                    "horizon"
                )
            )

            try:
                horizon = int(
                    raw_horizon
                )
                horizons.add(
                    horizon
                )
            except Exception:
                horizon = None

            if (
                symbol
                and horizon
                is not None
            ):
                key = (
                    symbol,
                    horizon,
                )

                if key in keys:
                    duplicates += 1

                keys.add(
                    key
                )

            forecast = obj.get(
                "forecast"
            )

            if not isinstance(
                forecast,
                dict,
            ):
                forecast = {}

            for field in EXPECTED_FIELDS:
                if not finite(
                    forecast.get(
                        field
                    )
                ):
                    missing[
                        field
                    ] += 1

    profile = {
        "path": str(
            path
        ),
        "size_bytes": (
            path.stat().st_size
        ),
        "row_count": (
            rows
        ),
        "symbol_count": len(
            symbols
        ),
        "horizons": sorted(
            horizons
        ),
        "decision_dates": sorted(
            dates
        ),
        "duplicate_symbol_horizon_keys": (
            duplicates
        ),
        "missing_required_surface_field_counts": (
            missing
        ),
        "expected_decision_date": (
            expected_date
        ),
    }

    if with_hash:
        profile[
            "sha256"
        ] = sha256_file(
            path
        )

    return profile


def profile_blockers(
    profile: dict[str, Any],
    expected_date: str,
) -> list[str]:
    blockers = []

    if profile[
        "row_count"
    ] != EXPECTED_ROWS:
        blockers.append(
            "forecast_row_count_not_"
            f"{EXPECTED_ROWS}:"
            f"{profile['row_count']}"
        )

    if profile[
        "symbol_count"
    ] != EXPECTED_SYMBOLS:
        blockers.append(
            "forecast_symbol_count_not_"
            f"{EXPECTED_SYMBOLS}:"
            f"{profile['symbol_count']}"
        )

    if set(
        profile[
            "horizons"
        ]
    ) != EXPECTED_HORIZONS:
        blockers.append(
            "forecast_horizons_not_expected:"
            f"{profile['horizons']}"
        )

    if profile[
        "decision_dates"
    ] != [
        expected_date
    ]:
        blockers.append(
            "forecast_decision_dates_not_exact:"
            f"{profile['decision_dates']}"
        )

    if (
        profile[
            "duplicate_symbol_horizon_keys"
        ]
        != 0
    ):
        blockers.append(
            "duplicate_symbol_horizon_keys:"
            f"{profile['duplicate_symbol_horizon_keys']}"
        )

    for (
        field,
        count,
    ) in profile[
        "missing_required_surface_field_counts"
    ].items():
        if count != 0:
            blockers.append(
                "missing_or_nonfinite_"
                f"{field}:{count}"
            )

    return blockers


def partition_dir(
    root: Path,
    decision_date: str,
) -> Path:
    return (
        root
        / (
            "decision_date="
            + decision_date
        )
    )


def control_reference(
    repo: Path,
    decision_date: str,
) -> Path | None:
    if (
        decision_date
        not in CONTROL_DATES
    ):
        return None

    return (
        repo
        / CONTROL_ROOT_REL
        / (
            "chronological_"
            + decision_date
        )
        / REPLAY_FILENAME
    )


def validate_partition(
    repo: Path,
    root: Path,
    decision_date: str,
    *,
    require_acceptance_file: bool,
) -> dict[str, Any]:
    pdir = partition_dir(
        root,
        decision_date,
    )

    replay_path = (
        pdir
        / REPLAY_FILENAME
    )
    acceptance_path = (
        pdir
        / PARTITION_ACCEPTANCE_FILENAME
    )

    blockers = []

    if not pdir.is_dir():
        blockers.append(
            "partition_directory_missing"
        )

        return {
            "decision_date": (
                decision_date
            ),
            "is_ready": False,
            "blockers": blockers,
            "partition_dir": str(
                pdir
            ),
        }

    if not replay_path.is_file():
        blockers.append(
            "forecast_replay_missing"
        )

        return {
            "decision_date": (
                decision_date
            ),
            "is_ready": False,
            "blockers": blockers,
            "partition_dir": str(
                pdir
            ),
        }

    profile = profile_forecast_file(
        replay_path,
        decision_date,
        with_hash=True,
    )

    blockers.extend(
        profile_blockers(
            profile,
            decision_date,
        )
    )

    acceptance = None

    if acceptance_path.is_file():
        try:
            acceptance = read_json(
                acceptance_path
            )
        except Exception as exc:
            blockers.append(
                "partition_acceptance_json_invalid:"
                f"{type(exc).__name__}"
            )

        if isinstance(
            acceptance,
            dict,
        ):
            if (
                acceptance.get(
                    "decision_date"
                )
                != decision_date
            ):
                blockers.append(
                    "partition_acceptance_date_mismatch"
                )

            if (
                acceptance.get(
                    "forecast_sha256"
                )
                != profile.get(
                    "sha256"
                )
            ):
                blockers.append(
                    "partition_acceptance_sha256_mismatch"
                )

    elif require_acceptance_file:
        blockers.append(
            "partition_acceptance_file_missing"
        )

    control = (
        control_reference(
            repo,
            decision_date,
        )
    )
    control_parity = None

    if control is not None:
        if not control.is_file():
            blockers.append(
                "accepted_control_reference_missing:"
                f"{control}"
            )
        else:
            control_sha256 = (
                sha256_file(
                    control
                )
            )

            control_parity = (
                profile.get(
                    "sha256"
                )
                == control_sha256
            )

            if not control_parity:
                blockers.append(
                    "accepted_control_exact_byte_parity_failed"
                )

    return {
        "decision_date": (
            decision_date
        ),
        "is_ready": (
            not blockers
        ),
        "blockers": (
            blockers
        ),
        "partition_dir": str(
            pdir
        ),
        "profile": (
            profile
        ),
        "control_exact_byte_parity": (
            control_parity
        ),
    }


def clean_stale_temp_dirs(
    root: Path,
) -> list[str]:
    removed = []

    if not root.is_dir():
        return removed

    for path in root.iterdir():
        if (
            path.is_dir()
            and path.name.startswith(
                ".tmp_decision_date="
            )
        ):
            shutil.rmtree(
                path
            )
            removed.append(
                str(
                    path
                )
            )

    return removed


def scan_completed_prefix(
    repo: Path,
    root: Path,
    dates: list[str],
) -> dict[str, Any]:
    existing = {}

    for decision_date in dates:
        pdir = partition_dir(
            root,
            decision_date,
        )

        if pdir.is_dir():
            existing[
                decision_date
            ] = validate_partition(
                repo,
                root,
                decision_date,
                require_acceptance_file=True,
            )

    bad_existing = {
        day: rec
        for (
            day,
            rec,
        ) in existing.items()
        if not rec[
            "is_ready"
        ]
    }

    if bad_existing:
        first_day = sorted(
            bad_existing
        )[0]

        raise RuntimeError(
            "existing full-history partition failed validation: "
            f"{first_day}: "
            f"{bad_existing[first_day]['blockers']}"
        )

    completed = []

    for decision_date in dates:
        if decision_date in existing:
            completed.append(
                decision_date
            )
        else:
            break

    completed_set = set(
        completed
    )

    later_existing = [
        day
        for day in existing
        if day not in completed_set
    ]

    if later_existing:
        raise RuntimeError(
            "existing accepted partitions are not a contiguous "
            "prefix of the required date manifest; first later date: "
            f"{sorted(later_existing)[0]}"
        )

    return {
        "completed_dates": (
            completed
        ),
        "completed_count": len(
            completed
        ),
        "last_completed_date": (
            completed[-1]
            if completed
            else None
        ),
        "validated_existing_partition_count": len(
            existing
        ),
    }


def load_accepted_repair_module(
    path: Path,
) -> Any:
    name = (
        "_signalforge_v1262_accepted_runtime"
    )

    spec = importlib.util.spec_from_file_location(
        name,
        path,
    )

    if (
        spec is None
        or spec.loader
        is None
    ):
        raise RuntimeError(
            "unable to load accepted v1.0.262 runtime module"
        )

    module = importlib.util.module_from_spec(
        spec
    )

    sys.modules[
        name
    ] = module

    spec.loader.exec_module(
        module
    )

    return module


def build_progress(
    *,
    dates: list[str],
    completed_count: int,
    current_date: str | None,
    current_date_index: int | None,
    run_started_monotonic: float,
    session_started_monotonic: float,
    session_completed_count: int,
    last_elapsed_seconds: float | None,
    latest_date: str | None,
    latest_profile: dict[str, Any] | None,
    adapter: Any,
    prefix_cache: Any,
    history_load_seconds: float,
    resume_prime: dict[str, Any] | None,
    control_parity: dict[str, bool],
    status: str,
    repo: Path,
) -> dict[str, Any]:
    now = time.perf_counter()

    total_count = len(
        dates
    )

    remaining = (
        total_count
        - completed_count
    )

    session_elapsed = (
        now
        - session_started_monotonic
    )

    completed_this_session = (
        session_completed_count
    )

    avg_session_seconds = (
        session_elapsed
        / completed_this_session
        if completed_this_session
        > 0
        else None
    )

    projected_remaining_seconds = (
        avg_session_seconds
        * remaining
        if avg_session_seconds
        is not None
        else None
    )

    return {
        "artifact_type": (
            "signalforge_v148_full_forecast_eligible_historical_materialization_progress"
        ),
        "runtime_version": (
            VERSION
        ),
        "status": (
            status
        ),
        "required_date_count": (
            total_count
        ),
        "completed_date_count": (
            completed_count
        ),
        "remaining_date_count": (
            remaining
        ),
        "completion_fraction": (
            completed_count
            / total_count
            if total_count
            else 0.0
        ),
        "current_date": (
            current_date
        ),
        "current_date_index_1_based": (
            current_date_index
        ),
        "latest_completed_date": (
            latest_date
        ),
        "last_date_elapsed_seconds": (
            last_elapsed_seconds
        ),
        "session_completed_date_count": (
            completed_this_session
        ),
        "session_elapsed_seconds": (
            session_elapsed
        ),
        "session_average_seconds_per_completed_date": (
            avg_session_seconds
        ),
        "projected_remaining_seconds_from_session_average": (
            projected_remaining_seconds
        ),
        "total_process_elapsed_seconds": (
            now
            - run_started_monotonic
        ),
        "history_load_seconds": (
            history_load_seconds
        ),
        "resume_prime": (
            resume_prime
        ),
        "adapter": {
            "state_key_count": len(
                adapter.state
            ),
            "rows_primed": (
                adapter.rows_primed
            ),
            "rows_advanced": (
                adapter.rows_advanced
            ),
            "completed_calls": (
                adapter.completed_call_count
            ),
            "summarize_proxy_calls": (
                adapter.summarize_proxy_call_count
            ),
            "original_fallbacks": (
                adapter.original_fallback_count
            ),
            "decreasing_asof_count": (
                adapter.decreasing_asof_count
            ),
            "proxy_iter_row_yields": (
                adapter.proxy_iter_row_yield_count
            ),
            "summary_cache_entries_current": len(
                adapter.summary_cache
            ),
        },
        "expected_return_cache": {
            "global_key_count": len(
                prefix_cache.values
            ),
            "build_seconds": (
                prefix_cache.build_seconds
            ),
            "queries": (
                prefix_cache.query_count
            ),
            "hits": (
                prefix_cache.hit_count
            ),
            "misses": (
                prefix_cache.miss_count
            ),
        },
        "control_exact_byte_parity": (
            control_parity
        ),
        "latest_profile": (
            latest_profile
        ),
        "disk": (
            disk_status(
                repo
            )
        ),
        "full_history_materialization_authorized": True,
    }


def main() -> int:
    ap = argparse.ArgumentParser()

    ap.add_argument(
        "--repo",
        required=True,
    )

    ap.add_argument(
        "--max-dates",
        type=int,
        default=None,
        help=(
            "Optional operational stop after N newly completed dates. "
            "Omit for the full 1,282-date run. This does not alter the "
            "required manifest and is only for controlled interruption."
        ),
    )

    args = ap.parse_args()

    repo = Path(
        args.repo
    ).resolve()

    required = {
        "v1262_summary": (
            repo
            / V1262_SUMMARY_REL
        ),
        "v1260_summary": (
            repo
            / V1260_SUMMARY_REL
        ),
        "v1257_summary": (
            repo
            / V1257_SUMMARY_REL
        ),
        "v1264_dates": (
            repo
            / V1264_DATES_REL
        ),
        "v1224_summary": (
            repo
            / V1224_SUMMARY_REL
        ),
        "v1229_evidence": (
            repo
            / V1229_EVIDENCE_REL
        ),
        "workflow": (
            repo
            / WORKFLOW_STATUS_REL
        ),
        "v1262_runner": (
            repo
            / V1262_RUNNER_REL
        ),
    }

    for (
        label,
        path,
    ) in required.items():
        if not path.is_file():
            raise RuntimeError(
                "missing required "
                f"{label}: {path}"
            )

    workflow = read_json(
        required[
            "workflow"
        ]
    )

    if (
        workflow.get(
            "active_next_stage_id"
        )
        != "04j_structure_valuation"
    ):
        raise RuntimeError(
            "workflow/current active stage is not 04j"
        )

    s1262 = read_json(
        required[
            "v1262_summary"
        ]
    )
    s1260 = read_json(
        required[
            "v1260_summary"
        ]
    )
    s1257 = read_json(
        required[
            "v1257_summary"
        ]
    )
    dates_manifest = read_json(
        required[
            "v1264_dates"
        ]
    )
    s1224 = read_json(
        required[
            "v1224_summary"
        ]
    )
    ev1229 = read_json(
        required[
            "v1229_evidence"
        ]
    )

    if (
        s1262.get(
            "decision"
        )
        != (
            "RESTART_TIMEZONE_SAFE_EAGER_STATE_PRIMING_EXACT_PARITY_PROVEN"
        )
        or not s1262.get(
            "full_history_materialization_authorized"
        )
    ):
        raise RuntimeError(
            "v1.0.262 has not authorized full historical materialization"
        )

    if not (
        s1260.get(
            "phase_a_three_date_ready"
        )
        and s1260.get(
            "phase_a_all_exact_byte_parity"
        )
    ):
        raise RuntimeError(
            "v1.0.260 three-date chronological carry-forward is not proven"
        )

    if (
        s1257.get(
            "decision"
        )
        != (
            "REQUIRED_DATE_SET_AND_SPARSE_WIDE_MATERIALIZATION_DESIGN_PROVEN"
        )
    ):
        raise RuntimeError(
            "v1.0.257 required date-set design is not proven"
        )

    dates = list(
        dates_manifest.get(
            "dates"
        )
        or []
    )

    target_eligible_count = int(
        dates_manifest.get(
            "target_eligible_date_count"
        )
        or 0
    )
    warmup_excluded_dates = list(
        dates_manifest.get(
            "forecast_warmup_excluded_dates"
        )
        or []
    )
    forecast_eligible_count = int(
        dates_manifest.get(
            "forecast_eligible_date_count"
        )
        or 0
    )

    if (
        dates_manifest.get(
            "decision"
        )
        != "FORECAST_WARMUP_FRONTIER_BOUND"
        or not dates_manifest.get(
            "full_forecast_eligible_materialization_authorized"
        )
    ):
        raise RuntimeError(
            "v1.0.264 Forecast warm-up frontier has not authorized materialization"
        )

    if (
        target_eligible_count
        != 1282
        or forecast_eligible_count
        != len(
            dates
        )
        or not dates
        or dates
        != sorted(
            dates
        )
        or len(
            dates
        )
        != len(
            set(
                dates
            )
        )
    ):
        raise RuntimeError(
            "Forecast-eligible date manifest is not exact sorted unique "
            "or does not reconcile to the accepted 1,282 target-eligible dates"
        )

    if (
        dates[0]
        != dates_manifest.get(
            "first_forecast_eligible_date"
        )
        or dates[-1]
        != "2026-07-10"
        or (
            len(
                warmup_excluded_dates
            )
            + len(
                dates
            )
        )
        != 1282
    ):
        raise RuntimeError(
            "Forecast-eligible manifest frontier/range does not reconcile "
            "to the target-eligible calendar"
        )

    history = Path(
        ev1229[
            "history"
        ]
    )
    model_map = Path(
        s1224[
            "bound_model_map"
        ]["path"]
    )

    for (
        label,
        path,
    ) in {
        "history": history,
        "model_map": (
            model_map
        ),
    }.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    for control_date in CONTROL_DATES:
        control = control_reference(
            repo,
            control_date,
        )

        if (
            control is None
            or not control.is_file()
        ):
            raise RuntimeError(
                "accepted control replay missing for "
                f"{control_date}: {control}"
            )

    require_disk_safe(
        repo,
        "v1265_start",
    )

    out_root = (
        repo
        / OUT_DIR_REL
    )
    out_root.mkdir(
        parents=True,
        exist_ok=True,
    )

    stale_removed = (
        clean_stale_temp_dirs(
            out_root
        )
    )

    print(
        "--- v1.4.8 FULL Forecast-eligible historical materialization v1.0.265 ---"
    )
    print(
        f"repository root:              {repo}"
    )
    print(
        f"output root:                  {out_root}"
    )
    print(
        f"history:                      {history}"
    )
    print(
        f"model map:                    {model_map}"
    )
    print(
        f"target-eligible date count:   {target_eligible_count}"
    )
    print(
        f"warmup-excluded date count:   {len(warmup_excluded_dates)}"
    )
    print(
        f"Forecast-eligible date count: {len(dates)}"
    )
    print(
        f"date range:                   {dates[0]} -> {dates[-1]}"
    )
    print(
        "date multiprocessing:         NO"
    )
    print(
        "history physical loads/session: 1"
    )
    print(
        "atomic per-date partitions:  YES"
    )
    print(
        "restart direct priming:       YES"
    )
    print(
        "frozen Forecast source edit: NO"
    )
    print(
        f"stale temp dirs removed:      {len(stale_removed)}"
    )

    if args.max_dates is not None:
        print(
            f"operational max new dates:    {args.max_dates}"
        )

    print()

    print(
        "--- validate existing accepted partition prefix ---",
        flush=True,
    )

    prefix = scan_completed_prefix(
        repo,
        out_root,
        dates,
    )

    completed_count = (
        prefix[
            "completed_count"
        ]
    )
    last_completed_date = (
        prefix[
            "last_completed_date"
        ]
    )

    print(
        f"validated completed dates:    {completed_count}"
    )
    print(
        f"last completed date:          {last_completed_date}"
    )
    print(
        f"remaining dates:              {len(dates) - completed_count}"
    )
    print()

    if completed_count == len(
        dates
    ):
        summary_path = (
            out_root
            / FINAL_SUMMARY_FILENAME
        )

        final_summary = {
            "artifact_type": (
                "signalforge_v148_full_forecast_eligible_historical_materialization_summary"
            ),
            "runtime_version": (
                VERSION
            ),
            "is_ready": True,
            "decision": (
                "FULL_FORECAST_ELIGIBLE_V148_HISTORICAL_MATERIALIZATION_COMPLETE"
            ),
            "required_date_count": (
                len(
                    dates
                )
            ),
            "completed_date_count": (
                completed_count
            ),
            "first_date": (
                dates[0]
            ),
            "last_date": (
                dates[-1]
            ),
            "resumed_existing_complete_run": True,
            "next_gate": (
                "JOIN_HISTORICAL_FORECAST_TO_V220_PHYSICAL_SURFACE_TARGETS"
            ),
        }

        atomic_write_json(
            summary_path,
            final_summary,
        )

        print(
            "--- already complete ---"
        )
        print(
            "is_ready:                     True"
        )
        print(
            "decision:                     "
            "FULL_FORECAST_ELIGIBLE_V148_HISTORICAL_MATERIALIZATION_COMPLETE"
        )
        print(
            "completed_date_count:         "
            f"{completed_count}"
        )
        print(
            "next_gate:                    "
            "JOIN_HISTORICAL_FORECAST_TO_V220_PHYSICAL_SURFACE_TARGETS"
        )
        print(
            f"summary:                      {summary_path}"
        )

        return 0

    src_root = str(
        repo
        / "src"
    )
    repo_text = str(
        repo
    )

    if src_root not in sys.path:
        sys.path.insert(
            0,
            src_root,
        )

    if repo_text not in sys.path:
        sys.path.insert(
            0,
            repo_text,
        )

    accepted = load_accepted_repair_module(
        required[
            "v1262_runner"
        ]
    )

    core = importlib.import_module(
        CORE_MODULE
    )
    replay = importlib.import_module(
        REPLAY_MODULE
    )

    HistoryStore = getattr(
        core,
        HISTORY_CLASS_NAME,
        None,
    )

    if HistoryStore is None:
        raise RuntimeError(
            f"{HISTORY_CLASS_NAME} missing from {CORE_MODULE}"
        )

    run_started = (
        time.perf_counter()
    )

    print(
        "--- one-time Forecast history load ---",
        flush=True,
    )

    t0 = time.perf_counter()

    store = (
        HistoryStore.from_jsonl(
            history
        )
    )

    history_load_seconds = (
        time.perf_counter()
        - t0
    )

    print(
        "history load seconds:         "
        f"{history_load_seconds:.3f}"
    )

    original_completed = (
        store._completed
    )
    original_summarize = (
        store._summarize
    )

    adapter = (
        accepted.EagerPrimedHistoryAdapter(
            store,
            original_completed,
            original_summarize,
        )
    )

    resume_prime = None

    if last_completed_date is not None:
        print(
            "--- direct restart-state reconstruction ---",
            flush=True,
        )

        resume_prime = (
            adapter.eager_prime_all(
                last_completed_date
            )
        )

        print(
            "resume floor:                "
            f"{last_completed_date}"
        )
        print(
            "prime seconds:               "
            f"{resume_prime['elapsed_seconds']:.3f}"
        )
        print(
            "primed state keys:           "
            f"{resume_prime['state_key_count']}"
        )
        print(
            "rows primed:                 "
            f"{resume_prime['rows_primed']}"
        )

    prefix_cache = (
        accepted.ExpectedReturnPrefixValueCache(
            store
        )
    )

    print(
        "expected_return cache build:  "
        f"{prefix_cache.build_seconds:.3f}s"
    )
    print(
        "expected_return global keys:  "
        f"{len(prefix_cache.values)}"
    )
    print()

    def patched_completed(
        self: Any,
        kind: str,
        key: Any,
        as_of: Any,
    ) -> Any:
        return adapter.completed(
            kind,
            key,
            as_of,
        )

    def patched_summarize(
        self: Any,
        rows_or_proxy: Any,
    ) -> Any:
        if isinstance(
            rows_or_proxy,
            accepted.FastCompletedProxy,
        ):
            return adapter.summarize_proxy(
                rows_or_proxy
            )

        adapter.summarize_nonproxy_call_count += 1

        return original_summarize(
            rows_or_proxy
        )

    store._completed = types.MethodType(
        patched_completed,
        store,
    )
    store._summarize = types.MethodType(
        patched_summarize,
        store,
    )

    helper_calls = 0
    helper_proxy_calls = 0
    helper_nonproxy_fallbacks = 0

    def expected_return_helper(
        global_rows: Any,
    ) -> list[Any]:
        nonlocal helper_calls
        nonlocal helper_proxy_calls
        nonlocal helper_nonproxy_fallbacks

        helper_calls += 1

        if isinstance(
            global_rows,
            accepted.FastCompletedProxy,
        ):
            if (
                global_rows.kind
                != "global"
            ):
                raise RuntimeError(
                    "expected_return helper received non-global proxy"
                )

            helper_proxy_calls += 1

            return prefix_cache.get(
                global_rows.key,
                global_rows.as_of,
            )

        helper_nonproxy_fallbacks += 1

        return [
            row.values[
                TARGET
            ]
            for row
            in global_rows
            if row.values[
                TARGET
            ]
            is not None
        ]

    core_source = Path(
        core.__file__
    ).read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )

    hotpath = (
        accepted.find_hotpath(
            core_source,
            ast.parse(
                core_source
            ),
        )
    )

    hot_restore = (
        accepted.build_patched_function(
            core,
            hotpath,
            expected_return_helper,
        )
    )

    loader_descriptor = (
        accepted.original_descriptor(
            HistoryStore,
            "from_jsonl",
        )
    )

    cached_loader_calls = 0

    def cached_from_jsonl(
        cls: type,
        path: Any,
    ) -> Any:
        nonlocal cached_loader_calls
        cached_loader_calls += 1
        return store

    HistoryStore.from_jsonl = classmethod(
        cached_from_jsonl
    )

    progress_path = (
        out_root
        / PROGRESS_FILENAME
    )
    final_summary_path = (
        out_root
        / FINAL_SUMMARY_FILENAME
    )
    final_evidence_path = (
        out_root
        / FINAL_EVIDENCE_FILENAME
    )

    session_started = (
        time.perf_counter()
    )
    session_completed = 0
    timing_rows = []
    control_parity = {}
    latest_profile = None
    latest_date = (
        last_completed_date
    )
    last_elapsed = None

    if last_completed_date is not None:
        for control_date in CONTROL_DATES:
            if (
                control_date
                <= last_completed_date
                and partition_dir(
                    out_root,
                    control_date,
                ).is_dir()
            ):
                rec = validate_partition(
                    repo,
                    out_root,
                    control_date,
                    require_acceptance_file=True,
                )

                if (
                    rec[
                        "control_exact_byte_parity"
                    ]
                    is not None
                ):
                    control_parity[
                        control_date
                    ] = bool(
                        rec[
                            "control_exact_byte_parity"
                        ]
                    )

    starting_index = (
        completed_count
    )

    print(
        "--- begin / resume chronological materialization ---"
    )
    print(
        "next decision date:           "
        f"{dates[starting_index]}"
    )
    print()

    try:
        for idx in range(
            starting_index,
            len(
                dates
            ),
        ):
            if (
                args.max_dates
                is not None
                and session_completed
                >= args.max_dates
            ):
                break

            decision_date = (
                dates[
                    idx
                ]
            )

            require_disk_safe(
                repo,
                "before_"
                + decision_date,
            )

            progress = build_progress(
                dates=dates,
                completed_count=(
                    completed_count
                ),
                current_date=(
                    decision_date
                ),
                current_date_index=(
                    idx + 1
                ),
                run_started_monotonic=(
                    run_started
                ),
                session_started_monotonic=(
                    session_started
                ),
                session_completed_count=(
                    session_completed
                ),
                last_elapsed_seconds=(
                    last_elapsed
                ),
                latest_date=(
                    latest_date
                ),
                latest_profile=(
                    latest_profile
                ),
                adapter=(
                    adapter
                ),
                prefix_cache=(
                    prefix_cache
                ),
                history_load_seconds=(
                    history_load_seconds
                ),
                resume_prime=(
                    resume_prime
                ),
                control_parity=(
                    control_parity
                ),
                status=(
                    "RUNNING"
                ),
                repo=(
                    repo
                ),
            )

            atomic_write_json(
                progress_path,
                progress,
            )

            print(
                f"[{idx + 1:04d}/{len(dates)}] "
                f"{decision_date} START",
                flush=True,
            )

            tmp_dir = (
                out_root
                / (
                    ".tmp_decision_date="
                    + decision_date
                    + f".pid={os.getpid()}"
                )
            )

            final_dir = (
                partition_dir(
                    out_root,
                    decision_date,
                )
            )

            if tmp_dir.exists():
                shutil.rmtree(
                    tmp_dir
                )

            tmp_dir.mkdir(
                parents=True,
                exist_ok=True,
            )

            before_completed_calls = (
                adapter.completed_call_count
            )
            before_summary_calls = (
                adapter.summarize_proxy_call_count
            )
            before_rows_advanced = (
                adapter.rows_advanced
            )
            before_fallbacks = (
                adapter.original_fallback_count
            )
            before_decreasing = (
                adapter.decreasing_asof_count
            )
            before_iter_yields = (
                adapter.proxy_iter_row_yield_count
            )
            before_cache_queries = (
                prefix_cache.query_count
            )
            before_cache_hits = (
                prefix_cache.hit_count
            )
            before_cache_misses = (
                prefix_cache.miss_count
            )
            before_helper_calls = (
                helper_calls
            )
            before_helper_fallbacks = (
                helper_nonproxy_fallbacks
            )

            argv = [
                "--repository-root",
                str(
                    repo
                ),
                "--history",
                str(
                    history
                ),
                "--model-map",
                str(
                    model_map
                ),
                "--decision-date",
                decision_date,
                "--output-root",
                str(
                    tmp_dir
                ),
            ]

            invoke = (
                accepted.invoke_replay_main(
                    replay,
                    argv,
                )
            )

            elapsed = float(
                invoke[
                    "elapsed_seconds"
                ]
            )

            replay_path = (
                tmp_dir
                / REPLAY_FILENAME
            )

            blockers = []

            if (
                invoke[
                    "returncode"
                ]
                != 0
            ):
                blockers.append(
                    "replay_nonzero_exit:"
                    f"{invoke['returncode']}"
                )

            profile = None

            if not replay_path.is_file():
                blockers.append(
                    "forecast_replay_missing"
                )
            else:
                profile = (
                    profile_forecast_file(
                        replay_path,
                        decision_date,
                        with_hash=True,
                    )
                )

                blockers.extend(
                    profile_blockers(
                        profile,
                        decision_date,
                    )
                )

            completed_calls_delta = (
                adapter.completed_call_count
                - before_completed_calls
            )
            summary_calls_delta = (
                adapter.summarize_proxy_call_count
                - before_summary_calls
            )
            rows_advanced_delta = (
                adapter.rows_advanced
                - before_rows_advanced
            )
            fallbacks_delta = (
                adapter.original_fallback_count
                - before_fallbacks
            )
            decreasing_delta = (
                adapter.decreasing_asof_count
                - before_decreasing
            )
            iter_yields_delta = (
                adapter.proxy_iter_row_yield_count
                - before_iter_yields
            )
            cache_queries_delta = (
                prefix_cache.query_count
                - before_cache_queries
            )
            cache_hits_delta = (
                prefix_cache.hit_count
                - before_cache_hits
            )
            cache_misses_delta = (
                prefix_cache.miss_count
                - before_cache_misses
            )
            helper_calls_delta = (
                helper_calls
                - before_helper_calls
            )
            helper_fallbacks_delta = (
                helper_nonproxy_fallbacks
                - before_helper_fallbacks
            )

            if (
                completed_calls_delta
                != 3860
            ):
                blockers.append(
                    "fast_completed_calls_not_3860:"
                    f"{completed_calls_delta}"
                )

            if (
                summary_calls_delta
                != 3860
            ):
                blockers.append(
                    "fast_summarize_calls_not_3860:"
                    f"{summary_calls_delta}"
                )

            if (
                fallbacks_delta
                != 0
            ):
                blockers.append(
                    "original_summary_fallbacks_nonzero:"
                    f"{fallbacks_delta}"
                )

            if (
                decreasing_delta
                != 0
            ):
                blockers.append(
                    "decreasing_asof_nonzero:"
                    f"{decreasing_delta}"
                )

            if (
                iter_yields_delta
                != 0
            ):
                blockers.append(
                    "expected_return_proxy_iter_yields_nonzero:"
                    f"{iter_yields_delta}"
                )

            if (
                cache_queries_delta
                != 965
            ):
                blockers.append(
                    "expected_return_cache_queries_not_965:"
                    f"{cache_queries_delta}"
                )

            if (
                cache_hits_delta
                != 960
            ):
                blockers.append(
                    "expected_return_cache_hits_not_960:"
                    f"{cache_hits_delta}"
                )

            if (
                cache_misses_delta
                != 5
            ):
                blockers.append(
                    "expected_return_cache_misses_not_5:"
                    f"{cache_misses_delta}"
                )

            if (
                helper_calls_delta
                != 965
            ):
                blockers.append(
                    "expected_return_helper_calls_not_965:"
                    f"{helper_calls_delta}"
                )

            if (
                helper_fallbacks_delta
                != 0
            ):
                blockers.append(
                    "expected_return_helper_nonproxy_fallbacks_nonzero:"
                    f"{helper_fallbacks_delta}"
                )

            control_ref = (
                control_reference(
                    repo,
                    decision_date,
                )
            )
            control_exact = None

            if (
                profile
                is not None
                and control_ref
                is not None
            ):
                control_exact = (
                    profile[
                        "sha256"
                    ]
                    == sha256_file(
                        control_ref
                    )
                )

                if not control_exact:
                    blockers.append(
                        "accepted_control_exact_byte_parity_failed"
                    )

            if blockers:
                failure = {
                    "artifact_type": (
                        "signalforge_v148_full_materialization_partition_failure"
                    ),
                    "runtime_version": (
                        VERSION
                    ),
                    "decision_date": (
                        decision_date
                    ),
                    "index_1_based": (
                        idx + 1
                    ),
                    "invoke": (
                        invoke
                    ),
                    "profile": (
                        profile
                    ),
                    "blockers": (
                        blockers
                    ),
                    "runtime_deltas": {
                        "completed_calls": (
                            completed_calls_delta
                        ),
                        "summarize_calls": (
                            summary_calls_delta
                        ),
                        "rows_advanced": (
                            rows_advanced_delta
                        ),
                        "original_fallbacks": (
                            fallbacks_delta
                        ),
                        "decreasing_asof": (
                            decreasing_delta
                        ),
                        "proxy_iter_row_yields": (
                            iter_yields_delta
                        ),
                        "cache_queries": (
                            cache_queries_delta
                        ),
                        "cache_hits": (
                            cache_hits_delta
                        ),
                        "cache_misses": (
                            cache_misses_delta
                        ),
                        "helper_calls": (
                            helper_calls_delta
                        ),
                        "helper_nonproxy_fallbacks": (
                            helper_fallbacks_delta
                        ),
                    },
                    "completed_prefix_count_before_failure": (
                        completed_count
                    ),
                    "restart_instruction": (
                        "Fix only this partition blocker, then rerun the same "
                        "v1.0.265 command. Accepted earlier partitions remain reusable."
                    ),
                }

                atomic_write_json(
                    tmp_dir
                    / "partition_failure_v1265.json",
                    failure,
                )

                progress = build_progress(
                    dates=dates,
                    completed_count=(
                        completed_count
                    ),
                    current_date=(
                        decision_date
                    ),
                    current_date_index=(
                        idx + 1
                    ),
                    run_started_monotonic=(
                        run_started
                    ),
                    session_started_monotonic=(
                        session_started
                    ),
                    session_completed_count=(
                        session_completed
                    ),
                    last_elapsed_seconds=(
                        elapsed
                    ),
                    latest_date=(
                        latest_date
                    ),
                    latest_profile=(
                        latest_profile
                    ),
                    adapter=(
                        adapter
                    ),
                    prefix_cache=(
                        prefix_cache
                    ),
                    history_load_seconds=(
                        history_load_seconds
                    ),
                    resume_prime=(
                        resume_prime
                    ),
                    control_parity=(
                        control_parity
                    ),
                    status=(
                        "BLOCKED"
                    ),
                    repo=(
                        repo
                    ),
                )

                progress[
                    "blockers"
                ] = blockers

                atomic_write_json(
                    progress_path,
                    progress,
                )

                raise RuntimeError(
                    "full materialization partition failed at "
                    f"{decision_date}: {blockers}"
                )

            acceptance = {
                "artifact_type": (
                    "signalforge_v148_full_materialization_partition_acceptance"
                ),
                "runtime_version": (
                    VERSION
                ),
                "decision_date": (
                    decision_date
                ),
                "index_1_based": (
                    idx + 1
                ),
                "forecast_sha256": (
                    profile[
                        "sha256"
                    ]
                ),
                "forecast_size_bytes": (
                    profile[
                        "size_bytes"
                    ]
                ),
                "row_count": (
                    profile[
                        "row_count"
                    ]
                ),
                "symbol_count": (
                    profile[
                        "symbol_count"
                    ]
                ),
                "horizons": (
                    profile[
                        "horizons"
                    ]
                ),
                "elapsed_seconds": (
                    elapsed
                ),
                "runtime_deltas": {
                    "completed_calls": (
                        completed_calls_delta
                    ),
                    "summarize_calls": (
                        summary_calls_delta
                    ),
                    "rows_advanced": (
                        rows_advanced_delta
                    ),
                    "original_fallbacks": (
                        fallbacks_delta
                    ),
                    "decreasing_asof": (
                        decreasing_delta
                    ),
                    "proxy_iter_row_yields": (
                        iter_yields_delta
                    ),
                    "cache_queries": (
                        cache_queries_delta
                    ),
                    "cache_hits": (
                        cache_hits_delta
                    ),
                    "cache_misses": (
                        cache_misses_delta
                    ),
                    "helper_calls": (
                        helper_calls_delta
                    ),
                    "helper_nonproxy_fallbacks": (
                        helper_fallbacks_delta
                    ),
                },
                "accepted_control_exact_byte_parity": (
                    control_exact
                ),
            }

            atomic_write_json(
                tmp_dir
                / PARTITION_ACCEPTANCE_FILENAME,
                acceptance,
            )

            if final_dir.exists():
                raise RuntimeError(
                    "target partition appeared unexpectedly during run: "
                    f"{final_dir}"
                )

            tmp_dir.replace(
                final_dir
            )

            completed_count += 1
            session_completed += 1
            latest_date = (
                decision_date
            )
            latest_profile = (
                profile
            )
            last_elapsed = (
                elapsed
            )

            if (
                control_exact
                is not None
            ):
                control_parity[
                    decision_date
                ] = bool(
                    control_exact
                )

            timing_rows.append({
                "decision_date": (
                    decision_date
                ),
                "index_1_based": (
                    idx + 1
                ),
                "elapsed_seconds": (
                    elapsed
                ),
                "rows_advanced": (
                    rows_advanced_delta
                ),
                "cache_hits": (
                    cache_hits_delta
                ),
                "cache_misses": (
                    cache_misses_delta
                ),
                "control_exact_byte_parity": (
                    control_exact
                ),
            })

            # Critical full-calendar memory bound:
            # retain rolling cumulative state, discard all prior as_of summaries.
            adapter.summary_cache.clear()

            if (
                session_completed
                % 10
                == 0
            ):
                gc.collect()

            progress = build_progress(
                dates=dates,
                completed_count=(
                    completed_count
                ),
                current_date=(
                    None
                ),
                current_date_index=(
                    None
                ),
                run_started_monotonic=(
                    run_started
                ),
                session_started_monotonic=(
                    session_started
                ),
                session_completed_count=(
                    session_completed
                ),
                last_elapsed_seconds=(
                    elapsed
                ),
                latest_date=(
                    latest_date
                ),
                latest_profile=(
                    latest_profile
                ),
                adapter=(
                    adapter
                ),
                prefix_cache=(
                    prefix_cache
                ),
                history_load_seconds=(
                    history_load_seconds
                ),
                resume_prime=(
                    resume_prime
                ),
                control_parity=(
                    control_parity
                ),
                status=(
                    "RUNNING"
                    if completed_count
                    < len(
                        dates
                    )
                    else "COMPLETE"
                ),
                repo=(
                    repo
                ),
            )

            atomic_write_json(
                progress_path,
                progress,
            )

            avg = (
                progress[
                    "session_average_seconds_per_completed_date"
                ]
            )

            remaining = (
                progress[
                    "remaining_date_count"
                ]
            )

            print(
                f"[{idx + 1:04d}/{len(dates)}] "
                f"{decision_date} ACCEPTED "
                f"elapsed={elapsed:.3f}s "
                f"rows_advanced={rows_advanced_delta} "
                f"cache=960/5 "
                f"completed={completed_count} "
                f"remaining={remaining}"
                + (
                    f" avg_session={avg:.3f}s/date"
                    if avg
                    is not None
                    else ""
                ),
                flush=True,
            )

    except KeyboardInterrupt:
        progress = build_progress(
            dates=dates,
            completed_count=(
                completed_count
            ),
            current_date=(
                None
            ),
            current_date_index=(
                None
            ),
            run_started_monotonic=(
                run_started
            ),
            session_started_monotonic=(
                session_started
            ),
            session_completed_count=(
                session_completed
            ),
            last_elapsed_seconds=(
                last_elapsed
            ),
            latest_date=(
                latest_date
            ),
            latest_profile=(
                latest_profile
            ),
            adapter=(
                adapter
            ),
            prefix_cache=(
                prefix_cache
            ),
            history_load_seconds=(
                history_load_seconds
            ),
            resume_prime=(
                resume_prime
            ),
            control_parity=(
                control_parity
            ),
            status=(
                "INTERRUPTED_RESUMABLE"
            ),
            repo=(
                repo
            ),
        )

        atomic_write_json(
            progress_path,
            progress,
        )

        print()
        print(
            "Interrupted. Accepted partitions are preserved."
        )
        print(
            "Rerun the same command to resume from the latest contiguous accepted date."
        )

        return 130

    finally:
        HistoryStore.from_jsonl = (
            loader_descriptor
        )
        accepted.restore_patched_function(
            hot_restore
        )
        store._completed = (
            original_completed
        )
        store._summarize = (
            original_summarize
        )

    operational_stop = (
        completed_count
        < len(
            dates
        )
    )

    if operational_stop:
        progress = build_progress(
            dates=dates,
            completed_count=(
                completed_count
            ),
            current_date=(
                None
            ),
            current_date_index=(
                None
            ),
            run_started_monotonic=(
                run_started
            ),
            session_started_monotonic=(
                session_started
            ),
            session_completed_count=(
                session_completed
            ),
            last_elapsed_seconds=(
                last_elapsed
            ),
            latest_date=(
                latest_date
            ),
            latest_profile=(
                latest_profile
            ),
            adapter=(
                adapter
            ),
            prefix_cache=(
                prefix_cache
            ),
            history_load_seconds=(
                history_load_seconds
            ),
            resume_prime=(
                resume_prime
            ),
            control_parity=(
                control_parity
            ),
            status=(
                "PAUSED_BY_MAX_DATES"
            ),
            repo=(
                repo
            ),
        )

        atomic_write_json(
            progress_path,
            progress,
        )

        print()
        print(
            "--- controlled operational stop ---"
        )
        print(
            f"completed_date_count:         {completed_count}"
        )
        print(
            f"remaining_date_count:         {len(dates) - completed_count}"
        )
        print(
            "resume:                       rerun the same command without --max-dates"
        )
        print(
            f"progress:                     {progress_path}"
        )

        return 0

    # Final full-run verification uses every partition acceptance contract,
    # not a Forecast rerun.
    print()
    print(
        "--- final 1,282-partition verification ---",
        flush=True,
    )

    final_prefix = scan_completed_prefix(
        repo,
        out_root,
        dates,
    )

    final_blockers = []

    if (
        final_prefix[
            "completed_count"
        ]
        != len(
            dates
        )
    ):
        final_blockers.append(
            "final_completed_partition_count_not_forecast_eligible_count:"
            f"{final_prefix['completed_count']}!="
            f"{len(dates)}"
        )

    for control_date in CONTROL_DATES:
        rec = validate_partition(
            repo,
            out_root,
            control_date,
            require_acceptance_file=True,
        )

        if not rec[
            "is_ready"
        ]:
            final_blockers.append(
                "control_partition_invalid:"
                f"{control_date}:"
                f"{rec['blockers']}"
            )

        if (
            rec[
                "control_exact_byte_parity"
            ]
            is not True
        ):
            final_blockers.append(
                "control_partition_exact_byte_parity_not_true:"
                f"{control_date}"
            )

    if (
        adapter.original_fallback_count
        != 0
    ):
        final_blockers.append(
            "session_original_summary_fallbacks_nonzero:"
            f"{adapter.original_fallback_count}"
        )

    if (
        adapter.decreasing_asof_count
        != 0
    ):
        final_blockers.append(
            "session_decreasing_asof_nonzero:"
            f"{adapter.decreasing_asof_count}"
        )

    if (
        adapter.proxy_iter_row_yield_count
        != 0
    ):
        final_blockers.append(
            "session_expected_return_proxy_iter_yields_nonzero:"
            f"{adapter.proxy_iter_row_yield_count}"
        )

    is_ready = (
        not final_blockers
    )

    decision = (
        "FULL_FORECAST_ELIGIBLE_V148_HISTORICAL_MATERIALIZATION_COMPLETE"
        if is_ready
        else "FULL_FORECAST_ELIGIBLE_V148_HISTORICAL_MATERIALIZATION_FINAL_VALIDATION_BLOCKED"
    )

    next_gate = (
        "JOIN_HISTORICAL_FORECAST_TO_V220_PHYSICAL_SURFACE_TARGETS"
        if is_ready
        else "RECONCILE_ONLY_FINAL_PARTITION_VALIDATION"
    )

    final_evidence = {
        "artifact_type": (
            "signalforge_v148_full_forecast_eligible_historical_materialization_evidence"
        ),
        "runtime_version": (
            VERSION
        ),
        "required_date_manifest": str(
            required[
                "v1264_dates"
            ]
        ),
        "target_eligible_date_count": (
            target_eligible_count
        ),
        "forecast_warmup_excluded_count": (
            len(
                warmup_excluded_dates
            )
        ),
        "forecast_warmup_excluded_dates": (
            warmup_excluded_dates
        ),
        "forecast_eligible_date_count": (
            len(
                dates
            )
        ),
        "required_date_count": (
            len(
                dates
            )
        ),
        "first_date": (
            dates[0]
        ),
        "last_date": (
            dates[-1]
        ),
        "history": str(
            history
        ),
        "model_map": str(
            model_map
        ),
        "output_root": str(
            out_root
        ),
        "session": {
            "started_with_completed_partition_count": (
                prefix[
                    "completed_count"
                ]
            ),
            "newly_completed_date_count": (
                session_completed
            ),
            "history_load_seconds": (
                history_load_seconds
            ),
            "history_physical_load_count": 1,
            "cached_loader_calls": (
                cached_loader_calls
            ),
            "resume_prime": (
                resume_prime
            ),
            "adapter_final": {
                "state_key_count": len(
                    adapter.state
                ),
                "rows_primed": (
                    adapter.rows_primed
                ),
                "rows_advanced": (
                    adapter.rows_advanced
                ),
                "completed_calls": (
                    adapter.completed_call_count
                ),
                "summarize_calls": (
                    adapter.summarize_proxy_call_count
                ),
                "original_fallbacks": (
                    adapter.original_fallback_count
                ),
                "decreasing_asof_count": (
                    adapter.decreasing_asof_count
                ),
                "proxy_iter_row_yields": (
                    adapter.proxy_iter_row_yield_count
                ),
                "summary_cache_entries_final": len(
                    adapter.summary_cache
                ),
            },
            "expected_return_cache_final": {
                "build_seconds": (
                    prefix_cache.build_seconds
                ),
                "global_key_count": len(
                    prefix_cache.values
                ),
                "queries": (
                    prefix_cache.query_count
                ),
                "hits": (
                    prefix_cache.hit_count
                ),
                "misses": (
                    prefix_cache.miss_count
                ),
            },
            "helper_calls": (
                helper_calls
            ),
            "helper_proxy_calls": (
                helper_proxy_calls
            ),
            "helper_nonproxy_fallbacks": (
                helper_nonproxy_fallbacks
            ),
            "timing_rows": (
                timing_rows
            ),
        },
        "control_exact_byte_parity": (
            {
                day: (
                    validate_partition(
                        repo,
                        out_root,
                        day,
                        require_acceptance_file=True,
                    )[
                        "control_exact_byte_parity"
                    ]
                )
                for day
                in CONTROL_DATES
            }
        ),
        "final_validated_completed_prefix_count": (
            final_prefix[
                "completed_count"
            ]
        ),
        "full_history_forecast_materialization_complete": (
            is_ready
        ),
        "frozen_forecast_source_modified_on_disk": False,
        "final_blockers": (
            final_blockers
        ),
        "disk_end": (
            disk_status(
                repo
            )
        ),
    }

    atomic_write_json(
        final_evidence_path,
        final_evidence,
    )

    total_elapsed = (
        time.perf_counter()
        - run_started
    )

    final_summary = {
        "artifact_type": (
            "signalforge_v148_full_forecast_eligible_historical_materialization_summary"
        ),
        "runtime_version": (
            VERSION
        ),
        "is_ready": (
            is_ready
        ),
        "decision": (
            decision
        ),
        "target_eligible_date_count": (
            target_eligible_count
        ),
        "forecast_warmup_excluded_count": (
            len(
                warmup_excluded_dates
            )
        ),
        "forecast_warmup_excluded_dates": (
            warmup_excluded_dates
        ),
        "forecast_eligible_date_count": (
            len(
                dates
            )
        ),
        "required_date_count": (
            len(
                dates
            )
        ),
        "completed_date_count": (
            final_prefix[
                "completed_count"
            ]
        ),
        "first_date": (
            dates[0]
        ),
        "last_date": (
            dates[-1]
        ),
        "session_newly_completed_date_count": (
            session_completed
        ),
        "session_history_load_seconds": (
            history_load_seconds
        ),
        "session_total_elapsed_seconds": (
            total_elapsed
        ),
        "session_average_seconds_per_new_date": (
            total_elapsed
            / session_completed
            if session_completed
            else None
        ),
        "original_summary_fallbacks": (
            adapter.original_fallback_count
        ),
        "decreasing_asof_count": (
            adapter.decreasing_asof_count
        ),
        "proxy_iter_row_yields": (
            adapter.proxy_iter_row_yield_count
        ),
        "control_exact_byte_parity": (
            final_evidence[
                "control_exact_byte_parity"
            ]
        ),
        "full_history_materialization_authorized": True,
        "full_history_materialization_complete": (
            is_ready
        ),
        "blocker_count": len(
            final_blockers
        ),
        "blockers": (
            final_blockers
        ),
        "next_gate": (
            next_gate
        ),
        "progress": str(
            progress_path
        ),
        "evidence": str(
            final_evidence_path
        ),
    }

    atomic_write_json(
        final_summary_path,
        final_summary,
    )

    progress = build_progress(
        dates=dates,
        completed_count=(
            final_prefix[
                "completed_count"
            ]
        ),
        current_date=None,
        current_date_index=None,
        run_started_monotonic=(
            run_started
        ),
        session_started_monotonic=(
            session_started
        ),
        session_completed_count=(
            session_completed
        ),
        last_elapsed_seconds=(
            last_elapsed
        ),
        latest_date=(
            dates[-1]
            if is_ready
            else latest_date
        ),
        latest_profile=(
            latest_profile
        ),
        adapter=(
            adapter
        ),
        prefix_cache=(
            prefix_cache
        ),
        history_load_seconds=(
            history_load_seconds
        ),
        resume_prime=(
            resume_prime
        ),
        control_parity=(
            final_evidence[
                "control_exact_byte_parity"
            ]
        ),
        status=(
            "COMPLETE"
            if is_ready
            else "FINAL_VALIDATION_BLOCKED"
        ),
        repo=(
            repo
        ),
    )

    atomic_write_json(
        progress_path,
        progress,
    )

    print()
    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     {is_ready}"
    )
    print(
        f"decision:                     {decision}"
    )
    print(
        f"required_date_count:          {len(dates)}"
    )
    print(
        "completed_date_count:         "
        f"{final_prefix['completed_count']}"
    )
    print(
        f"first_date:                   {dates[0]}"
    )
    print(
        f"last_date:                    {dates[-1]}"
    )
    print(
        "session_new_dates:            "
        f"{session_completed}"
    )
    print(
        "history_physical_load_count:  1"
    )
    print(
        "history_load_seconds:         "
        f"{history_load_seconds:.3f}"
    )
    print(
        "original_summary_fallbacks:   "
        f"{adapter.original_fallback_count}"
    )
    print(
        "decreasing_asof_count:        "
        f"{adapter.decreasing_asof_count}"
    )
    print(
        "proxy_iter_row_yields:        "
        f"{adapter.proxy_iter_row_yield_count}"
    )
    print(
        "control_exact_byte_parity:    "
        f"{final_evidence['control_exact_byte_parity']}"
    )
    print(
        "full_history_complete:        "
        f"{is_ready}"
    )
    print(
        f"blocker_count:                {len(final_blockers)}"
    )

    for blocker in final_blockers:
        print(
            f"  BLOCKER: {blocker}"
        )

    print(
        f"next_gate:                    {next_gate}"
    )
    print(
        f"progress:                     {progress_path}"
    )
    print(
        f"evidence:                     {final_evidence_path}"
    )
    print(
        f"summary:                      {final_summary_path}"
    )

    return (
        0
        if is_ready
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(
        main()
    )
