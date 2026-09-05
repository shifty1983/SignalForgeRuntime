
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
import re
import shutil
import sys
import time
import types
from pathlib import Path
from typing import Any

VERSION = "1.0.269"

REPLAY_FILENAME = "signalforge_calibrated_forecast_replay_v148.jsonl"
PARTITION_ACCEPTANCE_FILENAME = "partition_acceptance_v1268.json"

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
V1256_DATES_REL = Path(
    "artifacts/current_run/04_v148_full_history_materialization_design_wide_v1256/"
    "required_forecast_decision_dates_v1256.json"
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
    "artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268"
)

CORE_MODULE = "signalforge.engines.forecasting.calibrated_multi_target"
REPLAY_MODULE = "signalforge.engines.forecasting.calibrated_replay"
HISTORY_CLASS_NAME = "ChronologySafeForecastHistoryStore"
TARGET = "expected_return"

SYMBOL_COUNT = 193
EXPECTED_HORIZONS = {5, 10, 20, 40, 60}
EXPECTED_FIELDS = (
    "expected_return",
    "probability_up",
    "expected_absolute_move",
    "realized_volatility",
    "implied_volatility_change",
    "iv_realized_spread",
    "skew_forecast",
    "term_structure_forecast",
    "downside_tail",
    "upside_tail",
    "drawdown_before_upside",
)

CONTROL_DATES = (
    "2022-06-01",
    "2024-01-02",
    "2026-07-10",
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

PROGRESS_FILENAME = "full_materialization_progress_v1268.json"
FINAL_SUMMARY_FILENAME = "full_materialization_summary_v1268.json"
FINAL_EVIDENCE_FILENAME = "full_materialization_evidence_v1268.json"


def read_json(path: Path) -> Any:
    return json.loads(
        path.read_text(
            encoding="utf-8-sig",
            errors="ignore",
        )
    )


def atomic_write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp.{os.getpid()}")
    tmp.write_text(
        json.dumps(
            obj,
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def disk_status(repo: Path) -> dict[str, Any]:
    free = shutil.disk_usage(repo).free / (1024 ** 3)
    post = free - DISK_RESERVE_GIB
    return {
        "disk_free_gib": round(free, 3),
        "reserve_gib": DISK_RESERVE_GIB,
        "post_reserve_free_gib": round(post, 3),
        "hard_floor_gib": DISK_FLOOR_GIB,
        "is_safe": post >= DISK_FLOOR_GIB,
    }


def require_disk_safe(repo: Path, phase: str) -> dict[str, Any]:
    rec = {"phase": phase, **disk_status(repo)}
    if not rec["is_safe"]:
        raise RuntimeError(
            f"disk safety floor failed at {phase}: "
            f"{rec['post_reserve_free_gib']} GiB after reserve"
        )
    return rec


def finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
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
    seen = set()
    duplicates = 0
    horizon_counts: dict[int, int] = {}
    missing = {field: 0 for field in EXPECTED_FIELDS}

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

            rows += 1

            symbol = str(
                obj.get("symbol", "")
            ).strip().upper()

            if symbol:
                symbols.add(symbol)

            raw_date = obj.get("decision_date")
            if raw_date not in (None, ""):
                dates.add(str(raw_date)[:10])

            raw_h = (
                obj.get("horizon_days")
                if obj.get("horizon_days") not in (None, "")
                else obj.get("horizon")
            )

            try:
                horizon = int(raw_h)
                horizons.add(horizon)
                horizon_counts[horizon] = (
                    horizon_counts.get(horizon, 0) + 1
                )
            except Exception:
                horizon = None

            if symbol and horizon is not None:
                key = (symbol, horizon)
                if key in seen:
                    duplicates += 1
                seen.add(key)

            forecast = obj.get("forecast")
            if not isinstance(forecast, dict):
                forecast = {}

            for field in EXPECTED_FIELDS:
                if not finite(forecast.get(field)):
                    missing[field] += 1

    profile = {
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "row_count": rows,
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "horizon_row_counts": {
            str(k): horizon_counts[k]
            for k in sorted(horizon_counts)
        },
        "decision_dates": sorted(dates),
        "duplicate_symbol_horizon_keys": duplicates,
        "missing_required_forecast_field_counts": missing,
        "expected_decision_date": expected_date,
    }

    if with_hash:
        profile["sha256"] = sha256_file(path)

    return profile


def classify_profile(
    profile: dict[str, Any],
    expected_date: str,
    prior_active_horizons: set[int],
) -> tuple[str, list[str], set[int]]:
    blockers: list[str] = []

    rows = int(profile["row_count"])
    horizons = set(profile["horizons"])

    if rows == 0:
        if prior_active_horizons:
            blockers.append(
                "zero_forecast_rows_after_forecast_became_available"
            )

        if profile["symbol_count"] != 0:
            blockers.append(
                f"zero_row_partition_has_symbols:{profile['symbol_count']}"
            )

        if horizons:
            blockers.append(
                f"zero_row_partition_has_horizons:{sorted(horizons)}"
            )

        if profile["decision_dates"]:
            blockers.append(
                "zero_row_partition_has_decision_dates:"
                f"{profile['decision_dates']}"
            )

        return (
            "WARMUP_UNAVAILABLE",
            blockers,
            set(prior_active_horizons),
        )

    if profile["symbol_count"] != SYMBOL_COUNT:
        blockers.append(
            f"forecast_symbol_count_not_{SYMBOL_COUNT}:"
            f"{profile['symbol_count']}"
        )

    if not horizons:
        blockers.append(
            "nonzero_partition_has_no_horizons"
        )

    if not horizons.issubset(EXPECTED_HORIZONS):
        blockers.append(
            "unexpected_horizons:"
            f"{sorted(horizons - EXPECTED_HORIZONS)}"
        )

    if not prior_active_horizons.issubset(horizons):
        blockers.append(
            "previously_available_horizon_disappeared:"
            f"prior={sorted(prior_active_horizons)} "
            f"current={sorted(horizons)}"
        )

    expected_rows = (
        SYMBOL_COUNT * len(horizons)
    )

    if rows != expected_rows:
        blockers.append(
            "forecast_row_count_not_symbol_horizon_cross_product:"
            f"{rows}!={SYMBOL_COUNT}*{len(horizons)}"
        )

    for horizon in sorted(horizons):
        count = int(
            profile["horizon_row_counts"].get(
                str(horizon),
                0,
            )
        )
        if count != SYMBOL_COUNT:
            blockers.append(
                f"horizon_{horizon}_row_count_not_{SYMBOL_COUNT}:{count}"
            )

    if profile["decision_dates"] != [expected_date]:
        blockers.append(
            "forecast_decision_dates_not_exact:"
            f"{profile['decision_dates']}"
        )

    if profile["duplicate_symbol_horizon_keys"] != 0:
        blockers.append(
            "duplicate_symbol_horizon_keys:"
            f"{profile['duplicate_symbol_horizon_keys']}"
        )

    for field, count in profile[
        "missing_required_forecast_field_counts"
    ].items():
        if count != 0:
            blockers.append(
                f"missing_or_nonfinite_{field}:{count}"
            )

    return (
        "FORECAST_AVAILABLE",
        blockers,
        set(horizons),
    )


def partition_dir(
    root: Path,
    decision_date: str,
) -> Path:
    return root / f"decision_date={decision_date}"


def control_reference(
    repo: Path,
    decision_date: str,
) -> Path | None:
    if decision_date not in CONTROL_DATES:
        return None

    return (
        repo
        / CONTROL_ROOT_REL
        / f"chronological_{decision_date}"
        / REPLAY_FILENAME
    )


def validate_partition(
    repo: Path,
    root: Path,
    decision_date: str,
    prior_active_horizons: set[int],
) -> tuple[dict[str, Any], set[int]]:
    pdir = partition_dir(root, decision_date)
    replay_path = pdir / REPLAY_FILENAME
    acceptance_path = pdir / PARTITION_ACCEPTANCE_FILENAME
    blockers: list[str] = []

    if not pdir.is_dir():
        return (
            {
                "decision_date": decision_date,
                "is_ready": False,
                "blockers": ["partition_directory_missing"],
            },
            set(prior_active_horizons),
        )

    if not replay_path.is_file():
        return (
            {
                "decision_date": decision_date,
                "is_ready": False,
                "blockers": ["forecast_replay_missing"],
            },
            set(prior_active_horizons),
        )

    profile = profile_forecast_file(
        replay_path,
        decision_date,
        with_hash=True,
    )

    classification, profile_blockers, next_horizons = (
        classify_profile(
            profile,
            decision_date,
            prior_active_horizons,
        )
    )

    blockers.extend(profile_blockers)

    acceptance = None

    if not acceptance_path.is_file():
        blockers.append(
            "partition_acceptance_file_missing"
        )
    else:
        try:
            acceptance = read_json(acceptance_path)
        except Exception as exc:
            blockers.append(
                "partition_acceptance_json_invalid:"
                f"{type(exc).__name__}"
            )

    if isinstance(acceptance, dict):
        if acceptance.get("decision_date") != decision_date:
            blockers.append(
                "partition_acceptance_date_mismatch"
            )

        if acceptance.get("classification") != classification:
            blockers.append(
                "partition_acceptance_classification_mismatch"
            )

        if acceptance.get("forecast_sha256") != profile["sha256"]:
            blockers.append(
                "partition_acceptance_sha256_mismatch"
            )

        if list(
            acceptance.get("active_horizons") or []
        ) != sorted(next_horizons):
            blockers.append(
                "partition_acceptance_active_horizons_mismatch"
            )

    control = control_reference(
        repo,
        decision_date,
    )
    control_exact = None

    if control is not None:
        if not control.is_file():
            blockers.append(
                f"accepted_control_reference_missing:{control}"
            )
        else:
            control_exact = (
                profile["sha256"]
                == sha256_file(control)
            )
            if not control_exact:
                blockers.append(
                    "accepted_control_exact_byte_parity_failed"
                )

    return (
        {
            "decision_date": decision_date,
            "is_ready": not blockers,
            "classification": classification,
            "blockers": blockers,
            "profile": profile,
            "control_exact_byte_parity": control_exact,
        },
        next_horizons,
    )


def scan_completed_prefix(
    repo: Path,
    root: Path,
    dates: list[str],
) -> dict[str, Any]:
    completed: list[str] = []
    active_horizons: set[int] = set()
    classifications: dict[str, int] = {}
    activation_dates: dict[str, str] = {}

    first_missing_seen = False

    for decision_date in dates:
        pdir = partition_dir(
            root,
            decision_date,
        )

        if not pdir.is_dir():
            first_missing_seen = True
            continue

        if first_missing_seen:
            raise RuntimeError(
                "existing partitions are not a contiguous target-date prefix; "
                f"found later partition {decision_date}"
            )

        before = set(active_horizons)

        rec, active_horizons = validate_partition(
            repo,
            root,
            decision_date,
            active_horizons,
        )

        if not rec["is_ready"]:
            raise RuntimeError(
                "existing partition failed validation at "
                f"{decision_date}: {rec['blockers']}"
            )

        completed.append(decision_date)

        classification = rec["classification"]
        classifications[classification] = (
            classifications.get(classification, 0) + 1
        )

        for horizon in sorted(active_horizons - before):
            activation_dates[str(horizon)] = decision_date

    return {
        "completed_dates": completed,
        "completed_count": len(completed),
        "last_completed_date": (
            completed[-1] if completed else None
        ),
        "active_horizons": sorted(active_horizons),
        "classification_counts": classifications,
        "horizon_activation_dates": activation_dates,
    }


TEMP_DIR_RE = re.compile(
    r"^\.tmp_decision_date=(\d{4}-\d{2}-\d{2})\.pid=(\d+)$"
)


def promote_directory_with_retry(
    source: Path,
    target: Path,
    *,
    attempts: int = 12,
) -> dict[str, Any]:
    """
    Promote one completed partition directory on Windows.

    Preferred path is an atomic directory rename. Transient WinError 5 can
    occur when Defender/indexing briefly holds a handle on the directory.

    If direct rename remains blocked, copy the completed directory to a fresh
    sibling staging directory and atomically rename that staging directory.
    This preserves the already-computed replay and avoids rerunning Forecast.
    """
    if target.exists():
        raise RuntimeError(
            f"promotion target already exists: {target}"
        )

    errors: list[str] = []

    for attempt in range(1, attempts + 1):
        try:
            os.replace(
                str(source),
                str(target),
            )
            return {
                "method": "direct_os_replace",
                "attempts": attempt,
                "errors": errors,
            }
        except PermissionError as exc:
            errors.append(
                f"direct_attempt_{attempt}:{exc}"
            )
            gc.collect()
            time.sleep(
                min(
                    2.0,
                    0.15 * attempt,
                )
            )

    # A Windows process may be holding the ORIGINAL directory handle while
    # still allowing the completed files to be read. Copy to a fresh sibling
    # staging directory, then atomically promote that new directory.
    copy_stage = target.with_name(
        ".promotion_copy_"
        + target.name
        + f".pid={os.getpid()}"
    )

    if copy_stage.exists():
        shutil.rmtree(copy_stage)

    shutil.copytree(
        source,
        copy_stage,
    )

    for attempt in range(1, attempts + 1):
        try:
            os.replace(
                str(copy_stage),
                str(target),
            )
            cleanup_error = None

            try:
                shutil.rmtree(source)
            except Exception as exc:
                # Harmless stranded source copy; target is authoritative and
                # startup cleanup will remove it later.
                cleanup_error = (
                    f"{type(exc).__name__}:{exc}"
                )

            return {
                "method": "copy_stage_then_os_replace",
                "attempts": attempt,
                "errors": errors,
                "source_cleanup_error": cleanup_error,
            }

        except PermissionError as exc:
            errors.append(
                f"copy_stage_attempt_{attempt}:{exc}"
            )
            gc.collect()
            time.sleep(
                min(
                    2.0,
                    0.15 * attempt,
                )
            )

    raise PermissionError(
        "unable to atomically promote completed partition after "
        f"{attempts} direct attempts and {attempts} copy-stage attempts; "
        f"source preserved at {source}; target={target}; "
        f"recent_errors={errors[-4:]}"
    )


def validate_temp_partition_for_recovery(
    repo: Path,
    root: Path,
    temp_dir: Path,
) -> dict[str, Any]:
    match = TEMP_DIR_RE.match(
        temp_dir.name
    )

    if match is None:
        return {
            "is_recoverable": False,
            "decision_date": None,
            "blockers": [
                "temp_directory_name_not_recognized"
            ],
        }

    decision_date = match.group(1)

    replay_path = (
        temp_dir
        / REPLAY_FILENAME
    )
    acceptance_path = (
        temp_dir
        / PARTITION_ACCEPTANCE_FILENAME
    )

    blockers: list[str] = []

    if not replay_path.is_file():
        blockers.append(
            "forecast_replay_missing"
        )

    if not acceptance_path.is_file():
        blockers.append(
            "partition_acceptance_missing"
        )

    if blockers:
        return {
            "is_recoverable": False,
            "decision_date": decision_date,
            "blockers": blockers,
        }

    try:
        acceptance = read_json(
            acceptance_path
        )
    except Exception as exc:
        return {
            "is_recoverable": False,
            "decision_date": decision_date,
            "blockers": [
                "partition_acceptance_invalid:"
                f"{type(exc).__name__}:{exc}"
            ],
        }

    profile = profile_forecast_file(
        replay_path,
        decision_date,
        with_hash=True,
    )

    prior_active = set(
        int(x)
        for x in (
            acceptance.get(
                "prior_active_horizons"
            )
            or []
        )
    )

    (
        classification,
        shape_blockers,
        next_active,
    ) = classify_profile(
        profile,
        decision_date,
        prior_active,
    )

    blockers.extend(
        shape_blockers
    )

    if (
        acceptance.get(
            "decision_date"
        )
        != decision_date
    ):
        blockers.append(
            "acceptance_decision_date_mismatch"
        )

    if (
        acceptance.get(
            "classification"
        )
        != classification
    ):
        blockers.append(
            "acceptance_classification_mismatch"
        )

    if (
        acceptance.get(
            "forecast_sha256"
        )
        != profile[
            "sha256"
        ]
    ):
        blockers.append(
            "acceptance_sha256_mismatch"
        )

    if list(
        acceptance.get(
            "active_horizons"
        )
        or []
    ) != sorted(
        next_active
    ):
        blockers.append(
            "acceptance_active_horizons_mismatch"
        )

    control_ref = control_reference(
        repo,
        decision_date,
    )

    if control_ref is not None:
        if not control_ref.is_file():
            blockers.append(
                "control_reference_missing"
            )
        elif (
            sha256_file(
                control_ref
            )
            != profile[
                "sha256"
            ]
        ):
            blockers.append(
                "control_exact_byte_parity_failed"
            )

    return {
        "is_recoverable": (
            not blockers
        ),
        "decision_date": (
            decision_date
        ),
        "classification": (
            classification
        ),
        "profile": (
            profile
        ),
        "acceptance": (
            acceptance
        ),
        "blockers": (
            blockers
        ),
    }


def recover_or_clean_temp_dirs(
    repo: Path,
    root: Path,
    required_dates: list[str],
) -> dict[str, Any]:
    """
    Recover fully accepted temp partitions left behind ONLY because Windows
    blocked the final directory rename. Incomplete temp work is removed.
    """
    recovered: list[dict[str, Any]] = []
    removed: list[str] = []

    if not root.is_dir():
        return {
            "recovered": recovered,
            "removed": removed,
        }

    required_set = set(
        required_dates
    )

    temp_dirs = sorted(
        (
            path
            for path in root.iterdir()
            if (
                path.is_dir()
                and path.name.startswith(
                    ".tmp_decision_date="
                )
            )
        ),
        key=lambda p: p.name,
    )

    for temp_dir in temp_dirs:
        rec = validate_temp_partition_for_recovery(
            repo,
            root,
            temp_dir,
        )

        decision_date = rec.get(
            "decision_date"
        )

        if (
            rec.get(
                "is_recoverable"
            )
            and decision_date
            in required_set
        ):
            final_dir = partition_dir(
                root,
                decision_date,
            )

            if final_dir.exists():
                # The authoritative partition already exists; this is merely
                # an old stranded source directory.
                shutil.rmtree(
                    temp_dir,
                    ignore_errors=True,
                )
                removed.append(
                    str(
                        temp_dir
                    )
                )
                continue

            promotion = (
                promote_directory_with_retry(
                    temp_dir,
                    final_dir,
                )
            )

            recovered.append(
                {
                    "decision_date": (
                        decision_date
                    ),
                    "classification": (
                        rec[
                            "classification"
                        ]
                    ),
                    "row_count": (
                        rec[
                            "profile"
                        ][
                            "row_count"
                        ]
                    ),
                    "horizons": (
                        rec[
                            "profile"
                        ][
                            "horizons"
                        ]
                    ),
                    "promotion": (
                        promotion
                    ),
                    "final_dir": str(
                        final_dir
                    ),
                }
            )

            continue

        # Only incomplete / invalid temp work is deleted. A valid completed
        # replay is never thrown away merely because its final rename failed.
        shutil.rmtree(
            temp_dir,
            ignore_errors=False,
        )
        removed.append(
            str(
                temp_dir
            )
        )

    return {
        "recovered": recovered,
        "removed": removed,
    }


def load_module(path: Path) -> Any:
    name = "_signalforge_v1262_native_ramp_runtime"
    spec = importlib.util.spec_from_file_location(
        name,
        path,
    )

    if spec is None or spec.loader is None:
        raise RuntimeError(
            "unable to load accepted v1.0.262 runtime"
        )

    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def original_descriptor(
    cls: type,
    name: str,
) -> Any:
    value = cls.__dict__.get(name)
    if value is None:
        raise RuntimeError(
            f"{cls.__name__}.{name} missing"
        )
    return value


def progress_record(
    *,
    dates: list[str],
    completed_count: int,
    latest_date: str | None,
    current_date: str | None,
    active_horizons: set[int],
    activation_dates: dict[str, str],
    classification_counts: dict[str, int],
    session_completed: int,
    session_started: float,
    last_elapsed: float | None,
    history_load_seconds: float,
    resume_prime: dict[str, Any] | None,
    adapter: Any,
    prefix_cache: Any,
    control_parity: dict[str, bool],
    repo: Path,
    status: str,
) -> dict[str, Any]:
    session_elapsed = time.perf_counter() - session_started
    avg = (
        session_elapsed / session_completed
        if session_completed > 0
        else None
    )
    remaining = len(dates) - completed_count

    return {
        "artifact_type": (
            "signalforge_v148_native_horizon_ramp_full_materialization_progress"
        ),
        "runtime_version": VERSION,
        "status": status,
        "target_eligible_date_count": len(dates),
        "completed_target_date_count": completed_count,
        "remaining_target_date_count": remaining,
        "latest_completed_date": latest_date,
        "current_date": current_date,
        "active_horizons": sorted(active_horizons),
        "horizon_activation_dates": activation_dates,
        "classification_counts": classification_counts,
        "session_completed_date_count": session_completed,
        "session_elapsed_seconds": session_elapsed,
        "session_average_seconds_per_completed_date": avg,
        "projected_remaining_seconds": (
            avg * remaining if avg is not None else None
        ),
        "last_date_elapsed_seconds": last_elapsed,
        "history_load_seconds": history_load_seconds,
        "resume_prime": resume_prime,
        "adapter": {
            "state_key_count": len(adapter.state),
            "rows_primed": adapter.rows_primed,
            "rows_advanced": adapter.rows_advanced,
            "completed_calls": adapter.completed_call_count,
            "summarize_calls": adapter.summarize_proxy_call_count,
            "original_fallbacks": adapter.original_fallback_count,
            "decreasing_asof_count": adapter.decreasing_asof_count,
            "proxy_iter_row_yields": (
                adapter.proxy_iter_row_yield_count
            ),
            "summary_cache_entries_current": len(
                adapter.summary_cache
            ),
        },
        "expected_return_cache": {
            "global_key_count": len(prefix_cache.values),
            "build_seconds": prefix_cache.build_seconds,
            "queries": prefix_cache.query_count,
            "hits": prefix_cache.hit_count,
            "misses": prefix_cache.miss_count,
        },
        "control_exact_byte_parity": control_parity,
        "disk": disk_status(repo),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument(
        "--max-dates",
        type=int,
        default=None,
        help=(
            "Optional clean stop after N newly accepted target dates. "
            "Omit for the complete run."
        ),
    )
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "v1262_summary": repo / V1262_SUMMARY_REL,
        "v1260_summary": repo / V1260_SUMMARY_REL,
        "v1257_summary": repo / V1257_SUMMARY_REL,
        "v1256_dates": repo / V1256_DATES_REL,
        "v1224_summary": repo / V1224_SUMMARY_REL,
        "v1229_evidence": repo / V1229_EVIDENCE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
        "v1262_runner": repo / V1262_RUNNER_REL,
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

    s1262 = read_json(required["v1262_summary"])
    s1260 = read_json(required["v1260_summary"])
    s1257 = read_json(required["v1257_summary"])
    dates_manifest = read_json(required["v1256_dates"])
    s1224 = read_json(required["v1224_summary"])
    ev1229 = read_json(required["v1229_evidence"])

    if (
        s1262.get("decision")
        != "RESTART_TIMEZONE_SAFE_EAGER_STATE_PRIMING_EXACT_PARITY_PROVEN"
        or not s1262.get(
            "full_history_materialization_authorized"
        )
    ):
        raise RuntimeError(
            "v1.0.262 has not authorized full historical materialization"
        )

    if not (
        s1260.get("phase_a_three_date_ready")
        and s1260.get("phase_a_all_exact_byte_parity")
    ):
        raise RuntimeError(
            "v1.0.260 chronological exact parity is not proven"
        )

    if (
        s1257.get("decision")
        != "REQUIRED_DATE_SET_AND_SPARSE_WIDE_MATERIALIZATION_DESIGN_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.257 target-eligible date set is not proven"
        )

    dates = list(
        dates_manifest.get("dates") or []
    )

    if (
        len(dates) != 1282
        or dates != sorted(dates)
        or len(dates) != len(set(dates))
        or dates[0] != "2021-06-01"
        or dates[-1] != "2026-07-10"
    ):
        raise RuntimeError(
            "accepted 1,282 target-eligible date manifest is not exact"
        )

    history = Path(ev1229["history"])
    model_map = Path(
        s1224["bound_model_map"]["path"]
    )

    for label, path in {
        "history": history,
        "model_map": model_map,
    }.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    for day in CONTROL_DATES:
        ref = control_reference(repo, day)
        if ref is None or not ref.is_file():
            raise RuntimeError(
                f"accepted control missing for {day}: {ref}"
            )

    require_disk_safe(
        repo,
        "v1268_start",
    )

    out_root = repo / OUT_DIR_REL
    out_root.mkdir(
        parents=True,
        exist_ok=True,
    )

    temp_recovery = recover_or_clean_temp_dirs(
        repo,
        out_root,
        dates,
    )

    print(
        "--- v1.4.8 FULL native-horizon-ramp historical materialization v1.0.269 ---"
    )
    print(f"repository root:              {repo}")
    print(f"output root:                  {out_root}")
    print(f"target-eligible dates:        {len(dates)}")
    print(f"target date range:            {dates[0]} -> {dates[-1]}")
    print("native Forecast row contract: 193 × active horizons")
    print("allowed horizons:             [5, 10, 20, 40, 60]")
    print("leading zero-row warmup:      explicit accepted unavailable")
    print("horizon disappearance:        HARD BLOCK")
    print("date multiprocessing:         NO")
    print("atomic partitions:            YES")
    print("source mutation:              NO")
    print(
        f"recovered completed temp partitions: "
        f"{len(temp_recovery['recovered'])}"
    )
    for item in temp_recovery["recovered"]:
        print(
            "  RECOVERED: "
            f"{item['decision_date']} "
            f"rows={item['row_count']} "
            f"horizons={item['horizons']} "
            f"method={item['promotion']['method']}"
        )
    print(
        f"incomplete stale temp dirs removed: "
        f"{len(temp_recovery['removed'])}"
    )
    if args.max_dates is not None:
        print(f"operational max new dates:    {args.max_dates}")
    print()

    prefix = scan_completed_prefix(
        repo,
        out_root,
        dates,
    )

    completed_count = prefix["completed_count"]
    last_completed_date = prefix["last_completed_date"]
    active_horizons = set(prefix["active_horizons"])
    activation_dates = dict(prefix["horizon_activation_dates"])
    classification_counts = dict(prefix["classification_counts"])

    print(
        f"validated completed dates:    {completed_count}"
    )
    print(
        f"last completed date:          {last_completed_date}"
    )
    print(
        f"active horizons on resume:    {sorted(active_horizons)}"
    )
    print(
        f"horizon activation dates:     {activation_dates}"
    )
    print(
        f"remaining target dates:       {len(dates) - completed_count}"
    )
    print()

    if completed_count == len(dates):
        summary_path = out_root / FINAL_SUMMARY_FILENAME

        final_summary = {
            "artifact_type": (
                "signalforge_v148_native_horizon_ramp_full_materialization_summary"
            ),
            "runtime_version": VERSION,
            "is_ready": True,
            "decision": (
                "FULL_NATIVE_HORIZON_RAMP_V148_HISTORICAL_MATERIALIZATION_COMPLETE"
            ),
            "target_eligible_date_count": len(dates),
            "completed_target_date_count": completed_count,
            "classification_counts": classification_counts,
            "horizon_activation_dates": activation_dates,
            "final_active_horizons": sorted(active_horizons),
            "next_gate": (
                "JOIN_HISTORICAL_FORECAST_TO_V220_PHYSICAL_SURFACE_TARGETS"
            ),
        }

        atomic_write_json(
            summary_path,
            final_summary,
        )

        print("--- already complete ---")
        print("is_ready:                     True")
        print(
            "decision:                     "
            "FULL_NATIVE_HORIZON_RAMP_V148_HISTORICAL_MATERIALIZATION_COMPLETE"
        )
        print(
            f"completed_target_dates:       {completed_count}"
        )
        print(
            "next_gate:                    "
            "JOIN_HISTORICAL_FORECAST_TO_V220_PHYSICAL_SURFACE_TARGETS"
        )
        print(f"summary:                      {summary_path}")
        return 0

    src_root = str(repo / "src")
    repo_text = str(repo)

    if src_root not in sys.path:
        sys.path.insert(0, src_root)

    if repo_text not in sys.path:
        sys.path.insert(0, repo_text)

    accepted = load_module(
        required["v1262_runner"]
    )

    core = importlib.import_module(CORE_MODULE)
    replay = importlib.import_module(REPLAY_MODULE)

    HistoryStore = getattr(
        core,
        HISTORY_CLASS_NAME,
        None,
    )

    if HistoryStore is None:
        raise RuntimeError(
            f"{HISTORY_CLASS_NAME} missing"
        )

    print("--- one-time Forecast history load ---", flush=True)

    t0 = time.perf_counter()
    store = HistoryStore.from_jsonl(history)
    history_load_seconds = time.perf_counter() - t0

    print(
        f"history load seconds:         {history_load_seconds:.3f}"
    )

    original_completed = store._completed
    original_summarize = store._summarize

    adapter = accepted.EagerPrimedHistoryAdapter(
        store,
        original_completed,
        original_summarize,
    )

    resume_prime = None

    if last_completed_date is not None:
        print(
            "--- direct restart-state reconstruction ---",
            flush=True,
        )

        resume_prime = adapter.eager_prime_all(
            last_completed_date
        )

        print(
            f"resume floor:                 {last_completed_date}"
        )
        print(
            f"prime seconds:                "
            f"{resume_prime['elapsed_seconds']:.3f}"
        )
        print(
            f"primed state keys:            "
            f"{resume_prime['state_key_count']}"
        )
        print(
            f"rows primed:                  "
            f"{resume_prime['rows_primed']}"
        )

    prefix_cache = accepted.ExpectedReturnPrefixValueCache(
        store
    )

    print(
        f"expected_return cache build:  {prefix_cache.build_seconds:.3f}s"
    )
    print(
        f"expected_return global keys:  {len(prefix_cache.values)}"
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
            if global_rows.kind != "global":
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
            row.values[TARGET]
            for row in global_rows
            if row.values[TARGET] is not None
        ]

    core_source = Path(core.__file__).read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )

    hotpath = accepted.find_hotpath(
        core_source,
        ast.parse(core_source),
    )

    hot_restore = accepted.build_patched_function(
        core,
        hotpath,
        expected_return_helper,
    )

    loader_descriptor = original_descriptor(
        HistoryStore,
        "from_jsonl",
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

    progress_path = out_root / PROGRESS_FILENAME
    final_summary_path = out_root / FINAL_SUMMARY_FILENAME
    final_evidence_path = out_root / FINAL_EVIDENCE_FILENAME

    session_started = time.perf_counter()
    session_completed = 0
    last_elapsed = None
    latest_date = last_completed_date
    control_parity: dict[str, bool] = {}
    timing_rows = []

    # Rebind existing controls if resuming beyond them.
    prior_h = set()
    for day in dates[:completed_count]:
        if day in CONTROL_DATES:
            rec, prior_h = validate_partition(
                repo,
                out_root,
                day,
                prior_h,
            )
            if rec["control_exact_byte_parity"] is not None:
                control_parity[day] = bool(
                    rec["control_exact_byte_parity"]
                )
        else:
            # Advance prior_h cheaply from acceptance.
            acceptance = read_json(
                partition_dir(
                    out_root,
                    day,
                )
                / PARTITION_ACCEPTANCE_FILENAME
            )
            prior_h = set(
                int(x)
                for x in (
                    acceptance.get("active_horizons")
                    or []
                )
            )

    try:
        for idx in range(
            completed_count,
            len(dates),
        ):
            if (
                args.max_dates is not None
                and session_completed >= args.max_dates
            ):
                break

            decision_date = dates[idx]

            require_disk_safe(
                repo,
                "before_" + decision_date,
            )

            atomic_write_json(
                progress_path,
                progress_record(
                    dates=dates,
                    completed_count=completed_count,
                    latest_date=latest_date,
                    current_date=decision_date,
                    active_horizons=active_horizons,
                    activation_dates=activation_dates,
                    classification_counts=classification_counts,
                    session_completed=session_completed,
                    session_started=session_started,
                    last_elapsed=last_elapsed,
                    history_load_seconds=history_load_seconds,
                    resume_prime=resume_prime,
                    adapter=adapter,
                    prefix_cache=prefix_cache,
                    control_parity=control_parity,
                    repo=repo,
                    status="RUNNING",
                ),
            )

            print(
                f"[{idx + 1:04d}/{len(dates)}] "
                f"{decision_date} START "
                f"active={sorted(active_horizons)}",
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

            final_dir = partition_dir(
                out_root,
                decision_date,
            )

            if tmp_dir.exists():
                shutil.rmtree(tmp_dir)

            tmp_dir.mkdir(
                parents=True,
                exist_ok=True,
            )

            before = {
                "completed": adapter.completed_call_count,
                "summarize": adapter.summarize_proxy_call_count,
                "rows_advanced": adapter.rows_advanced,
                "fallbacks": adapter.original_fallback_count,
                "decreasing": adapter.decreasing_asof_count,
                "iter_yields": adapter.proxy_iter_row_yield_count,
                "cache_queries": prefix_cache.query_count,
                "cache_hits": prefix_cache.hit_count,
                "cache_misses": prefix_cache.miss_count,
                "helper_calls": helper_calls,
                "helper_fallbacks": helper_nonproxy_fallbacks,
            }

            argv = [
                "--repository-root",
                str(repo),
                "--history",
                str(history),
                "--model-map",
                str(model_map),
                "--decision-date",
                decision_date,
                "--output-root",
                str(tmp_dir),
            ]

            invoke = accepted.invoke_replay_main(
                replay,
                argv,
            )

            replay_path = tmp_dir / REPLAY_FILENAME
            blockers: list[str] = []

            if invoke["returncode"] != 0:
                blockers.append(
                    f"replay_nonzero_exit:{invoke['returncode']}"
                )

            if not replay_path.is_file():
                blockers.append(
                    "forecast_replay_missing"
                )
                profile = None
                classification = "UNKNOWN"
                next_active_horizons = set(active_horizons)
            else:
                profile = profile_forecast_file(
                    replay_path,
                    decision_date,
                    with_hash=True,
                )

                (
                    classification,
                    shape_blockers,
                    next_active_horizons,
                ) = classify_profile(
                    profile,
                    decision_date,
                    active_horizons,
                )

                blockers.extend(shape_blockers)

            after = {
                "completed": adapter.completed_call_count,
                "summarize": adapter.summarize_proxy_call_count,
                "rows_advanced": adapter.rows_advanced,
                "fallbacks": adapter.original_fallback_count,
                "decreasing": adapter.decreasing_asof_count,
                "iter_yields": adapter.proxy_iter_row_yield_count,
                "cache_queries": prefix_cache.query_count,
                "cache_hits": prefix_cache.hit_count,
                "cache_misses": prefix_cache.miss_count,
                "helper_calls": helper_calls,
                "helper_fallbacks": helper_nonproxy_fallbacks,
            }

            delta = {
                key: after[key] - before[key]
                for key in after
            }

            row_count = (
                int(profile["row_count"])
                if profile is not None
                else 0
            )
            persisted_horizon_count = (
                len(profile["horizons"])
                if profile is not None
                else 0
            )

            # Frozen v1.4.8 computes the COMPLETE 193 x 5 candidate universe
            # on every decision date, even when chronology-safe persistence
            # subsequently emits only 0 / 193 / 386 / 579 / 772 / 965 rows.
            #
            # Proven directly on 2021-06-01:
            #   persisted rows      = 0
            #   _completed calls    = 3860
            #   _summarize calls    = 3860
            #   expected_return q   = 965
            #   cache hits / misses = 960 / 5
            #
            # Therefore runtime optimization assertions are invariant to
            # persisted row count. Persistence availability remains governed
            # independently by classify_profile().
            expected_completed = 3860
            expected_summarize = 3860
            expected_cache_queries = 965
            expected_helper_calls = 965

            # Prefix cache misses are DATA-DEPENDENT across chronological dates.
            #
            # Each of the 5 global horizon keys is queried 193 times/date.
            # The first query for a key is a MISS only when bisect_left(...)
            # advances to a new prefix stop. If no newly completed expected_return
            # history row exists between adjacent decision dates, that key's
            # current prefix remains valid and all 193 queries are hits.
            #
            # Therefore the exact invariant is:
            #   total queries = 965
            #   0 <= misses <= 5
            #   hits + misses = 965
            #   hits >= 960
            #
            # Proven:
            #   2021-06-01 -> 960 hits / 5 misses
            #   2021-06-02 -> 965 hits / 0 misses

            if delta["completed"] != expected_completed:
                blockers.append(
                    "fast_completed_calls_not_full_candidate_contract:"
                    f"{delta['completed']}!={expected_completed}"
                )

            if delta["summarize"] != expected_summarize:
                blockers.append(
                    "fast_summarize_calls_not_full_candidate_contract:"
                    f"{delta['summarize']}!={expected_summarize}"
                )

            if delta["fallbacks"] != 0:
                blockers.append(
                    f"original_summary_fallbacks_nonzero:{delta['fallbacks']}"
                )

            if delta["decreasing"] != 0:
                blockers.append(
                    f"decreasing_asof_nonzero:{delta['decreasing']}"
                )

            if delta["iter_yields"] != 0:
                blockers.append(
                    "expected_return_proxy_iter_yields_nonzero:"
                    f"{delta['iter_yields']}"
                )

            if delta["cache_queries"] != expected_cache_queries:
                blockers.append(
                    "expected_return_cache_queries_not_full_candidate_contract:"
                    f"{delta['cache_queries']}!={expected_cache_queries}"
                )

            if not (
                0
                <= delta["cache_misses"]
                <= 5
            ):
                blockers.append(
                    "expected_return_cache_misses_outside_0_to_5:"
                    f"{delta['cache_misses']}"
                )

            if (
                delta["cache_hits"]
                + delta["cache_misses"]
                != expected_cache_queries
            ):
                blockers.append(
                    "expected_return_cache_hits_plus_misses_not_965:"
                    f"{delta['cache_hits']}+{delta['cache_misses']}"
                )

            if delta["cache_hits"] < 960:
                blockers.append(
                    "expected_return_cache_hits_below_960:"
                    f"{delta['cache_hits']}"
                )

            if delta["helper_calls"] != expected_helper_calls:
                blockers.append(
                    "expected_return_helper_calls_not_full_candidate_contract:"
                    f"{delta['helper_calls']}!={expected_helper_calls}"
                )

            if delta["helper_fallbacks"] != 0:
                blockers.append(
                    "expected_return_helper_nonproxy_fallbacks_nonzero:"
                    f"{delta['helper_fallbacks']}"
                )

            control_ref = control_reference(
                repo,
                decision_date,
            )
            control_exact = None

            if (
                profile is not None
                and control_ref is not None
            ):
                control_exact = (
                    profile["sha256"]
                    == sha256_file(control_ref)
                )

                if not control_exact:
                    blockers.append(
                        "accepted_control_exact_byte_parity_failed"
                    )

            if blockers:
                failure = {
                    "artifact_type": (
                        "signalforge_v148_native_horizon_ramp_partition_failure"
                    ),
                    "runtime_version": VERSION,
                    "decision_date": decision_date,
                    "index_1_based": idx + 1,
                    "classification": classification,
                    "prior_active_horizons": sorted(active_horizons),
                    "candidate_active_horizons": sorted(
                        next_active_horizons
                    ),
                    "profile": profile,
                    "runtime_deltas": delta,
                    "blockers": blockers,
                    "completed_prefix_count_before_failure": (
                        completed_count
                    ),
                    "restart_instruction": (
                        "Reconcile only this date's native Forecast contract, "
                        "then rerun v1.0.269. Earlier accepted partitions remain reusable."
                    ),
                }

                atomic_write_json(
                    tmp_dir / "partition_failure_v1268.json",
                    failure,
                )

                raise RuntimeError(
                    "native-horizon full materialization failed at "
                    f"{decision_date}: {blockers}"
                )

            newly_activated = (
                next_active_horizons
                - active_horizons
            )

            for horizon in sorted(newly_activated):
                activation_dates[str(horizon)] = decision_date

            acceptance = {
                "artifact_type": (
                    "signalforge_v148_native_horizon_ramp_partition_acceptance"
                ),
                "runtime_version": VERSION,
                "decision_date": decision_date,
                "index_1_based": idx + 1,
                "classification": classification,
                "forecast_sha256": profile["sha256"],
                "forecast_size_bytes": profile["size_bytes"],
                "row_count": profile["row_count"],
                "symbol_count": profile["symbol_count"],
                "horizons": profile["horizons"],
                "horizon_row_counts": profile["horizon_row_counts"],
                "prior_active_horizons": sorted(active_horizons),
                "newly_activated_horizons": sorted(newly_activated),
                "active_horizons": sorted(next_active_horizons),
                "elapsed_seconds": invoke["elapsed_seconds"],
                "runtime_deltas": delta,
                "accepted_control_exact_byte_parity": control_exact,
            }

            atomic_write_json(
                tmp_dir / PARTITION_ACCEPTANCE_FILENAME,
                acceptance,
            )

            if final_dir.exists():
                raise RuntimeError(
                    f"target partition unexpectedly exists: {final_dir}"
                )

            promotion = promote_directory_with_retry(
                tmp_dir,
                final_dir,
            )

            active_horizons = set(
                next_active_horizons
            )
            completed_count += 1
            session_completed += 1
            latest_date = decision_date
            last_elapsed = float(
                invoke["elapsed_seconds"]
            )

            classification_counts[classification] = (
                classification_counts.get(classification, 0) + 1
            )

            if control_exact is not None:
                control_parity[decision_date] = bool(
                    control_exact
                )

            timing_rows.append(
                {
                    "decision_date": decision_date,
                    "index_1_based": idx + 1,
                    "classification": classification,
                    "row_count": row_count,
                    "horizons": profile["horizons"],
                    "elapsed_seconds": last_elapsed,
                    "rows_advanced": delta["rows_advanced"],
                    "cache_hits": delta["cache_hits"],
                    "cache_misses": delta["cache_misses"],
                    "control_exact_byte_parity": control_exact,
                    "promotion_method": (
                        promotion["method"]
                    ),
                    "promotion_attempts": (
                        promotion["attempts"]
                    ),
                }
            )

            # Retain cumulative state; discard date-local summaries.
            adapter.summary_cache.clear()

            if session_completed % 10 == 0:
                gc.collect()

            atomic_write_json(
                progress_path,
                progress_record(
                    dates=dates,
                    completed_count=completed_count,
                    latest_date=latest_date,
                    current_date=None,
                    active_horizons=active_horizons,
                    activation_dates=activation_dates,
                    classification_counts=classification_counts,
                    session_completed=session_completed,
                    session_started=session_started,
                    last_elapsed=last_elapsed,
                    history_load_seconds=history_load_seconds,
                    resume_prime=resume_prime,
                    adapter=adapter,
                    prefix_cache=prefix_cache,
                    control_parity=control_parity,
                    repo=repo,
                    status=(
                        "COMPLETE"
                        if completed_count == len(dates)
                        else "RUNNING"
                    ),
                ),
            )

            print(
                f"[{idx + 1:04d}/{len(dates)}] "
                f"{decision_date} ACCEPTED "
                f"class={classification} "
                f"rows={row_count} "
                f"horizons={profile['horizons']} "
                f"elapsed={last_elapsed:.3f}s "
                f"completed={completed_count} "
                f"remaining={len(dates) - completed_count}",
                flush=True,
            )

    except KeyboardInterrupt:
        atomic_write_json(
            progress_path,
            progress_record(
                dates=dates,
                completed_count=completed_count,
                latest_date=latest_date,
                current_date=None,
                active_horizons=active_horizons,
                activation_dates=activation_dates,
                classification_counts=classification_counts,
                session_completed=session_completed,
                session_started=session_started,
                last_elapsed=last_elapsed,
                history_load_seconds=history_load_seconds,
                resume_prime=resume_prime,
                adapter=adapter,
                prefix_cache=prefix_cache,
                control_parity=control_parity,
                repo=repo,
                status="INTERRUPTED_RESUMABLE",
            ),
        )

        print()
        print(
            "Interrupted. Accepted partitions are preserved; "
            "rerun the same v1.0.268 command to resume."
        )
        return 130

    finally:
        HistoryStore.from_jsonl = loader_descriptor
        accepted.restore_patched_function(
            hot_restore
        )
        store._completed = original_completed
        store._summarize = original_summarize

    if completed_count < len(dates):
        print()
        print("--- controlled operational stop ---")
        print(
            f"completed_target_dates:       {completed_count}"
        )
        print(
            f"remaining_target_dates:       {len(dates) - completed_count}"
        )
        print(
            "resume:                       rerun v1.0.269"
        )
        print(
            f"progress:                     {progress_path}"
        )
        return 0

    print()
    print("--- final 1,282-partition verification ---")

    final_prefix = scan_completed_prefix(
        repo,
        out_root,
        dates,
    )

    final_blockers: list[str] = []

    if final_prefix["completed_count"] != 1282:
        final_blockers.append(
            "final_completed_target_date_count_not_1282:"
            f"{final_prefix['completed_count']}"
        )

    if set(final_prefix["active_horizons"]) != EXPECTED_HORIZONS:
        final_blockers.append(
            "final_active_horizons_not_all_five:"
            f"{final_prefix['active_horizons']}"
        )

    for day in CONTROL_DATES:
        # Derive prior horizon set from the immediately previous partition
        # through a linear accepted-prefix scan for this final check.
        pass

    for day in CONTROL_DATES:
        ref = control_reference(repo, day)
        replay_path = (
            partition_dir(out_root, day)
            / REPLAY_FILENAME
        )
        if (
            ref is None
            or not ref.is_file()
            or not replay_path.is_file()
        ):
            final_blockers.append(
                f"control_missing:{day}"
            )
        elif sha256_file(ref) != sha256_file(replay_path):
            final_blockers.append(
                f"control_exact_byte_parity_failed:{day}"
            )

    if adapter.original_fallback_count != 0:
        final_blockers.append(
            "session_original_summary_fallbacks_nonzero:"
            f"{adapter.original_fallback_count}"
        )

    if adapter.decreasing_asof_count != 0:
        final_blockers.append(
            "session_decreasing_asof_nonzero:"
            f"{adapter.decreasing_asof_count}"
        )

    if adapter.proxy_iter_row_yield_count != 0:
        final_blockers.append(
            "session_expected_return_proxy_iter_yields_nonzero:"
            f"{adapter.proxy_iter_row_yield_count}"
        )

    ready = not final_blockers

    decision = (
        "FULL_NATIVE_HORIZON_RAMP_V148_HISTORICAL_MATERIALIZATION_COMPLETE"
        if ready
        else "FULL_NATIVE_HORIZON_RAMP_V148_HISTORICAL_MATERIALIZATION_FINAL_VALIDATION_BLOCKED"
    )

    next_gate = (
        "JOIN_HISTORICAL_FORECAST_TO_V220_PHYSICAL_SURFACE_TARGETS"
        if ready
        else "RECONCILE_ONLY_FINAL_PARTITION_VALIDATION"
    )

    final_evidence = {
        "artifact_type": (
            "signalforge_v148_native_horizon_ramp_full_materialization_evidence"
        ),
        "runtime_version": VERSION,
        "target_eligible_date_count": len(dates),
        "first_target_date": dates[0],
        "last_target_date": dates[-1],
        "completed_target_date_count": (
            final_prefix["completed_count"]
        ),
        "classification_counts": (
            final_prefix["classification_counts"]
        ),
        "horizon_activation_dates": (
            final_prefix["horizon_activation_dates"]
        ),
        "final_active_horizons": (
            final_prefix["active_horizons"]
        ),
        "history": str(history),
        "model_map": str(model_map),
        "output_root": str(out_root),
        "session": {
            "history_load_seconds": history_load_seconds,
            "history_physical_load_count": 1,
            "cached_loader_calls": cached_loader_calls,
            "resume_prime": resume_prime,
            "newly_completed_target_dates": session_completed,
            "adapter_final": {
                "state_key_count": len(adapter.state),
                "rows_primed": adapter.rows_primed,
                "rows_advanced": adapter.rows_advanced,
                "original_fallbacks": adapter.original_fallback_count,
                "decreasing_asof_count": adapter.decreasing_asof_count,
                "proxy_iter_row_yields": (
                    adapter.proxy_iter_row_yield_count
                ),
            },
            "expected_return_cache_final": {
                "queries": prefix_cache.query_count,
                "hits": prefix_cache.hit_count,
                "misses": prefix_cache.miss_count,
            },
            "helper_calls": helper_calls,
            "helper_proxy_calls": helper_proxy_calls,
            "helper_nonproxy_fallbacks": (
                helper_nonproxy_fallbacks
            ),
            "timing_rows": timing_rows,
        },
        "control_exact_byte_parity": {
            day: (
                sha256_file(
                    partition_dir(out_root, day)
                    / REPLAY_FILENAME
                )
                == sha256_file(
                    control_reference(repo, day)
                )
            )
            for day in CONTROL_DATES
        },
        "frozen_forecast_source_modified_on_disk": False,
        "final_blockers": final_blockers,
        "disk_end": disk_status(repo),
    }

    atomic_write_json(
        final_evidence_path,
        final_evidence,
    )

    final_summary = {
        "artifact_type": (
            "signalforge_v148_native_horizon_ramp_full_materialization_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "target_eligible_date_count": len(dates),
        "completed_target_date_count": (
            final_prefix["completed_count"]
        ),
        "classification_counts": (
            final_prefix["classification_counts"]
        ),
        "horizon_activation_dates": (
            final_prefix["horizon_activation_dates"]
        ),
        "final_active_horizons": (
            final_prefix["active_horizons"]
        ),
        "session_newly_completed_target_dates": (
            session_completed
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
            final_evidence["control_exact_byte_parity"]
        ),
        "blocker_count": len(final_blockers),
        "blockers": final_blockers,
        "next_gate": next_gate,
        "progress": str(progress_path),
        "evidence": str(final_evidence_path),
    }

    atomic_write_json(
        final_summary_path,
        final_summary,
    )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(
        f"target_eligible_date_count:   {len(dates)}"
    )
    print(
        "completed_target_date_count: "
        f"{final_prefix['completed_count']}"
    )
    print(
        "classification_counts:       "
        f"{final_prefix['classification_counts']}"
    )
    print(
        "horizon_activation_dates:    "
        f"{final_prefix['horizon_activation_dates']}"
    )
    print(
        "final_active_horizons:        "
        f"{final_prefix['active_horizons']}"
    )
    print(
        "control_exact_byte_parity:    "
        f"{final_evidence['control_exact_byte_parity']}"
    )
    print(
        f"blocker_count:                {len(final_blockers)}"
    )

    for blocker in final_blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {next_gate}")
    print(f"progress:                     {progress_path}")
    print(f"evidence:                     {final_evidence_path}")
    print(f"summary:                      {final_summary_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
