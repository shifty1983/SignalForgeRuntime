from __future__ import annotations

import csv
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from signalforge.engines.strategy_selection.historical_probability_expectancy import (
    FEATURE_VERSION,
    HistoricalExpectancyPolicy,
    expectancy_projection_sql,
)

SCHEMA_VERSION = "signalforge_all_structure_walk_forward_expectancy_features.v1"
ARTIFACT_TYPE = "signalforge_all_structure_walk_forward_expectancy_features"
CACHE_ARTIFACT_TYPE = "signalforge_all_structure_expectancy_feature_cache"
EXPECTED_STRUCTURES = 6_023_199
EXPECTED_COMPLETE_OUTCOMES = 816_462
EXPECTED_CONTROLS = 77_470
EXPECTED_MATERIALIZATION_SOURCE_SHA256 = "7a2ae5ddd22fadf1fb1517ca37c7e5d65e1e0274fd35d98eb4b89ae7fd17a5bb"
REQUIRED_OUTCOME_COLUMNS = {
    "structure_id", "source_strategy_candidate_id", "symbol", "decision_date", "decision_year",
    "strategy", "holding_period_days", "lifecycle_policy_id", "is_current_control", "target_exit_date",
    "earliest_expiration", "expiration_count", "selected_leg_count", "selected_exit_date", "data_state",
    "net_executable_adjusted_return",
}
FORBIDDEN_FEATURE_COLUMNS = {
    "data_state", "selected_exit_date", "selected_source_layer_id", "entry_net_executable_debit",
    "exit_strategy_executable_value", "round_trip_fees_per_contract_dollars", "net_pnl_per_contract_dollars",
    "executable_risk_capital_per_contract_dollars", "net_executable_adjusted_return", "maximum_relative_spread",
}


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical_json(value: Mapping[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected object: {path}")
    return value


def write_json_atomic(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def write_csv(path: Path, rows: list[Mapping[str, Any]]) -> None:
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


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def discover_ready_materialization_summary(repo_root: Path) -> tuple[Path, dict[str, Any]]:
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob("signalforge_all_structure_bulk_outcome_materialization_summary.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            summary = read_json(path)
        except Exception:
            continue
        metrics = summary.get("metrics") or {}
        checks = summary.get("checks") or {}
        cache = summary.get("cache") or {}
        if not (
            summary.get("is_ready") is True
            and int(summary.get("blocker_count") or 0) == 0
            and checks.get("materialized_rows_exact") is True
            and checks.get("materialized_ids_unique") is True
            and checks.get("materialized_control_parity_exact") is True
            and int(metrics.get("materialized_row_count") or 0) == EXPECTED_STRUCTURES
            and int(metrics.get("complete_outcome_count") or 0) == EXPECTED_COMPLETE_OUTCOMES
            and int(metrics.get("materialized_current_control_count") or 0) == EXPECTED_CONTROLS
        ):
            continue
        outcome_glob = clean(cache.get("parquet_glob"))
        success_path = Path(clean(cache.get("success_path")))
        if outcome_glob and success_path.is_file():
            return path, summary
    raise FileNotFoundError("No ready all-structure bulk outcome materialization summary was found.")


def validate_input_contract(repo_root: Path) -> dict[str, Any]:
    summary_path, summary = discover_ready_materialization_summary(repo_root)
    cache = summary["cache"]
    success_path = Path(clean(cache["success_path"]))
    source_path = repo_root / "src" / "signalforge" / "backtesting" / "all_structure_bulk_outcome_materialization.py"
    if not source_path.is_file():
        raise FileNotFoundError(f"Installed materialization source is missing: {source_path}")
    source_hash = sha256(source_path)
    if source_hash != EXPECTED_MATERIALIZATION_SOURCE_SHA256:
        raise ValueError(
            "Installed all-structure outcome materialization source differs from the source that produced the ready cache. "
            f"Expected {EXPECTED_MATERIALIZATION_SOURCE_SHA256}, found {source_hash}."
        )
    success = read_json(success_path)
    if int(success.get("materialized_row_count") or 0) != EXPECTED_STRUCTURES:
        raise ValueError(f"Outcome cache success marker has an unexpected row count: {success_path}")
    if int(success.get("complete_outcome_count") or 0) != EXPECTED_COMPLETE_OUTCOMES:
        raise ValueError(f"Outcome cache success marker has an unexpected complete count: {success_path}")
    return {
        "materialization_summary_path": str(summary_path.resolve()),
        "materialization_summary_sha256": sha256(summary_path),
        "materialization_source_path": str(source_path.resolve()),
        "materialization_source_sha256": source_hash,
        "outcome_cache_key": clean(cache["cache_key"]),
        "outcome_cache_root": clean(cache["cache_root"]),
        "outcome_parquet_glob": clean(cache["parquet_glob"]),
        "outcome_success_path": str(success_path.resolve()),
        "outcome_success_sha256": sha256(success_path),
        "source_year_counts": {str(k): int(v) for k, v in (summary.get("metrics", {}).get("observed_year_counts") or {}).items()},
        "policy_contract": dict(summary.get("policy_contract") or {}),
    }


def build_cache_key(input_contract: Mapping[str, Any], policy: HistoricalExpectancyPolicy) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "feature_version": FEATURE_VERSION,
        "materialization_summary_sha256": input_contract["materialization_summary_sha256"],
        "outcome_success_sha256": input_contract["outcome_success_sha256"],
        "policy": {
            "minimum_scope_sample_count": policy.minimum_scope_sample_count,
            "shrinkage_prior_count": policy.shrinkage_prior_count,
            "positive_return_threshold": policy.positive_return_threshold,
        },
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()[:24]


def feature_partition_path(cache_root: Path, year: int) -> Path:
    return cache_root / "parquet" / "features" / f"decision_year={int(year)}" / "part-00000.parquet"


def feature_glob(cache_root: Path) -> str:
    return str((cache_root / "parquet" / "features" / "decision_year=*" / "*.parquet").resolve()).replace("\\", "/")


def checkpoint_path(cache_root: Path) -> Path:
    return cache_root / "signalforge_all_structure_expectancy_feature_checkpoint.json"


def database_path(cache_root: Path) -> Path:
    return cache_root / "work" / "expectancy_statistics.duckdb"


def load_or_initialize_checkpoint(
    *, cache_root: Path, cache_key: str, input_contract: Mapping[str, Any], policy: HistoricalExpectancyPolicy
) -> dict[str, Any]:
    path = checkpoint_path(cache_root)
    if path.is_file():
        checkpoint = read_json(path)
        if checkpoint.get("cache_key") != cache_key or checkpoint.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(f"Existing feature checkpoint does not match cache key {cache_key}: {path}")
        return checkpoint
    checkpoint = {
        "artifact_type": CACHE_ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "feature_version": FEATURE_VERSION,
        "cache_key": cache_key,
        "created_utc": utc_stamp(),
        "updated_utc": utc_stamp(),
        "input_contract": dict(input_contract),
        "policy": {
            "minimum_scope_sample_count": policy.minimum_scope_sample_count,
            "shrinkage_prior_count": policy.shrinkage_prior_count,
            "positive_return_threshold": policy.positive_return_threshold,
            "outcome_availability_field": "selected_exit_date",
            "visibility_rule": "selected_exit_date_strictly_before_candidate_decision_date",
            "scope_order": ["symbol_strategy_horizon", "strategy_horizon", "strategy", "global"],
        },
        "statistics_state": "pending",
        "partitions": {},
        "canonical_mutation_policy": "none",
        "candidate_filter_applied": False,
        "positive_or_negative_expectancy_filter_applied": False,
        "model_fit_performed": False,
        "promotion_performed": False,
        "commit_performed": False,
    }
    write_json_atomic(path, checkpoint)
    return checkpoint


def partition_entry_is_valid(cache_root: Path, entry: Mapping[str, Any], expected_count: int) -> bool:
    if entry.get("state") != "complete":
        return False
    relative = clean(entry.get("relative_path"))
    if not relative:
        return False
    path = cache_root / Path(relative)
    return (
        path.is_file()
        and int(entry.get("row_count") or -1) == int(expected_count)
        and int(entry.get("bytes") or -1) == path.stat().st_size
        and clean(entry.get("sha256")) == sha256(path)
    )


def open_connection(*, db_path: Path, outcome_glob: str, threads: int, temp_dir: Path) -> Any:
    import duckdb

    db_path.parent.mkdir(parents=True, exist_ok=True)
    temp_dir.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect(str(db_path))
    connection.execute(f"PRAGMA threads={max(1, int(threads))}")
    connection.execute("PRAGMA preserve_insertion_order=false")
    connection.execute(f"PRAGMA temp_directory={sql_literal(temp_dir)}")
    connection.execute("PRAGMA enable_progress_bar=false")
    connection.execute(
        f"CREATE OR REPLACE VIEW all_structure_outcomes AS "
        f"SELECT * FROM read_parquet({sql_literal(outcome_glob)}, hive_partitioning=true)"
    )
    return connection


def validate_outcome_schema(connection: Any) -> list[str]:
    columns = {clean(row[0]) for row in connection.execute("DESCRIBE all_structure_outcomes").fetchall()}
    return sorted(REQUIRED_OUTCOME_COLUMNS - columns)


def build_statistics_tables(connection: Any, *, threshold: float) -> dict[str, Any]:
    missing = validate_outcome_schema(connection)
    if missing:
        raise ValueError(f"Outcome materialization schema is missing required columns: {missing}")
    connection.execute("DROP TABLE IF EXISTS expectancy_exact_daily")
    connection.execute("DROP TABLE IF EXISTS expectancy_exact_cumulative")
    connection.execute("DROP TABLE IF EXISTS expectancy_horizon_daily")
    connection.execute("DROP TABLE IF EXISTS expectancy_horizon_cumulative")
    connection.execute("DROP TABLE IF EXISTS expectancy_strategy_daily")
    connection.execute("DROP TABLE IF EXISTS expectancy_strategy_cumulative")
    connection.execute("DROP TABLE IF EXISTS expectancy_global_daily")
    connection.execute("DROP TABLE IF EXISTS expectancy_global_cumulative")

    connection.execute(
        f"""
        CREATE TABLE expectancy_exact_daily AS
        SELECT CAST(selected_exit_date AS DATE) AS availability_date,
               upper(symbol) AS symbol_key, strategy,
               CAST(holding_period_days AS INTEGER) AS holding_period_days,
               COUNT(*)::BIGINT AS sample_count_day,
               SUM(CASE WHEN net_executable_adjusted_return>{float(threshold)} THEN 1 ELSE 0 END)::BIGINT AS positive_count_day,
               SUM(net_executable_adjusted_return)::DOUBLE AS return_sum_day,
               SUM(net_executable_adjusted_return*net_executable_adjusted_return)::DOUBLE AS return_square_sum_day
          FROM all_structure_outcomes
         WHERE data_state='complete'
           AND selected_exit_date IS NOT NULL
           AND net_executable_adjusted_return IS NOT NULL
           AND isfinite(net_executable_adjusted_return)
         GROUP BY 1,2,3,4
        """
    )
    connection.execute(
        """
        CREATE TABLE expectancy_exact_cumulative AS
        SELECT availability_date, symbol_key, strategy, holding_period_days,
               CAST(SUM(sample_count_day) OVER w AS BIGINT) AS sample_count,
               CAST(SUM(positive_count_day) OVER w AS BIGINT) AS positive_count,
               CAST(SUM(return_sum_day) OVER w AS DOUBLE) AS return_sum,
               CAST(SUM(return_square_sum_day) OVER w AS DOUBLE) AS return_square_sum
          FROM expectancy_exact_daily
        WINDOW w AS (PARTITION BY symbol_key,strategy,holding_period_days ORDER BY availability_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
         ORDER BY symbol_key,strategy,holding_period_days,availability_date
        """
    )
    connection.execute(
        """
        CREATE TABLE expectancy_horizon_daily AS
        SELECT availability_date, strategy, holding_period_days,
               SUM(sample_count_day)::BIGINT AS sample_count_day,
               SUM(positive_count_day)::BIGINT AS positive_count_day,
               SUM(return_sum_day)::DOUBLE AS return_sum_day,
               SUM(return_square_sum_day)::DOUBLE AS return_square_sum_day
          FROM expectancy_exact_daily GROUP BY 1,2,3
        """
    )
    connection.execute(
        """
        CREATE TABLE expectancy_horizon_cumulative AS
        SELECT availability_date, strategy, holding_period_days,
               CAST(SUM(sample_count_day) OVER w AS BIGINT) AS sample_count,
               CAST(SUM(positive_count_day) OVER w AS BIGINT) AS positive_count,
               CAST(SUM(return_sum_day) OVER w AS DOUBLE) AS return_sum,
               CAST(SUM(return_square_sum_day) OVER w AS DOUBLE) AS return_square_sum
          FROM expectancy_horizon_daily
        WINDOW w AS (PARTITION BY strategy,holding_period_days ORDER BY availability_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
         ORDER BY strategy,holding_period_days,availability_date
        """
    )
    connection.execute(
        """
        CREATE TABLE expectancy_strategy_daily AS
        SELECT availability_date, strategy,
               SUM(sample_count_day)::BIGINT AS sample_count_day,
               SUM(positive_count_day)::BIGINT AS positive_count_day,
               SUM(return_sum_day)::DOUBLE AS return_sum_day,
               SUM(return_square_sum_day)::DOUBLE AS return_square_sum_day
          FROM expectancy_exact_daily GROUP BY 1,2
        """
    )
    connection.execute(
        """
        CREATE TABLE expectancy_strategy_cumulative AS
        SELECT availability_date, strategy,
               CAST(SUM(sample_count_day) OVER w AS BIGINT) AS sample_count,
               CAST(SUM(positive_count_day) OVER w AS BIGINT) AS positive_count,
               CAST(SUM(return_sum_day) OVER w AS DOUBLE) AS return_sum,
               CAST(SUM(return_square_sum_day) OVER w AS DOUBLE) AS return_square_sum
          FROM expectancy_strategy_daily
        WINDOW w AS (PARTITION BY strategy ORDER BY availability_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
         ORDER BY strategy,availability_date
        """
    )
    connection.execute(
        """
        CREATE TABLE expectancy_global_daily AS
        SELECT availability_date,
               SUM(sample_count_day)::BIGINT AS sample_count_day,
               SUM(positive_count_day)::BIGINT AS positive_count_day,
               SUM(return_sum_day)::DOUBLE AS return_sum_day,
               SUM(return_square_sum_day)::DOUBLE AS return_square_sum_day
          FROM expectancy_exact_daily GROUP BY 1
        """
    )
    connection.execute(
        """
        CREATE TABLE expectancy_global_cumulative AS
        SELECT availability_date,
               CAST(SUM(sample_count_day) OVER w AS BIGINT) AS sample_count,
               CAST(SUM(positive_count_day) OVER w AS BIGINT) AS positive_count,
               CAST(SUM(return_sum_day) OVER w AS DOUBLE) AS return_sum,
               CAST(SUM(return_square_sum_day) OVER w AS DOUBLE) AS return_square_sum
          FROM expectancy_global_daily
        WINDOW w AS (ORDER BY availability_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
         ORDER BY availability_date
        """
    )
    source = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               SUM(CASE WHEN net_executable_adjusted_return>{float(threshold)} THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN net_executable_adjusted_return<{float(threshold)} THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN net_executable_adjusted_return={float(threshold)} THEN 1 ELSE 0 END)::BIGINT,
               MIN(CAST(selected_exit_date AS DATE)), MAX(CAST(selected_exit_date AS DATE))
          FROM all_structure_outcomes
         WHERE data_state='complete' AND net_executable_adjusted_return IS NOT NULL
           AND isfinite(net_executable_adjusted_return)
        """
    ).fetchone()
    table_counts = {}
    for table in (
        "expectancy_exact_cumulative", "expectancy_horizon_cumulative",
        "expectancy_strategy_cumulative", "expectancy_global_cumulative",
    ):
        table_counts[table] = int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    return {
        "training_observation_count": int(source[0]),
        "training_positive_count": int(source[1]),
        "training_negative_count": int(source[2]),
        "training_zero_count": int(source[3]),
        "training_min_availability_date": None if source[4] is None else str(source[4]),
        "training_max_availability_date": None if source[5] is None else str(source[5]),
        "statistics_table_counts": table_counts,
    }


def materialize_partition(
    *, connection: Any, cache_root: Path, year: int, expected_count: int, policy: HistoricalExpectancyPolicy
) -> dict[str, Any]:
    destination = feature_partition_path(cache_root, year)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name("part-00000.tmp.parquet")
    if temporary.exists():
        temporary.unlink()
    started = time.monotonic()
    connection.execute(
        f"CREATE OR REPLACE TEMP VIEW year_candidates AS SELECT * FROM all_structure_outcomes "
        f"WHERE CAST(decision_year AS INTEGER)={int(year)}"
    )
    projection = expectancy_projection_sql(policy=policy)
    connection.execute(f"CREATE OR REPLACE TEMP TABLE year_expectancy_features AS {projection}")
    row = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN historical_positive_probability IS NOT NULL THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN is_current_control THEN 1 ELSE 0 END)::BIGINT
          FROM year_expectancy_features
        """
    ).fetchone()
    row_count, unique_count, scoreable_count, control_count = map(int, row)
    if row_count != expected_count or unique_count != expected_count:
        raise ValueError(
            f"Decision year {year} feature rows/IDs were {row_count}/{unique_count}; expected {expected_count}."
        )
    state_rows = connection.execute(
        "SELECT expectancy_state, COUNT(*)::BIGINT FROM year_expectancy_features GROUP BY 1 ORDER BY 1"
    ).fetchall()
    connection.execute(
        f"COPY (SELECT * EXCLUDE(decision_year) FROM year_expectancy_features ORDER BY structure_id) "
        f"TO {sql_literal(temporary)} (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)"
    )
    connection.execute("DROP TABLE year_expectancy_features")
    os.replace(temporary, destination)
    runtime = time.monotonic() - started
    return {
        "state": "complete",
        "decision_year": int(year),
        "relative_path": str(destination.relative_to(cache_root)),
        "row_count": row_count,
        "unique_structure_id_count": unique_count,
        "scoreable_count": scoreable_count,
        "current_control_count": control_count,
        "expectancy_state_counts": {clean(name): int(count) for name, count in state_rows},
        "bytes": destination.stat().st_size,
        "sha256": sha256(destination),
        "runtime_seconds": runtime,
        "completed_utc": utc_stamp(),
    }


def fetch_rows(connection: Any, sql: str, fields: list[str]) -> list[dict[str, Any]]:
    return [dict(zip(fields, row)) for row in connection.execute(sql).fetchall()]


def validate_materialized_features(
    *, connection: Any, cache_root: Path, expected_year_counts: Mapping[str, int], output_dir: Path
) -> tuple[dict[str, Any], dict[str, int], dict[str, int], list[dict[str, Any]], list[dict[str, Any]]]:
    glob = feature_glob(cache_root)
    connection.execute(
        f"CREATE OR REPLACE VIEW all_expectancy_features AS "
        f"SELECT * FROM read_parquet({sql_literal(glob)}, hive_partitioning=true)"
    )
    feature_columns = {clean(row[0]) for row in connection.execute("DESCRIBE all_expectancy_features").fetchall()}
    forbidden_present = sorted(feature_columns & FORBIDDEN_FEATURE_COLUMNS)
    source = connection.execute(
        """
        SELECT COUNT(*)::BIGINT, COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN is_current_control THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END)::BIGINT
          FROM all_structure_outcomes
        """
    ).fetchone()
    features = connection.execute(
        """
        SELECT COUNT(*)::BIGINT, COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN is_current_control THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN historical_positive_probability IS NOT NULL THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN expectancy_state='no_prior_history' THEN 1 ELSE 0 END)::BIGINT
          FROM all_expectancy_features
        """
    ).fetchone()
    missing = int(connection.execute(
        "SELECT COUNT(*) FROM all_structure_outcomes o LEFT JOIN all_expectancy_features f USING (structure_id) WHERE f.structure_id IS NULL"
    ).fetchone()[0])
    excess = int(connection.execute(
        "SELECT COUNT(*) FROM all_expectancy_features f LEFT JOIN all_structure_outcomes o USING (structure_id) WHERE o.structure_id IS NULL"
    ).fetchone()[0])
    invalid_probability = int(connection.execute(
        """
        SELECT COUNT(*) FROM all_expectancy_features
         WHERE historical_positive_probability IS NOT NULL
           AND (NOT isfinite(historical_positive_probability)
                OR historical_positive_probability<0 OR historical_positive_probability>1)
        """
    ).fetchone()[0])
    invalid_numeric = int(connection.execute(
        """
        SELECT COUNT(*) FROM all_expectancy_features
         WHERE (historical_expected_return IS NOT NULL AND NOT isfinite(historical_expected_return))
            OR (historical_return_stddev IS NOT NULL AND (NOT isfinite(historical_return_stddev) OR historical_return_stddev<0))
            OR (NOT isfinite(historical_score_confidence) OR historical_score_confidence<0 OR historical_score_confidence>1)
        """
    ).fetchone()[0])
    leakage = int(connection.execute(
        """
        SELECT COUNT(*) FROM all_expectancy_features
         WHERE history_latest_availability_date IS NOT NULL
           AND history_latest_availability_date>=decision_date
        """
    ).fetchone()[0])
    null_state_mismatch = int(connection.execute(
        """
        SELECT COUNT(*) FROM all_expectancy_features
         WHERE (expectancy_state='no_prior_history' AND historical_positive_probability IS NOT NULL)
            OR (expectancy_state<>'no_prior_history' AND historical_positive_probability IS NULL)
        """
    ).fetchone()[0])
    observed_year_counts = {
        str(int(year)): int(count)
        for year, count in connection.execute(
            "SELECT CAST(decision_year AS INTEGER), COUNT(*)::BIGINT FROM all_expectancy_features GROUP BY 1 ORDER BY 1"
        ).fetchall()
    }
    partition_rows_exact = observed_year_counts == {str(k): int(v) for k, v in expected_year_counts.items()}
    state_counts = {
        clean(state): int(count)
        for state, count in connection.execute(
            "SELECT expectancy_state, COUNT(*)::BIGINT FROM all_expectancy_features GROUP BY 1 ORDER BY 1"
        ).fetchall()
    }
    scope_counts = {
        clean(scope) or "none": int(count)
        for scope, count in connection.execute(
            "SELECT expectancy_scope, COUNT(*)::BIGINT FROM all_expectancy_features GROUP BY 1 ORDER BY 1"
        ).fetchall()
    }
    rank_sql = """
      WITH eligible AS (
        SELECT f.decision_date, f.decision_year, f.structure_id,
               f.historical_positive_probability, f.historical_expected_return,
               o.net_executable_adjusted_return AS observed_return
          FROM all_expectancy_features f
          JOIN all_structure_outcomes o USING (structure_id)
         WHERE o.data_state='complete'
           AND f.historical_positive_probability IS NOT NULL
      ), ranked AS (
        SELECT *, NTILE(10) OVER (
          PARTITION BY decision_date
          ORDER BY historical_positive_probability, historical_expected_return NULLS FIRST, structure_id
        ) AS rank_bucket
        FROM eligible
      )
      SELECT rank_bucket, COUNT(*)::BIGINT AS row_count,
             AVG(historical_positive_probability)::DOUBLE AS average_historical_positive_probability,
             AVG(historical_expected_return)::DOUBLE AS average_historical_expected_return,
             AVG(CASE WHEN observed_return>0 THEN 1.0 ELSE 0.0 END)::DOUBLE AS observed_positive_rate,
             AVG(observed_return)::DOUBLE AS observed_average_return
        FROM ranked GROUP BY 1 ORDER BY 1
    """
    rank_rows = fetch_rows(
        connection, rank_sql,
        ["rank_bucket", "row_count", "average_historical_positive_probability", "average_historical_expected_return", "observed_positive_rate", "observed_average_return"],
    )
    year_rank_sql = """
      WITH eligible AS (
        SELECT f.decision_date, f.decision_year, f.structure_id,
               f.historical_positive_probability, f.historical_expected_return,
               o.net_executable_adjusted_return AS observed_return
          FROM all_expectancy_features f
          JOIN all_structure_outcomes o USING (structure_id)
         WHERE o.data_state='complete'
           AND f.historical_positive_probability IS NOT NULL
      ), ranked AS (
        SELECT *, NTILE(10) OVER (
          PARTITION BY decision_date
          ORDER BY historical_positive_probability, historical_expected_return NULLS FIRST, structure_id
        ) AS rank_bucket
        FROM eligible
      )
      SELECT CAST(decision_year AS INTEGER), rank_bucket, COUNT(*)::BIGINT,
             AVG(CASE WHEN observed_return>0 THEN 1.0 ELSE 0.0 END)::DOUBLE,
             AVG(observed_return)::DOUBLE
        FROM ranked GROUP BY 1,2 ORDER BY 1,2
    """
    year_rank_rows = fetch_rows(
        connection, year_rank_sql,
        ["decision_year", "rank_bucket", "row_count", "observed_positive_rate", "observed_average_return"],
    )
    metrics = {
        "source_row_count": int(source[0]),
        "source_unique_structure_id_count": int(source[1]),
        "source_current_control_count": int(source[2]),
        "source_complete_outcome_count": int(source[3]),
        "feature_row_count": int(features[0]),
        "feature_unique_structure_id_count": int(features[1]),
        "feature_current_control_count": int(features[2]),
        "scoreable_row_count": int(features[3]),
        "no_prior_history_row_count": int(features[4]),
        "missing_source_structure_id_count": missing,
        "excess_feature_structure_id_count": excess,
        "invalid_probability_count": invalid_probability,
        "invalid_numeric_count": invalid_numeric,
        "future_visibility_violation_count": leakage,
        "null_score_state_mismatch_count": null_state_mismatch,
        "forbidden_future_outcome_feature_column_count": len(forbidden_present),
        "forbidden_future_outcome_feature_columns": forbidden_present,
        "observed_year_counts": observed_year_counts,
        "partition_rows_exact": partition_rows_exact,
    }
    return metrics, state_counts, scope_counts, rank_rows, year_rank_rows


def build_features(
    *,
    repo_root: Path,
    output_dir: Path,
    threads: int = 4,
    minimum_scope_sample_count: int = 20,
    shrinkage_prior_count: float = 40.0,
) -> dict[str, Any]:
    started = time.monotonic()
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    policy = HistoricalExpectancyPolicy(
        minimum_scope_sample_count=minimum_scope_sample_count,
        shrinkage_prior_count=shrinkage_prior_count,
        positive_return_threshold=0.0,
    )
    policy_errors = policy.validate()
    if policy_errors:
        raise ValueError(f"Invalid policy: {policy_errors}")
    input_contract = validate_input_contract(repo_root)
    cache_key = build_cache_key(input_contract, policy)
    cache_root = repo_root / "artifacts" / "all_structure_expectancy_feature_cache" / cache_key
    cache_root.mkdir(parents=True, exist_ok=True)
    checkpoint = load_or_initialize_checkpoint(
        cache_root=cache_root, cache_key=cache_key, input_contract=input_contract, policy=policy
    )
    db_path = database_path(cache_root)
    temp_dir = cache_root / "work" / "tmp"
    connection = open_connection(
        db_path=db_path, outcome_glob=input_contract["outcome_parquet_glob"], threads=threads, temp_dir=temp_dir
    )
    try:
        if checkpoint.get("statistics_state") != "complete":
            print("[statistics] building prior-only cumulative scope tables", flush=True)
            statistics_summary = build_statistics_tables(connection, threshold=policy.positive_return_threshold)
            if statistics_summary["training_observation_count"] != EXPECTED_COMPLETE_OUTCOMES:
                raise ValueError(
                    f"Training observation count was {statistics_summary['training_observation_count']}; "
                    f"expected {EXPECTED_COMPLETE_OUTCOMES}."
                )
            checkpoint["statistics_state"] = "complete"
            checkpoint["statistics_summary"] = statistics_summary
            checkpoint["updated_utc"] = utc_stamp()
            write_json_atomic(checkpoint_path(cache_root), checkpoint)
        else:
            statistics_summary = dict(checkpoint.get("statistics_summary") or {})
            required_tables = (
                "expectancy_exact_cumulative", "expectancy_horizon_cumulative",
                "expectancy_strategy_cumulative", "expectancy_global_cumulative",
            )
            missing_tables = [
                name for name in required_tables
                if int(connection.execute(
                    "SELECT COUNT(*) FROM information_schema.tables WHERE table_name=?", [name]
                ).fetchone()[0]) == 0
            ]
            if missing_tables:
                checkpoint["statistics_state"] = "pending"
                write_json_atomic(checkpoint_path(cache_root), checkpoint)
                raise RuntimeError(f"Checkpoint says statistics are complete but tables are missing: {missing_tables}. Rerun.")

        year_counts = {str(k): int(v) for k, v in input_contract["source_year_counts"].items()}
        built = 0
        resumed = 0
        print(
            f"[features] cache={cache_key} partitions={len(year_counts)} structures={sum(year_counts.values()):,}",
            flush=True,
        )
        for index, (year_text, expected_count) in enumerate(sorted(year_counts.items()), start=1):
            year = int(year_text)
            existing = (checkpoint.get("partitions") or {}).get(year_text)
            if existing and partition_entry_is_valid(cache_root, existing, expected_count):
                resumed += 1
                print(f"[partition {index}/{len(year_counts)}] decision_year={year} resume rows={expected_count:,}", flush=True)
                continue
            print(f"[partition {index}/{len(year_counts)}] decision_year={year} build rows={expected_count:,}", flush=True)
            entry = materialize_partition(
                connection=connection, cache_root=cache_root, year=year, expected_count=expected_count, policy=policy
            )
            checkpoint.setdefault("partitions", {})[year_text] = entry
            checkpoint["updated_utc"] = utc_stamp()
            write_json_atomic(checkpoint_path(cache_root), checkpoint)
            built += 1
            print(
                f"[partition {index}/{len(year_counts)}] decision_year={year} complete "
                f"rows={entry['row_count']:,} scoreable={entry['scoreable_count']:,} seconds={entry['runtime_seconds']:.3f}",
                flush=True,
            )

        print("[validate] reconciling all feature rows, chronology, and no-label-leakage contract", flush=True)
        metrics, state_counts, scope_counts, rank_rows, year_rank_rows = validate_materialized_features(
            connection=connection, cache_root=cache_root, expected_year_counts=year_counts, output_dir=output_dir
        )
    finally:
        connection.close()

    checks = {
        "source_rows_exact": metrics["source_row_count"] == EXPECTED_STRUCTURES,
        "source_ids_unique": metrics["source_unique_structure_id_count"] == EXPECTED_STRUCTURES,
        "source_complete_outcomes_exact": metrics["source_complete_outcome_count"] == EXPECTED_COMPLETE_OUTCOMES,
        "feature_rows_exact": metrics["feature_row_count"] == EXPECTED_STRUCTURES,
        "feature_ids_unique": metrics["feature_unique_structure_id_count"] == EXPECTED_STRUCTURES,
        "source_ids_missing_zero": metrics["missing_source_structure_id_count"] == 0,
        "feature_ids_excess_zero": metrics["excess_feature_structure_id_count"] == 0,
        "current_controls_exact": metrics["feature_current_control_count"] == EXPECTED_CONTROLS,
        "scoreable_rows_positive": metrics["scoreable_row_count"] > 0,
        "probabilities_valid": metrics["invalid_probability_count"] == 0,
        "numeric_features_valid": metrics["invalid_numeric_count"] == 0,
        "strict_prior_only_visibility": metrics["future_visibility_violation_count"] == 0,
        "null_score_states_consistent": metrics["null_score_state_mismatch_count"] == 0,
        "future_outcome_columns_excluded": metrics["forbidden_future_outcome_feature_column_count"] == 0,
        "partition_rows_exact": metrics["partition_rows_exact"] is True,
        "all_candidate_rows_retained": metrics["feature_row_count"] == metrics["source_row_count"],
        "positive_and_negative_training_retained": (
            int(statistics_summary.get("training_positive_count") or 0) > 0
            and int(statistics_summary.get("training_negative_count") or 0) > 0
        ),
        "candidate_filter_not_applied": True,
        "positive_or_negative_expectancy_filter_not_applied": True,
        "model_fit_not_performed": True,
        "canonical_mutation_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    state_path = output_dir / "signalforge_all_structure_expectancy_state_counts.csv"
    scope_path = output_dir / "signalforge_all_structure_expectancy_scope_counts.csv"
    rank_path = output_dir / "signalforge_all_structure_expectancy_rank_bucket_evaluation.csv"
    year_rank_path = output_dir / "signalforge_all_structure_expectancy_year_rank_bucket_evaluation.csv"
    partition_manifest_path = output_dir / "signalforge_all_structure_expectancy_partition_manifest.csv"
    checkpoint_snapshot_path = output_dir / "signalforge_all_structure_expectancy_feature_checkpoint_snapshot.json"
    write_csv(state_path, [{"expectancy_state": key, "row_count": value} for key, value in sorted(state_counts.items())])
    write_csv(scope_path, [{"expectancy_scope": key, "row_count": value} for key, value in sorted(scope_counts.items())])
    write_csv(rank_path, rank_rows)
    write_csv(year_rank_path, year_rank_rows)
    partition_rows = []
    for year, entry in sorted((checkpoint.get("partitions") or {}).items()):
        partition_rows.append({
            "decision_year": int(year),
            "row_count": entry.get("row_count"),
            "scoreable_count": entry.get("scoreable_count"),
            "current_control_count": entry.get("current_control_count"),
            "bytes": entry.get("bytes"),
            "sha256": entry.get("sha256"),
            "runtime_seconds": entry.get("runtime_seconds"),
            "relative_path": entry.get("relative_path"),
        })
    write_csv(partition_manifest_path, partition_rows)
    write_json_atomic(checkpoint_snapshot_path, checkpoint)

    summary_path = output_dir / "signalforge_all_structure_walk_forward_expectancy_features_summary.json"
    summary = {
        "adapter_type": "all_structure_walk_forward_expectancy_features_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "feature_version": FEATURE_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": input_contract,
        "policy": checkpoint["policy"],
        "statistics": statistics_summary,
        "metrics": metrics,
        "state_counts": state_counts,
        "scope_counts": scope_counts,
        "partitioning": {
            "partition_key": "decision_year",
            "partition_count": len(year_counts),
            "built_partition_count": built,
            "resumed_partition_count": resumed,
            "checkpoint_resume_supported": True,
            "expected_year_counts": year_counts,
        },
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root.resolve()),
            "parquet_glob": feature_glob(cache_root),
            "checkpoint_path": str(checkpoint_path(cache_root).resolve()),
            "database_path": str(db_path.resolve()),
        },
        "paths": {
            "summary_path": str(summary_path.resolve()),
            "state_counts_path": str(state_path.resolve()),
            "scope_counts_path": str(scope_path.resolve()),
            "rank_bucket_evaluation_path": str(rank_path.resolve()),
            "year_rank_bucket_evaluation_path": str(year_rank_path.resolve()),
            "partition_manifest_path": str(partition_manifest_path.resolve()),
            "checkpoint_snapshot_path": str(checkpoint_snapshot_path.resolve()),
        },
        "candidate_filter_applied": False,
        "positive_or_negative_expectancy_filter_applied": False,
        "expectancy_used_as_rank_feature_only": True,
        "model_fit_performed": False,
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
        "paper_candidate_lock_authorized": False,
        "runtime_seconds": time.monotonic() - started,
        "recommended_next_action": (
            "audit rank-bucket monotonicity and support coverage, then connect the prior-only probability and expected-return "
            "features to the grouped current-period selector without dropping rule-compliant candidates before ranking"
        ),
    }
    write_json_atomic(summary_path, summary)
    success_path = cache_root / "_SUCCESS.json"
    if not blockers:
        write_json_atomic(success_path, {
            "artifact_type": "signalforge_all_structure_walk_forward_expectancy_features_success",
            "schema_version": SCHEMA_VERSION,
            "feature_version": FEATURE_VERSION,
            "cache_key": cache_key,
            "completed_utc": utc_stamp(),
            "feature_row_count": metrics["feature_row_count"],
            "scoreable_row_count": metrics["scoreable_row_count"],
            "future_visibility_violation_count": metrics["future_visibility_violation_count"],
            "candidate_filter_applied": False,
            "positive_or_negative_expectancy_filter_applied": False,
            "model_fit_performed": False,
            "canonical_mutation_policy": "none",
            "promotion_performed": False,
            "commit_performed": False,
            "summary_path": str(summary_path.resolve()),
        })
    print(json.dumps(summary, indent=2, sort_keys=True, default=str), flush=True)
    return summary
