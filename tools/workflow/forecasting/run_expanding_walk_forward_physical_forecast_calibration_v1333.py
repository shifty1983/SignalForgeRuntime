
from __future__ import annotations

import argparse
import csv
import hashlib
import heapq
import json
import math
import shutil
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

VERSION = "1.0.333"

V1332_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_binding_v1332/"
    "physical_forecast_calibration_panel_binding_v1332.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_expanding_walk_forward_physical_forecast_calibration_v1333"
)

CURRENT_APPLICATION_DATE = "2026-08-27"

FEATURES = (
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

COORDINATES = (
    "atm_iv_change",
    "skew_25delta_iv_change",
    "atm_term_slope_change",
)

HORIZONS = (5, 10, 20, 40, 60)

MIN_TRAINING_ORIGIN_DATES = 252
MIN_TRAINING_SAMPLES = 10000

# Objective on standardized predictors:
# mean squared error + RIDGE_ALPHA * ||beta||^2
RIDGE_ALPHA = 0.01
MIN_STD = 1e-10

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


def finite_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None

    try:
        x = float(value)
    except Exception:
        return None

    return x if math.isfinite(x) else None


@dataclass
class SufficientState:
    p: int
    n: int = 0
    sum_x: np.ndarray = field(init=False)
    sum_x2: np.ndarray = field(init=False)
    xtx: np.ndarray = field(init=False)
    xty: np.ndarray = field(init=False)
    sum_y: float = 0.0
    sum_y2: float = 0.0
    origin_dates: set[str] = field(default_factory=set)
    realization_dates: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.sum_x = np.zeros(self.p, dtype=np.float64)
        self.sum_x2 = np.zeros(self.p, dtype=np.float64)
        self.xtx = np.zeros((self.p, self.p), dtype=np.float64)
        self.xty = np.zeros(self.p, dtype=np.float64)

    def add(
        self,
        x: np.ndarray,
        y: float,
        origin_date: str,
        realization_date: str,
    ) -> None:
        self.n += 1
        self.sum_x += x
        self.sum_x2 += x * x
        self.xtx += np.outer(x, x)
        self.xty += x * y
        self.sum_y += y
        self.sum_y2 += y * y
        self.origin_dates.add(origin_date)
        self.realization_dates.add(realization_date)

    @property
    def origin_date_count(self) -> int:
        return len(self.origin_dates)

    @property
    def realization_date_count(self) -> int:
        return len(self.realization_dates)

    def ready(self) -> bool:
        return (
            self.n >= MIN_TRAINING_SAMPLES
            and self.origin_date_count >= MIN_TRAINING_ORIGIN_DATES
        )

    def fit(self) -> dict[str, Any] | None:
        if not self.ready():
            return None

        n = float(self.n)
        mean_x = self.sum_x / n

        var_x = (
            self.sum_x2 / n
            - mean_x * mean_x
        )
        var_x = np.maximum(var_x, 0.0)

        std_x = np.sqrt(var_x)
        active = std_x > MIN_STD

        safe_std = std_x.copy()
        safe_std[~active] = 1.0

        centered_xtx = (
            self.xtx
            - n * np.outer(mean_x, mean_x)
        )

        ztz = centered_xtx / np.outer(
            safe_std,
            safe_std,
        )

        centered_xty = (
            self.xty
            - mean_x * self.sum_y
        )

        zty = centered_xty / safe_std

        # Inactive/constant features should have zero slope.
        ztz[~active, :] = 0.0
        ztz[:, ~active] = 0.0
        zty[~active] = 0.0

        penalty = (
            RIDGE_ALPHA
            * n
            * np.eye(self.p, dtype=np.float64)
        )

        penalty[~active, ~active] = 1.0

        system = ztz + penalty

        try:
            beta_z = np.linalg.solve(
                system,
                zty,
            )
            solver = "solve"
        except np.linalg.LinAlgError:
            beta_z = np.linalg.pinv(
                system,
                rcond=1e-12,
            ) @ zty
            solver = "pinv"

        beta_z[~active] = 0.0

        mean_y = self.sum_y / n
        beta_raw = beta_z / safe_std
        intercept_raw = (
            mean_y
            - float(
                mean_x @ beta_raw
            )
        )

        return {
            "n": self.n,
            "origin_date_count":
                self.origin_date_count,
            "realization_date_count":
                self.realization_date_count,
            "mean_y":
                mean_y,
            "mean_x":
                mean_x,
            "std_x":
                std_x,
            "active":
                active,
            "beta_z":
                beta_z,
            "beta_raw":
                beta_raw,
            "intercept_raw":
                intercept_raw,
            "solver":
                solver,
        }


def predict(
    model: dict[str, Any],
    x: np.ndarray,
) -> float:
    value = (
        model["intercept_raw"]
        + float(
            x @ model["beta_raw"]
        )
    )

    if not math.isfinite(value):
        raise RuntimeError(
            "nonfinite calibrated prediction"
        )

    return value


def model_key(
    coordinate: str,
    horizon: int,
) -> tuple[str, int]:
    return (
        coordinate,
        horizon,
    )


def metric_bucket() -> dict[str, float]:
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


def add_metric(
    bucket: dict[str, float],
    prediction: float,
    target: float,
) -> None:
    err = prediction - target
    zero_err = -target

    bucket["n"] += 1.0
    bucket["sse_calibrated"] += err * err
    bucket["sse_zero"] += zero_err * zero_err
    bucket["sae_calibrated"] += abs(err)
    bucket["sae_zero"] += abs(zero_err)
    bucket["signed_error_calibrated"] += err
    bucket["signed_error_zero"] += zero_err
    bucket["sum_target"] += target
    bucket["sum_target2"] += target * target
    bucket["sum_prediction"] += prediction
    bucket["sum_prediction2"] += prediction * prediction
    bucket["sum_prediction_target"] += prediction * target


def finalize_metric(
    bucket: dict[str, float],
) -> dict[str, Any]:
    n = int(bucket["n"])

    if n <= 0:
        return {
            "n": 0,
            "rmse_calibrated": None,
            "rmse_zero": None,
            "mae_calibrated": None,
            "mae_zero": None,
            "rmse_ratio_vs_zero": None,
            "rmse_improvement_fraction_vs_zero": None,
            "mae_improvement_fraction_vs_zero": None,
            "mean_error_calibrated": None,
            "mean_error_zero": None,
            "prediction_target_correlation": None,
        }

    rmse_cal = math.sqrt(
        bucket["sse_calibrated"] / n
    )
    rmse_zero = math.sqrt(
        bucket["sse_zero"] / n
    )
    mae_cal = (
        bucket["sae_calibrated"] / n
    )
    mae_zero = (
        bucket["sae_zero"] / n
    )

    mean_p = (
        bucket["sum_prediction"] / n
    )
    mean_t = (
        bucket["sum_target"] / n
    )

    var_p = (
        bucket["sum_prediction2"] / n
        - mean_p * mean_p
    )
    var_t = (
        bucket["sum_target2"] / n
        - mean_t * mean_t
    )

    cov_pt = (
        bucket["sum_prediction_target"] / n
        - mean_p * mean_t
    )

    corr = None

    if var_p > 0.0 and var_t > 0.0:
        corr = (
            cov_pt
            / math.sqrt(
                var_p * var_t
            )
        )

    return {
        "n": n,
        "rmse_calibrated":
            rmse_cal,
        "rmse_zero":
            rmse_zero,
        "mae_calibrated":
            mae_cal,
        "mae_zero":
            mae_zero,
        "rmse_ratio_vs_zero": (
            rmse_cal / rmse_zero
            if rmse_zero > 0
            else None
        ),
        "rmse_improvement_fraction_vs_zero": (
            1.0 - rmse_cal / rmse_zero
            if rmse_zero > 0
            else None
        ),
        "mae_improvement_fraction_vs_zero": (
            1.0 - mae_cal / mae_zero
            if mae_zero > 0
            else None
        ),
        "mean_error_calibrated":
            bucket["signed_error_calibrated"] / n,
        "mean_error_zero":
            bucket["signed_error_zero"] / n,
        "prediction_target_correlation":
            corr,
    }


def serialize_model(
    model: dict[str, Any] | None,
    state: SufficientState,
) -> dict[str, Any]:
    if model is None:
        return {
            "is_ready":
                False,
            "training_sample_count":
                state.n,
            "training_origin_date_count":
                state.origin_date_count,
            "training_realization_date_count":
                state.realization_date_count,
        }

    return {
        "is_ready":
            True,
        "training_sample_count":
            state.n,
        "training_origin_date_count":
            state.origin_date_count,
        "training_realization_date_count":
            state.realization_date_count,
        "solver":
            model["solver"],
        "intercept":
            float(
                model["intercept_raw"]
            ),
        "coefficients": {
            feature:
                float(
                    model[
                        "beta_raw"
                    ][idx]
                )
            for idx, feature in enumerate(
                FEATURES
            )
        },
        "training_feature_mean": {
            feature:
                float(
                    model[
                        "mean_x"
                    ][idx]
                )
            for idx, feature in enumerate(
                FEATURES
            )
        },
        "training_feature_std": {
            feature:
                float(
                    model[
                        "std_x"
                    ][idx]
                )
            for idx, feature in enumerate(
                FEATURES
            )
        },
        "active_features": [
            feature
            for idx, feature in enumerate(
                FEATURES
            )
            if bool(
                model[
                    "active"
                ][idx]
            )
        ],
        "training_target_mean":
            float(
                model[
                    "mean_y"
                ]
            ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--repo",
        required=True,
    )
    args = ap.parse_args()

    repo = Path(
        args.repo
    ).resolve()

    evidence_path = (
        repo / V1332_REL
    )

    if not evidence_path.is_file():
        raise RuntimeError(
            f"missing v1332 calibration-panel evidence: {evidence_path}"
        )

    e1332 = read_json(
        evidence_path
    )

    if (
        e1332.get("decision")
        != "PHYSICAL_FORECAST_CALIBRATION_PANEL_CHRONOLOGY_AND_COVERAGE_BOUND"
    ):
        raise RuntimeError(
            "v1332 calibration panel is not accepted"
        )

    if e1332.get("blocker_count") != 0:
        raise RuntimeError(
            "v1332 calibration panel has blockers"
        )

    if e1332.get(
        "chronology_violation_count"
    ) != 0:
        raise RuntimeError(
            "v1332 chronology violations are nonzero"
        )

    panel_path = Path(
        e1332[
            "calibration_panel"
        ]
    ).resolve()

    if not panel_path.is_file():
        raise RuntimeError(
            f"v1332 calibration panel missing: {panel_path}"
        )

    expected_panel_sha = (
        e1332.get(
            "calibration_panel_sha256"
        )
    )

    current_panel_sha = sha256_file(
        panel_path
    )

    if (
        expected_panel_sha
        and current_panel_sha
        != expected_panel_sha
    ):
        raise RuntimeError(
            "v1332 calibration panel SHA-256 changed"
        )

    free_before = free_gib(
        repo
    )

    if free_before < 75.0:
        raise RuntimeError(
            f"disk governance failed before calibration: "
            f"free={free_before:.3f} GiB"
        )

    out_dir = (
        repo / OUT_REL
    ).resolve()

    if out_dir.exists():
        shutil.rmtree(
            out_dir
        )

    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    daily_metrics_path = (
        out_dir
        / "physical_forecast_walk_forward_daily_metrics_v1333.csv"
    )

    states = {
        model_key(
            coordinate,
            horizon,
        ): SufficientState(
            p=len(FEATURES)
        )
        for coordinate in COORDINATES
        for horizon in HORIZONS
    }

    # Pending labels are released into training only once:
    # realization_date < current prediction decision_date.
    pending: list[
        tuple[
            str,
            int,
            str,
            int,
            str,
            np.ndarray,
            float,
        ]
    ] = []

    pending_sequence = 0

    aggregate = {
        key:
            metric_bucket()
        for key in states
    }

    daily = defaultdict(
        lambda: {
            key:
                metric_bucket()
            for key in states
        }
    )

    first_oos_date = {}
    last_oos_date = {}
    ready_prediction_count = defaultdict(
        int
    )
    not_ready_target_count = defaultdict(
        int
    )

    released_training_labels = defaultdict(
        int
    )

    rows_read = 0
    target_rows_evaluated = 0
    monotonic_date_failures = 0

    current_date = None
    model_cache: dict[
        tuple[str, int],
        dict[str, Any] | None,
    ] = {}

    def release_before(
        decision_date: str,
    ) -> None:
        while (
            pending
            and pending[0][0]
            < decision_date
        ):
            (
                realization_date,
                _sequence,
                coordinate,
                horizon,
                origin_date,
                x,
                y,
            ) = heapq.heappop(
                pending
            )

            key = model_key(
                coordinate,
                horizon,
            )

            states[
                key
            ].add(
                x,
                y,
                origin_date,
                realization_date,
            )

            released_training_labels[
                key
            ] += 1

    def refresh_models() -> None:
        model_cache.clear()

        for key, state in states.items():
            model_cache[
                key
            ] = state.fit()

    print(
        "--- expanding walk-forward physical Forecast calibration v1.0.333 ---"
    )
    print(
        f"repository root:              {repo}"
    )
    print(
        f"calibration panel:            {panel_path}"
    )
    print(
        f"panel bytes:                  {panel_path.stat().st_size}"
    )
    print(
        f"panel sha256:                 {current_panel_sha}"
    )
    print(
        f"features:                     {len(FEATURES)}"
    )
    print(
        f"model count:                  {len(states)}"
    )
    print(
        f"ridge alpha:                  {RIDGE_ALPHA}"
    )
    print(
        f"minimum training samples:     {MIN_TRAINING_SAMPLES}"
    )
    print(
        f"minimum training origin dates:{MIN_TRAINING_ORIGIN_DATES}"
    )
    print(
        "training label rule:          realization_date < prediction_date"
    )
    print(
        f"final model as-of:            {CURRENT_APPLICATION_DATE}"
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

    with panel_path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line_number, line in enumerate(
            fh,
            1,
        ):
            raw = line.strip()

            if not raw:
                continue

            row = json.loads(
                raw
            )

            decision_date = str(
                row["decision_date"]
            )[:10]

            horizon = int(
                row["horizon"]
            )

            if horizon not in HORIZONS:
                raise RuntimeError(
                    f"unexpected horizon at row {line_number}: {horizon}"
                )

            if current_date is None:
                current_date = decision_date
                release_before(
                    current_date
                )
                refresh_models()

            elif decision_date != current_date:
                if decision_date < current_date:
                    monotonic_date_failures += 1
                    raise RuntimeError(
                        f"panel decision dates are not monotonic: "
                        f"{decision_date} after {current_date}"
                    )

                current_date = decision_date
                release_before(
                    current_date
                )
                refresh_models()

            forecast = row[
                "forecast"
            ]

            x_values = []

            for feature in FEATURES:
                value = finite_float(
                    forecast.get(
                        feature
                    )
                )

                if value is None:
                    raise RuntimeError(
                        f"nonfinite feature {feature} at row {line_number}"
                    )

                x_values.append(
                    value
                )

            x = np.asarray(
                x_values,
                dtype=np.float64,
            )

            targets = (
                row.get(
                    "targets"
                )
                or {}
            )

            realization_date = (
                row.get(
                    "target_realization_date"
                )
            )

            if realization_date is not None:
                realization_date = str(
                    realization_date
                )[:10]

            for coordinate in COORDINATES:
                target = finite_float(
                    targets.get(
                        coordinate
                    )
                )

                if target is None:
                    continue

                target_rows_evaluated += 1

                key = model_key(
                    coordinate,
                    horizon,
                )

                model = model_cache[
                    key
                ]

                if model is None:
                    not_ready_target_count[
                        key
                    ] += 1
                else:
                    prediction = predict(
                        model,
                        x,
                    )

                    add_metric(
                        aggregate[
                            key
                        ],
                        prediction,
                        target,
                    )

                    add_metric(
                        daily[
                            current_date
                        ][
                            key
                        ],
                        prediction,
                        target,
                    )

                    ready_prediction_count[
                        key
                    ] += 1

                    if key not in first_oos_date:
                        first_oos_date[
                            key
                        ] = current_date

                    last_oos_date[
                        key
                    ] = current_date

                if realization_date is not None:
                    pending_sequence += 1

                    heapq.heappush(
                        pending,
                        (
                            realization_date,
                            pending_sequence,
                            coordinate,
                            horizon,
                            decision_date,
                            x.copy(),
                            target,
                        ),
                    )

            rows_read += 1

            if (
                rows_read % 100000 == 0
            ):
                print(
                    f"calibration stream: "
                    f"rows={rows_read:,} "
                    f"date={current_date} "
                    f"pending_labels={len(pending):,}"
                )

    # Build final calibration state as it would have been known strictly
    # before the accepted current application date.
    release_before(
        CURRENT_APPLICATION_DATE
    )
    refresh_models()

    final_models = {}

    final_not_ready = []

    for coordinate in COORDINATES:
        final_models[
            coordinate
        ] = {}

        for horizon in HORIZONS:
            key = model_key(
                coordinate,
                horizon,
            )

            model = model_cache[
                key
            ]

            serialized = serialize_model(
                model,
                states[
                    key
                ],
            )

            final_models[
                coordinate
            ][
                str(horizon)
            ] = serialized

            if model is None:
                final_not_ready.append(
                    f"{coordinate}|{horizon}"
                )

    blockers = []

    if monotonic_date_failures:
        blockers.append(
            f"panel_monotonic_date_failures:"
            f"{monotonic_date_failures}"
        )

    if final_not_ready:
        blockers.append(
            "final_models_not_ready:"
            + ",".join(
                final_not_ready
            )
        )

    zero_oos_models = []

    oos_summary = {}

    for coordinate in COORDINATES:
        oos_summary[
            coordinate
        ] = {}

        for horizon in HORIZONS:
            key = model_key(
                coordinate,
                horizon,
            )

            final_metric = finalize_metric(
                aggregate[
                    key
                ]
            )

            oos_summary[
                coordinate
            ][
                str(horizon)
            ] = {
                **final_metric,
                "first_oos_date":
                    first_oos_date.get(
                        key
                    ),
                "last_oos_date":
                    last_oos_date.get(
                        key
                    ),
                "not_ready_target_count":
                    not_ready_target_count[
                        key
                    ],
                "released_training_label_count":
                    released_training_labels[
                        key
                    ],
            }

            if final_metric["n"] <= 0:
                zero_oos_models.append(
                    f"{coordinate}|{horizon}"
                )

    if zero_oos_models:
        blockers.append(
            "zero_oos_predictions:"
            + ",".join(
                zero_oos_models
            )
        )

    # Write compact daily OOS ledger.
    fieldnames = [
        "decision_date",
        "coordinate",
        "horizon",
        "n",
        "sse_calibrated",
        "sse_zero",
        "sae_calibrated",
        "sae_zero",
        "signed_error_calibrated",
        "signed_error_zero",
        "sum_target",
        "sum_target2",
        "sum_prediction",
        "sum_prediction2",
        "sum_prediction_target",
    ]

    with daily_metrics_path.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=fieldnames,
        )
        writer.writeheader()

        for decision_date in sorted(
            daily
        ):
            for coordinate in COORDINATES:
                for horizon in HORIZONS:
                    key = model_key(
                        coordinate,
                        horizon,
                    )

                    bucket = daily[
                        decision_date
                    ][
                        key
                    ]

                    if bucket[
                        "n"
                    ] <= 0:
                        continue

                    writer.writerow({
                        "decision_date":
                            decision_date,
                        "coordinate":
                            coordinate,
                        "horizon":
                            horizon,
                        **bucket,
                    })

    free_after = free_gib(
        repo
    )

    if free_after < HARD_FLOOR_GIB:
        blockers.append(
            f"disk_below_hard_floor_after_calibration:"
            f"{free_after:.3f}"
        )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_expanding_walk_forward_physical_forecast_calibration",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "EXPANDING_WALK_FORWARD_PHYSICAL_FORECAST_CALIBRATION_MATERIALIZED"
            if ready
            else
            "EXPANDING_WALK_FORWARD_PHYSICAL_FORECAST_CALIBRATION_BLOCKED"
        ),
        "source_evidence":
            str(evidence_path),
        "source_panel":
            str(panel_path),
        "source_panel_sha256":
            current_panel_sha,
        "model_contract": {
            "coordinates":
                list(COORDINATES),
            "horizons":
                list(HORIZONS),
            "features":
                list(FEATURES),
            "model_family":
                "horizon_specific_coordinate_specific_expanding_ridge",
            "ridge_alpha":
                RIDGE_ALPHA,
            "ridge_objective":
                "mean_squared_error_on_training_rows_plus_alpha_times_l2_squared_on_standardized_slopes",
            "intercept_penalized":
                False,
            "standardization":
                "expanding_training_only",
            "minimum_training_samples":
                MIN_TRAINING_SAMPLES,
            "minimum_training_origin_dates":
                MIN_TRAINING_ORIGIN_DATES,
            "training_label_release_rule":
                "target_realization_date < prediction_decision_date",
            "prediction_timing":
                "model fitted only from labels released before current decision date",
            "hyperparameter_selection":
                "none; alpha prespecified before OOS evaluation",
        },
        "rows_read":
            rows_read,
        "finite_target_rows_seen":
            target_rows_evaluated,
        "pending_label_count_after_current_date_release":
            len(pending),
        "current_application_date":
            CURRENT_APPLICATION_DATE,
        "final_models":
            final_models,
        "oos_summary":
            oos_summary,
        "daily_oos_metrics":
            str(daily_metrics_path),
        "daily_oos_metrics_sha256":
            sha256_file(
                daily_metrics_path
            ),
        "daily_oos_metrics_bytes":
            daily_metrics_path.stat().st_size,
        "forecast_source_mutation":
            False,
        "physical_target_semantic_reopening":
            False,
        "oos_acceptance_decision":
            "NOT_YET_PERFORMED",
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
            "VALIDATE_PHYSICAL_FORECAST_CALIBRATION_OOS_VS_ZERO_CHANGE_BASELINE"
            if ready
            else
            "RECONCILE_ONLY_REPORTED_EXPANDING_CALIBRATION_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "expanding_walk_forward_physical_forecast_calibration_v1333.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print(
        "--- OOS calibration preview (NOT acceptance) ---"
    )

    for coordinate in COORDINATES:
        print(
            coordinate
        )

        for horizon in HORIZONS:
            rec = oos_summary[
                coordinate
            ][
                str(horizon)
            ]

            improvement = (
                rec[
                    "rmse_improvement_fraction_vs_zero"
                ]
            )

            improvement_text = (
                "None"
                if improvement is None
                else f"{improvement:.6f}"
            )

            print(
                f"  h={horizon:2d}: "
                f"n={rec['n']} "
                f"first={rec['first_oos_date']} "
                f"last={rec['last_oos_date']} "
                f"rmse_improvement_vs_zero="
                f"{improvement_text}"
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
        f"rows_read:                    "
        f"{rows_read}"
    )
    print(
        f"finite_target_rows_seen:      "
        f"{target_rows_evaluated}"
    )
    print(
        f"final_model_count:            "
        f"{sum(1 for c in COORDINATES for h in HORIZONS if final_models[c][str(h)]['is_ready'])}/15"
    )
    print(
        f"daily_oos_metrics_bytes:      "
        f"{daily_metrics_path.stat().st_size}"
    )
    print(
        "training_label_release_rule:  target_realization_date < prediction_decision_date"
    )
    print(
        "oos_acceptance_decision:      NOT_YET_PERFORMED"
    )
    print(
        "physical_target_semantic_reopening: False"
    )
    print(
        "forecast_source_mutation:     False"
    )
    print(
        "downstream_advance:           False"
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
