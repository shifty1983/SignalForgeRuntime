
from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import math
import re
import shutil
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable

VERSION = "1.0.331"

V1329_REL = Path(
    "artifacts/current_run/"
    "04_forecast_historical_v148_materialization_workflow_closure_v1329/"
    "forecast_historical_v148_materialization_workflow_closure_v1329.json"
)

FORECAST_ROOT_REL = Path(
    "artifacts/current_run/"
    "04_v148_native_horizon_ramp_full_materialization_v1268"
)

TARGET_REL = Path(
    "artifacts/current_run/"
    "04_physical_surface_semantic_closure_v1314/"
    "historical_physical_surface_forward_targets_canonical_v1314.jsonl"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_binding_v1331"
)

ALLOWED_HORIZONS = (5, 10, 20, 40, 60)
TARGET_TOLERANCE_DAYS = 4

FORECAST_FIELDS = (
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

TARGET_COORDINATES = {
    "atm_iv_change": "atm_iv_30d",
    "skew_25delta_iv_change": "skew_25delta",
    "atm_term_slope_change": "atm_term_slope",
}

DATE_RE = re.compile(r"(20\d{2}-\d{2}-\d{2})")

SYMBOL_ALIASES = (
    "symbol",
    "ticker",
    "underlying_symbol",
    "underlying",
)

DATE_ALIASES = (
    "decision_date",
    "forecast_date",
    "date",
    "as_of_date",
)

HORIZON_ALIASES = (
    "horizon",
    "horizon_days",
    "forecast_horizon",
    "forecast_horizon_days",
    "calendar_horizon_days",
)

STATE_ALIASES = (
    "state_regime",
    "regime",
    "state",
)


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


def is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def scalar_from_target(value: Any) -> float | None:
    if value is None:
        return None

    if is_finite_number(value):
        return float(value)

    if isinstance(value, dict):
        preferred = (
            "value",
            "target_value",
            "change",
            "forward_change",
            "delta",
        )

        preferred_values = []

        for key in preferred:
            if key not in value:
                continue

            item = value[key]

            if item is None:
                return None

            if is_finite_number(item):
                preferred_values.append(float(item))

        if len(preferred_values) == 1:
            return preferred_values[0]

        if (
            len(preferred_values) > 1
            and len(set(preferred_values)) == 1
        ):
            return preferred_values[0]

        numeric = [
            float(v)
            for v in value.values()
            if is_finite_number(v)
        ]

        if len(numeric) == 1:
            return numeric[0]

        if not numeric:
            return None

    raise RuntimeError(
        f"target value is not an unambiguous scalar: {value!r}"
    )


def walk_dicts(
    obj: Any,
    path: tuple[Any, ...] = (),
) -> Iterable[tuple[tuple[Any, ...], dict[str, Any]]]:
    if isinstance(obj, dict):
        yield path, obj

        for key, value in obj.items():
            yield from walk_dicts(
                value,
                path + (key,),
            )

    elif isinstance(obj, list):
        for idx, value in enumerate(obj):
            yield from walk_dicts(
                value,
                path + (idx,),
            )


def walk_scalars(
    obj: Any,
    path: tuple[Any, ...] = (),
) -> Iterable[tuple[tuple[Any, ...], str, Any]]:
    if isinstance(obj, dict):
        for key, value in obj.items():
            current = path + (key,)

            if isinstance(value, (dict, list)):
                yield from walk_scalars(
                    value,
                    current,
                )
            else:
                yield current, str(key), value

    elif isinstance(obj, list):
        for idx, value in enumerate(obj):
            current = path + (idx,)

            if isinstance(value, (dict, list)):
                yield from walk_scalars(
                    value,
                    current,
                )


def get_path(obj: Any, path: tuple[Any, ...]) -> Any:
    cur = obj

    for part in path:
        cur = cur[part]

    return cur


def normalized_symbol(value: Any) -> str | None:
    if value is None:
        return None

    text = str(value).strip().upper()

    return text or None


def normalized_date(value: Any) -> str | None:
    if value is None:
        return None

    m = DATE_RE.search(str(value).strip())

    return m.group(1) if m else None


def normalized_horizon(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None

    try:
        h = int(value)
    except Exception:
        return None

    return h if h in ALLOWED_HORIZONS else None


def bind_scalar_path(
    row: dict[str, Any],
    aliases: tuple[str, ...],
    normalizer,
    label: str,
) -> tuple[Any, ...]:
    aliases_low = {
        item.lower()
        for item in aliases
    }

    candidates = []

    for path, key, value in walk_scalars(row):
        if key.lower() not in aliases_low:
            continue

        normalized = normalizer(value)

        if normalized is None:
            continue

        candidates.append(
            (path, normalized)
        )

    unique_values = {
        value
        for _, value in candidates
    }

    if len(unique_values) != 1:
        raise RuntimeError(
            f"could not bind unique {label}; "
            f"candidates={[(p, v) for p, v in candidates]}"
        )

    chosen = next(iter(unique_values))

    paths = [
        path
        for path, value in candidates
        if value == chosen
    ]

    paths.sort(
        key=lambda p: (
            len(p),
            repr(p),
        )
    )

    return paths[0]


def bind_optional_state_path(
    row: dict[str, Any],
) -> tuple[Any, ...] | None:
    aliases_low = {
        item.lower()
        for item in STATE_ALIASES
    }

    candidates = []

    for path, key, value in walk_scalars(row):
        if key.lower() not in aliases_low:
            continue

        if value is None:
            continue

        text = str(value).strip()

        if text:
            candidates.append(
                (path, text)
            )

    if not candidates:
        return None

    candidates.sort(
        key=lambda rec: (
            len(rec[0]),
            repr(rec[0]),
        )
    )

    return candidates[0][0]


def bind_forecast_mapping_path(
    row: dict[str, Any],
) -> tuple[Any, ...]:
    required = set(FORECAST_FIELDS)

    matches = [
        path
        for path, mapping in walk_dicts(row)
        if required.issubset(mapping.keys())
    ]

    if len(matches) != 1:
        raise RuntimeError(
            "expected exactly one nested mapping containing all "
            f"Forecast fields; found {matches}"
        )

    return matches[0]


def target_key(
    coordinate_root: str,
    horizon: int,
) -> str:
    return f"{coordinate_root}|{horizon}"


def required_target_keys() -> set[str]:
    return {
        target_key(root, horizon)
        for root in TARGET_COORDINATES.values()
        for horizon in ALLOWED_HORIZONS
    }


def bind_target_mapping_path(
    row: dict[str, Any],
) -> tuple[Any, ...]:
    """
    v1330 incorrectly required the 15 accepted target keys at row root.
    v1331 binds the unique nested dict whose keyset contains all 15 accepted
    canonical target keys.
    """
    required = required_target_keys()

    matches = []

    for path, mapping in walk_dicts(row):
        keys = set(mapping.keys())

        if required.issubset(keys):
            matches.append(
                (
                    path,
                    len(keys),
                    sorted(
                        keys - required
                    ),
                )
            )

    if not matches:
        # Produce bounded schema evidence only — no broad archaeology.
        sampled_mappings = []

        for path, mapping in walk_dicts(row):
            overlap = (
                required
                & set(mapping.keys())
            )

            if overlap:
                sampled_mappings.append({
                    "path": list(path),
                    "overlap_count": len(overlap),
                    "overlap_sample": sorted(overlap)[:10],
                    "mapping_key_count": len(mapping),
                })

        raise RuntimeError(
            "no nested mapping contains the full accepted 15-key target "
            f"contract; partial_overlaps={sampled_mappings[:10]}"
        )

    # Prefer the tightest mapping containing the contract, then shallowest.
    matches.sort(
        key=lambda rec: (
            rec[1],
            len(rec[0]),
            repr(rec[0]),
        )
    )

    best = matches[0]

    tied = [
        rec
        for rec in matches
        if (
            rec[1],
            len(rec[0]),
        )
        == (
            best[1],
            len(best[0]),
        )
    ]

    if len(tied) > 1:
        raise RuntimeError(
            "ambiguous nested physical-target mapping paths: "
            f"{[list(rec[0]) for rec in tied]}"
        )

    return best[0]


def discover_forecast_files(
    root: Path,
) -> dict[str, Path]:
    mapping = {}

    for path in root.rglob(
        "signalforge_calibrated_forecast_replay_v148.jsonl"
    ):
        if any(
            str(part).startswith(
                ".tmp_decision_date="
            )
            for part in path.parts
        ):
            continue

        dates = DATE_RE.findall(
            str(path)
        )

        if not dates:
            continue

        decision_date = dates[-1]

        if decision_date in mapping:
            raise RuntimeError(
                "duplicate accepted Forecast replay files for "
                f"{decision_date}: {mapping[decision_date]} and {path}"
            )

        mapping[
            decision_date
        ] = path.resolve()

    if not mapping:
        raise RuntimeError(
            f"no accepted Forecast replay files discovered under {root}"
        )

    return dict(
        sorted(
            mapping.items()
        )
    )


def load_targets(
    path: Path,
) -> tuple[
    dict[tuple[str, str], dict[str, Any]],
    dict[str, list[str]],
    dict[str, Any],
]:
    target_rows = {}
    symbol_dates: dict[str, list[str]] = defaultdict(list)

    schema = None
    row_count = 0

    with path.open(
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

            row = json.loads(raw)

            if not isinstance(row, dict):
                raise RuntimeError(
                    f"target row {line_number} is not an object"
                )

            if schema is None:
                target_mapping_path = (
                    bind_target_mapping_path(
                        row
                    )
                )

                symbol_path = bind_scalar_path(
                    row,
                    SYMBOL_ALIASES,
                    normalized_symbol,
                    "target symbol",
                )

                date_path = bind_scalar_path(
                    row,
                    DATE_ALIASES,
                    normalized_date,
                    "target decision date",
                )

                target_mapping = get_path(
                    row,
                    target_mapping_path,
                )

                schema = {
                    "target_mapping_path":
                        list(
                            target_mapping_path
                        ),
                    "symbol_path":
                        list(symbol_path),
                    "date_path":
                        list(date_path),
                    "target_mapping_key_count":
                        len(target_mapping),
                    "target_mapping_extra_keys":
                        sorted(
                            set(target_mapping.keys())
                            - required_target_keys()
                        ),
                    "target_keys":
                        sorted(
                            required_target_keys()
                        ),
                }

            symbol = normalized_symbol(
                get_path(
                    row,
                    tuple(
                        schema[
                            "symbol_path"
                        ]
                    ),
                )
            )

            decision_date = normalized_date(
                get_path(
                    row,
                    tuple(
                        schema[
                            "date_path"
                        ]
                    ),
                )
            )

            if symbol is None or decision_date is None:
                raise RuntimeError(
                    f"target row {line_number} lacks bound symbol/date"
                )

            target_mapping = get_path(
                row,
                tuple(
                    schema[
                        "target_mapping_path"
                    ]
                ),
            )

            if not isinstance(
                target_mapping,
                dict,
            ):
                raise RuntimeError(
                    f"target mapping changed shape at row {line_number}"
                )

            missing = (
                required_target_keys()
                - set(
                    target_mapping.keys()
                )
            )

            if missing:
                raise RuntimeError(
                    f"target row {line_number} lost accepted target keys: "
                    f"{sorted(missing)}"
                )

            key = (
                decision_date,
                symbol,
            )

            if key in target_rows:
                raise RuntimeError(
                    f"duplicate canonical physical target key: {key}"
                )

            # Retain the whole row plus the already-bound target mapping.
            target_rows[key] = {
                "row": row,
                "targets": target_mapping,
            }

            symbol_dates[
                symbol
            ].append(
                decision_date
            )

            row_count += 1

    for symbol in symbol_dates:
        symbol_dates[
            symbol
        ] = sorted(
            set(
                symbol_dates[
                    symbol
                ]
            )
        )

    return (
        target_rows,
        dict(symbol_dates),
        {
            "row_count":
                row_count,
            "symbol_count":
                len(symbol_dates),
            "date_count":
                len(
                    {
                        d
                        for d, _
                        in target_rows
                    }
                ),
            "schema":
                schema,
        },
    )


def realization_date(
    decision_date: str,
    horizon: int,
    available_dates: list[str],
) -> tuple[str | None, int | None]:
    d0 = date.fromisoformat(
        decision_date
    )

    nominal = d0 + timedelta(
        days=horizon
    )

    idx = bisect.bisect_left(
        available_dates,
        nominal.isoformat(),
    )

    if idx >= len(
        available_dates
    ):
        return None, None

    observed = date.fromisoformat(
        available_dates[idx]
    )

    lag = (
        observed - nominal
    ).days

    if lag < 0:
        raise RuntimeError(
            "calendar binding returned a pre-target observation"
        )

    if lag > TARGET_TOLERANCE_DAYS:
        return None, lag

    return (
        observed.isoformat(),
        lag,
    )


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

    closure_path = (
        repo / V1329_REL
    )

    if not closure_path.is_file():
        raise RuntimeError(
            f"missing v1329 workflow closure: {closure_path}"
        )

    closure = read_json(
        closure_path
    )

    if (
        closure.get("decision")
        != "FORECAST_HISTORICAL_V148_MATERIALIZATION_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        raise RuntimeError(
            "historical v1.4.8 materialization is not documented accepted"
        )

    if (
        closure.get("forecast_overall_status")
        != "ACTIVE_UPDATE"
    ):
        raise RuntimeError(
            "Forecast overall stage is not ACTIVE_UPDATE"
        )

    if (
        closure.get("downstream_advance_authorized")
        is not False
    ):
        raise RuntimeError(
            "v1329 incorrectly authorizes downstream advance"
        )

    forecast_root = (
        repo / FORECAST_ROOT_REL
    ).resolve()

    target_path = (
        repo / TARGET_REL
    ).resolve()

    if not forecast_root.is_dir():
        raise RuntimeError(
            f"canonical Forecast root missing: {forecast_root}"
        )

    if not target_path.is_file():
        raise RuntimeError(
            f"canonical v1314 physical target file missing: {target_path}"
        )

    free_before = free_gib(
        repo
    )

    if free_before < 75.0:
        raise RuntimeError(
            f"disk governance failed before panel binding: "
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

    panel_path = (
        out_dir
        / "physical_forecast_calibration_panel_v1331.jsonl"
    )

    print(
        "--- physical Forecast calibration panel binding v1.0.331 ---"
    )
    print(
        f"repository root:              {repo}"
    )
    print(
        f"Forecast history root:        {forecast_root}"
    )
    print(
        f"physical targets:             {target_path}"
    )
    print(
        "physical target semantics:    PRESERVED v1314"
    )
    print(
        "v1330 top-level-key assumption: REMOVED"
    )
    print(
        "Forecast source mutation:     NO"
    )
    print(
        "model fitting:                NO"
    )
    print(
        "downstream advance:           NO"
    )
    print(
        f"free disk GiB:                {free_before:.3f}"
    )
    print()

    print(
        "--- bind accepted physical target authority ---"
    )

    (
        target_rows,
        symbol_dates,
        target_summary,
    ) = load_targets(
        target_path
    )

    target_schema = (
        target_summary[
            "schema"
        ]
    )

    print(
        f"target rows:                  "
        f"{target_summary['row_count']}"
    )
    print(
        f"target symbols:               "
        f"{target_summary['symbol_count']}"
    )
    print(
        f"target dates:                 "
        f"{target_summary['date_count']}"
    )
    print(
        f"target mapping path:          "
        f"{target_schema['target_mapping_path']}"
    )
    print(
        f"target mapping key count:     "
        f"{target_schema['target_mapping_key_count']}"
    )
    print(
        f"target mapping extra keys:    "
        f"{target_schema['target_mapping_extra_keys']}"
    )
    print()

    forecast_files = discover_forecast_files(
        forecast_root
    )

    print(
        "--- accepted Forecast partitions ---"
    )
    print(
        f"partition count:              "
        f"{len(forecast_files)}"
    )
    print(
        f"first partition date:         "
        f"{next(iter(forecast_files))}"
    )
    print(
        f"last partition date:          "
        f"{next(reversed(forecast_files))}"
    )
    print()

    forecast_mapping_path = None
    symbol_path = None
    date_path = None
    horizon_path = None
    state_path = None

    total_forecast_rows = 0
    forecast_date_with_rows = set()
    forecast_key_seen = set()

    horizon_counts = Counter()
    target_join_present = 0
    target_join_missing = 0
    chronology_violations = 0
    nonfinite_forecast_count = 0

    finite_target_counts = Counter()
    missing_target_counts = Counter()
    unavailable_realization_counts = Counter()
    target_present_but_value_missing_counts = Counter()

    earliest_realization = None
    latest_realization = None

    with panel_path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as out:
        for partition_index, (
            partition_date,
            replay_path,
        ) in enumerate(
            forecast_files.items(),
            1,
        ):
            with replay_path.open(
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

                    row = json.loads(raw)

                    if not isinstance(
                        row,
                        dict,
                    ):
                        raise RuntimeError(
                            f"Forecast row is not an object: "
                            f"{replay_path}:{line_number}"
                        )

                    if forecast_mapping_path is None:
                        forecast_mapping_path = (
                            bind_forecast_mapping_path(
                                row
                            )
                        )

                        symbol_path = bind_scalar_path(
                            row,
                            SYMBOL_ALIASES,
                            normalized_symbol,
                            "Forecast symbol",
                        )

                        date_path = bind_scalar_path(
                            row,
                            DATE_ALIASES,
                            normalized_date,
                            "Forecast decision date",
                        )

                        horizon_path = bind_scalar_path(
                            row,
                            HORIZON_ALIASES,
                            normalized_horizon,
                            "Forecast horizon",
                        )

                        state_path = (
                            bind_optional_state_path(
                                row
                            )
                        )

                        print(
                            "--- bound Forecast row schema ---"
                        )
                        print(
                            f"forecast mapping path:        "
                            f"{forecast_mapping_path}"
                        )
                        print(
                            f"symbol path:                  "
                            f"{symbol_path}"
                        )
                        print(
                            f"decision-date path:           "
                            f"{date_path}"
                        )
                        print(
                            f"horizon path:                 "
                            f"{horizon_path}"
                        )
                        print(
                            f"state path:                   "
                            f"{state_path}"
                        )
                        print()

                    forecast = get_path(
                        row,
                        forecast_mapping_path,
                    )

                    if not isinstance(
                        forecast,
                        dict,
                    ):
                        raise RuntimeError(
                            "bound Forecast mapping path changed shape"
                        )

                    missing_forecast_keys = [
                        field
                        for field in FORECAST_FIELDS
                        if field not in forecast
                    ]

                    if missing_forecast_keys:
                        raise RuntimeError(
                            f"Forecast mapping missing fields "
                            f"{missing_forecast_keys} at "
                            f"{replay_path}:{line_number}"
                        )

                    symbol = normalized_symbol(
                        get_path(
                            row,
                            symbol_path,
                        )
                    )

                    decision_date = normalized_date(
                        get_path(
                            row,
                            date_path,
                        )
                    )

                    horizon = normalized_horizon(
                        get_path(
                            row,
                            horizon_path,
                        )
                    )

                    if (
                        symbol is None
                        or decision_date is None
                        or horizon is None
                    ):
                        raise RuntimeError(
                            f"bound Forecast key failed at "
                            f"{replay_path}:{line_number}"
                        )

                    if decision_date != partition_date:
                        raise RuntimeError(
                            f"partition-date mismatch: "
                            f"path={partition_date} row={decision_date}"
                        )

                    key = (
                        decision_date,
                        symbol,
                        horizon,
                    )

                    if key in forecast_key_seen:
                        raise RuntimeError(
                            f"duplicate Forecast calibration key: {key}"
                        )

                    forecast_key_seen.add(
                        key
                    )

                    forecast_values = {}

                    for field in FORECAST_FIELDS:
                        value = forecast[
                            field
                        ]

                        if not is_finite_number(
                            value
                        ):
                            nonfinite_forecast_count += 1
                            raise RuntimeError(
                                f"nonfinite Forecast field "
                                f"{field} for {key}: {value!r}"
                            )

                        forecast_values[
                            field
                        ] = float(value)

                    target_bundle = (
                        target_rows.get(
                            (
                                decision_date,
                                symbol,
                            )
                        )
                    )

                    if target_bundle is None:
                        target_join_missing += 1
                    else:
                        target_join_present += 1

                    dates_for_symbol = (
                        symbol_dates.get(
                            symbol,
                            [],
                        )
                    )

                    observed_date, lag_days = (
                        realization_date(
                            decision_date,
                            horizon,
                            dates_for_symbol,
                        )
                    )

                    if (
                        observed_date is not None
                        and observed_date
                        <= decision_date
                    ):
                        chronology_violations += 1

                    if observed_date is not None:
                        if (
                            earliest_realization is None
                            or observed_date
                            < earliest_realization
                        ):
                            earliest_realization = observed_date

                        if (
                            latest_realization is None
                            or observed_date
                            > latest_realization
                        ):
                            latest_realization = observed_date

                    target_values = {}

                    for output_name, root in TARGET_COORDINATES.items():
                        combo = (
                            output_name,
                            horizon,
                        )

                        if (
                            target_bundle is None
                            or observed_date is None
                        ):
                            target_values[
                                output_name
                            ] = None
                            missing_target_counts[
                                combo
                            ] += 1
                            unavailable_realization_counts[
                                combo
                            ] += 1
                            continue

                        target_mapping = (
                            target_bundle[
                                "targets"
                            ]
                        )

                        raw_target = (
                            target_mapping[
                                target_key(
                                    root,
                                    horizon,
                                )
                            ]
                        )

                        scalar = scalar_from_target(
                            raw_target
                        )

                        target_values[
                            output_name
                        ] = scalar

                        if scalar is None:
                            missing_target_counts[
                                combo
                            ] += 1
                            target_present_but_value_missing_counts[
                                combo
                            ] += 1
                        else:
                            finite_target_counts[
                                combo
                            ] += 1

                    state_regime = None

                    if state_path is not None:
                        state_value = get_path(
                            row,
                            state_path,
                        )

                        if state_value is not None:
                            state_regime = str(
                                state_value
                            )

                    output_row = {
                        "decision_date":
                            decision_date,
                        "symbol":
                            symbol,
                        "horizon":
                            horizon,
                        "state_regime":
                            state_regime,
                        "forecast":
                            forecast_values,
                        "target_realization_date":
                            observed_date,
                        "target_realization_lag_days":
                            lag_days,
                        "target_row_present":
                            target_bundle is not None,
                        "targets":
                            target_values,
                    }

                    out.write(
                        json.dumps(
                            output_row,
                            separators=(",", ":"),
                            allow_nan=False,
                        )
                        + "\n"
                    )

                    total_forecast_rows += 1
                    horizon_counts[
                        horizon
                    ] += 1
                    forecast_date_with_rows.add(
                        decision_date
                    )

            if (
                partition_index % 100 == 0
                or partition_index
                == len(forecast_files)
            ):
                print(
                    f"calibration panel: "
                    f"{partition_index}/"
                    f"{len(forecast_files)} partitions "
                    f"rows={total_forecast_rows}"
                )

    blockers = []

    if chronology_violations != 0:
        blockers.append(
            f"target_realization_chronology_violations:"
            f"{chronology_violations}"
        )

    if nonfinite_forecast_count != 0:
        blockers.append(
            f"nonfinite_forecast_fields:"
            f"{nonfinite_forecast_count}"
        )

    missing_combos = []

    for output_name in TARGET_COORDINATES:
        for horizon in ALLOWED_HORIZONS:
            if finite_target_counts[
                (
                    output_name,
                    horizon,
                )
            ] <= 0:
                missing_combos.append(
                    f"{output_name}|{horizon}"
                )

    if missing_combos:
        blockers.append(
            "no_finite_calibration_targets:"
            + ",".join(
                missing_combos
            )
        )

    if total_forecast_rows <= 0:
        blockers.append(
            "zero_forecast_rows"
        )

    free_after = free_gib(
        repo
    )

    if free_after < 70.0:
        blockers.append(
            f"disk_below_hard_floor_after_panel:"
            f"{free_after:.3f}"
        )

    combo_summary = {}

    for output_name in TARGET_COORDINATES:
        combo_summary[
            output_name
        ] = {}

        for horizon in ALLOWED_HORIZONS:
            combo = (
                output_name,
                horizon,
            )

            combo_summary[
                output_name
            ][str(horizon)] = {
                "finite_target_count":
                    finite_target_counts[
                        combo
                    ],
                "missing_target_count":
                    missing_target_counts[
                        combo
                    ],
                "unavailable_realization_count":
                    unavailable_realization_counts[
                        combo
                    ],
                "target_present_but_value_missing_count":
                    target_present_but_value_missing_counts[
                        combo
                    ],
            }

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_physical_forecast_calibration_panel_binding",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "PHYSICAL_FORECAST_CALIBRATION_PANEL_CHRONOLOGY_AND_COVERAGE_BOUND"
            if ready
            else
            "PHYSICAL_FORECAST_CALIBRATION_PANEL_BINDING_BLOCKED"
        ),
        "correction_from_v1330": {
            "defect":
                "v1330 assumed the accepted 15 physical target keys "
                "were top-level row keys",
            "correction":
                "bind the unique nested mapping containing the full "
                "accepted 15-key target contract",
            "semantic_change":
                False,
        },
        "source_closure":
            str(closure_path),
        "forecast_root":
            str(forecast_root),
        "target_authority":
            str(target_path),
        "target_authority_sha256":
            sha256_file(target_path),
        "forecast_partition_count":
            len(forecast_files),
        "forecast_partition_first_date":
            next(iter(forecast_files)),
        "forecast_partition_last_date":
            next(reversed(forecast_files)),
        "forecast_dates_with_rows":
            len(forecast_date_with_rows),
        "forecast_row_count":
            total_forecast_rows,
        "forecast_horizon_counts": {
            str(h):
                horizon_counts[h]
            for h in ALLOWED_HORIZONS
        },
        "forecast_schema": {
            "forecast_mapping_path":
                list(
                    forecast_mapping_path
                    or ()
                ),
            "symbol_path":
                list(
                    symbol_path
                    or ()
                ),
            "decision_date_path":
                list(
                    date_path
                    or ()
                ),
            "horizon_path":
                list(
                    horizon_path
                    or ()
                ),
            "state_path": (
                list(state_path)
                if state_path is not None
                else None
            ),
            "forecast_fields":
                list(FORECAST_FIELDS),
        },
        "physical_target_summary":
            target_summary,
        "target_join_present_count":
            target_join_present,
        "target_join_missing_count":
            target_join_missing,
        "target_realization_rule": {
            "nominal":
                "decision_date + horizon calendar days",
            "selection":
                "first available physical-surface date on/after nominal",
            "tolerance_days":
                TARGET_TOLERANCE_DAYS,
            "chronology_training_rule_for_next_stage":
                "target_realization_date < prediction_decision_date",
        },
        "target_realization_earliest":
            earliest_realization,
        "target_realization_latest":
            latest_realization,
        "chronology_violation_count":
            chronology_violations,
        "target_coordinate_horizon_counts":
            combo_summary,
        "calibration_panel":
            str(panel_path),
        "calibration_panel_sha256":
            sha256_file(panel_path),
        "calibration_panel_bytes":
            panel_path.stat().st_size,
        "free_disk_before_gib":
            free_before,
        "free_disk_after_gib":
            free_after,
        "forecast_source_mutation":
            False,
        "physical_target_semantic_reopening":
            False,
        "model_fitting":
            False,
        "downstream_advance":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "BUILD_EXPANDING_WALK_FORWARD_PHYSICAL_FORECAST_CALIBRATION"
            if ready
            else
            "RECONCILE_ONLY_REPORTED_CALIBRATION_PANEL_BINDING_BLOCKER"
        ),
    }

    result_path = (
        out_dir
        / "physical_forecast_calibration_panel_binding_v1331.json"
    )

    write_json(
        result_path,
        result,
    )

    print()
    print(
        "--- calibration target coverage ---"
    )

    for output_name in TARGET_COORDINATES:
        print(output_name)

        for horizon in ALLOWED_HORIZONS:
            rec = combo_summary[
                output_name
            ][
                str(horizon)
            ]

            print(
                f"  h={horizon:2d}: "
                f"finite={rec['finite_target_count']} "
                f"missing={rec['missing_target_count']} "
                f"unavailable={rec['unavailable_realization_count']}"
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
        f"target_mapping_path:          "
        f"{target_schema['target_mapping_path']}"
    )
    print(
        f"target_mapping_key_count:     "
        f"{target_schema['target_mapping_key_count']}"
    )
    print(
        f"forecast_partition_count:     "
        f"{len(forecast_files)}"
    )
    print(
        f"forecast_row_count:           "
        f"{total_forecast_rows}"
    )
    print(
        f"target_join_present_count:    "
        f"{target_join_present}"
    )
    print(
        f"target_join_missing_count:    "
        f"{target_join_missing}"
    )
    print(
        f"chronology_violation_count:   "
        f"{chronology_violations}"
    )
    print(
        f"calibration_panel_bytes:      "
        f"{panel_path.stat().st_size}"
    )
    print(
        "physical_target_semantic_reopening: False"
    )
    print(
        "model_fitting:                False"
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
