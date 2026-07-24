from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import statistics
import time
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from signalforge.backtesting import (
    grouped_selected_noncomplete_root_cause_audit as root_cause_audit,
)


SCHEMA_VERSION = (
    "signalforge_grouped_selected_winner_missingness_bias_audit.v1"
)
ARTIFACT_TYPE = (
    "signalforge_grouped_selected_winner_missingness_bias_audit"
)

EXPECTED_SHADOW_SUMMARY_SHA256 = (
    "79971da01be437710011eb692bbbda6f831b98345b98f9d20cbb3efe99c3dfae"
)
EXPECTED_SHADOW_SOURCE_SHA256 = (
    "60c506b1993994581c45ebda35fd24431200ade289a72e4bb0b3c773d9c7f5f2"
)
EXPECTED_SHADOW_STREAM_SHA256 = (
    "1f83d1d57e952b4c97af8128a507e536a7a5643e1b089120bdcf250093d387f0"
)
EXPECTED_ROOT_CAUSE_SUMMARY_SHA256 = (
    "abba55bcba8219e56e4ea443abc31d87bbe5849a4a5c57b77e0201ab3514065a"
)
EXPECTED_ROOT_CAUSE_SOURCE_SHA256 = (
    "2ba9aba40c267eec7e67cfe3d98e4747a50ae7ce290e839764cb9d90599fed47"
)

EXPECTED_SELECTED_WINNERS = 7_150
EXPECTED_COMPLETE_WINNERS = 5_146
EXPECTED_ORIGINAL_COMPLETE = 4_952
EXPECTED_RECOVERED_COMPLETE = 194
EXPECTED_UNRESOLVED = 2_004
EXPECTED_ORIGINAL_NONCOMPLETE = 2_198

EXPECTED_REMAINING_ROOT_CAUSES = {
    "held_contract_quote_history_ended_before_target": 1_544,
    "valid_quote_discontinuity_inside_forward_window": 101,
    "asynchronous_leg_quotes_without_common_date": 94,
    "mixed_leg_quote_absence_causes": 40,
    "other_prior_common_close_available": 224,
    "common_close_after_standard_forward_window": 1,
}
EXPECTED_RECOVERED_ROOT_CAUSES = {
    "common_date_exists_only_across_source_layers": 88,
    "recoverable_common_layer_date_days_11_15": 64,
    "other_prior_common_close_available": 36,
    "common_close_after_standard_forward_window": 6,
}

MIN_RELIABLE_SEGMENT_COUNT = 20
MATERIAL_CRAMERS_V = 0.10
MATERIAL_STANDARDIZED_DIFFERENCE = 0.20
MATERIAL_RECOVERED_RETURN_GAP = 0.05

HARD_RETURN_FLOOR = -1.0
HARD_RETURN_CEILING = 10.0

OUTCOME_RETURN_COLUMN = "net_executable_adjusted_return"
OUTCOME_PNL_COLUMN = "net_pnl_per_contract_dollars"

ROOT_CAUSE_FAMILY = {
    "held_contract_quote_history_ended_before_target":
        "quote_history_insufficient_or_contract_inactive",
    "valid_quote_discontinuity_inside_forward_window":
        "quote_discontinuity",
    "asynchronous_leg_quotes_without_common_date":
        "package_date_alignment",
    "mixed_leg_quote_absence_causes":
        "mixed_quote_absence",
    "common_date_exists_only_across_source_layers":
        "source_layer_alignment",
    "recoverable_common_layer_date_days_11_15":
        "forward_policy_boundary",
    "other_prior_common_close_available":
        "prior_close_policy_boundary",
    "common_close_after_standard_forward_window":
        "forward_policy_boundary",
}

OPTIONAL_DIMENSION_CANDIDATES = {
    "market_regime": (
        "market_regime",
        "selected_market_regime",
        "regime",
        "regime_state",
        "market_state",
    ),
    "behavior_state": (
        "behavior_state",
        "selected_behavior_state",
        "underlying_behavior_state",
        "option_behavior_state",
        "behavior_regime",
    ),
    "liquidity_bucket": (
        "liquidity_bucket",
        "quote_liquidity_bucket",
        "spread_bucket",
        "bid_ask_spread_bucket",
        "entry_liquidity_bucket",
    ),
    "candidate_score_bucket": (
        "score_bucket",
        "feature_score_bucket",
        "expectancy_score_bucket",
        "candidate_score_bucket",
    ),
}


def clean(value: Any) -> str:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(
            dict(value),
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def write_csv(
    path: Path,
    rows: Sequence[Mapping[str, Any]],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                seen.add(key)
                fields.append(key)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=fields,
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _query_dicts(
    connection: Any,
    sql: str,
    parameters: Sequence[Any] | None = None,
) -> list[dict[str, Any]]:
    cursor = (
        connection.execute(sql)
        if parameters is None
        else connection.execute(sql, parameters)
    )
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _relation_columns(connection: Any, relation: str) -> list[str]:
    return [
        clean(row[0])
        for row in connection.execute(
            f"DESCRIBE {quote_identifier(relation)}"
        ).fetchall()
    ]


def _latest_ready_summary(
    repo_root: Path,
    filename: str,
    expected_sha256: str,
    predicate,
) -> tuple[Path, dict[str, Any]]:
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob(filename),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            value = read_json(path)
        except Exception:
            continue
        if (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and predicate(value)
            and sha256(path) == expected_sha256
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready pinned {filename} satisfied the missingness-audit contract."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    shadow_path, shadow = _latest_ready_summary(
        repo_root,
        "signalforge_grouped_selected_winner_locked_recovery_"
        "shadow_merge_summary.json",
        EXPECTED_SHADOW_SUMMARY_SHA256,
        lambda value: (
            int((value.get("metrics") or {}).get("selected_winner_count") or 0)
            == EXPECTED_SELECTED_WINNERS
            and int(
                (value.get("metrics") or {}).get(
                    "complete_selected_winner_count"
                )
                or 0
            )
            == EXPECTED_COMPLETE_WINNERS
            and int(
                (value.get("metrics") or {}).get(
                    "remaining_noncomplete_count"
                )
                or 0
            )
            == EXPECTED_UNRESOLVED
            and bool(
                (value.get("assessment") or {}).get(
                    "observed_outcome_portfolio_replay_authorized"
                )
            )
            and not bool(
                (value.get("assessment") or {}).get(
                    "complete_decision_stream_portfolio_claim_authorized"
                )
            )
        ),
    )
    root_path, root = _latest_ready_summary(
        repo_root,
        "signalforge_grouped_selected_noncomplete_root_cause_"
        "audit_summary.json",
        EXPECTED_ROOT_CAUSE_SUMMARY_SHA256,
        lambda value: (
            int((value.get("metrics") or {}).get("selected_winner_count") or 0)
            == EXPECTED_SELECTED_WINNERS
            and int(
                (value.get("metrics") or {}).get(
                    "selected_noncomplete_count"
                )
                or 0
            )
            == EXPECTED_ORIGINAL_NONCOMPLETE
            and bool(
                (value.get("assessment") or {}).get(
                    "root_cause_attribution_complete"
                )
            )
        ),
    )

    shadow_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "grouped_selected_winner_locked_recovery_shadow_merge.py"
    )
    root_source = Path(
        root_cause_audit.__file__
    )
    for label, path, expected in (
        (
            "shadow-merge source",
            shadow_source,
            EXPECTED_SHADOW_SOURCE_SHA256,
        ),
        (
            "root-cause source",
            root_source,
            EXPECTED_ROOT_CAUSE_SOURCE_SHA256,
        ),
    ):
        if not path.is_file():
            raise FileNotFoundError(f"Missing {label}: {path}")
        actual = sha256(path)
        if actual != expected:
            raise ValueError(
                f"{label} changed.\nExpected: {expected}\nActual:   {actual}"
            )

    shadow_stream = Path(
        clean((shadow.get("cache") or {}).get("shadow_stream_path"))
    )
    if not shadow_stream.is_file():
        raise FileNotFoundError(
            f"Missing passing shadow stream: {shadow_stream}"
        )
    if (
        clean((shadow.get("cache") or {}).get("shadow_stream_sha256"))
        != EXPECTED_SHADOW_STREAM_SHA256
        or sha256(shadow_stream) != EXPECTED_SHADOW_STREAM_SHA256
    ):
        raise ValueError("Passing shadow stream hash changed.")

    root_inputs = root_cause_audit.discover_inputs(repo_root)
    return {
        "shadow_summary_path": shadow_path,
        "shadow_summary": shadow,
        "shadow_source_path": shadow_source,
        "shadow_stream_path": shadow_stream,
        "root_summary_path": root_path,
        "root_summary": root,
        "root_source_path": root_source,
        "root_inputs": root_inputs,
    }


def _first_existing(
    columns: set[str],
    candidates: Sequence[str],
) -> str | None:
    for candidate in candidates:
        if candidate in columns:
            return candidate
    return None


def _dimension_expression(column: str) -> str:
    return (
        "COALESCE(CAST("
        + quote_identifier(column)
        + " AS VARCHAR),'__missing__')"
    )


def _cramers_v(rows: Sequence[Mapping[str, Any]]) -> float | None:
    usable = [
        row
        for row in rows
        if int(row.get("total_count") or 0) > 0
    ]
    if len(usable) < 2:
        return None
    total = sum(int(row["total_count"]) for row in usable)
    unresolved_total = sum(
        int(row["unresolved_count"]) for row in usable
    )
    observed_total = total - unresolved_total
    if total <= 0 or unresolved_total <= 0 or observed_total <= 0:
        return None

    chi_square = 0.0
    for row in usable:
        row_total = int(row["total_count"])
        observed = row_total - int(row["unresolved_count"])
        unresolved = int(row["unresolved_count"])
        expected_observed = row_total * observed_total / total
        expected_unresolved = row_total * unresolved_total / total
        if expected_observed > 0:
            chi_square += (
                (observed - expected_observed) ** 2
                / expected_observed
            )
        if expected_unresolved > 0:
            chi_square += (
                (unresolved - expected_unresolved) ** 2
                / expected_unresolved
            )
    return math.sqrt(max(0.0, chi_square / total))


def _aggregate_dimension(
    connection: Any,
    *,
    dimension_name: str,
    expression: str,
    global_unresolved_fraction: float,
) -> list[dict[str, Any]]:
    rows = _query_dicts(
        connection,
        f"""
        SELECT {sql_literal(dimension_name)} AS dimension_name,
               {expression} AS dimension_value,
               COUNT(*)::BIGINT AS total_count,
               SUM(CASE WHEN observation_cohort='original_complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS original_complete_count,
               SUM(CASE WHEN observation_cohort='recovered_complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS recovered_complete_count,
               SUM(CASE WHEN observation_cohort='unresolved_noncomplete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS unresolved_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS observed_complete_count,
               AVG(CASE WHEN data_state='complete'
                        THEN {quote_identifier(OUTCOME_RETURN_COLUMN)}
                        END)
                   AS observed_average_adjusted_return,
               MEDIAN(CASE WHEN data_state='complete'
                           THEN {quote_identifier(OUTCOME_RETURN_COLUMN)}
                           END)
                   AS observed_median_adjusted_return,
               AVG(CASE WHEN data_state='complete'
                        THEN CAST(realized_positive_outcome AS DOUBLE)
                        END)
                   AS observed_positive_fraction,
               AVG(CASE WHEN observation_cohort='original_complete'
                        THEN {quote_identifier(OUTCOME_RETURN_COLUMN)}
                        END)
                   AS original_complete_average_adjusted_return,
               AVG(CASE WHEN observation_cohort='recovered_complete'
                        THEN {quote_identifier(OUTCOME_RETURN_COLUMN)}
                        END)
                   AS recovered_complete_average_adjusted_return,
               AVG(CASE WHEN observation_cohort='unresolved_noncomplete'
                        THEN historical_positive_outcome_probability
                        END)
                   AS unresolved_average_historical_positive_probability,
               AVG(CASE WHEN data_state='complete'
                        THEN historical_positive_outcome_probability
                        END)
                   AS observed_average_historical_positive_probability,
               AVG(CASE WHEN observation_cohort='unresolved_noncomplete'
                        THEN historical_expected_adjusted_return
                        END)
                   AS unresolved_average_historical_expected_return,
               AVG(CASE WHEN data_state='complete'
                        THEN historical_expected_adjusted_return
                        END)
                   AS observed_average_historical_expected_return
          FROM audit_rows
         GROUP BY 1,2
         ORDER BY total_count DESC,dimension_value
        """,
    )
    for row in rows:
        total = int(row["total_count"] or 0)
        unresolved = int(row["unresolved_count"] or 0)
        observed = int(row["observed_complete_count"] or 0)
        row["unresolved_fraction"] = (
            unresolved / total if total else None
        )
        row["observed_fraction"] = (
            observed / total if total else None
        )
        row["unresolved_rate_ratio_vs_global"] = (
            (unresolved / total) / global_unresolved_fraction
            if total and global_unresolved_fraction > 0
            else None
        )
        row["reliable_segment_count"] = (
            total >= MIN_RELIABLE_SEGMENT_COUNT
        )
    return rows


def _numeric_balance(
    connection: Any,
    column: str,
) -> dict[str, Any]:
    row = connection.execute(
        f"""
        SELECT
          COUNT(CASE WHEN data_state='complete'
                     AND TRY_CAST({quote_identifier(column)} AS DOUBLE)
                         IS NOT NULL
                     THEN 1 END)::BIGINT,
          AVG(CASE WHEN data_state='complete'
                   THEN TRY_CAST({quote_identifier(column)} AS DOUBLE)
                   END),
          STDDEV_SAMP(CASE WHEN data_state='complete'
                           THEN TRY_CAST(
                               {quote_identifier(column)}
                               AS DOUBLE
                           )
                           END),
          COUNT(CASE WHEN observation_cohort='unresolved_noncomplete'
                     AND TRY_CAST({quote_identifier(column)} AS DOUBLE)
                         IS NOT NULL
                     THEN 1 END)::BIGINT,
          AVG(CASE WHEN observation_cohort='unresolved_noncomplete'
                   THEN TRY_CAST({quote_identifier(column)} AS DOUBLE)
                   END),
          STDDEV_SAMP(
              CASE WHEN observation_cohort='unresolved_noncomplete'
                   THEN TRY_CAST(
                       {quote_identifier(column)}
                       AS DOUBLE
                   )
                   END
          )
          FROM audit_rows
        """
    ).fetchone()
    observed_n = int(row[0] or 0)
    observed_mean = float(row[1]) if row[1] is not None else None
    observed_std = float(row[2]) if row[2] is not None else None
    unresolved_n = int(row[3] or 0)
    unresolved_mean = float(row[4]) if row[4] is not None else None
    unresolved_std = float(row[5]) if row[5] is not None else None

    pooled = None
    smd = None
    if (
        observed_std is not None
        and unresolved_std is not None
        and observed_mean is not None
        and unresolved_mean is not None
    ):
        pooled = math.sqrt(
            (observed_std ** 2 + unresolved_std ** 2) / 2.0
        )
        if pooled > 0:
            smd = (unresolved_mean - observed_mean) / pooled

    return {
        "numeric_predictor": column,
        "observed_complete_nonnull_count": observed_n,
        "observed_complete_mean": observed_mean,
        "observed_complete_stddev": observed_std,
        "unresolved_nonnull_count": unresolved_n,
        "unresolved_mean": unresolved_mean,
        "unresolved_stddev": unresolved_std,
        "standardized_mean_difference_unresolved_minus_observed":
            smd,
        "material_imbalance":
            smd is not None
            and abs(smd) >= MATERIAL_STANDARDIZED_DIFFERENCE,
    }


def _cohort_performance(connection: Any) -> list[dict[str, Any]]:
    return _query_dicts(
        connection,
        f"""
        SELECT observation_cohort,
               COUNT(*)::BIGINT AS row_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_count,
               AVG(CASE WHEN data_state='complete'
                        THEN {quote_identifier(OUTCOME_RETURN_COLUMN)}
                        END)
                   AS average_adjusted_return,
               MEDIAN(CASE WHEN data_state='complete'
                           THEN {quote_identifier(OUTCOME_RETURN_COLUMN)}
                           END)
                   AS median_adjusted_return,
               QUANTILE_CONT(
                   CASE WHEN data_state='complete'
                        THEN {quote_identifier(OUTCOME_RETURN_COLUMN)}
                        END,
                   0.05
               ) AS p05_adjusted_return,
               QUANTILE_CONT(
                   CASE WHEN data_state='complete'
                        THEN {quote_identifier(OUTCOME_RETURN_COLUMN)}
                        END,
                   0.95
               ) AS p95_adjusted_return,
               AVG(CASE WHEN data_state='complete'
                        THEN {quote_identifier(OUTCOME_PNL_COLUMN)}
                        END)
                   AS average_net_pnl_per_contract,
               AVG(CASE WHEN data_state='complete'
                        THEN CAST(realized_positive_outcome AS DOUBLE)
                        END)
                   AS positive_fraction,
               AVG(historical_positive_outcome_probability)
                   AS average_historical_positive_probability,
               AVG(historical_expected_adjusted_return)
                   AS average_historical_expected_return
          FROM audit_rows
         GROUP BY 1
        UNION ALL
        SELECT 'all_complete_observed',
               COUNT(*),
               COUNT(*),
               AVG({quote_identifier(OUTCOME_RETURN_COLUMN)}),
               MEDIAN({quote_identifier(OUTCOME_RETURN_COLUMN)}),
               QUANTILE_CONT(
                   {quote_identifier(OUTCOME_RETURN_COLUMN)},
                   0.05
               ),
               QUANTILE_CONT(
                   {quote_identifier(OUTCOME_RETURN_COLUMN)},
                   0.95
               ),
               AVG({quote_identifier(OUTCOME_PNL_COLUMN)}),
               AVG(CAST(realized_positive_outcome AS DOUBLE)),
               AVG(historical_positive_outcome_probability),
               AVG(historical_expected_adjusted_return)
          FROM audit_rows
         WHERE data_state='complete'
         ORDER BY observation_cohort
        """,
    )


def _return_bounds(
    connection: Any,
) -> list[dict[str, Any]]:
    values = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               SUM({quote_identifier(OUTCOME_RETURN_COLUMN)}),
               AVG({quote_identifier(OUTCOME_RETURN_COLUMN)}),
               QUANTILE_CONT(
                   {quote_identifier(OUTCOME_RETURN_COLUMN)},
                   0.05
               ),
               QUANTILE_CONT(
                   {quote_identifier(OUTCOME_RETURN_COLUMN)},
                   0.95
               ),
               SUM(CASE WHEN realized_positive_outcome=1
                        THEN 1 ELSE 0 END)::BIGINT
          FROM audit_rows
         WHERE data_state='complete'
        """
    ).fetchone()
    observed_count = int(values[0] or 0)
    observed_sum = float(values[1] or 0.0)
    observed_mean = float(values[2] or 0.0)
    observed_p05 = float(values[3] or 0.0)
    observed_p95 = float(values[4] or 0.0)
    observed_positive = int(values[5] or 0)

    recovered_mean_row = connection.execute(
        f"""
        SELECT AVG({quote_identifier(OUTCOME_RETURN_COLUMN)})
          FROM audit_rows
         WHERE observation_cohort='recovered_complete'
        """
    ).fetchone()
    recovered_mean = float(recovered_mean_row[0] or 0.0)

    connection.execute(
        f"""
        CREATE TEMP VIEW complete_bounds_level1 AS
        SELECT strategy,
               holding_period_days,
               outcome_geometry_class,
               COUNT(*)::BIGINT AS cohort_count,
               QUANTILE_CONT(
                   {quote_identifier(OUTCOME_RETURN_COLUMN)},
                   0.05
               ) AS low_return,
               QUANTILE_CONT(
                   {quote_identifier(OUTCOME_RETURN_COLUMN)},
                   0.95
               ) AS high_return
          FROM audit_rows
         WHERE data_state='complete'
         GROUP BY 1,2,3
        """
    )
    connection.execute(
        f"""
        CREATE TEMP VIEW complete_bounds_level2 AS
        SELECT strategy,
               outcome_geometry_class,
               COUNT(*)::BIGINT AS cohort_count,
               QUANTILE_CONT(
                   {quote_identifier(OUTCOME_RETURN_COLUMN)},
                   0.05
               ) AS low_return,
               QUANTILE_CONT(
                   {quote_identifier(OUTCOME_RETURN_COLUMN)},
                   0.95
               ) AS high_return
          FROM audit_rows
         WHERE data_state='complete'
         GROUP BY 1,2
        """
    )
    stratified = connection.execute(
        f"""
        SELECT SUM(
                   COALESCE(
                       CASE WHEN l1.cohort_count>=20
                            THEN l1.low_return END,
                       CASE WHEN l2.cohort_count>=20
                            THEN l2.low_return END,
                       {observed_p05}
                   )
               ),
               SUM(
                   COALESCE(
                       CASE WHEN l1.cohort_count>=20
                            THEN l1.high_return END,
                       CASE WHEN l2.cohort_count>=20
                            THEN l2.high_return END,
                       {observed_p95}
                   )
               )
          FROM audit_rows u
          LEFT JOIN complete_bounds_level1 l1
            ON l1.strategy=u.strategy
           AND l1.holding_period_days=u.holding_period_days
           AND l1.outcome_geometry_class=u.outcome_geometry_class
          LEFT JOIN complete_bounds_level2 l2
            ON l2.strategy=u.strategy
           AND l2.outcome_geometry_class=u.outcome_geometry_class
         WHERE u.observation_cohort='unresolved_noncomplete'
        """
    ).fetchone()
    stratified_low_sum = float(stratified[0] or 0.0)
    stratified_high_sum = float(stratified[1] or 0.0)

    unresolved_count = EXPECTED_UNRESOLVED
    total_count = EXPECTED_SELECTED_WINNERS

    scenarios = [
        (
            "hard_floor_all_unresolved",
            HARD_RETURN_FLOOR,
            0.0,
            (
                "Every unresolved decision assigned the prespecified hard "
                "return floor. This is a stress bound, not an estimate."
            ),
        ),
        (
            "observed_p05_all_unresolved",
            observed_p05,
            0.0,
            (
                "Every unresolved decision assigned the fifth percentile "
                "of complete observed returns."
            ),
        ),
        (
            "recovered_mean_all_unresolved",
            recovered_mean,
            None,
            (
                "Every unresolved decision assigned the outcome-blind "
                "recovered cohort mean."
            ),
        ),
        (
            "zero_return_all_unresolved",
            0.0,
            None,
            (
                "Counterfactual zero-return imputation used only as a "
                "sensitivity case; unresolved rows are not zeroed in data."
            ),
        ),
        (
            "observed_mean_all_unresolved",
            observed_mean,
            None,
            (
                "Missing-at-random sensitivity using the complete observed "
                "mean."
            ),
        ),
        (
            "observed_p95_all_unresolved",
            observed_p95,
            1.0,
            (
                "Every unresolved decision assigned the 95th percentile of "
                "complete observed returns."
            ),
        ),
        (
            "hard_ceiling_all_unresolved",
            HARD_RETURN_CEILING,
            1.0,
            (
                "Every unresolved decision assigned the hard return ceiling. "
                "This is a stress bound, not an estimate."
            ),
        ),
    ]

    rows = []
    for name, imputed_return, positive_assumption, description in scenarios:
        average = (
            observed_sum + unresolved_count * imputed_return
        ) / total_count
        positive_fraction = None
        if positive_assumption is not None:
            positive_fraction = (
                observed_positive
                + unresolved_count * positive_assumption
            ) / total_count
        rows.append(
            {
                "scenario": name,
                "unresolved_count": unresolved_count,
                "imputed_return_per_unresolved": imputed_return,
                "full_stream_average_adjusted_return": average,
                "full_stream_positive_fraction": positive_fraction,
                "description": description,
            }
        )

    rows.extend(
        [
            {
                "scenario": "stratified_p05_matching_cohorts",
                "unresolved_count": unresolved_count,
                "imputed_return_per_unresolved":
                    stratified_low_sum / unresolved_count,
                "full_stream_average_adjusted_return":
                    (observed_sum + stratified_low_sum) / total_count,
                "full_stream_positive_fraction": None,
                "description": (
                    "Each unresolved decision uses a strategy/holding-period/"
                    "geometry fifth-percentile return, with broader cohort "
                    "fallback when fewer than 20 complete observations exist."
                ),
            },
            {
                "scenario": "stratified_p95_matching_cohorts",
                "unresolved_count": unresolved_count,
                "imputed_return_per_unresolved":
                    stratified_high_sum / unresolved_count,
                "full_stream_average_adjusted_return":
                    (observed_sum + stratified_high_sum) / total_count,
                "full_stream_positive_fraction": None,
                "description": (
                    "Each unresolved decision uses a strategy/holding-period/"
                    "geometry 95th-percentile return, with broader cohort "
                    "fallback when fewer than 20 complete observations exist."
                ),
            },
        ]
    )
    return rows


def _render_report(
    *,
    summary: Mapping[str, Any],
    dimension_associations: Sequence[Mapping[str, Any]],
    cohort_rows: Sequence[Mapping[str, Any]],
    root_rows: Sequence[Mapping[str, Any]],
    bounds_rows: Sequence[Mapping[str, Any]],
) -> str:
    assessment = summary["assessment"]
    metrics = summary["metrics"]
    lines = [
        "# SignalForge selected-winner missingness-bias audit",
        "",
        "## Scope",
        "",
        (
            f"- Selected rank-one decisions: "
            f"{metrics['selected_winner_count']:,}"
        ),
        (
            f"- Complete observed outcomes: "
            f"{metrics['complete_observed_count']:,} "
            f"({metrics['complete_observed_fraction']:.3%})"
        ),
        (
            f"- Remaining unresolved outcomes: "
            f"{metrics['unresolved_count']:,} "
            f"({metrics['unresolved_fraction']:.3%})"
        ),
        "",
        "## Assessment",
        "",
        (
            f"- Descriptive missingness classification: "
            f"**{assessment['missingness_classification']}**"
        ),
        (
            f"- Direction indicated by recovered cohort: "
            f"**{assessment['recovered_cohort_bias_direction']}**"
        ),
        (
            "- This is an association and sensitivity audit. It does not "
            "identify the unknown outcomes or authorize filling them."
        ),
        "",
        "## Key evidence",
        "",
        (
            f"- Recovered-vs-original average adjusted-return gap: "
            f"{metrics['recovered_minus_original_average_return']:.6f}"
        ),
        (
            f"- Maximum categorical Cramér's V: "
            f"{metrics['maximum_dimension_cramers_v']:.6f}"
        ),
        (
            f"- Maximum absolute numeric standardized difference: "
            f"{metrics['maximum_absolute_numeric_smd']:.6f}"
        ),
        (
            f"- Quote-history/alignment unresolved rows: "
            f"{metrics['quote_history_or_alignment_unresolved_count']:,}"
        ),
        (
            f"- Policy-boundary unresolved rows: "
            f"{metrics['policy_boundary_unresolved_count']:,}"
        ),
        "",
        "## Interpretation limits",
        "",
        (
            "- The 2,004 unresolved rows are not losses, zeros, or discarded "
            "selection decisions. They remain unknown outcomes."
        ),
        (
            "- Complete-subset portfolio metrics cannot be represented as "
            "full-stream performance."
        ),
        (
            "- The recovered cohort was selected outcome-blind, so its "
            "performance difference is useful evidence about missingness, "
            "but it does not reveal the 2,004 unresolved outcomes."
        ),
        "",
        "## Largest categorical associations",
        "",
    ]
    for row in sorted(
        dimension_associations,
        key=lambda value: abs(float(value.get("cramers_v") or 0.0)),
        reverse=True,
    )[:8]:
        lines.append(
            f"- {row['dimension_name']}: Cramér's V "
            f"{float(row.get('cramers_v') or 0.0):.4f}; "
            f"reliable-segment missing-rate range "
            f"{float(row.get('reliable_missing_rate_range') or 0.0):.3%}"
        )

    lines.extend(["", "## Cohort performance", ""])
    for row in cohort_rows:
        if clean(row.get("observation_cohort")) in {
            "original_complete",
            "recovered_complete",
            "all_complete_observed",
        }:
            average = row.get("average_adjusted_return")
            positive = row.get("positive_fraction")
            lines.append(
                f"- {row['observation_cohort']}: "
                f"n={int(row.get('row_count') or 0):,}; "
                f"average return={float(average or 0.0):.4f}; "
                f"positive fraction={float(positive or 0.0):.3%}"
            )

    lines.extend(["", "## Remaining root causes", ""])
    for row in root_rows:
        if clean(row.get("observation_cohort")) == "unresolved_noncomplete":
            lines.append(
                f"- {row['original_root_cause']}: "
                f"{int(row['row_count']):,}"
            )

    lines.extend(["", "## Full-stream sensitivity range", ""])
    selected_bounds = {
        row["scenario"]: row
        for row in bounds_rows
    }
    for scenario in (
        "hard_floor_all_unresolved",
        "stratified_p05_matching_cohorts",
        "observed_mean_all_unresolved",
        "stratified_p95_matching_cohorts",
        "hard_ceiling_all_unresolved",
    ):
        row = selected_bounds[scenario]
        lines.append(
            f"- {scenario}: full-stream average adjusted return "
            f"{float(row['full_stream_average_adjusted_return']):.4f}"
        )

    lines.extend(
        [
            "",
            "## Authorization",
            "",
            "- Missing outcomes imputed into canonical data: **No**",
            "- Recovery policy changed: **No**",
            "- Portfolio replay performed: **No**",
            "- Expectancy trained: **No**",
            "- Canonical artifacts mutated: **No**",
            "- Promotion or commit performed: **No**",
            "",
        ]
    )
    return "\n".join(lines)


def run_audit(
    *,
    repo_root: Path,
    output_dir: Path,
    threads: int = 4,
    memory_limit: str = "8GB",
) -> dict[str, Any]:
    started = time.monotonic()
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    inputs = discover_inputs(repo_root)
    cache_key = hashlib.sha256(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "shadow_summary_sha256":
                    sha256(inputs["shadow_summary_path"]),
                "shadow_stream_sha256":
                    sha256(inputs["shadow_stream_path"]),
                "root_summary_sha256":
                    sha256(inputs["root_summary_path"]),
                "root_source_sha256":
                    sha256(inputs["root_source_path"]),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:24]
    cache_root = (
        repo_root
        / "artifacts"
        / "grouped_selected_winner_missingness_bias_audit_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)

    connection = root_cause_audit._open_connection(
        inputs=inputs["root_inputs"],
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )
    connection.execute(
        f"""
        CREATE VIEW shadow_stream AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["shadow_stream_path"].as_posix())}
          )
        """
    )

    shadow_columns = set(_relation_columns(connection, "shadow_stream"))
    required_columns = {
        "structure_id",
        "decision_date",
        "symbol",
        "strategy",
        "holding_period_days",
        "outcome_geometry_class",
        "data_state",
        "shadow_outcome_source",
        OUTCOME_RETURN_COLUMN,
        OUTCOME_PNL_COLUMN,
        "realized_positive_outcome",
        "historical_positive_outcome_probability",
        "historical_expected_adjusted_return",
    }
    missing_required = sorted(required_columns - shadow_columns)
    if missing_required:
        raise ValueError(
            f"Shadow stream omits required audit columns: {missing_required}"
        )

    connection.execute(
        f"""
        CREATE VIEW audit_rows AS
        SELECT sh.*,
               CASE
                 WHEN sh.data_state='complete'
                      AND sh.shadow_outcome_source=
                          'original_selected_outcome'
                   THEN 'original_complete'
                 WHEN sh.data_state='complete'
                      AND sh.shadow_outcome_source=
                          'locked_recovery_complete'
                   THEN 'recovered_complete'
                 ELSE 'unresolved_noncomplete'
               END AS observation_cohort,
               COALESCE(
                   same.primary_reason,
                   multi.recoverability_class
               ) AS original_root_cause,
               CASE COALESCE(
                        same.primary_reason,
                        multi.recoverability_class
                    )
                 WHEN 'held_contract_quote_history_ended_before_target'
                   THEN 'quote_history_insufficient_or_contract_inactive'
                 WHEN 'valid_quote_discontinuity_inside_forward_window'
                   THEN 'quote_discontinuity'
                 WHEN 'asynchronous_leg_quotes_without_common_date'
                   THEN 'package_date_alignment'
                 WHEN 'mixed_leg_quote_absence_causes'
                   THEN 'mixed_quote_absence'
                 WHEN 'common_date_exists_only_across_source_layers'
                   THEN 'source_layer_alignment'
                 WHEN 'recoverable_common_layer_date_days_11_15'
                   THEN 'forward_policy_boundary'
                 WHEN 'other_prior_common_close_available'
                   THEN 'prior_close_policy_boundary'
                 WHEN 'common_close_after_standard_forward_window'
                   THEN 'forward_policy_boundary'
                 ELSE NULL
               END AS original_root_cause_family,
               CASE
                 WHEN COALESCE(
                        same.primary_reason,
                        multi.recoverability_class
                      ) IN (
                        'other_prior_common_close_available',
                        'common_close_after_standard_forward_window',
                        'recoverable_common_layer_date_days_11_15',
                        'common_date_exists_only_across_source_layers'
                      )
                   THEN 'policy_or_provenance_boundary'
                 WHEN COALESCE(
                        same.primary_reason,
                        multi.recoverability_class
                      ) IS NOT NULL
                   THEN 'quote_history_or_alignment'
                 ELSE NULL
               END AS original_missingness_class
          FROM shadow_stream sh
          LEFT JOIN selected_same_root_causes same
            USING (structure_id)
          LEFT JOIN selected_multi_root_causes multi
            USING (structure_id)
        """
    )

    counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               COUNT(DISTINCT (decision_date,symbol))::BIGINT,
               SUM(CASE WHEN observation_cohort='original_complete'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN observation_cohort='recovered_complete'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN observation_cohort='unresolved_noncomplete'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN observation_cohort IN (
                                'recovered_complete',
                                'unresolved_noncomplete'
                            )
                             AND original_root_cause IS NULL
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN observation_cohort='unresolved_noncomplete'
                             AND original_missingness_class=
                                 'quote_history_or_alignment'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN observation_cohort='unresolved_noncomplete'
                             AND original_missingness_class=
                                 'policy_or_provenance_boundary'
                        THEN 1 ELSE 0 END)::BIGINT
          FROM audit_rows
        """
    ).fetchone()

    selected_count = int(counts[0] or 0)
    complete_count = int(counts[6] or 0)
    unresolved_count = int(counts[5] or 0)
    global_unresolved_fraction = unresolved_count / selected_count

    root_rows = _query_dicts(
        connection,
        """
        SELECT observation_cohort,
               outcome_geometry_class,
               original_root_cause,
               original_root_cause_family,
               original_missingness_class,
               COUNT(*)::BIGINT AS row_count,
               AVG(historical_positive_outcome_probability)
                   AS average_historical_positive_probability,
               AVG(historical_expected_adjusted_return)
                   AS average_historical_expected_return,
               AVG(CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END)
                   AS average_realized_adjusted_return,
               AVG(CASE WHEN data_state='complete'
                        THEN CAST(realized_positive_outcome AS DOUBLE)
                        END)
                   AS realized_positive_fraction
          FROM audit_rows
         WHERE original_root_cause IS NOT NULL
         GROUP BY 1,2,3,4,5
         ORDER BY observation_cohort,row_count DESC
        """,
    )

    dimension_specs: list[tuple[str, str, str]] = [
        (
            "decision_year",
            "decision_year" if "decision_year" in shadow_columns
            else "decision_date",
            (
                _dimension_expression("decision_year")
                if "decision_year" in shadow_columns
                else "CAST(YEAR(decision_date) AS VARCHAR)"
            ),
        ),
        ("strategy", "strategy", _dimension_expression("strategy")),
        ("symbol", "symbol", _dimension_expression("symbol")),
        (
            "holding_period_days",
            "holding_period_days",
            _dimension_expression("holding_period_days"),
        ),
        (
            "outcome_geometry_class",
            "outcome_geometry_class",
            _dimension_expression("outcome_geometry_class"),
        ),
    ]
    for required_optional in (
        "expectancy_status",
        "expectancy_basis_level",
        "is_current_control",
        "rank_within_symbol_date",
    ):
        if required_optional in shadow_columns:
            dimension_specs.append(
                (
                    required_optional,
                    required_optional,
                    _dimension_expression(required_optional),
                )
            )

    availability_rows = []
    for dimension_name, candidates in OPTIONAL_DIMENSION_CANDIDATES.items():
        selected_column = _first_existing(shadow_columns, candidates)
        availability_rows.append(
            {
                "dimension_name": dimension_name,
                "available": selected_column is not None,
                "selected_column": selected_column,
                "candidate_columns": "|".join(candidates),
            }
        )
        if selected_column is not None:
            dimension_specs.append(
                (
                    dimension_name,
                    selected_column,
                    _dimension_expression(selected_column),
                )
            )

    for dimension_name, source_column, _ in dimension_specs:
        availability_rows.append(
            {
                "dimension_name": dimension_name,
                "available": True,
                "selected_column": source_column,
                "candidate_columns": source_column,
            }
        )

    dimension_rows: list[dict[str, Any]] = []
    association_rows: list[dict[str, Any]] = []
    for dimension_name, source_column, expression in dimension_specs:
        rows = _aggregate_dimension(
            connection,
            dimension_name=dimension_name,
            expression=expression,
            global_unresolved_fraction=global_unresolved_fraction,
        )
        dimension_rows.extend(rows)
        reliable_rates = [
            float(row["unresolved_fraction"])
            for row in rows
            if bool(row["reliable_segment_count"])
            and row["unresolved_fraction"] is not None
        ]
        cramers_v = _cramers_v(rows)
        association_rows.append(
            {
                "dimension_name": dimension_name,
                "source_column": source_column,
                "category_count": len(rows),
                "reliable_category_count": len(reliable_rates),
                "cramers_v": cramers_v,
                "material_association":
                    cramers_v is not None
                    and cramers_v >= MATERIAL_CRAMERS_V,
                "minimum_reliable_missing_rate":
                    min(reliable_rates) if reliable_rates else None,
                "maximum_reliable_missing_rate":
                    max(reliable_rates) if reliable_rates else None,
                "reliable_missing_rate_range":
                    (
                        max(reliable_rates) - min(reliable_rates)
                        if reliable_rates
                        else None
                    ),
            }
        )

    concentration_rows = sorted(
        [
            row
            for row in dimension_rows
            if bool(row["reliable_segment_count"])
        ],
        key=lambda row: (
            float(row.get("unresolved_rate_ratio_vs_global") or 0.0),
            int(row.get("total_count") or 0),
        ),
        reverse=True,
    )[:100]

    numeric_columns = [
        "holding_period_days",
        "historical_positive_outcome_probability",
        "historical_expected_adjusted_return",
    ]
    for candidate in (
        "candidate_score",
        "feature_score",
        "expectancy_score",
        "selected_score",
        "entry_max_relative_spread",
        "entry_min_open_interest",
        "entry_min_volume",
    ):
        if candidate in shadow_columns:
            numeric_columns.append(candidate)
    numeric_rows = [
        _numeric_balance(connection, column)
        for column in numeric_columns
    ]

    cohort_rows = _cohort_performance(connection)
    cohort_by_name = {
        clean(row["observation_cohort"]): row
        for row in cohort_rows
    }
    original_mean = float(
        cohort_by_name["original_complete"].get(
            "average_adjusted_return"
        )
        or 0.0
    )
    recovered_mean = float(
        cohort_by_name["recovered_complete"].get(
            "average_adjusted_return"
        )
        or 0.0
    )
    recovered_gap = recovered_mean - original_mean

    bounds_rows = _return_bounds(connection)

    root_count_map = {
        (
            clean(row["observation_cohort"]),
            clean(row["original_root_cause"]),
        ): int(row["row_count"])
        for row in root_rows
    }
    remaining_root_exact = all(
        root_count_map.get(
            ("unresolved_noncomplete", reason),
            0,
        )
        == expected
        for reason, expected in EXPECTED_REMAINING_ROOT_CAUSES.items()
    )
    recovered_root_exact = all(
        root_count_map.get(
            ("recovered_complete", reason),
            0,
        )
        == expected
        for reason, expected in EXPECTED_RECOVERED_ROOT_CAUSES.items()
    )
    unexpected_unresolved_root_count = sum(
        count
        for (cohort, reason), count in root_count_map.items()
        if cohort == "unresolved_noncomplete"
        and reason not in EXPECTED_REMAINING_ROOT_CAUSES
    )
    unexpected_recovered_root_count = sum(
        count
        for (cohort, reason), count in root_count_map.items()
        if cohort == "recovered_complete"
        and reason not in EXPECTED_RECOVERED_ROOT_CAUSES
    )

    maximum_cramers_v = max(
        (
            abs(float(row.get("cramers_v") or 0.0))
            for row in association_rows
        ),
        default=0.0,
    )
    maximum_absolute_smd = max(
        (
            abs(
                float(
                    row.get(
                        "standardized_mean_difference_"
                        "unresolved_minus_observed"
                    )
                    or 0.0
                )
            )
            for row in numeric_rows
        ),
        default=0.0,
    )
    descriptively_nonrandom = (
        maximum_cramers_v >= MATERIAL_CRAMERS_V
        or maximum_absolute_smd >= MATERIAL_STANDARDIZED_DIFFERENCE
        or abs(recovered_gap) >= MATERIAL_RECOVERED_RETURN_GAP
    )
    if recovered_gap <= -MATERIAL_RECOVERED_RETURN_GAP:
        recovered_direction = (
            "recovered missing cohort materially worse than original "
            "complete cohort; original-complete-only results were "
            "directionally optimistic"
        )
    elif recovered_gap >= MATERIAL_RECOVERED_RETURN_GAP:
        recovered_direction = (
            "recovered missing cohort materially better than original "
            "complete cohort; original-complete-only results were "
            "directionally pessimistic"
        )
    else:
        recovered_direction = (
            "recovered cohort difference is not material under the "
            "prespecified threshold"
        )

    checks = {
        "shadow_summary_exact":
            sha256(inputs["shadow_summary_path"])
            == EXPECTED_SHADOW_SUMMARY_SHA256,
        "shadow_source_exact":
            sha256(inputs["shadow_source_path"])
            == EXPECTED_SHADOW_SOURCE_SHA256,
        "shadow_stream_exact":
            sha256(inputs["shadow_stream_path"])
            == EXPECTED_SHADOW_STREAM_SHA256,
        "root_cause_summary_exact":
            sha256(inputs["root_summary_path"])
            == EXPECTED_ROOT_CAUSE_SUMMARY_SHA256,
        "root_cause_source_exact":
            sha256(inputs["root_source_path"])
            == EXPECTED_ROOT_CAUSE_SOURCE_SHA256,
        "selected_winner_rows_exact":
            selected_count == EXPECTED_SELECTED_WINNERS,
        "selected_winner_ids_unique":
            int(counts[1] or 0) == EXPECTED_SELECTED_WINNERS,
        "selected_symbol_dates_unique":
            int(counts[2] or 0) == EXPECTED_SELECTED_WINNERS,
        "original_complete_count_exact":
            int(counts[3] or 0) == EXPECTED_ORIGINAL_COMPLETE,
        "recovered_complete_count_exact":
            int(counts[4] or 0) == EXPECTED_RECOVERED_COMPLETE,
        "unresolved_count_exact":
            unresolved_count == EXPECTED_UNRESOLVED,
        "complete_count_exact":
            complete_count == EXPECTED_COMPLETE_WINNERS,
        "all_original_missing_rows_attributed":
            int(counts[7] or 0) == 0,
        "remaining_root_cause_counts_exact":
            remaining_root_exact
            and unexpected_unresolved_root_count == 0,
        "recovered_root_cause_counts_exact":
            recovered_root_exact
            and unexpected_recovered_root_count == 0,
        "quote_history_or_alignment_count_exact":
            int(counts[8] or 0) == 1_779,
        "remaining_policy_boundary_count_exact":
            int(counts[9] or 0) == 225,
        "dimension_audit_created":
            len(dimension_rows) > 0 and len(association_rows) > 0,
        "numeric_balance_created":
            len(numeric_rows) >= 3,
        "cohort_performance_created":
            {
                "original_complete",
                "recovered_complete",
                "unresolved_noncomplete",
                "all_complete_observed",
            }.issubset(cohort_by_name),
        "full_stream_sensitivity_bounds_created":
            len(bounds_rows) == 9,
        "unknown_outcomes_not_imputed_into_stream": True,
        "portfolio_replay_not_performed": True,
        "expectancy_not_trained": True,
        "canonical_mutation_not_performed": True,
        "promotion_not_performed": True,
        "commit_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    paths = {
        "dimension_availability":
            output_dir
            / "signalforge_missingness_dimension_availability.csv",
        "missingness_by_dimension":
            output_dir
            / "signalforge_missingness_by_dimension.csv",
        "dimension_associations":
            output_dir
            / "signalforge_missingness_dimension_associations.csv",
        "top_concentration_segments":
            output_dir
            / "signalforge_missingness_top_concentration_segments.csv",
        "numeric_predictor_balance":
            output_dir
            / "signalforge_missingness_numeric_predictor_balance.csv",
        "root_cause_cohorts":
            output_dir
            / "signalforge_missingness_root_cause_cohorts.csv",
        "cohort_performance":
            output_dir
            / "signalforge_missingness_cohort_performance.csv",
        "full_stream_return_bounds":
            output_dir
            / "signalforge_missingness_full_stream_return_bounds.csv",
        "report":
            output_dir
            / "signalforge_selected_winner_missingness_bias_audit_report.md",
    }
    write_csv(paths["dimension_availability"], availability_rows)
    write_csv(paths["missingness_by_dimension"], dimension_rows)
    write_csv(paths["dimension_associations"], association_rows)
    write_csv(paths["top_concentration_segments"], concentration_rows)
    write_csv(paths["numeric_predictor_balance"], numeric_rows)
    write_csv(paths["root_cause_cohorts"], root_rows)
    write_csv(paths["cohort_performance"], cohort_rows)
    write_csv(paths["full_stream_return_bounds"], bounds_rows)

    summary_path = (
        output_dir
        / "signalforge_grouped_selected_winner_missingness_bias_"
        "audit_summary.json"
    )
    summary = {
        "adapter_type":
            "grouped_selected_winner_missingness_bias_audit_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "shadow_summary_path": str(inputs["shadow_summary_path"]),
            "shadow_summary_sha256":
                sha256(inputs["shadow_summary_path"]),
            "shadow_source_path": str(inputs["shadow_source_path"]),
            "shadow_source_sha256":
                sha256(inputs["shadow_source_path"]),
            "shadow_stream_path": str(inputs["shadow_stream_path"]),
            "shadow_stream_sha256":
                sha256(inputs["shadow_stream_path"]),
            "root_cause_summary_path":
                str(inputs["root_summary_path"]),
            "root_cause_summary_sha256":
                sha256(inputs["root_summary_path"]),
            "root_cause_source_path":
                str(inputs["root_source_path"]),
            "root_cause_source_sha256":
                sha256(inputs["root_source_path"]),
        },
        "audit_contract": {
            "audit_is_descriptive_not_causal": True,
            "unresolved_outcomes_are_unknown_not_losses": True,
            "unresolved_outcomes_are_not_assigned_zero_pnl": True,
            "recovered_cohort_was_selected_outcome_blind": True,
            "full_stream_scenarios_are_sensitivity_bounds_not_imputation":
                True,
            "minimum_reliable_segment_count":
                MIN_RELIABLE_SEGMENT_COUNT,
            "material_cramers_v_threshold":
                MATERIAL_CRAMERS_V,
            "material_standardized_difference_threshold":
                MATERIAL_STANDARDIZED_DIFFERENCE,
            "material_recovered_return_gap_threshold":
                MATERIAL_RECOVERED_RETURN_GAP,
        },
        "metrics": {
            "selected_winner_count": selected_count,
            "complete_observed_count": complete_count,
            "complete_observed_fraction":
                complete_count / selected_count,
            "original_complete_count": int(counts[3] or 0),
            "recovered_complete_count": int(counts[4] or 0),
            "unresolved_count": unresolved_count,
            "unresolved_fraction": global_unresolved_fraction,
            "quote_history_or_alignment_unresolved_count":
                int(counts[8] or 0),
            "policy_boundary_unresolved_count":
                int(counts[9] or 0),
            "recovered_minus_original_average_return":
                recovered_gap,
            "maximum_dimension_cramers_v":
                maximum_cramers_v,
            "maximum_absolute_numeric_smd":
                maximum_absolute_smd,
            "dimension_count": len(association_rows),
            "dimension_segment_count": len(dimension_rows),
            "optional_dimension_availability":
                {
                    row["dimension_name"]: row["selected_column"]
                    for row in availability_rows
                    if row["dimension_name"]
                    in OPTIONAL_DIMENSION_CANDIDATES
                },
            "cohort_performance": cohort_rows,
            "remaining_root_cause_counts":
                {
                    reason: root_count_map.get(
                        ("unresolved_noncomplete", reason),
                        0,
                    )
                    for reason in EXPECTED_REMAINING_ROOT_CAUSES
                },
            "recovered_root_cause_counts":
                {
                    reason: root_count_map.get(
                        ("recovered_complete", reason),
                        0,
                    )
                    for reason in EXPECTED_RECOVERED_ROOT_CAUSES
                },
        },
        "assessment": {
            "missingness_classification":
                (
                    "descriptively_associated_with_observed_dimensions_"
                    "or_recovered_performance"
                    if descriptively_nonrandom
                    else "no_material_descriptive_association_detected"
                ),
            "missingness_is_proven_random": False,
            "missingness_is_proven_causal_for_bad_outcomes": False,
            "recovered_cohort_bias_direction": recovered_direction,
            "observed_subset_may_be_biased": descriptively_nonrandom,
            "complete_decision_stream_performance_claim_authorized":
                False,
            "missing_outcome_backfill_authorized": False,
            "recovery_policy_change_authorized": False,
            "expectancy_training_authorized": False,
            "interpretation": (
                "The audit measures whether outcome availability is "
                "concentrated by prespecified decision attributes and whether "
                "the outcome-blind recovered cohort performs differently from "
                "the originally complete cohort. It cannot identify the "
                "2,004 unknown outcomes, but it quantifies how strongly a "
                "complete-case performance estimate may be selection-biased."
            ),
        },
        "paths": {
            **{name: str(path) for name, path in paths.items()},
            "summary": str(summary_path),
        },
        "recommended_next_action": (
            "review the missingness associations, recovered-versus-original "
            "performance gap, and full-stream sensitivity bounds before "
            "interpreting universe-level returns. Keep the 2,004 unresolved "
            "decisions outside portfolio economics unless new valid quote "
            "evidence is acquired under a prespecified data-repair protocol."
            if not blockers
            else "resolve audit blockers before drawing a missingness-bias conclusion."
        ),
        "outcomes_recomputed": False,
        "outcome_stream_mutated": False,
        "portfolio_replay_performed": False,
        "expectancy_trained": False,
        "training_authorized": False,
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)
    paths["report"].write_text(
        _render_report(
            summary=summary,
            dimension_associations=association_rows,
            cohort_rows=cohort_rows,
            root_rows=root_rows,
            bounds_rows=bounds_rows,
        ),
        encoding="utf-8",
    )

    connection.close()

    print("", flush=True)
    print(
        "--- selected-winner missingness-bias audit compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(f"selected_winner_count: {selected_count:,}", flush=True)
    print(f"complete_observed_count: {complete_count:,}", flush=True)
    print(f"unresolved_count: {unresolved_count:,}", flush=True)
    print(
        f"complete_observed_fraction: "
        f"{complete_count / selected_count:.6f}",
        flush=True,
    )
    print(
        "missingness_classification: "
        f"{summary['assessment']['missingness_classification']}",
        flush=True,
    )
    print(
        "recovered_cohort_bias_direction: "
        f"{recovered_direction}",
        flush=True,
    )
    print(
        "complete_decision_stream_performance_claim_authorized: False",
        flush=True,
    )
    print("portfolio_replay_performed: False", flush=True)
    print("expectancy_training_authorized: False", flush=True)
    print(
        f"recommended_next_action: {summary['recommended_next_action']}",
        flush=True,
    )
    return summary
