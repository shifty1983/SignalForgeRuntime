from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "signalforge_all_structure_walk_forward_probability_return_distribution_features.v2"
ARTIFACT_TYPE = "signalforge_all_structure_walk_forward_probability_return_distribution_features"
CACHE_ARTIFACT_TYPE = "signalforge_all_structure_walk_forward_probability_return_distribution_cache"

EXPECTED_TOTAL_ROWS = 6_023_199
EXPECTED_SAME_EXPIRATION_ROWS = 4_935_443
EXPECTED_MULTI_EXPIRATION_ROWS = 1_087_756
EXPECTED_LABELED_ROWS = 3_673_743
EXPECTED_SCORED_ROWS = 5_989_838
EXPECTED_INSUFFICIENT_HISTORY_ROWS = 33_361
EXPECTED_UNSCORED_MULTI_EXPIRATION_ROWS = 0

EXPECTED_BASIS_LOCK_SUMMARY_SHA256 = "843d6f495b7a64a63ef2f62492b38a1d2fc1351ebd2d1d5327a34e62030db017"
EXPECTED_BASIS_LOCK_SOURCE_SHA256 = "b305b480ac24e061bb63c9a0756cfaa02151e2ed13ba4b9853401e3e6113df62"
EXPECTED_FEATURE_SUMMARY_SHA256 = "ab543bfa3d656e1b0a66cddabf4a30dd465ff20fac7c56ded36d9060cc1a94cc"
EXPECTED_FEATURE_SOURCE_SHA256 = "061147e2a27ee5cd2f32705204c8d105ff9eff012cb7389ce27dbb682778735a"

MULTI_EXPIRATION_LABEL_SOURCE = "multi_expiration_exact_date_coordinated_close"

MINIMUM_PRIOR_LABELED_COUNT = 100
POSITIVE_OUTCOME_SQL = "net_pnl_per_contract_dollars>0"
WILSON_Z = 1.959963984540054

HIERARCHY = (
    "exact",
    "strategy_horizon_symbol",
    "strategy_horizon_profile",
    "strategy_horizon",
    "strategy",
    "global_geometry",
)
EXPECTED_CHOSEN_LEVEL_COUNTS = {
    "exact": 3_314_849,
    "strategy_horizon_symbol": 2_382_845,
    "strategy_horizon_profile": 124_577,
    "strategy_horizon": 147_509,
    "strategy": 19_742,
    "global_geometry": 316,
    "insufficient_prior_labels": 33_361,
}

LEVEL_KEYS: dict[str, tuple[str, ...]] = {
    "global_geometry": ("outcome_geometry_class",),
    "strategy": ("outcome_geometry_class", "strategy"),
    "strategy_horizon": (
        "outcome_geometry_class",
        "strategy",
        "holding_period_days",
    ),
    "strategy_horizon_symbol": (
        "outcome_geometry_class",
        "strategy",
        "holding_period_days",
        "symbol",
    ),
    "strategy_horizon_profile": (
        "outcome_geometry_class",
        "strategy",
        "holding_period_days",
        "selected_leg_count",
        "entry_dte_bucket",
        "entry_spread_bucket",
        "entry_open_interest_bucket",
        "entry_volume_bucket",
    ),
    "exact": (
        "outcome_geometry_class",
        "strategy",
        "holding_period_days",
        "symbol",
        "selected_leg_count",
        "entry_dte_bucket",
        "entry_spread_bucket",
        "entry_open_interest_bucket",
        "entry_volume_bucket",
    ),
}

OUTPUT_COLUMNS = (
    "structure_id",
    "source_strategy_candidate_id",
    "symbol",
    "decision_date",
    "strategy",
    "holding_period_days",
    "selected_leg_count",
    "outcome_geometry_class",
    "entry_dte_bucket",
    "entry_spread_bucket",
    "entry_open_interest_bucket",
    "entry_volume_bucket",
    "expectancy_status",
    "expectancy_basis_level",
    "prior_structure_count",
    "prior_label_eligible_count",
    "prior_labeled_count",
    "prior_positive_count",
    "historical_positive_outcome_probability",
    "historical_positive_outcome_probability_wilson_lower_95",
    "historical_expected_adjusted_return",
    "historical_adjusted_return_stddev",
    "historical_mean_positive_adjusted_return",
    "historical_mean_nonpositive_adjusted_return",
    "historical_expected_net_pnl_per_contract",
    "historical_profit_factor",
    "historical_label_availability_rate",
    "historical_scheduled_close_label_fraction",
    "historical_prior_close_label_fraction",
    "historical_multi_expiration_close_label_fraction",
    "historical_first_labeled_date",
    "historical_last_labeled_date",
    "historical_labeled_span_days",
    "historical_sample_count",
    "historical_confidence_tier",
)

BANNED_OUTPUT_COLUMNS = (
    "is_current_control",
    "data_state",
    "label_available_flag",
    "label_availability_class",
    "net_pnl_per_contract_dollars",
    "net_executable_adjusted_return",
    "target_positive_outcome",
    "current_outcome",
)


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
        json.dumps(dict(value), indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def write_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                seen.add(key)
                fields.append(key)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def confidence_tier(count: int | None) -> str:
    value = int(count or 0)
    if value < 100:
        return "00_unscored_lt_100"
    if value < 250:
        return "01_moderate_100_249"
    if value < 1_000:
        return "02_strong_250_999"
    if value < 5_000:
        return "03_deep_1000_4999"
    return "04_very_deep_ge_5000"


def wilson_lower_bound(positive_count: int, total_count: int, z: float = WILSON_Z) -> float | None:
    if total_count <= 0:
        return None
    probability = positive_count / total_count
    z2 = z * z
    denominator = 1.0 + z2 / total_count
    center = probability + z2 / (2.0 * total_count)
    margin = z * math.sqrt(
        probability * (1.0 - probability) / total_count
        + z2 / (4.0 * total_count * total_count)
    )
    return (center - margin) / denominator


def _latest_ready_summary(
    repo_root: Path,
    filename: str,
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
        ):
            return path, value
    raise FileNotFoundError(f"No ready {filename} satisfied the required contract.")


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    lock_summary_path, lock_summary = _latest_ready_summary(
        repo_root,
        "signalforge_all_structure_walk_forward_expectancy_basis_lock_summary.json",
        lambda value: (
            clean(((value.get("lock") or {}).get("lock_state"))) == "locked"
            and int((value.get("metrics") or {}).get(
                "eligible_with_minimum_100_prior_labels_count"
            ) or 0)
            == EXPECTED_SCORED_ROWS
            and int((value.get("metrics") or {}).get(
                "eligible_without_minimum_100_prior_labels_count"
            ) or 0)
            == EXPECTED_INSUFFICIENT_HISTORY_ROWS
            and int((((value.get("lock") or {}).get("walk_forward_contract") or {}).get(
                "minimum_prior_labeled_count"
            )) or 0)
            == MINIMUM_PRIOR_LABELED_COUNT
            and bool(((value.get("lock") or {}).get("label_contract") or {}).get(
                "multi_expiration_candidate_eligible"
            ))
            and bool(((value.get("lock") or {}).get("label_contract") or {}).get(
                "multi_expiration_exact_date_close_labels_included"
            ))
        ),
    )
    if sha256(lock_summary_path) != EXPECTED_BASIS_LOCK_SUMMARY_SHA256:
        raise ValueError(
            "Basis-lock summary changed: "
            f"expected {EXPECTED_BASIS_LOCK_SUMMARY_SHA256}, "
            f"found {sha256(lock_summary_path)}"
        )

    lock_source_path = (
        repo_root
        / "src"
        / "signalforge"
        / "backtesting"
        / "all_structure_walk_forward_expectancy_basis_lock.py"
    )
    feature_source_path = (
        repo_root
        / "src"
        / "signalforge"
        / "backtesting"
        / "all_structure_label_availability_confidence_features.py"
    )
    source_contracts = {
        lock_source_path: EXPECTED_BASIS_LOCK_SOURCE_SHA256,
        feature_source_path: EXPECTED_FEATURE_SOURCE_SHA256,
    }
    for path, expected_hash in source_contracts.items():
        if not path.is_file():
            raise FileNotFoundError(f"Required source is missing: {path}")
        actual_hash = sha256(path)
        if actual_hash != expected_hash:
            raise ValueError(
                f"Installed source changed: {path}\n"
                f"Expected: {expected_hash}\nActual:   {actual_hash}"
            )

    feature_summary_path = Path(
        clean((lock_summary.get("inputs") or {}).get("feature_summary_path"))
    )
    if not feature_summary_path.is_file():
        raise FileNotFoundError(
            f"Locked feature summary is missing: {feature_summary_path}"
        )
    if sha256(feature_summary_path) != EXPECTED_FEATURE_SUMMARY_SHA256:
        raise ValueError(
            "Locked feature summary changed: "
            f"expected {EXPECTED_FEATURE_SUMMARY_SHA256}, "
            f"found {sha256(feature_summary_path)}"
        )
    feature_summary = read_json(feature_summary_path)

    feature_glob = clean(
        (feature_summary.get("cache") or {}).get("feature_parquet_glob")
    )
    outcome_glob = clean(
        (feature_summary.get("inputs") or {}).get("merged_outcome_glob")
    )
    if not feature_glob:
        raise ValueError("Feature summary did not provide feature_parquet_glob.")
    if not outcome_glob:
        raise ValueError("Feature summary did not provide merged_outcome_glob.")

    return {
        "lock_summary_path": lock_summary_path,
        "lock_summary": lock_summary,
        "lock_source_path": lock_source_path,
        "feature_summary_path": feature_summary_path,
        "feature_summary": feature_summary,
        "feature_source_path": feature_source_path,
        "feature_glob": feature_glob.replace("\\", "/"),
        "outcome_glob": outcome_glob.replace("\\", "/"),
    }


def build_cache_key(inputs: Mapping[str, Any]) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "lock_summary_sha256": sha256(inputs["lock_summary_path"]),
        "feature_summary_sha256": sha256(inputs["feature_summary_path"]),
        "lock_source_sha256": sha256(inputs["lock_source_path"]),
        "feature_source_sha256": sha256(inputs["feature_source_path"]),
        "minimum_prior_labeled_count": MINIMUM_PRIOR_LABELED_COUNT,
        "hierarchy": list(HIERARCHY),
        "positive_outcome_sql": POSITIVE_OUTCOME_SQL,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:24]


def _open_connection(
    *,
    inputs: Mapping[str, Any],
    temp_directory: Path,
    threads: int,
    memory_limit: str,
) -> Any:
    import duckdb

    temp_directory.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect()
    connection.execute(f"PRAGMA threads={max(1, int(threads))}")
    connection.execute("PRAGMA preserve_insertion_order=false")
    connection.execute(f"PRAGMA memory_limit={sql_literal(memory_limit)}")
    connection.execute(f"PRAGMA temp_directory={sql_literal(temp_directory.as_posix())}")
    connection.execute(
        f"CREATE VIEW feature_rows AS SELECT * FROM read_parquet("
        f"{sql_literal(inputs['feature_glob'])}, hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE VIEW outcome_rows AS SELECT * FROM read_parquet("
        f"{sql_literal(inputs['outcome_glob'])}, hive_partitioning=true)"
    )
    return connection


def _build_expectancy_base(connection: Any) -> None:
    connection.execute("DROP TABLE IF EXISTS expectancy_base")
    connection.execute(
        """
        CREATE TEMP TABLE expectancy_base AS
        SELECT f.structure_id,
               f.source_strategy_candidate_id,
               f.symbol,
               f.decision_date,
               CAST(f.decision_year AS INTEGER) AS decision_year,
               f.strategy,
               CAST(f.holding_period_days AS INTEGER) AS holding_period_days,
               CAST(f.selected_leg_count AS INTEGER) AS selected_leg_count,
               f.outcome_geometry_class,
               f.entry_dte_bucket,
               f.entry_spread_bucket,
               f.entry_open_interest_bucket,
               f.entry_volume_bucket,
               CAST(f.label_eligible_flag AS INTEGER) AS label_eligible_flag,
               CAST(f.label_available_flag AS INTEGER) AS label_available_flag,
               f.reference_evidence_level_100,
               CAST(f.reference_prior_labeled_count_100 AS BIGINT)
                   AS reference_prior_labeled_count_100,
               CAST(f.is_current_control AS BOOLEAN) AS is_current_control,
               o.outcome_label_source,
               o.net_pnl_per_contract_dollars,
               o.net_executable_adjusted_return
          FROM feature_rows f
          JOIN outcome_rows o USING (structure_id)
        """
    )


def _history_table_name(level: str) -> str:
    return f"expectancy_history_{level}"


def _build_history_level(connection: Any, level: str) -> None:
    keys = LEVEL_KEYS[level]
    key_sql = ", ".join(quote_identifier(key) for key in keys)
    partition_sql = ", ".join(quote_identifier(key) for key in keys)
    table_name = _history_table_name(level)
    connection.execute(f"DROP TABLE IF EXISTS {table_name}")
    connection.execute(
        f"""
        CREATE TEMP TABLE {table_name} AS
        WITH daily AS (
            SELECT {key_sql},
                   decision_date,
                   COUNT(*)::BIGINT AS daily_structure_count,
                   SUM(label_eligible_flag)::BIGINT AS daily_label_eligible_count,
                   SUM(label_available_flag)::BIGINT AS daily_labeled_count,
                   SUM(
                       CASE WHEN label_available_flag=1
                                  AND net_pnl_per_contract_dollars>0
                            THEN 1 ELSE 0 END
                   )::BIGINT AS daily_positive_count,
                   SUM(
                       CASE WHEN label_available_flag=1
                            THEN net_executable_adjusted_return ELSE 0 END
                   )::DOUBLE AS daily_adjusted_return_sum,
                   SUM(
                       CASE WHEN label_available_flag=1
                            THEN net_executable_adjusted_return
                                 * net_executable_adjusted_return
                            ELSE 0 END
                   )::DOUBLE AS daily_adjusted_return_square_sum,
                   SUM(
                       CASE WHEN label_available_flag=1
                                  AND net_pnl_per_contract_dollars>0
                            THEN net_executable_adjusted_return ELSE 0 END
                   )::DOUBLE AS daily_positive_adjusted_return_sum,
                   SUM(
                       CASE WHEN label_available_flag=1
                                  AND net_pnl_per_contract_dollars<=0
                            THEN net_executable_adjusted_return ELSE 0 END
                   )::DOUBLE AS daily_nonpositive_adjusted_return_sum,
                   SUM(
                       CASE WHEN label_available_flag=1
                            THEN net_pnl_per_contract_dollars ELSE 0 END
                   )::DOUBLE AS daily_net_pnl_sum,
                   SUM(
                       CASE WHEN label_available_flag=1
                                  AND net_pnl_per_contract_dollars>0
                            THEN net_pnl_per_contract_dollars ELSE 0 END
                   )::DOUBLE AS daily_positive_net_pnl_sum,
                   SUM(
                       CASE WHEN label_available_flag=1
                                  AND net_pnl_per_contract_dollars<0
                            THEN -net_pnl_per_contract_dollars ELSE 0 END
                   )::DOUBLE AS daily_negative_net_pnl_abs_sum,
                   SUM(
                       CASE WHEN label_available_flag=1
                                  AND outcome_label_source='prespecified_prior_close'
                            THEN 1 ELSE 0 END
                   )::BIGINT AS daily_prior_close_label_count,
                   SUM(
                       CASE WHEN label_available_flag=1
                                  AND outcome_label_source='scheduled_close_common_date'
                            THEN 1 ELSE 0 END
                   )::BIGINT AS daily_scheduled_close_label_count,
                   SUM(
                       CASE WHEN label_available_flag=1
                                  AND outcome_label_source=
                                      'multi_expiration_exact_date_coordinated_close'
                            THEN 1 ELSE 0 END
                   )::BIGINT AS daily_multi_expiration_close_label_count
              FROM expectancy_base
             GROUP BY {key_sql},decision_date
        )
        SELECT {key_sql},
               decision_date,
               COALESCE(
                   SUM(daily_structure_count) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::BIGINT AS prior_structure_count,
               COALESCE(
                   SUM(daily_label_eligible_count) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::BIGINT AS prior_label_eligible_count,
               COALESCE(
                   SUM(daily_labeled_count) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::BIGINT AS prior_labeled_count,
               COALESCE(
                   SUM(daily_positive_count) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::BIGINT AS prior_positive_count,
               COALESCE(
                   SUM(daily_adjusted_return_sum) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::DOUBLE AS prior_adjusted_return_sum,
               COALESCE(
                   SUM(daily_adjusted_return_square_sum) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::DOUBLE AS prior_adjusted_return_square_sum,
               COALESCE(
                   SUM(daily_positive_adjusted_return_sum) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::DOUBLE AS prior_positive_adjusted_return_sum,
               COALESCE(
                   SUM(daily_nonpositive_adjusted_return_sum) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::DOUBLE AS prior_nonpositive_adjusted_return_sum,
               COALESCE(
                   SUM(daily_net_pnl_sum) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::DOUBLE AS prior_net_pnl_sum,
               COALESCE(
                   SUM(daily_positive_net_pnl_sum) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::DOUBLE AS prior_positive_net_pnl_sum,
               COALESCE(
                   SUM(daily_negative_net_pnl_abs_sum) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::DOUBLE AS prior_negative_net_pnl_abs_sum,
               COALESCE(
                   SUM(daily_prior_close_label_count) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::BIGINT AS prior_prior_close_label_count,
               COALESCE(
                   SUM(daily_scheduled_close_label_count) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::BIGINT AS prior_scheduled_close_label_count,
               COALESCE(
                   SUM(daily_multi_expiration_close_label_count) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::BIGINT AS prior_multi_expiration_close_label_count,
               MIN(
                   CASE WHEN daily_labeled_count>0 THEN decision_date ELSE NULL END
               ) OVER (
                   PARTITION BY {partition_sql}
                   ORDER BY decision_date
                   ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
               ) AS prior_first_labeled_date,
               MAX(
                   CASE WHEN daily_labeled_count>0 THEN decision_date ELSE NULL END
               ) OVER (
                   PARTITION BY {partition_sql}
                   ORDER BY decision_date
                   ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
               ) AS prior_last_labeled_date
          FROM daily
        """
    )


def _join_condition(level: str, base_alias: str, history_alias: str) -> str:
    parts = [
        f"{base_alias}.{quote_identifier(key)}="
        f"{history_alias}.{quote_identifier(key)}"
        for key in LEVEL_KEYS[level]
    ]
    parts.append(f"{base_alias}.decision_date={history_alias}.decision_date")
    return " AND ".join(parts)


def _selected_metric_case(metric: str, default_sql: str = "NULL") -> str:
    aliases = {
        "exact": "hx",
        "strategy_horizon_symbol": "hss",
        "strategy_horizon_profile": "hsp",
        "strategy_horizon": "hsh",
        "strategy": "hs",
        "global_geometry": "hg",
    }
    clauses = [
        f"WHEN b.reference_evidence_level_100={sql_literal(level)} "
        f"THEN {aliases[level]}.{metric}"
        for level in HIERARCHY
    ]
    return "CASE " + " ".join(clauses) + f" ELSE {default_sql} END"


def _raw_selected_sql(decision_year: int | None = None) -> str:
    aliases = {
        "exact": "hx",
        "strategy_horizon_symbol": "hss",
        "strategy_horizon_profile": "hsp",
        "strategy_horizon": "hsh",
        "strategy": "hs",
        "global_geometry": "hg",
    }
    joins = [
        f"LEFT JOIN {_history_table_name(level)} {aliases[level]} ON "
        f"{_join_condition(level, 'b', aliases[level])}"
        for level in HIERARCHY
    ]
    where = (
        f"WHERE b.decision_year={int(decision_year)}"
        if decision_year is not None
        else ""
    )
    metric_names = (
        "prior_structure_count",
        "prior_label_eligible_count",
        "prior_labeled_count",
        "prior_positive_count",
        "prior_adjusted_return_sum",
        "prior_adjusted_return_square_sum",
        "prior_positive_adjusted_return_sum",
        "prior_nonpositive_adjusted_return_sum",
        "prior_net_pnl_sum",
        "prior_positive_net_pnl_sum",
        "prior_negative_net_pnl_abs_sum",
        "prior_prior_close_label_count",
        "prior_scheduled_close_label_count",
        "prior_multi_expiration_close_label_count",
        "prior_first_labeled_date",
        "prior_last_labeled_date",
    )
    selected_metrics = ",\n               ".join(
        f"{_selected_metric_case(name)} AS {name}" for name in metric_names
    )
    return f"""
        SELECT b.structure_id,
               b.source_strategy_candidate_id,
               b.symbol,
               b.decision_date,
               b.decision_year,
               b.strategy,
               b.holding_period_days,
               b.selected_leg_count,
               b.outcome_geometry_class,
               b.entry_dte_bucket,
               b.entry_spread_bucket,
               b.entry_open_interest_bucket,
               b.entry_volume_bucket,
               b.reference_evidence_level_100,
               b.reference_prior_labeled_count_100,
               {selected_metrics}
          FROM expectancy_base b
          {' '.join(joins)}
          {where}
    """


def _feature_select_sql(decision_year: int | None = None) -> str:
    raw_sql = _raw_selected_sql(decision_year)
    z = WILSON_Z
    z2 = z * z
    return f"""
        WITH raw AS (
            {raw_sql}
        ), prepared AS (
            SELECT *,
                   CASE
                     WHEN reference_evidence_level_100='insufficient_prior_labels'
                       THEN 'unscored_insufficient_prior_history'
                     ELSE 'scored_walk_forward'
                   END AS expectancy_status,
                   reference_evidence_level_100 AS expectancy_basis_level,
                   CASE WHEN prior_labeled_count>0
                        THEN prior_positive_count*1.0/prior_labeled_count
                        ELSE NULL END AS probability_positive
              FROM raw
        )
        SELECT structure_id,
               source_strategy_candidate_id,
               symbol,
               decision_date,
               strategy,
               holding_period_days,
               selected_leg_count,
               outcome_geometry_class,
               entry_dte_bucket,
               entry_spread_bucket,
               entry_open_interest_bucket,
               entry_volume_bucket,
               expectancy_status,
               expectancy_basis_level,
               CASE WHEN expectancy_status='scored_walk_forward'
                    THEN prior_structure_count ELSE 0 END::BIGINT
                   AS prior_structure_count,
               CASE WHEN expectancy_status='scored_walk_forward'
                    THEN prior_label_eligible_count ELSE 0 END::BIGINT
                   AS prior_label_eligible_count,
               CASE WHEN expectancy_status='scored_walk_forward'
                    THEN prior_labeled_count ELSE 0 END::BIGINT
                   AS prior_labeled_count,
               CASE WHEN expectancy_status='scored_walk_forward'
                    THEN prior_positive_count ELSE 0 END::BIGINT
                   AS prior_positive_count,
               CASE WHEN expectancy_status='scored_walk_forward'
                    THEN probability_positive ELSE NULL END
                   AS historical_positive_outcome_probability,
               CASE
                 WHEN expectancy_status='scored_walk_forward'
                  AND prior_labeled_count>0
                 THEN GREATEST(
                     0.0,
                     LEAST(
                         1.0,
                         (
                           probability_positive
                           + {z2}/(2.0*prior_labeled_count)
                           - {z}*SQRT(
                               probability_positive*(1.0-probability_positive)
                                   /prior_labeled_count
                               + {z2}/(
                                   4.0*prior_labeled_count*prior_labeled_count
                                 )
                             )
                         )/(1.0+{z2}/prior_labeled_count)
                     )
                 )
                 ELSE NULL
               END AS historical_positive_outcome_probability_wilson_lower_95,
               CASE WHEN expectancy_status='scored_walk_forward'
                    THEN prior_adjusted_return_sum/prior_labeled_count
                    ELSE NULL END AS historical_expected_adjusted_return,
               CASE
                 WHEN expectancy_status='scored_walk_forward'
                  AND prior_labeled_count>=2
                 THEN SQRT(
                     GREATEST(
                         (
                           prior_adjusted_return_square_sum
                           - prior_adjusted_return_sum*prior_adjusted_return_sum
                             /prior_labeled_count
                         )/(prior_labeled_count-1),
                         0.0
                     )
                 )
                 ELSE NULL
               END AS historical_adjusted_return_stddev,
               CASE
                 WHEN expectancy_status='scored_walk_forward'
                  AND prior_positive_count>0
                 THEN prior_positive_adjusted_return_sum/prior_positive_count
                 ELSE NULL
               END AS historical_mean_positive_adjusted_return,
               CASE
                 WHEN expectancy_status='scored_walk_forward'
                  AND prior_labeled_count-prior_positive_count>0
                 THEN prior_nonpositive_adjusted_return_sum
                      /(prior_labeled_count-prior_positive_count)
                 ELSE NULL
               END AS historical_mean_nonpositive_adjusted_return,
               CASE WHEN expectancy_status='scored_walk_forward'
                    THEN prior_net_pnl_sum/prior_labeled_count
                    ELSE NULL END AS historical_expected_net_pnl_per_contract,
               CASE
                 WHEN expectancy_status='scored_walk_forward'
                  AND prior_negative_net_pnl_abs_sum>0
                 THEN prior_positive_net_pnl_sum/prior_negative_net_pnl_abs_sum
                 ELSE NULL
               END AS historical_profit_factor,
               CASE
                 WHEN expectancy_status='scored_walk_forward'
                  AND prior_label_eligible_count>0
                 THEN prior_labeled_count*1.0/prior_label_eligible_count
                 ELSE NULL
               END AS historical_label_availability_rate,
               CASE
                 WHEN expectancy_status='scored_walk_forward'
                  AND prior_labeled_count>0
                 THEN prior_scheduled_close_label_count*1.0/prior_labeled_count
                 ELSE NULL
               END AS historical_scheduled_close_label_fraction,
               CASE
                 WHEN expectancy_status='scored_walk_forward'
                  AND prior_labeled_count>0
                 THEN prior_prior_close_label_count*1.0/prior_labeled_count
                 ELSE NULL
               END AS historical_prior_close_label_fraction,
               CASE
                 WHEN expectancy_status='scored_walk_forward'
                  AND prior_labeled_count>0
                 THEN prior_multi_expiration_close_label_count
                      *1.0/prior_labeled_count
                 ELSE NULL
               END AS historical_multi_expiration_close_label_fraction,
               CASE WHEN expectancy_status='scored_walk_forward'
                    THEN prior_first_labeled_date ELSE NULL END
                   AS historical_first_labeled_date,
               CASE WHEN expectancy_status='scored_walk_forward'
                    THEN prior_last_labeled_date ELSE NULL END
                   AS historical_last_labeled_date,
               CASE
                 WHEN expectancy_status='scored_walk_forward'
                  AND prior_first_labeled_date IS NOT NULL
                  AND prior_last_labeled_date IS NOT NULL
                 THEN DATE_DIFF(
                     'day',
                     prior_first_labeled_date,
                     prior_last_labeled_date
                 )
                 ELSE NULL
               END AS historical_labeled_span_days,
               CASE WHEN expectancy_status='scored_walk_forward'
                    THEN prior_labeled_count ELSE 0 END::BIGINT
                   AS historical_sample_count,
               CASE
                 WHEN expectancy_status<>'scored_walk_forward'
                   THEN '00_unscored_lt_100'
                 WHEN prior_labeled_count<250
                   THEN '01_moderate_100_249'
                 WHEN prior_labeled_count<1000
                   THEN '02_strong_250_999'
                 WHEN prior_labeled_count<5000
                   THEN '03_deep_1000_4999'
                 ELSE '04_very_deep_ge_5000'
               END AS historical_confidence_tier
          FROM prepared
    """


def partition_path(cache_root: Path, decision_year: int) -> Path:
    return (
        cache_root
        / "parquet"
        / "features"
        / f"decision_year={int(decision_year)}"
        / "part-00000.parquet"
    )


def checkpoint_path(cache_root: Path) -> Path:
    return cache_root / "signalforge_walk_forward_probability_return_checkpoint.json"


def load_checkpoint(
    *,
    cache_root: Path,
    cache_key: str,
    inputs: Mapping[str, Any],
) -> dict[str, Any]:
    path = checkpoint_path(cache_root)
    if path.is_file():
        value = read_json(path)
        if clean(value.get("cache_key")) != cache_key:
            raise ValueError(f"Checkpoint cache key mismatch: {path}")
        if not isinstance(value.get("partitions"), dict):
            raise ValueError(f"Checkpoint partitions payload is invalid: {path}")
        return value

    value = {
        "artifact_type": CACHE_ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "cache_key": cache_key,
        "created_utc": utc_stamp(),
        "updated_utc": utc_stamp(),
        "inputs": {
            "lock_summary_sha256": sha256(inputs["lock_summary_path"]),
            "feature_summary_sha256": sha256(inputs["feature_summary_path"]),
            "lock_source_sha256": sha256(inputs["lock_source_path"]),
            "feature_source_sha256": sha256(inputs["feature_source_path"]),
        },
        "partitions": {},
        "canonical_mutation_policy": "none",
        "expectancy_trained": False,
        "promotion_performed": False,
        "commit_performed": False,
    }
    write_json(path, value)
    return value


def partition_valid(
    cache_root: Path,
    entry: Mapping[str, Any],
    expected_rows: int,
) -> bool:
    if clean(entry.get("state")) != "complete":
        return False
    relative_path = clean(entry.get("relative_path"))
    if not relative_path:
        return False
    path = cache_root / relative_path
    return (
        path.is_file()
        and int(entry.get("row_count") or -1) == expected_rows
        and int(entry.get("bytes") or -1) == path.stat().st_size
        and clean(entry.get("sha256")) == sha256(path)
    )


def _write_partition(
    *,
    connection: Any,
    cache_root: Path,
    decision_year: int,
    expected_rows: int,
) -> dict[str, Any]:
    started = time.monotonic()
    destination = partition_path(cache_root, decision_year)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name("part-00000.tmp.parquet")
    if temporary.exists():
        temporary.unlink()

    select_sql = _feature_select_sql(decision_year)
    observed_rows = int(
        connection.execute(f"SELECT COUNT(*) FROM ({select_sql})").fetchone()[0]
    )
    if observed_rows != expected_rows:
        raise ValueError(
            f"Feature rows for {decision_year} changed: "
            f"expected {expected_rows}, found {observed_rows}"
        )

    connection.execute(
        f"""
        COPY (
            SELECT * 
              FROM ({select_sql})
             ORDER BY structure_id
        ) TO {sql_literal(temporary.as_posix())}
        (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)
        """
    )
    os.replace(temporary, destination)

    status_counts = {
        clean(status): int(count)
        for status, count in connection.execute(
            f"""
            SELECT expectancy_status,COUNT(*)::BIGINT
              FROM ({select_sql})
             GROUP BY 1
             ORDER BY 1
            """
        ).fetchall()
    }
    return {
        "state": "complete",
        "decision_year": int(decision_year),
        "row_count": observed_rows,
        "status_counts": status_counts,
        "bytes": destination.stat().st_size,
        "sha256": sha256(destination),
        "runtime_seconds": time.monotonic() - started,
        "relative_path": str(destination.relative_to(cache_root)),
        "completed_utc": utc_stamp(),
    }


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _relation_columns(connection: Any, relation: str) -> list[str]:
    return [clean(row[0]) for row in connection.execute(f"DESCRIBE {relation}").fetchall()]


def run_materialization(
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
    cache_key = build_cache_key(inputs)
    cache_root = (
        repo_root
        / "artifacts"
        / "walk_forward_probability_return_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)
    checkpoint = load_checkpoint(
        cache_root=cache_root,
        cache_key=cache_key,
        inputs=inputs,
    )

    connection = _open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )

    print(f"[cache] key={cache_key} root={cache_root}", flush=True)
    print("[base] joining expanded candidate features to merged outcomes", flush=True)
    _build_expectancy_base(connection)

    base_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN outcome_geometry_class='same_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN outcome_geometry_class='multi_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(label_available_flag)::BIGINT,
               SUM(CASE WHEN label_available_flag=1
                              AND net_pnl_per_contract_dollars IS NULL
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN label_available_flag=1
                              AND net_executable_adjusted_return IS NULL
                        THEN 1 ELSE 0 END)::BIGINT
          FROM expectancy_base
        """
    ).fetchone()

    for index, level in enumerate(HIERARCHY, start=1):
        print(
            f"[history {index}/{len(HIERARCHY)}] level={level}",
            flush=True,
        )
        _build_history_level(connection, level)

    earliest_history_violations: dict[str, int] = {}
    for level in HIERARCHY:
        table = _history_table_name(level)
        keys = LEVEL_KEYS[level]
        key_sql = ", ".join(quote_identifier(key) for key in keys)
        join_parts = [
            f"h.{quote_identifier(key)}=m.{quote_identifier(key)}"
            for key in keys
        ]
        join_parts.append("h.decision_date=m.minimum_decision_date")
        earliest_history_violations[level] = int(
            connection.execute(
                f"""
                SELECT COUNT(*)::BIGINT
                  FROM {table} h
                  JOIN (
                        SELECT {key_sql},
                               MIN(decision_date) AS minimum_decision_date
                          FROM {table}
                         GROUP BY {key_sql}
                       ) m
                    ON {' AND '.join(join_parts)}
                 WHERE h.prior_structure_count<>0
                    OR h.prior_label_eligible_count<>0
                    OR h.prior_labeled_count<>0
                    OR h.prior_positive_count<>0
                    OR h.prior_adjusted_return_sum<>0
                    OR h.prior_net_pnl_sum<>0
                """
            ).fetchone()[0]
        )

    year_counts = {
        int(year): int(count)
        for year, count in connection.execute(
            """
            SELECT decision_year,COUNT(*)::BIGINT
              FROM expectancy_base
             GROUP BY 1
             ORDER BY 1
            """
        ).fetchall()
    }
    if sum(year_counts.values()) != EXPECTED_TOTAL_ROWS:
        raise ValueError(f"Year counts do not total {EXPECTED_TOTAL_ROWS}: {year_counts}")

    partition_rows: list[dict[str, Any]] = []
    built = 0
    resumed = 0
    for index, (decision_year, expected_rows) in enumerate(year_counts.items(), start=1):
        existing = (checkpoint.get("partitions") or {}).get(str(decision_year)) or {}
        if partition_valid(cache_root, existing, expected_rows):
            partition_rows.append(dict(existing))
            resumed += 1
            print(
                f"[partition {index}/{len(year_counts)}] "
                f"year={decision_year} resume rows={expected_rows:,}",
                flush=True,
            )
            continue

        print(
            f"[partition {index}/{len(year_counts)}] "
            f"year={decision_year} build rows={expected_rows:,}",
            flush=True,
        )
        entry = _write_partition(
            connection=connection,
            cache_root=cache_root,
            decision_year=decision_year,
            expected_rows=expected_rows,
        )
        checkpoint.setdefault("partitions", {})[str(decision_year)] = entry
        checkpoint["updated_utc"] = utc_stamp()
        write_json(checkpoint_path(cache_root), checkpoint)
        partition_rows.append(entry)
        built += 1
        print(
            f"[partition {index}/{len(year_counts)}] year={decision_year} "
            f"complete seconds={entry['runtime_seconds']:.3f}",
            flush=True,
        )

    output_glob = (
        cache_root
        / "parquet"
        / "features"
        / "decision_year=*"
        / "*.parquet"
    ).as_posix()
    connection.execute(
        f"CREATE VIEW output_features AS SELECT * FROM read_parquet("
        f"{sql_literal(output_glob)}, hive_partitioning=true)"
    )

    print("[validate] reconciling walk-forward feature warehouse", flush=True)
    counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN expectancy_status='scored_walk_forward'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN expectancy_status=
                                  'unscored_insufficient_prior_history'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN outcome_geometry_class='multi_expiration'
                              AND expectancy_status
                                  NOT IN (
                                      'scored_walk_forward',
                                      'unscored_insufficient_prior_history'
                                  )
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN expectancy_status='scored_walk_forward'
                              AND prior_labeled_count<100
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN expectancy_status<>'scored_walk_forward'
                              AND (
                                historical_positive_outcome_probability IS NOT NULL
                                OR historical_expected_adjusted_return IS NOT NULL
                                OR historical_expected_net_pnl_per_contract IS NOT NULL
                              )
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN expectancy_status='scored_walk_forward'
                              AND (
                                historical_positive_outcome_probability IS NULL
                                OR historical_expected_adjusted_return IS NULL
                                OR historical_adjusted_return_stddev IS NULL
                                OR historical_expected_net_pnl_per_contract IS NULL
                                OR historical_label_availability_rate IS NULL
                              )
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN expectancy_status='scored_walk_forward'
                              AND (
                                historical_positive_outcome_probability<0
                                OR historical_positive_outcome_probability>1
                                OR historical_positive_outcome_probability_wilson_lower_95<0
                                OR historical_positive_outcome_probability_wilson_lower_95>1
                                OR prior_positive_count>prior_labeled_count
                                OR prior_labeled_count<>historical_sample_count
                              )
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN expectancy_status='scored_walk_forward'
                              AND ABS(
                                  COALESCE(
                                      historical_scheduled_close_label_fraction,
                                      0
                                  )
                                  +COALESCE(
                                      historical_prior_close_label_fraction,
                                      0
                                  )
                                  +COALESCE(
                                      historical_multi_expiration_close_label_fraction,
                                      0
                                  )
                                  -1.0
                              )>1e-9
                        THEN 1 ELSE 0 END)::BIGINT
          FROM output_features
        """
    ).fetchone()

    constraint_diagnostics = connection.execute(
        """
        SELECT
          SUM(
              CASE WHEN expectancy_status='scored_walk_forward'
                         AND (
                           historical_positive_outcome_probability<0
                           OR historical_positive_outcome_probability>1
                         )
                   THEN 1 ELSE 0 END
          )::BIGINT AS probability_range_violation_count,
          SUM(
              CASE WHEN expectancy_status='scored_walk_forward'
                         AND (
                           historical_positive_outcome_probability_wilson_lower_95<0
                           OR historical_positive_outcome_probability_wilson_lower_95>1
                         )
                   THEN 1 ELSE 0 END
          )::BIGINT AS wilson_range_violation_count,
          SUM(
              CASE WHEN expectancy_status='scored_walk_forward'
                         AND prior_positive_count>prior_labeled_count
                   THEN 1 ELSE 0 END
          )::BIGINT AS positive_count_violation_count,
          SUM(
              CASE WHEN expectancy_status='scored_walk_forward'
                         AND prior_labeled_count<>historical_sample_count
                   THEN 1 ELSE 0 END
          )::BIGINT AS sample_count_violation_count,
          MIN(
              CASE WHEN expectancy_status='scored_walk_forward'
                   THEN historical_positive_outcome_probability END
          ) AS minimum_positive_probability,
          MAX(
              CASE WHEN expectancy_status='scored_walk_forward'
                   THEN historical_positive_outcome_probability END
          ) AS maximum_positive_probability,
          MIN(
              CASE WHEN expectancy_status='scored_walk_forward'
                   THEN historical_positive_outcome_probability_wilson_lower_95 END
          ) AS minimum_wilson_lower_95,
          MAX(
              CASE WHEN expectancy_status='scored_walk_forward'
                   THEN historical_positive_outcome_probability_wilson_lower_95 END
          ) AS maximum_wilson_lower_95
          FROM output_features
        """
    ).fetchone()

    selected_count_mismatch = int(
        connection.execute(
            """
            SELECT COUNT(*)::BIGINT
              FROM output_features o
              JOIN feature_rows f USING (structure_id)
             WHERE (
                    o.expectancy_status='scored_walk_forward'
                    AND o.prior_labeled_count<>f.reference_prior_labeled_count_100
                   )
                OR (
                    o.expectancy_status='unscored_insufficient_prior_history'
                    AND f.reference_evidence_level_100<>
                        'insufficient_prior_labels'
                   )
                OR (
                    o.expectancy_status='scored_walk_forward'
                    AND o.expectancy_basis_level<>f.reference_evidence_level_100
                   )
            """
        ).fetchone()[0]
    )

    level_counts = {
        clean(level): int(count)
        for level, count in connection.execute(
            """
            SELECT expectancy_basis_level,COUNT(*)::BIGINT
              FROM output_features
             GROUP BY 1
             ORDER BY 1
            """
        ).fetchall()
    }
    expected_level_counts = dict(EXPECTED_CHOSEN_LEVEL_COUNTS)

    output_columns = _relation_columns(connection, "output_features")
    missing_output_columns = [
        column for column in OUTPUT_COLUMNS if column not in output_columns
    ]
    banned_columns_present = [
        column for column in BANNED_OUTPUT_COLUMNS if column in output_columns
    ]

    by_status_path = (
        output_dir / "signalforge_walk_forward_expectancy_feature_status_counts.csv"
    )
    write_csv(
        by_status_path,
        _query_dicts(
            connection,
            """
            SELECT expectancy_status,expectancy_basis_level,
                   COUNT(*)::BIGINT AS structure_count,
                   MEDIAN(prior_labeled_count) AS median_prior_labeled_count,
                   AVG(historical_positive_outcome_probability)
                       AS average_historical_positive_probability,
                   MEDIAN(historical_positive_outcome_probability)
                       AS median_historical_positive_probability,
                   AVG(historical_expected_adjusted_return)
                       AS average_historical_expected_adjusted_return,
                   MEDIAN(historical_expected_adjusted_return)
                       AS median_historical_expected_adjusted_return
              FROM output_features
             GROUP BY 1,2
             ORDER BY 1,2
            """,
        ),
    )
    by_year_path = (
        output_dir / "signalforge_walk_forward_expectancy_features_by_year.csv"
    )
    write_csv(
        by_year_path,
        _query_dicts(
            connection,
            """
            SELECT decision_year,expectancy_status,
                   COUNT(*)::BIGINT AS structure_count,
                   AVG(historical_positive_outcome_probability)
                       AS average_historical_positive_probability,
                   MEDIAN(historical_positive_outcome_probability)
                       AS median_historical_positive_probability,
                   quantile_cont(
                       historical_positive_outcome_probability,0.10
                   ) AS p10_historical_positive_probability,
                   quantile_cont(
                       historical_positive_outcome_probability,0.90
                   ) AS p90_historical_positive_probability,
                   AVG(historical_expected_adjusted_return)
                       AS average_historical_expected_adjusted_return
              FROM output_features
             GROUP BY 1,2
             ORDER BY 1,2
            """,
        ),
    )
    by_strategy_path = (
        output_dir
        / "signalforge_walk_forward_expectancy_features_by_strategy_horizon.csv"
    )
    write_csv(
        by_strategy_path,
        _query_dicts(
            connection,
            """
            SELECT strategy,holding_period_days,expectancy_status,
                   COUNT(*)::BIGINT AS structure_count,
                   AVG(historical_positive_outcome_probability)
                       AS average_historical_positive_probability,
                   MEDIAN(historical_positive_outcome_probability)
                       AS median_historical_positive_probability,
                   AVG(historical_expected_adjusted_return)
                       AS average_historical_expected_adjusted_return,
                   MEDIAN(historical_expected_adjusted_return)
                       AS median_historical_expected_adjusted_return,
                   MEDIAN(prior_labeled_count) AS median_prior_labeled_count
              FROM output_features
             GROUP BY 1,2,3
             ORDER BY 1,2,3
            """,
        ),
    )
    candidate_type_path = (
        output_dir
        / "signalforge_walk_forward_expectancy_features_candidate_type_audit.csv"
    )
    write_csv(
        candidate_type_path,
        _query_dicts(
            connection,
            """
            SELECT CASE WHEN b.is_current_control THEN 'current_control'
                        ELSE 'expanded_alternative' END AS candidate_type,
                   o.expectancy_status,
                   COUNT(*)::BIGINT AS structure_count,
                   AVG(o.historical_positive_outcome_probability)
                       AS average_historical_positive_probability,
                   MEDIAN(o.historical_positive_outcome_probability)
                       AS median_historical_positive_probability,
                   AVG(o.historical_expected_adjusted_return)
                       AS average_historical_expected_adjusted_return
              FROM output_features o
              JOIN expectancy_base b USING (structure_id)
             GROUP BY 1,2
             ORDER BY 1,2
            """,
        ),
    )
    source_mix_path = (
        output_dir
        / "signalforge_walk_forward_expectancy_historical_label_source_mix.csv"
    )
    write_csv(
        source_mix_path,
        _query_dicts(
            connection,
            """
            SELECT expectancy_basis_level,
                   COUNT(*)::BIGINT AS scored_structure_count,
                   AVG(historical_scheduled_close_label_fraction)
                       AS average_scheduled_close_label_fraction,
                   AVG(historical_prior_close_label_fraction)
                       AS average_prior_close_label_fraction,
                   AVG(
                       historical_multi_expiration_close_label_fraction
                   ) AS average_multi_expiration_close_label_fraction,
                   MEDIAN(historical_label_availability_rate)
                       AS median_historical_label_availability_rate,
                   MEDIAN(historical_labeled_span_days)
                       AS median_historical_labeled_span_days
              FROM output_features
             WHERE expectancy_status='scored_walk_forward'
             GROUP BY 1
             ORDER BY 1
            """,
        ),
    )
    partition_manifest_path = (
        output_dir
        / "signalforge_walk_forward_expectancy_feature_partition_manifest.csv"
    )
    write_csv(partition_manifest_path, partition_rows)

    probability_constraint_path = (
        output_dir
        / "signalforge_walk_forward_expectancy_probability_constraint_diagnostics.csv"
    )
    write_csv(
        probability_constraint_path,
        [
            {
                "probability_range_violation_count":
                    int(constraint_diagnostics[0] or 0),
                "wilson_range_violation_count":
                    int(constraint_diagnostics[1] or 0),
                "positive_count_violation_count":
                    int(constraint_diagnostics[2] or 0),
                "sample_count_violation_count":
                    int(constraint_diagnostics[3] or 0),
                "minimum_positive_probability": constraint_diagnostics[4],
                "maximum_positive_probability": constraint_diagnostics[5],
                "minimum_wilson_lower_95": constraint_diagnostics[6],
                "maximum_wilson_lower_95": constraint_diagnostics[7],
                "wilson_boundary_policy": "clamp_to_closed_unit_interval",
            }
        ],
    )

    checks = {
        "base_rows_exact": int(base_counts[0]) == EXPECTED_TOTAL_ROWS,
        "base_ids_unique": int(base_counts[1]) == EXPECTED_TOTAL_ROWS,
        "base_same_expiration_exact": int(base_counts[2])
        == EXPECTED_SAME_EXPIRATION_ROWS,
        "base_multi_expiration_exact": int(base_counts[3])
        == EXPECTED_MULTI_EXPIRATION_ROWS,
        "base_labeled_rows_exact": int(base_counts[4]) == EXPECTED_LABELED_ROWS,
        "complete_label_pnl_nonnull": int(base_counts[5] or 0) == 0,
        "complete_label_return_nonnull": int(base_counts[6] or 0) == 0,
        "earliest_group_history_zero": all(
            value == 0 for value in earliest_history_violations.values()
        ),
        "output_rows_exact": int(counts[0]) == EXPECTED_TOTAL_ROWS,
        "output_ids_unique": int(counts[1]) == EXPECTED_TOTAL_ROWS,
        "scored_rows_exact": int(counts[2]) == EXPECTED_SCORED_ROWS,
        "insufficient_history_rows_exact": int(counts[3])
        == EXPECTED_INSUFFICIENT_HISTORY_ROWS,
        "unscored_multi_expiration_rows_zero": int(counts[4])
        == EXPECTED_UNSCORED_MULTI_EXPIRATION_ROWS,
        "scored_minimum_count_exact": int(counts[5] or 0) == 0,
        "unscored_statistics_null": int(counts[6] or 0) == 0,
        "scored_core_statistics_nonnull": int(counts[7] or 0) == 0,
        "scored_probability_constraints_exact": (
            int(counts[8] or 0) == 0
            and int(constraint_diagnostics[0] or 0) == 0
            and int(constraint_diagnostics[1] or 0) == 0
            and int(constraint_diagnostics[2] or 0) == 0
            and int(constraint_diagnostics[3] or 0) == 0
        ),
        "historical_label_source_fractions_complete":
            int(counts[9] or 0) == 0,
        "selected_reference_count_and_level_parity": selected_count_mismatch == 0,
        "chosen_level_counts_exact": level_counts == expected_level_counts,
        "required_output_columns_present": not missing_output_columns,
        "banned_current_outcome_columns_absent": not banned_columns_present,
        "partition_rows_exact": sum(
            int(row["row_count"]) for row in partition_rows
        )
        == EXPECTED_TOTAL_ROWS,
        "canonical_mutation_not_performed": True,
        "expectancy_model_not_trained": True,
        "promotion_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    checkpoint_snapshot_path = (
        output_dir
        / "signalforge_walk_forward_expectancy_feature_checkpoint_snapshot.json"
    )
    write_json(checkpoint_snapshot_path, checkpoint)

    success_path = cache_root / "_SUCCESS.json"
    summary_path = (
        output_dir
        / "signalforge_all_structure_walk_forward_probability_return_distribution_features_summary.json"
    )
    summary = {
        "adapter_type":
            "all_structure_walk_forward_probability_return_distribution_features_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "contract":
            "all_structure_walk_forward_probability_return_distribution_features",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "basis_lock_summary_path": str(inputs["lock_summary_path"]),
            "basis_lock_summary_sha256": sha256(inputs["lock_summary_path"]),
            "basis_lock_source_path": str(inputs["lock_source_path"]),
            "basis_lock_source_sha256": sha256(inputs["lock_source_path"]),
            "feature_summary_path": str(inputs["feature_summary_path"]),
            "feature_summary_sha256": sha256(inputs["feature_summary_path"]),
            "feature_source_path": str(inputs["feature_source_path"]),
            "feature_source_sha256": sha256(inputs["feature_source_path"]),
            "input_feature_parquet_glob": inputs["feature_glob"],
            "merged_outcome_parquet_glob": inputs["outcome_glob"],
        },
        "feature_contract": {
            "all_structure_candidates_retained": True,
            "primary_rank_feature":
                "historical_positive_outcome_probability",
            "positive_outcome_definition":
                "net_pnl_per_contract_dollars_strictly_greater_than_zero",
            "minimum_prior_labeled_count": MINIMUM_PRIOR_LABELED_COUNT,
            "fallback_hierarchy": list(HIERARCHY),
            "history_cutoff":
                "labeled_outcome_decision_date_strictly_less_than_candidate_decision_date",
            "same_day_labels_excluded": True,
            "future_labels_excluded": True,
            "current_outcome_columns_present_in_feature_output": False,
            "candidate_type_present_in_feature_output": False,
            "candidate_type_used_only_for_audit_report": True,
            "positive_or_negative_expectancy_used_as_filter": False,
            "insufficient_history_candidates_retained": True,
            "multi_expiration_candidates_retained": True,
            "multi_expiration_candidates_scored": True,
            "expected_adjusted_return_secondary_feature": True,
            "return_dispersion_feature":
                "historical_adjusted_return_stddev",
            "wilson_lower_bound_boundary_policy":
                "clamp_floating_point_result_to_closed_unit_interval",
            "confidence_features": [
                "historical_sample_count",
                "historical_confidence_tier",
                "historical_label_availability_rate",
                "historical_positive_outcome_probability_wilson_lower_95",
                "historical_labeled_span_days",
            ],
        },
        "metrics": {
            "feature_row_count": int(counts[0]),
            "unique_structure_id_count": int(counts[1]),
            "scored_walk_forward_count": int(counts[2]),
            "unscored_insufficient_prior_history_count": int(counts[3]),
            "unscored_multi_expiration_count": int(counts[4]),
            "scored_fraction_of_all_structures":
                EXPECTED_SCORED_ROWS / EXPECTED_TOTAL_ROWS,
            "historical_label_source_fraction_violation_count":
                int(counts[9] or 0),
            "chosen_level_counts": level_counts,
            "selected_reference_count_mismatch_count": selected_count_mismatch,
            "probability_range_violation_count":
                int(constraint_diagnostics[0] or 0),
            "wilson_range_violation_count":
                int(constraint_diagnostics[1] or 0),
            "positive_count_violation_count":
                int(constraint_diagnostics[2] or 0),
            "sample_count_violation_count":
                int(constraint_diagnostics[3] or 0),
            "minimum_positive_probability": constraint_diagnostics[4],
            "maximum_positive_probability": constraint_diagnostics[5],
            "minimum_wilson_lower_95": constraint_diagnostics[6],
            "maximum_wilson_lower_95": constraint_diagnostics[7],
            "earliest_history_violation_counts":
                earliest_history_violations,
            "built_partition_count": built,
            "resumed_partition_count": resumed,
            "output_column_count": len(output_columns),
            "missing_required_output_columns": missing_output_columns,
            "banned_output_columns_present": banned_columns_present,
        },
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
            "feature_parquet_glob": output_glob,
            "checkpoint_path": str(checkpoint_path(cache_root)),
            "success_path": str(success_path),
        },
        "paths": {
            "status_counts": str(by_status_path),
            "by_year": str(by_year_path),
            "by_strategy_horizon": str(by_strategy_path),
            "candidate_type_audit": str(candidate_type_path),
            "historical_label_source_mix": str(source_mix_path),
            "partition_manifest": str(partition_manifest_path),
            "probability_constraint_diagnostics":
                str(probability_constraint_path),
            "checkpoint_snapshot": str(checkpoint_snapshot_path),
            "summary": str(summary_path),
        },
        "assessment": {
            "selection_replay_authorized": not blockers,
            "expectancy_model_training_authorized": False,
            "interpretation": (
                "Each same- and multi-expiration candidate now carries strictly "
                "prior-date positive-outcome probability, expected return, return "
                "dispersion and confidence features under the locked hierarchy. "
                "Current outcome values and candidate type are absent from the feature "
                "warehouse."
            ),
        },
        "recommended_next_action": (
            "run a historical grouped ranking replay that keeps every rule-compliant "
            "same- and multi-expiration candidate, ranks scored candidates first by "
            "historical positive-outcome probability and then by prespecified secondary "
            "features, and retains the 33,361 insufficient-history candidates with an "
            "explicit unscored status."
            if not blockers
            else "resolve walk-forward feature blockers before ranking replay."
        ),
        "canonical_mutation_policy": "none",
        "feature_materialization_performed": True,
        "expectancy_trained": False,
        "training_authorized": False,
        "selection_replay_authorized": not blockers,
        "paper_candidate_lock_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)

    if not blockers:
        write_json(
            success_path,
            {
                "artifact_type":
                    "signalforge_all_structure_walk_forward_probability_return_distribution_features_success",
                "schema_version": SCHEMA_VERSION,
                "cache_key": cache_key,
                "completed_utc": utc_stamp(),
                "feature_row_count": int(counts[0]),
                "scored_walk_forward_count": int(counts[2]),
                "unscored_insufficient_prior_history_count": int(counts[3]),
                "unscored_multi_expiration_count": int(counts[4]),
                "summary_path": str(summary_path),
                "canonical_mutation_policy": "none",
                "expectancy_trained": False,
                "promotion_performed": False,
                "commit_performed": False,
            },
        )

    connection.close()

    print("", flush=True)
    print("--- walk-forward probability/return features compact ---", flush=True)
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(f"feature_row_count: {int(counts[0]):,}", flush=True)
    print(f"scored_walk_forward_count: {int(counts[2]):,}", flush=True)
    print(
        "unscored_insufficient_prior_history_count: "
        f"{int(counts[3]):,}",
        flush=True,
    )
    print(
        f"unscored_multi_expiration_count: {int(counts[4]):,}",
        flush=True,
    )
    print(
        "selected_reference_count_mismatch_count: "
        f"{selected_count_mismatch:,}",
        flush=True,
    )
    print(
        "selection_replay_authorized: "
        f"{summary['selection_replay_authorized']}",
        flush=True,
    )
    print("expectancy_model_training_authorized: False", flush=True)
    print(f"recommended_next_action: {summary['recommended_next_action']}", flush=True)
    return summary
