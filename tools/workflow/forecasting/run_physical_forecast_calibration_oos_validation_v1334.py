
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

VERSION = "1.0.334"

V1333_REL = Path(
    "artifacts/current_run/"
    "04_expanding_walk_forward_physical_forecast_calibration_v1333/"
    "expanding_walk_forward_physical_forecast_calibration_v1333.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_oos_validation_v1334"
)

COORDINATES = (
    "atm_iv_change",
    "skew_25delta_iv_change",
    "atm_term_slope_change",
)

HORIZONS = (5, 10, 20, 40, 60)

CONFIRMATION_DATE_COUNT = 252
SELECTION_MIN_OOS_DATES = 126
SELECTION_MIN_OOS_SAMPLES = 5000

BOOTSTRAP_REPS = 2000
BOOTSTRAP_BLOCK_DATES = 20
BOOTSTRAP_SEED = 1334

SELECTION_BOOTSTRAP_LOWER_BOUND = 0.0
CONFIRMATION_BOOTSTRAP_LOWER_BOUND = 0.0

SELECTED_CELL_CONFIRMATION_MAX_RMSE_RATIO = 1.10

HARD_FLOOR_GIB = 70.0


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


def key_name(coordinate: str, horizon: int) -> str:
    return f"{coordinate}|{horizon}"


def empty_bucket() -> dict[str, float]:
    return {
        "n": 0.0,
        "sse_calibrated": 0.0,
        "sse_zero": 0.0,
        "sae_calibrated": 0.0,
        "sae_zero": 0.0,
        "signed_error_calibrated": 0.0,
        "signed_error_zero": 0.0,
        "sum_target": 0.0,
        "sum_target2": 0.0,
        "sum_prediction": 0.0,
        "sum_prediction2": 0.0,
        "sum_prediction_target": 0.0,
    }


def add_bucket(
    dst: dict[str, float],
    src: dict[str, float],
    calibrated: bool = True,
) -> None:
    dst["n"] += src["n"]

    if calibrated:
        dst["sse_calibrated"] += src["sse_calibrated"]
        dst["sae_calibrated"] += src["sae_calibrated"]
        dst["signed_error_calibrated"] += src["signed_error_calibrated"]
        dst["sum_prediction"] += src["sum_prediction"]
        dst["sum_prediction2"] += src["sum_prediction2"]
        dst["sum_prediction_target"] += src["sum_prediction_target"]
    else:
        # Policy fallback predicts zero. The calibrated-side policy loss
        # therefore equals the retained zero-change loss.
        dst["sse_calibrated"] += src["sse_zero"]
        dst["sae_calibrated"] += src["sae_zero"]
        dst["signed_error_calibrated"] += src["signed_error_zero"]
        # Zero prediction has zero prediction moments.

    dst["sse_zero"] += src["sse_zero"]
    dst["sae_zero"] += src["sae_zero"]
    dst["signed_error_zero"] += src["signed_error_zero"]
    dst["sum_target"] += src["sum_target"]
    dst["sum_target2"] += src["sum_target2"]


def finalize(bucket: dict[str, float]) -> dict[str, Any]:
    n = int(round(bucket["n"]))

    if n <= 0:
        return {
            "n": 0,
            "rmse_policy": None,
            "rmse_zero": None,
            "mae_policy": None,
            "mae_zero": None,
            "rmse_ratio_vs_zero": None,
            "rmse_improvement_fraction_vs_zero": None,
            "mae_improvement_fraction_vs_zero": None,
            "mean_error_policy": None,
            "mean_error_zero": None,
        }

    rmse_policy = math.sqrt(bucket["sse_calibrated"] / n)
    rmse_zero = math.sqrt(bucket["sse_zero"] / n)
    mae_policy = bucket["sae_calibrated"] / n
    mae_zero = bucket["sae_zero"] / n

    return {
        "n": n,
        "rmse_policy": rmse_policy,
        "rmse_zero": rmse_zero,
        "mae_policy": mae_policy,
        "mae_zero": mae_zero,
        "rmse_ratio_vs_zero": (
            rmse_policy / rmse_zero
            if rmse_zero > 0
            else None
        ),
        "rmse_improvement_fraction_vs_zero": (
            1.0 - rmse_policy / rmse_zero
            if rmse_zero > 0
            else None
        ),
        "mae_improvement_fraction_vs_zero": (
            1.0 - mae_policy / mae_zero
            if mae_zero > 0
            else None
        ),
        "mean_error_policy":
            bucket["signed_error_calibrated"] / n,
        "mean_error_zero":
            bucket["signed_error_zero"] / n,
    }


def load_daily_ledger(
    path: Path,
) -> tuple[
    dict[tuple[str, int], dict[str, dict[str, float]]],
    list[str],
]:
    ledger: dict[
        tuple[str, int],
        dict[str, dict[str, float]],
    ] = defaultdict(dict)

    dates = set()

    numeric_fields = tuple(empty_bucket().keys())

    with path.open(
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as fh:
        reader = csv.DictReader(fh)

        required = {
            "decision_date",
            "coordinate",
            "horizon",
            *numeric_fields,
        }

        missing = required - set(reader.fieldnames or [])

        if missing:
            raise RuntimeError(
                f"daily OOS ledger missing columns: {sorted(missing)}"
            )

        for row_number, row in enumerate(reader, 2):
            decision_date = str(row["decision_date"])[:10]
            coordinate = str(row["coordinate"])
            horizon = int(row["horizon"])

            if coordinate not in COORDINATES:
                raise RuntimeError(
                    f"unexpected coordinate at CSV row {row_number}: "
                    f"{coordinate}"
                )

            if horizon not in HORIZONS:
                raise RuntimeError(
                    f"unexpected horizon at CSV row {row_number}: "
                    f"{horizon}"
                )

            key = (coordinate, horizon)

            if decision_date in ledger[key]:
                raise RuntimeError(
                    f"duplicate daily OOS key: {key} {decision_date}"
                )

            bucket = {}

            for field in numeric_fields:
                value = float(row[field])

                if not math.isfinite(value):
                    raise RuntimeError(
                        f"nonfinite daily metric {field} at row {row_number}"
                    )

                bucket[field] = value

            if bucket["n"] <= 0:
                raise RuntimeError(
                    f"nonpositive n at daily row {row_number}"
                )

            ledger[key][decision_date] = bucket
            dates.add(decision_date)

    return ledger, sorted(dates)


def aggregate_dates(
    cell_dates: dict[str, dict[str, float]],
    dates: set[str],
    use_calibrated: bool = True,
) -> dict[str, float]:
    out = empty_bucket()

    for decision_date, bucket in cell_dates.items():
        if decision_date not in dates:
            continue

        add_bucket(
            out,
            bucket,
            calibrated=use_calibrated,
        )

    return out


def bootstrap_rmse_improvement(
    date_buckets: dict[str, dict[str, float]],
    ordered_dates: list[str],
    reps: int,
    block_dates: int,
    seed: int,
) -> dict[str, Any]:
    usable_dates = [
        d
        for d in ordered_dates
        if d in date_buckets
        and date_buckets[d]["n"] > 0
        and date_buckets[d]["sse_zero"] > 0
    ]

    m = len(usable_dates)

    if m < 2:
        return {
            "date_count": m,
            "reps": reps,
            "block_dates": block_dates,
            "lower_95": None,
            "median": None,
            "upper_95": None,
        }

    cal = np.asarray(
        [
            date_buckets[d]["sse_calibrated"]
            for d in usable_dates
        ],
        dtype=np.float64,
    )

    zero = np.asarray(
        [
            date_buckets[d]["sse_zero"]
            for d in usable_dates
        ],
        dtype=np.float64,
    )

    block = max(1, min(block_dates, m))
    blocks_needed = int(math.ceil(m / block))

    rng = np.random.default_rng(seed)
    values = np.empty(reps, dtype=np.float64)

    offsets = np.arange(block, dtype=np.int64)

    for rep in range(reps):
        starts = rng.integers(
            0,
            m,
            size=blocks_needed,
        )

        idx = (
            starts[:, None]
            + offsets[None, :]
        ) % m

        idx = idx.reshape(-1)[:m]

        cal_sum = float(cal[idx].sum())
        zero_sum = float(zero[idx].sum())

        if zero_sum <= 0:
            values[rep] = float("nan")
        else:
            values[rep] = (
                1.0
                - math.sqrt(
                    cal_sum / zero_sum
                )
            )

    values = values[np.isfinite(values)]

    if values.size == 0:
        return {
            "date_count": m,
            "reps": reps,
            "block_dates": block,
            "lower_95": None,
            "median": None,
            "upper_95": None,
        }

    lower, median, upper = np.quantile(
        values,
        [0.025, 0.5, 0.975],
    )

    return {
        "date_count": m,
        "reps": int(values.size),
        "block_dates": block,
        "lower_95": float(lower),
        "median": float(median),
        "upper_95": float(upper),
    }


def aggregate_policy_by_date(
    ledger: dict[
        tuple[str, int],
        dict[str, dict[str, float]],
    ],
    dates: set[str],
    selected: dict[tuple[str, int], bool],
    coordinate_filter: str | None = None,
) -> dict[str, dict[str, float]]:
    by_date: dict[str, dict[str, float]] = {}

    for key, cell_dates in ledger.items():
        coordinate, _horizon = key

        if (
            coordinate_filter is not None
            and coordinate != coordinate_filter
        ):
            continue

        use_calibrated = selected[key]

        for decision_date, bucket in cell_dates.items():
            if decision_date not in dates:
                continue

            dst = by_date.setdefault(
                decision_date,
                empty_bucket(),
            )

            add_bucket(
                dst,
                bucket,
                calibrated=use_calibrated,
            )

    return by_date


def aggregate_date_buckets(
    by_date: dict[str, dict[str, float]],
) -> dict[str, float]:
    out = empty_bucket()

    for bucket in by_date.values():
        # Already-policy-adjusted on calibrated side.
        for key, value in bucket.items():
            out[key] += value

    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    evidence_path = repo / V1333_REL

    if not evidence_path.is_file():
        raise RuntimeError(
            f"missing v1333 calibration evidence: {evidence_path}"
        )

    e1333 = read_json(evidence_path)

    if (
        e1333.get("decision")
        != "EXPANDING_WALK_FORWARD_PHYSICAL_FORECAST_CALIBRATION_MATERIALIZED"
    ):
        raise RuntimeError(
            "v1333 expanding calibration is not accepted"
        )

    if e1333.get("blocker_count") != 0:
        raise RuntimeError(
            "v1333 expanding calibration has blockers"
        )

    if e1333.get("oos_acceptance_decision") != "NOT_YET_PERFORMED":
        raise RuntimeError(
            "v1333 OOS acceptance state is not pristine"
        )

    ledger_path = Path(
        e1333["daily_oos_metrics"]
    ).resolve()

    if not ledger_path.is_file():
        raise RuntimeError(
            f"v1333 daily OOS ledger missing: {ledger_path}"
        )

    expected_ledger_sha = e1333.get(
        "daily_oos_metrics_sha256"
    )
    current_ledger_sha = sha256_file(
        ledger_path
    )

    if (
        expected_ledger_sha
        and current_ledger_sha != expected_ledger_sha
    ):
        raise RuntimeError(
            "v1333 daily OOS ledger SHA-256 changed"
        )

    free_before = free_gib(repo)

    if free_before < 75.0:
        raise RuntimeError(
            f"disk governance failed before OOS validation: "
            f"free={free_before:.3f} GiB"
        )

    out_dir = (repo / OUT_REL).resolve()

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    print(
        "--- physical Forecast calibration OOS validation v1.0.334 ---"
    )
    print(f"repository root:              {repo}")
    print(f"v1333 evidence:               {evidence_path}")
    print(f"daily OOS ledger:             {ledger_path}")
    print(f"ledger sha256:                {current_ledger_sha}")
    print(
        f"confirmation date count:      "
        f"{CONFIRMATION_DATE_COUNT}"
    )
    print(
        f"selection bootstrap:          "
        f"{BOOTSTRAP_REPS} reps / "
        f"{BOOTSTRAP_BLOCK_DATES}-date moving blocks"
    )
    print(
        "cell selection uses:          PRE-CONFIRMATION OOS ONLY"
    )
    print(
        "confirmation changes policy:  NO"
    )
    print(
        "zero-change fallback:         YES for unselected cells"
    )
    print(
        "physical target semantics:    PRESERVED"
    )
    print(
        "Forecast source mutation:     NO"
    )
    print(
        "downstream advance:           NO"
    )
    print()

    ledger, all_dates = load_daily_ledger(
        ledger_path
    )

    if len(all_dates) <= CONFIRMATION_DATE_COUNT:
        raise RuntimeError(
            f"insufficient OOS dates for {CONFIRMATION_DATE_COUNT}-date "
            f"confirmation split: {len(all_dates)}"
        )

    confirmation_dates = all_dates[
        -CONFIRMATION_DATE_COUNT:
    ]
    selection_dates = all_dates[
        :-CONFIRMATION_DATE_COUNT
    ]

    selection_set = set(
        selection_dates
    )
    confirmation_set = set(
        confirmation_dates
    )

    print("--- temporal validation split ---")
    print(f"all OOS dates:                {len(all_dates)}")
    print(
        f"selection OOS dates:          "
        f"{len(selection_dates)} "
        f"{selection_dates[0]} -> {selection_dates[-1]}"
    )
    print(
        f"confirmation OOS dates:       "
        f"{len(confirmation_dates)} "
        f"{confirmation_dates[0]} -> {confirmation_dates[-1]}"
    )
    print()

    blockers = []

    # Reconcile daily ledger against v1333's full OOS summaries.
    parity_failures = []

    for coordinate in COORDINATES:
        for horizon in HORIZONS:
            key = (coordinate, horizon)
            full_bucket = aggregate_dates(
                ledger[key],
                set(all_dates),
                use_calibrated=True,
            )
            full = finalize(full_bucket)

            recorded = (
                e1333
                .get("oos_summary", {})
                .get(coordinate, {})
                .get(str(horizon), {})
            )

            if full["n"] != int(recorded.get("n", -1)):
                parity_failures.append(
                    f"{key_name(coordinate, horizon)}:n"
                )
                continue

            recorded_rmse = recorded.get(
                "rmse_calibrated"
            )
            recorded_zero = recorded.get(
                "rmse_zero"
            )

            if (
                recorded_rmse is None
                or recorded_zero is None
                or not math.isclose(
                    float(recorded_rmse),
                    float(full["rmse_policy"]),
                    rel_tol=1e-10,
                    abs_tol=1e-12,
                )
                or not math.isclose(
                    float(recorded_zero),
                    float(full["rmse_zero"]),
                    rel_tol=1e-10,
                    abs_tol=1e-12,
                )
            ):
                parity_failures.append(
                    f"{key_name(coordinate, horizon)}:rmse"
                )

    if parity_failures:
        blockers.append(
            "v1333_daily_ledger_summary_parity_failures:"
            + ",".join(parity_failures)
        )

    selection_decisions: dict[
        tuple[str, int],
        bool,
    ] = {}

    cell_results: dict[str, Any] = {}

    for coordinate_index, coordinate in enumerate(
        COORDINATES
    ):
        cell_results[coordinate] = {}

        for horizon_index, horizon in enumerate(
            HORIZONS
        ):
            key = (coordinate, horizon)

            selection_bucket = aggregate_dates(
                ledger[key],
                selection_set,
                use_calibrated=True,
            )
            selection_metric = finalize(
                selection_bucket
            )

            selection_cell_dates = sorted(
                d
                for d in ledger[key]
                if d in selection_set
            )

            bootstrap = (
                bootstrap_rmse_improvement(
                    ledger[key],
                    selection_cell_dates,
                    reps=BOOTSTRAP_REPS,
                    block_dates=BOOTSTRAP_BLOCK_DATES,
                    seed=(
                        BOOTSTRAP_SEED
                        + coordinate_index * 100
                        + horizon_index
                    ),
                )
            )

            selection_reasons = []

            if (
                selection_metric["n"]
                < SELECTION_MIN_OOS_SAMPLES
            ):
                selection_reasons.append(
                    "insufficient_selection_samples"
                )

            if (
                len(selection_cell_dates)
                < SELECTION_MIN_OOS_DATES
            ):
                selection_reasons.append(
                    "insufficient_selection_dates"
                )

            improvement = (
                selection_metric[
                    "rmse_improvement_fraction_vs_zero"
                ]
            )

            if (
                improvement is None
                or improvement <= 0.0
            ):
                selection_reasons.append(
                    "selection_rmse_not_better_than_zero"
                )

            if (
                bootstrap["lower_95"] is None
                or bootstrap["lower_95"]
                <= SELECTION_BOOTSTRAP_LOWER_BOUND
            ):
                selection_reasons.append(
                    "selection_block_bootstrap_lower95_not_positive"
                )

            selected = not selection_reasons
            selection_decisions[key] = selected

            confirmation_bucket = aggregate_dates(
                ledger[key],
                confirmation_set,
                use_calibrated=True,
            )
            confirmation_metric = finalize(
                confirmation_bucket
            )

            confirmation_cell_dates = sorted(
                d
                for d in ledger[key]
                if d in confirmation_set
            )

            confirmation_bootstrap = (
                bootstrap_rmse_improvement(
                    ledger[key],
                    confirmation_cell_dates,
                    reps=BOOTSTRAP_REPS,
                    block_dates=BOOTSTRAP_BLOCK_DATES,
                    seed=(
                        BOOTSTRAP_SEED
                        + 10000
                        + coordinate_index * 100
                        + horizon_index
                    ),
                )
            )

            cell_results[
                coordinate
            ][str(horizon)] = {
                "selected_for_policy":
                    selected,
                "selection_reasons_if_rejected":
                    selection_reasons,
                "selection": {
                    **selection_metric,
                    "oos_date_count":
                        len(selection_cell_dates),
                    "block_bootstrap_rmse_improvement":
                        bootstrap,
                },
                "confirmation_calibrator_only": {
                    **confirmation_metric,
                    "oos_date_count":
                        len(confirmation_cell_dates),
                    "block_bootstrap_rmse_improvement":
                        confirmation_bootstrap,
                },
            }

    selected_cells = [
        key
        for key, selected
        in selection_decisions.items()
        if selected
    ]

    if not selected_cells:
        blockers.append(
            "selection_policy_contains_zero_calibrated_cells"
        )

    # Confirmation is used only to ACCEPT/REJECT the already frozen policy.
    # It does not alter which cells are calibrated versus zero-change fallback.
    policy_by_date = aggregate_policy_by_date(
        ledger,
        confirmation_set,
        selection_decisions,
    )

    overall_confirmation = finalize(
        aggregate_date_buckets(
            policy_by_date
        )
    )

    overall_bootstrap = (
        bootstrap_rmse_improvement(
            policy_by_date,
            confirmation_dates,
            reps=BOOTSTRAP_REPS,
            block_dates=BOOTSTRAP_BLOCK_DATES,
            seed=BOOTSTRAP_SEED + 20000,
        )
    )

    if (
        overall_confirmation[
            "rmse_improvement_fraction_vs_zero"
        ] is None
        or overall_confirmation[
            "rmse_improvement_fraction_vs_zero"
        ] <= 0.0
    ):
        blockers.append(
            "confirmation_policy_overall_rmse_not_better_than_zero"
        )

    if (
        overall_bootstrap["lower_95"] is None
        or overall_bootstrap["lower_95"]
        <= CONFIRMATION_BOOTSTRAP_LOWER_BOUND
    ):
        blockers.append(
            "confirmation_policy_overall_block_bootstrap_lower95_not_positive"
        )

    coordinate_confirmation = {}

    for coordinate_index, coordinate in enumerate(
        COORDINATES
    ):
        by_date = aggregate_policy_by_date(
            ledger,
            confirmation_set,
            selection_decisions,
            coordinate_filter=coordinate,
        )

        metric = finalize(
            aggregate_date_buckets(by_date)
        )

        bootstrap = (
            bootstrap_rmse_improvement(
                by_date,
                confirmation_dates,
                reps=BOOTSTRAP_REPS,
                block_dates=BOOTSTRAP_BLOCK_DATES,
                seed=(
                    BOOTSTRAP_SEED
                    + 30000
                    + coordinate_index
                ),
            )
        )

        selected_count = sum(
            1
            for horizon in HORIZONS
            if selection_decisions[
                (coordinate, horizon)
            ]
        )

        coordinate_confirmation[
            coordinate
        ] = {
            **metric,
            "selected_calibrated_cell_count":
                selected_count,
            "block_bootstrap_rmse_improvement":
                bootstrap,
        }

        if selected_count <= 0:
            blockers.append(
                f"{coordinate}:no_selected_calibrated_cells"
            )

        if (
            metric[
                "rmse_improvement_fraction_vs_zero"
            ] is None
            or metric[
                "rmse_improvement_fraction_vs_zero"
            ] <= 0.0
        ):
            blockers.append(
                f"{coordinate}:confirmation_policy_rmse_not_better_than_zero"
            )

        if (
            bootstrap["lower_95"] is None
            or bootstrap["lower_95"]
            <= CONFIRMATION_BOOTSTRAP_LOWER_BOUND
        ):
            blockers.append(
                f"{coordinate}:confirmation_policy_block_bootstrap_lower95_not_positive"
            )

    # A selected cell is allowed ordinary confirmation noise, but a >10%
    # RMSE degradation is a hard instability guardrail. We do not modify the
    # policy using confirmation; the whole gate fails instead.
    unstable_selected = []

    for coordinate, horizon in selected_cells:
        metric = (
            cell_results[
                coordinate
            ][
                str(horizon)
            ][
                "confirmation_calibrator_only"
            ]
        )

        ratio = metric[
            "rmse_ratio_vs_zero"
        ]

        if (
            ratio is None
            or ratio
            > SELECTED_CELL_CONFIRMATION_MAX_RMSE_RATIO
        ):
            unstable_selected.append(
                key_name(
                    coordinate,
                    horizon,
                )
            )

    if unstable_selected:
        blockers.append(
            "selected_cells_exceed_confirmation_instability_guardrail:"
            + ",".join(unstable_selected)
        )

    # Build the immutable application policy. Rejected cells fall back to
    # zero change; selected cells use the final as-of-current-date coefficients
    # already materialized by v1333.
    application_policy = {
        "policy_type":
            "physical_forecast_calibration_with_zero_change_fallback",
        "selection_period": {
            "first_date":
                selection_dates[0],
            "last_date":
                selection_dates[-1],
            "date_count":
                len(selection_dates),
        },
        "confirmation_period": {
            "first_date":
                confirmation_dates[0],
            "last_date":
                confirmation_dates[-1],
            "date_count":
                len(confirmation_dates),
        },
        "current_application_date":
            e1333.get(
                "current_application_date"
            ),
        "cells": {},
    }

    final_models = e1333.get(
        "final_models",
        {}
    )

    for coordinate in COORDINATES:
        application_policy["cells"][
            coordinate
        ] = {}

        for horizon in HORIZONS:
            selected = selection_decisions[
                (coordinate, horizon)
            ]

            if selected:
                application_policy[
                    "cells"
                ][coordinate][str(horizon)] = {
                    "mode":
                        "calibrated",
                    "model":
                        final_models[
                            coordinate
                        ][
                            str(horizon)
                        ],
                }
            else:
                application_policy[
                    "cells"
                ][coordinate][str(horizon)] = {
                    "mode":
                        "zero_change_fallback",
                    "model":
                        None,
                }

    policy_path = (
        out_dir
        / "physical_forecast_calibration_application_policy_v1334.json"
    )

    write_json(
        policy_path,
        application_policy,
    )

    cell_csv_path = (
        out_dir
        / "physical_forecast_calibration_cell_validation_v1334.csv"
    )

    with cell_csv_path.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "coordinate",
            "horizon",
            "selected_for_policy",
            "selection_n",
            "selection_dates",
            "selection_rmse_improvement_vs_zero",
            "selection_bootstrap_lower95",
            "selection_bootstrap_median",
            "selection_bootstrap_upper95",
            "confirmation_n",
            "confirmation_rmse_improvement_vs_zero",
            "confirmation_rmse_ratio_vs_zero",
            "confirmation_bootstrap_lower95",
            "rejection_reasons",
        ])

        for coordinate in COORDINATES:
            for horizon in HORIZONS:
                rec = cell_results[
                    coordinate
                ][str(horizon)]
                sel = rec["selection"]
                con = rec[
                    "confirmation_calibrator_only"
                ]

                writer.writerow([
                    coordinate,
                    horizon,
                    rec["selected_for_policy"],
                    sel["n"],
                    sel["oos_date_count"],
                    sel[
                        "rmse_improvement_fraction_vs_zero"
                    ],
                    sel[
                        "block_bootstrap_rmse_improvement"
                    ]["lower_95"],
                    sel[
                        "block_bootstrap_rmse_improvement"
                    ]["median"],
                    sel[
                        "block_bootstrap_rmse_improvement"
                    ]["upper_95"],
                    con["n"],
                    con[
                        "rmse_improvement_fraction_vs_zero"
                    ],
                    con[
                        "rmse_ratio_vs_zero"
                    ],
                    con[
                        "block_bootstrap_rmse_improvement"
                    ]["lower_95"],
                    ";".join(
                        rec[
                            "selection_reasons_if_rejected"
                        ]
                    ),
                ])

    free_after = free_gib(repo)

    if free_after < HARD_FLOOR_GIB:
        blockers.append(
            f"disk_below_hard_floor_after_validation:"
            f"{free_after:.3f}"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_physical_forecast_calibration_oos_validation",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "PHYSICAL_FORECAST_CALIBRATION_OOS_ACCEPTED"
            if ready
            else
            "PHYSICAL_FORECAST_CALIBRATION_OOS_BLOCKED"
        ),
        "source_evidence":
            str(evidence_path),
        "source_daily_ledger":
            str(ledger_path),
        "source_daily_ledger_sha256":
            current_ledger_sha,
        "validation_contract": {
            "selection_confirmation_separation":
                True,
            "selection_uses_confirmation_data":
                False,
            "confirmation_changes_policy":
                False,
            "confirmation_date_count":
                CONFIRMATION_DATE_COUNT,
            "selection_min_oos_dates":
                SELECTION_MIN_OOS_DATES,
            "selection_min_oos_samples":
                SELECTION_MIN_OOS_SAMPLES,
            "selection_cell_requires_positive_rmse_improvement":
                True,
            "selection_cell_requires_positive_block_bootstrap_lower95":
                True,
            "bootstrap_reps":
                BOOTSTRAP_REPS,
            "bootstrap_block_dates":
                BOOTSTRAP_BLOCK_DATES,
            "bootstrap_seed":
                BOOTSTRAP_SEED,
            "rejected_cell_policy":
                "zero_change_fallback",
            "confirmation_overall_requires_positive_rmse_improvement":
                True,
            "confirmation_overall_requires_positive_block_bootstrap_lower95":
                True,
            "confirmation_each_coordinate_requires_positive_rmse_improvement":
                True,
            "confirmation_each_coordinate_requires_positive_block_bootstrap_lower95":
                True,
            "selected_cell_confirmation_max_rmse_ratio":
                SELECTED_CELL_CONFIRMATION_MAX_RMSE_RATIO,
        },
        "temporal_split": {
            "all_oos_date_count":
                len(all_dates),
            "selection": {
                "first_date":
                    selection_dates[0],
                "last_date":
                    selection_dates[-1],
                "date_count":
                    len(selection_dates),
            },
            "confirmation": {
                "first_date":
                    confirmation_dates[0],
                "last_date":
                    confirmation_dates[-1],
                "date_count":
                    len(confirmation_dates),
            },
        },
        "selected_calibrated_cell_count":
            len(selected_cells),
        "selected_calibrated_cells": [
            key_name(*key)
            for key in selected_cells
        ],
        "zero_change_fallback_cell_count":
            15 - len(selected_cells),
        "cell_results":
            cell_results,
        "confirmation_policy_overall": {
            **overall_confirmation,
            "block_bootstrap_rmse_improvement":
                overall_bootstrap,
        },
        "confirmation_policy_by_coordinate":
            coordinate_confirmation,
        "application_policy":
            str(policy_path),
        "application_policy_sha256":
            sha256_file(policy_path),
        "cell_validation_csv":
            str(cell_csv_path),
        "cell_validation_csv_sha256":
            sha256_file(cell_csv_path),
        "forecast_source_mutation":
            False,
        "physical_target_semantic_reopening":
            False,
        "downstream_advance":
            False,
        "free_disk_before_gib":
            free_before,
        "free_disk_after_gib":
            free_after,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "DOCUMENT_AND_MARK_PHYSICAL_FORECAST_CALIBRATION_OOS_SUBLAYER_COMPLETE_ACCEPTED"
            if ready
            else
            "RECONCILE_ONLY_REPORTED_PHYSICAL_FORECAST_OOS_VALIDATION_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "physical_forecast_calibration_oos_validation_v1334.json"
    )

    write_json(
        result_path,
        result,
    )

    print("--- selection policy ---")
    print(
        f"selected calibrated cells:    "
        f"{len(selected_cells)}/15"
    )

    for coordinate in COORDINATES:
        selected_horizons = [
            h
            for h in HORIZONS
            if selection_decisions[
                (coordinate, h)
            ]
        ]

        print(
            f"{coordinate}: calibrated={selected_horizons} "
            f"fallback={[h for h in HORIZONS if h not in selected_horizons]}"
        )

    print()
    print("--- untouched confirmation policy ---")
    overall_imp = overall_confirmation[
        "rmse_improvement_fraction_vs_zero"
    ]
    print(
        f"overall rmse improvement:     "
        f"{overall_imp}"
    )
    print(
        f"overall bootstrap lower95:    "
        f"{overall_bootstrap['lower_95']}"
    )

    for coordinate in COORDINATES:
        rec = coordinate_confirmation[
            coordinate
        ]
        print(
            f"{coordinate}: "
            f"selected={rec['selected_calibrated_cell_count']} "
            f"rmse_improvement="
            f"{rec['rmse_improvement_fraction_vs_zero']} "
            f"bootstrap_lower95="
            f"{rec['block_bootstrap_rmse_improvement']['lower_95']}"
        )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {result['decision']}")
    print(
        f"selection_oos_dates:          "
        f"{len(selection_dates)}"
    )
    print(
        f"confirmation_oos_dates:       "
        f"{len(confirmation_dates)}"
    )
    print(
        f"selected_calibrated_cells:    "
        f"{len(selected_cells)}/15"
    )
    print(
        f"zero_change_fallback_cells:   "
        f"{15 - len(selected_cells)}/15"
    )
    print(
        f"confirmation_overall_rmse_improvement: "
        f"{overall_imp}"
    )
    print(
        f"confirmation_overall_bootstrap_lower95: "
        f"{overall_bootstrap['lower_95']}"
    )
    print("selection_uses_confirmation_data: False")
    print("confirmation_changes_policy:  False")
    print("physical_target_semantic_reopening: False")
    print("forecast_source_mutation:     False")
    print("downstream_advance:           False")
    print(f"blocker_count:                {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                    {result['next_gate']}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
