
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

VERSION = "1.0.394"

V1393_CONTROL_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1333_logical_two_file_calibration_execution_v1393/"
    "forecast_v1333_logical_two_file_calibration_execution_v1393.json"
)
V1393_CALIBRATOR_RESULT_REL = Path(
    "artifacts/current_run/"
    "04_expanding_walk_forward_physical_forecast_calibration_logical_panel_v1393/"
    "expanding_walk_forward_physical_forecast_calibration_v1333.json"
)
V1393_DAILY_REL = Path(
    "artifacts/current_run/"
    "04_expanding_walk_forward_physical_forecast_calibration_logical_panel_v1393/"
    "physical_forecast_walk_forward_daily_metrics_v1333.csv"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_corrected_v1333_oos_calibration_validation_v1394"
)

COORDINATES = (
    "atm_iv_change",
    "skew_25delta_iv_change",
    "atm_term_slope_change",
)
HORIZONS = (5, 10, 20, 40, 60)

EPS = 1e-12


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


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


def finite_float(value: Any) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def finite_int(value: Any) -> int | None:
    x = finite_float(value)
    if x is None:
        return None
    i = int(round(x))
    return i if abs(x - i) <= 1e-9 else None


def get_cell_summary(
    oos_summary: Any,
    coordinate: str,
    horizon: int,
) -> dict[str, Any] | None:
    if not isinstance(oos_summary, dict):
        return None

    coord = oos_summary.get(coordinate)
    if not isinstance(coord, dict):
        return None

    rec = coord.get(str(horizon))
    if rec is None:
        rec = coord.get(horizon)

    return rec if isinstance(rec, dict) else None


def aggregate_daily_csv(path: Path) -> tuple[
    dict[tuple[str, int], dict[str, Any]],
    list[str],
]:
    numeric_fields = (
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
    )

    acc: dict[tuple[str, int], dict[str, Any]] = {}
    blockers: list[str] = []

    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)

        required = {
            "decision_date",
            "coordinate",
            "horizon",
            *numeric_fields,
        }

        missing_columns = sorted(required - set(reader.fieldnames or []))
        if missing_columns:
            return {}, [
                "daily_metrics_missing_columns:"
                + ",".join(missing_columns)
            ]

        for row_number, row in enumerate(reader, 2):
            coordinate = str(row["coordinate"])
            horizon = finite_int(row["horizon"])
            date = str(row["decision_date"])[:10]

            if coordinate not in COORDINATES:
                blockers.append(
                    f"unexpected_coordinate_row_{row_number}:{coordinate}"
                )
                continue

            if horizon not in HORIZONS:
                blockers.append(
                    f"unexpected_horizon_row_{row_number}:{horizon}"
                )
                continue

            key = (coordinate, horizon)

            rec = acc.setdefault(
                key,
                {
                    "n": 0,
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
                    "first_date": None,
                    "last_date": None,
                    "oos_date_count": 0,
                    "daily_sse_calibrated_better_dates": 0,
                    "daily_sse_zero_better_dates": 0,
                    "daily_sse_tie_dates": 0,
                    "daily_sse_improvement_sum": 0.0,
                    "daily_sse_improvements": [],
                },
            )

            parsed = {}

            for field in numeric_fields:
                value = finite_float(row[field])

                if value is None:
                    blockers.append(
                        f"nonfinite_daily_metric_row_{row_number}:{field}"
                    )
                    value = 0.0

                parsed[field] = value

            n = finite_int(row["n"])
            if n is None or n < 0:
                blockers.append(
                    f"invalid_daily_n_row_{row_number}:{row['n']}"
                )
                n = 0

            rec["n"] += n

            for field in numeric_fields:
                if field == "n":
                    continue
                rec[field] += parsed[field]

            if rec["first_date"] is None or date < rec["first_date"]:
                rec["first_date"] = date
            if rec["last_date"] is None or date > rec["last_date"]:
                rec["last_date"] = date

            rec["oos_date_count"] += 1

            diff = (
                parsed["sse_zero"]
                - parsed["sse_calibrated"]
            )
            rec["daily_sse_improvement_sum"] += diff
            rec["daily_sse_improvements"].append(diff)

            if diff > EPS:
                rec["daily_sse_calibrated_better_dates"] += 1
            elif diff < -EPS:
                rec["daily_sse_zero_better_dates"] += 1
            else:
                rec["daily_sse_tie_dates"] += 1

    return acc, blockers


def metric_close(a: Any, b: Any) -> bool:
    fa = finite_float(a)
    fb = finite_float(b)

    if fa is None or fb is None:
        return fa is None and fb is None

    scale = max(1.0, abs(fa), abs(fb))
    return abs(fa - fb) <= 1e-8 * scale


def derive_cell(
    coordinate: str,
    horizon: int,
    daily: dict[str, Any],
    summary: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    blockers = []

    n = int(daily["n"])

    if n <= 0:
        blockers.append(f"zero_oos_n:{coordinate}|{horizon}")

    sse_cal = float(daily["sse_calibrated"])
    sse_zero = float(daily["sse_zero"])
    sae_cal = float(daily["sae_calibrated"])
    sae_zero = float(daily["sae_zero"])

    if sse_cal < -EPS:
        blockers.append(f"negative_sse_calibrated:{coordinate}|{horizon}")
    if sse_zero < -EPS:
        blockers.append(f"negative_sse_zero:{coordinate}|{horizon}")
    if sae_cal < -EPS:
        blockers.append(f"negative_sae_calibrated:{coordinate}|{horizon}")
    if sae_zero < -EPS:
        blockers.append(f"negative_sae_zero:{coordinate}|{horizon}")

    rmse_cal = math.sqrt(max(0.0, sse_cal) / n) if n > 0 else None
    rmse_zero = math.sqrt(max(0.0, sse_zero) / n) if n > 0 else None
    mae_cal = sae_cal / n if n > 0 else None
    mae_zero = sae_zero / n if n > 0 else None

    if rmse_zero is not None and rmse_zero > 0:
        rmse_improvement = (
            (rmse_zero - rmse_cal) / rmse_zero
            if rmse_cal is not None
            else None
        )
    elif rmse_zero == 0:
        rmse_improvement = (
            0.0 if rmse_cal == 0 else float("-inf")
        )
    else:
        rmse_improvement = None

    if mae_zero is not None and mae_zero > 0:
        mae_improvement = (
            (mae_zero - mae_cal) / mae_zero
            if mae_cal is not None
            else None
        )
    elif mae_zero == 0:
        mae_improvement = (
            0.0 if mae_cal == 0 else float("-inf")
        )
    else:
        mae_improvement = None

    # Prespecified selector: lower aggregate OOS RMSE wins.
    if rmse_cal is not None and rmse_zero is not None and rmse_cal < rmse_zero:
        selected_policy = "CALIBRATED_MODEL"
    else:
        selected_policy = "ZERO_CHANGE_FALLBACK"

    date_count = int(daily["oos_date_count"])
    better_dates = int(daily["daily_sse_calibrated_better_dates"])
    worse_dates = int(daily["daily_sse_zero_better_dates"])
    tie_dates = int(daily["daily_sse_tie_dates"])

    daily_win_fraction = (
        better_dates / date_count if date_count > 0 else None
    )
    daily_loss_fraction = (
        worse_dates / date_count if date_count > 0 else None
    )

    improvements = sorted(
        float(x) for x in daily["daily_sse_improvements"]
    )

    median_daily_sse_improvement = None
    if improvements:
        m = len(improvements) // 2
        if len(improvements) % 2:
            median_daily_sse_improvement = improvements[m]
        else:
            median_daily_sse_improvement = (
                improvements[m - 1] + improvements[m]
            ) / 2.0

    # Reconcile key aggregate fields against v1333 oos_summary.
    summary_checks = {
        "n": n,
        "sse_calibrated": sse_cal,
        "sse_zero": sse_zero,
        "sae_calibrated": sae_cal,
        "sae_zero": sae_zero,
        "first_oos_date": daily["first_date"],
        "last_oos_date": daily["last_date"],
    }

    for field, derived in summary_checks.items():
        reported = summary.get(field)

        if field in ("first_oos_date", "last_oos_date"):
            if reported is not None and str(reported)[:10] != str(derived)[:10]:
                blockers.append(
                    f"summary_mismatch:{coordinate}|{horizon}|{field}"
                )
        else:
            if reported is not None and not metric_close(reported, derived):
                blockers.append(
                    f"summary_mismatch:{coordinate}|{horizon}|{field}"
                )

    reported_improvement = summary.get(
        "rmse_improvement_fraction_vs_zero"
    )

    if (
        reported_improvement is not None
        and rmse_improvement is not None
        and math.isfinite(rmse_improvement)
        and not metric_close(reported_improvement, rmse_improvement)
    ):
        blockers.append(
            f"summary_mismatch:{coordinate}|{horizon}|"
            "rmse_improvement_fraction_vs_zero"
        )

    cell = {
        "coordinate": coordinate,
        "horizon": horizon,
        "n": n,
        "first_oos_date": daily["first_date"],
        "last_oos_date": daily["last_date"],
        "oos_date_count": date_count,
        "rmse_calibrated": rmse_cal,
        "rmse_zero": rmse_zero,
        "rmse_improvement_fraction_vs_zero": rmse_improvement,
        "mae_calibrated": mae_cal,
        "mae_zero": mae_zero,
        "mae_improvement_fraction_vs_zero": mae_improvement,
        "signed_error_calibrated": daily["signed_error_calibrated"],
        "signed_error_zero": daily["signed_error_zero"],
        "mean_signed_error_calibrated": (
            daily["signed_error_calibrated"] / n if n > 0 else None
        ),
        "mean_signed_error_zero": (
            daily["signed_error_zero"] / n if n > 0 else None
        ),
        "daily_sse_calibrated_better_dates": better_dates,
        "daily_sse_zero_better_dates": worse_dates,
        "daily_sse_tie_dates": tie_dates,
        "daily_sse_calibrated_win_fraction": daily_win_fraction,
        "daily_sse_zero_win_fraction": daily_loss_fraction,
        "median_daily_sse_improvement": median_daily_sse_improvement,
        "selector_metric": "aggregate_oos_rmse",
        "selector_rule":
            "CALIBRATED_MODEL iff rmse_calibrated < rmse_zero; "
            "otherwise ZERO_CHANGE_FALLBACK",
        "selected_policy": selected_policy,
        "confirmation_diagnostics_only": {
            "mae_improvement_fraction_vs_zero": mae_improvement,
            "daily_sse_calibrated_win_fraction": daily_win_fraction,
            "median_daily_sse_improvement": median_daily_sse_improvement,
            "mean_signed_error_calibrated": (
                daily["signed_error_calibrated"] / n if n > 0 else None
            ),
            "mean_signed_error_zero": (
                daily["signed_error_zero"] / n if n > 0 else None
            ),
        },
    }

    return cell, blockers


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    control_path = repo / V1393_CONTROL_REL
    calibrator_path = repo / V1393_CALIBRATOR_RESULT_REL
    daily_path = repo / V1393_DAILY_REL

    for label, path in (
        ("v1393 execution evidence", control_path),
        ("v1393 calibrator result", calibrator_path),
        ("v1393 daily OOS metrics", daily_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    control = read_json(control_path)
    calibrator = read_json(calibrator_path)

    if control.get("is_ready") is not True:
        raise RuntimeError("v1393 execution evidence is not ready")

    if control.get("decision") != (
        "V1333_LOGICAL_TWO_FILE_EXPANDING_WALK_FORWARD_CALIBRATION_MATERIALIZED"
    ):
        raise RuntimeError("v1393 execution decision mismatch")

    if control.get("oos_acceptance_authorized") is not False:
        raise RuntimeError(
            "v1393 unexpectedly authorized OOS acceptance"
        )

    if calibrator.get("is_ready") is not True:
        raise RuntimeError("v1333 calibrator result is not ready")

    if calibrator.get("decision") != (
        "EXPANDING_WALK_FORWARD_PHYSICAL_FORECAST_CALIBRATION_MATERIALIZED"
    ):
        raise RuntimeError("v1333 calibrator decision mismatch")

    if calibrator.get("blocker_count") != 0:
        raise RuntimeError("v1333 calibrator has blockers")

    model_contract = calibrator.get("model_contract") or {}

    if model_contract.get("coordinates") != list(COORDINATES):
        raise RuntimeError("coordinate contract mismatch")

    if model_contract.get("horizons") != list(HORIZONS):
        raise RuntimeError("horizon contract mismatch")

    daily_agg, blockers = aggregate_daily_csv(daily_path)

    oos_summary = calibrator.get("oos_summary")

    cells = []
    selected_counts = {
        "CALIBRATED_MODEL": 0,
        "ZERO_CHANGE_FALLBACK": 0,
    }

    for coordinate in COORDINATES:
        for horizon in HORIZONS:
            key = (coordinate, horizon)

            if key not in daily_agg:
                blockers.append(
                    f"missing_daily_oos_cell:{coordinate}|{horizon}"
                )
                continue

            summary = get_cell_summary(
                oos_summary,
                coordinate,
                horizon,
            )

            if summary is None:
                blockers.append(
                    f"missing_oos_summary_cell:{coordinate}|{horizon}"
                )
                continue

            cell, cell_blockers = derive_cell(
                coordinate,
                horizon,
                daily_agg[key],
                summary,
            )

            blockers.extend(cell_blockers)
            cells.append(cell)
            selected_counts[cell["selected_policy"]] += 1

    if len(cells) != 15:
        blockers.append(f"interpreted_cell_count_not_15:{len(cells)}")

    if sum(selected_counts.values()) != 15:
        blockers.append(
            "selected_policy_count_not_15:"
            + str(selected_counts)
        )

    if any((cell.get("n") or 0) <= 0 for cell in cells):
        blockers.append("one_or_more_cells_have_zero_oos_n")

    ready = not blockers

    policy = {
        "contract":
            "signalforge_corrected_physical_forecast_calibration_cell_policy",
        "version":
            VERSION,
        "status":
            "VALIDATED_INTERPRETATION" if ready else "BLOCKED",
        "selector": {
            "metric":
                "aggregate_oos_rmse",
            "rule":
                "CALIBRATED_MODEL iff rmse_calibrated < rmse_zero; "
                "otherwise ZERO_CHANGE_FALLBACK",
            "tie_policy":
                "ZERO_CHANGE_FALLBACK",
            "threshold_search":
                False,
            "post_hoc_tuning":
                False,
            "mae_or_daily_diagnostics_affect_selection":
                False,
        },
        "cell_count":
            len(cells),
        "calibrated_model_cell_count":
            selected_counts["CALIBRATED_MODEL"],
        "zero_change_fallback_cell_count":
            selected_counts["ZERO_CHANGE_FALLBACK"],
        "cells":
            cells,
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    policy_path = (
        out_dir
        / "corrected_physical_forecast_calibration_cell_policy_v1394.json"
    )
    write_json(policy_path, policy)

    result = {
        "artifact_type":
            "signalforge_forecast_corrected_v1333_oos_calibration_validation",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "CORRECTED_V1333_OOS_CALIBRATION_15_CELL_POLICY_VALIDATED"
            if ready
            else "CORRECTED_V1333_OOS_CALIBRATION_VALIDATION_BLOCKED"
        ),
        "source_execution_evidence":
            str(control_path),
        "source_execution_evidence_sha256":
            sha256_file(control_path),
        "source_calibrator_result":
            str(calibrator_path),
        "source_calibrator_result_sha256":
            sha256_file(calibrator_path),
        "source_daily_oos_metrics":
            str(daily_path),
        "source_daily_oos_metrics_sha256":
            sha256_file(daily_path),
        "selector_contract":
            policy["selector"],
        "cell_policy":
            str(policy_path),
        "cell_policy_sha256":
            sha256_file(policy_path),
        "cell_count":
            len(cells),
        "calibrated_model_cell_count":
            selected_counts["CALIBRATED_MODEL"],
        "zero_change_fallback_cell_count":
            selected_counts["ZERO_CHANGE_FALLBACK"],
        "cells":
            cells,
        "oos_validation_status":
            "VALIDATED" if ready else "BLOCKED",
        "calibration_acceptance_status":
            "NOT_YET_LOCKED",
        "forecast_output_application":
            False,
        "model_refit":
            False,
        "threshold_search":
            False,
        "post_hoc_tuning":
            False,
        "workflow_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "LOCK_CORRECTED_PHYSICAL_FORECAST_CALIBRATION_CELL_POLICY"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1394_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "forecast_corrected_v1333_oos_calibration_validation_v1394.json"
    )
    write_json(result_path, result)

    print(
        "--- Forecast corrected v1333 OOS calibration validation "
        "v1.0.394 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print("selector_metric:                  aggregate_oos_rmse")
    print(
        "selector_rule:                    "
        "CALIBRATED_MODEL iff RMSE(calibrated) < RMSE(zero)"
    )
    print("tie_policy:                       ZERO_CHANGE_FALLBACK")
    print("threshold_search:                 False")
    print("post_hoc_tuning:                  False")
    print(f"cell_count:                       {len(cells)}")
    print(
        f"calibrated_model_cell_count:      "
        f"{selected_counts['CALIBRATED_MODEL']}"
    )
    print(
        f"zero_change_fallback_cell_count:  "
        f"{selected_counts['ZERO_CHANGE_FALLBACK']}"
    )

    print()
    print("--- 15-cell OOS decisions ---")
    for cell in cells:
        imp = cell["rmse_improvement_fraction_vs_zero"]
        imp_text = (
            f"{imp:+.6%}"
            if isinstance(imp, float) and math.isfinite(imp)
            else str(imp)
        )
        daily_win = cell["daily_sse_calibrated_win_fraction"]
        daily_win_text = (
            f"{daily_win:.3%}"
            if isinstance(daily_win, float)
            else str(daily_win)
        )

        print(
            f"{cell['coordinate']:28s} "
            f"h={cell['horizon']:2d} "
            f"n={cell['n']:7d} "
            f"rmse_improvement={imp_text:>12s} "
            f"daily_win={daily_win_text:>9s} "
            f"=> {cell['selected_policy']}"
        )

    print()
    print("oos_validation_status:            "
          + ("VALIDATED" if ready else "BLOCKED"))
    print("calibration_acceptance_status:    NOT_YET_LOCKED")
    print("forecast_output_application:      False")
    print("model_refit:                      False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"cell_policy:                       {policy_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
