from __future__ import annotations

import csv
import hashlib
import json
import os
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "signalforge_all_structure_grouped_ranked_selection_replay.v2"
ARTIFACT_TYPE = "signalforge_all_structure_grouped_ranked_selection_replay"
CACHE_ARTIFACT_TYPE = "signalforge_all_structure_grouped_ranked_selection_cache"

EXPECTED_TOTAL_ROWS = 6_023_199
EXPECTED_SCORED_ROWS = 5_989_838
EXPECTED_INSUFFICIENT_HISTORY_ROWS = 33_361
EXPECTED_SAME_EXPIRATION_ROWS = 4_935_443
EXPECTED_MULTI_EXPIRATION_ROWS = 1_087_756
EXPECTED_UNSCORED_MULTI_EXPIRATION_ROWS = 0

EXPECTED_FEATURE_SUMMARY_SHA256 = "f3811f7ae498b7ee7c0b853cdad2c9129d06c9fd4c4dde087f0cd48870d81f64"
EXPECTED_FEATURE_SOURCE_SHA256 = "8f6d298f48bde07fb1045252d3fb0d62b4cc734425dcfd00324807e310a1b617"

GROUP_KEYS = ("decision_date", "symbol")

RANKING_ORDER = (
    "expectancy_status_priority ASC",
    "historical_positive_outcome_probability DESC NULLS LAST",
    "historical_expected_adjusted_return DESC NULLS LAST",
    "historical_positive_outcome_probability_wilson_lower_95 DESC NULLS LAST",
    "historical_sample_count DESC",
    "historical_label_availability_rate DESC NULLS LAST",
    "historical_adjusted_return_stddev ASC NULLS LAST",
    "strategy ASC",
    "holding_period_days ASC",
    "structure_id ASC",
)

BANNED_RANKING_COLUMNS = (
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


def status_priority(status: str) -> int:
    priorities = {
        "scored_walk_forward": 0,
        "unscored_insufficient_prior_history": 1,
    }
    return priorities.get(status, 99)


def probability_bucket(probability: float | None) -> str:
    if probability is None:
        return "unscored"
    value = max(0.0, min(1.0, float(probability)))
    lower = min(90, int(value * 10) * 10)
    upper = lower + 10
    return f"{lower:02d}_{upper:02d}pct"


def _latest_ready_feature_summary(repo_root: Path) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_all_structure_walk_forward_probability_return_"
        "distribution_features_summary.json"
    )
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
        metrics = value.get("metrics") or {}
        if (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and clean(value.get("schema_version"))
            == "signalforge_all_structure_walk_forward_probability_return_distribution_features.v2"
            and bool(value.get("selection_replay_authorized"))
            and int(metrics.get("feature_row_count") or 0) == EXPECTED_TOTAL_ROWS
            and int(metrics.get("scored_walk_forward_count") or 0)
            == EXPECTED_SCORED_ROWS
            and int(metrics.get("unscored_insufficient_prior_history_count") or 0)
            == EXPECTED_INSUFFICIENT_HISTORY_ROWS
            and int(metrics.get("unscored_multi_expiration_count") or 0)
            == EXPECTED_UNSCORED_MULTI_EXPIRATION_ROWS
            and bool(
                (value.get("feature_contract") or {}).get(
                    "multi_expiration_candidates_scored"
                )
            )
            and not list(metrics.get("banned_output_columns_present") or [])
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready {filename} satisfying the grouped replay contract was found."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    summary_path, summary = _latest_ready_feature_summary(repo_root)
    actual_summary_hash = sha256(summary_path)
    if actual_summary_hash != EXPECTED_FEATURE_SUMMARY_SHA256:
        raise ValueError(
            "Walk-forward feature summary changed: "
            f"expected {EXPECTED_FEATURE_SUMMARY_SHA256}, found {actual_summary_hash}"
        )

    source_path = (
        repo_root
        / "src"
        / "signalforge"
        / "backtesting"
        / "all_structure_walk_forward_probability_return_distribution_features.py"
    )
    if not source_path.is_file():
        raise FileNotFoundError(f"Walk-forward feature source is missing: {source_path}")
    actual_source_hash = sha256(source_path)
    if actual_source_hash != EXPECTED_FEATURE_SOURCE_SHA256:
        raise ValueError(
            "Walk-forward feature source changed: "
            f"expected {EXPECTED_FEATURE_SOURCE_SHA256}, found {actual_source_hash}"
        )

    feature_glob = clean((summary.get("cache") or {}).get("feature_parquet_glob"))
    outcome_glob = clean((summary.get("inputs") or {}).get("merged_outcome_parquet_glob"))
    if not feature_glob:
        raise ValueError("Feature summary did not provide feature_parquet_glob.")
    if not outcome_glob:
        raise ValueError("Feature summary did not provide merged_outcome_parquet_glob.")

    return {
        "feature_summary_path": summary_path,
        "feature_summary": summary,
        "feature_source_path": source_path,
        "feature_glob": feature_glob.replace("\\", "/"),
        "outcome_glob": outcome_glob.replace("\\", "/"),
    }


def build_cache_key(inputs: Mapping[str, Any]) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "feature_summary_sha256": sha256(inputs["feature_summary_path"]),
        "feature_source_sha256": sha256(inputs["feature_source_path"]),
        "group_keys": list(GROUP_KEYS),
        "ranking_order": list(RANKING_ORDER),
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


def _ranking_select_sql(decision_year: int | None = None) -> str:
    where = (
        f"WHERE CAST(decision_year AS INTEGER)={int(decision_year)}"
        if decision_year is not None
        else ""
    )
    order_sql = ", ".join(RANKING_ORDER)
    return f"""
        WITH prepared AS (
            SELECT *,
                   CASE expectancy_status
                     WHEN 'scored_walk_forward' THEN 0
                     WHEN 'unscored_insufficient_prior_history' THEN 1
                     ELSE 99
                   END::INTEGER AS expectancy_status_priority
              FROM feature_rows
              {where}
        )
        SELECT *,
               ROW_NUMBER() OVER (
                   PARTITION BY decision_date,symbol
                   ORDER BY {order_sql}
               )::BIGINT AS symbol_date_rank,
               COUNT(*) OVER (
                   PARTITION BY decision_date,symbol
               )::BIGINT AS symbol_date_candidate_count,
               SUM(
                   CASE WHEN expectancy_status='scored_walk_forward'
                        THEN 1 ELSE 0 END
               ) OVER (
                   PARTITION BY decision_date,symbol
               )::BIGINT AS symbol_date_scored_count,
               SUM(
                   CASE WHEN expectancy_status=
                                  'unscored_insufficient_prior_history'
                        THEN 1 ELSE 0 END
               ) OVER (
                   PARTITION BY decision_date,symbol
               )::BIGINT AS symbol_date_insufficient_history_count,
               SUM(
                   CASE WHEN outcome_geometry_class='same_expiration'
                        THEN 1 ELSE 0 END
               ) OVER (
                   PARTITION BY decision_date,symbol
               )::BIGINT AS symbol_date_same_expiration_count,
               SUM(
                   CASE WHEN outcome_geometry_class='multi_expiration'
                        THEN 1 ELSE 0 END
               ) OVER (
                   PARTITION BY decision_date,symbol
               )::BIGINT AS symbol_date_multi_expiration_count
          FROM prepared
    """


def ranked_partition_path(cache_root: Path, decision_year: int) -> Path:
    return (
        cache_root
        / "parquet"
        / "ranked"
        / f"decision_year={int(decision_year)}"
        / "part-00000.parquet"
    )


def checkpoint_path(cache_root: Path) -> Path:
    return cache_root / "signalforge_grouped_ranked_selection_checkpoint.json"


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
            "feature_summary_sha256": sha256(inputs["feature_summary_path"]),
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


def _write_ranked_partition(
    *,
    connection: Any,
    cache_root: Path,
    decision_year: int,
    expected_rows: int,
) -> dict[str, Any]:
    started = time.monotonic()
    destination = ranked_partition_path(cache_root, decision_year)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name("part-00000.tmp.parquet")
    if temporary.exists():
        temporary.unlink()

    select_sql = _ranking_select_sql(decision_year)
    counts = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT (decision_date,symbol))::BIGINT,
               SUM(CASE WHEN symbol_date_rank=1 THEN 1 ELSE 0 END)::BIGINT
          FROM ({select_sql})
        """
    ).fetchone()
    if int(counts[0]) != expected_rows:
        raise ValueError(
            f"Ranked rows for {decision_year} changed: "
            f"expected {expected_rows}, found {int(counts[0])}"
        )
    if int(counts[1]) != int(counts[2]):
        raise ValueError(
            f"Winner count for {decision_year} does not equal distinct symbol/date groups."
        )

    connection.execute(
        f"""
        COPY (
            SELECT * EXCLUDE(decision_year)
              FROM ({select_sql})
             ORDER BY decision_date,symbol,symbol_date_rank
        ) TO {sql_literal(temporary.as_posix())}
        (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)
        """
    )
    os.replace(temporary, destination)

    return {
        "state": "complete",
        "decision_year": int(decision_year),
        "row_count": int(counts[0]),
        "symbol_date_group_count": int(counts[1]),
        "selected_winner_count": int(counts[2]),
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


def run_replay(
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
        / "grouped_ranked_selection_cache"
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

    source_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN expectancy_status='scored_walk_forward'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN expectancy_status=
                                  'unscored_insufficient_prior_history'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN outcome_geometry_class='same_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN outcome_geometry_class='multi_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN expectancy_status IS NULL
                              OR expectancy_status NOT IN (
                                  'scored_walk_forward',
                                  'unscored_insufficient_prior_history'
                              )
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN decision_date IS NULL OR COALESCE(symbol,'')=''
                        THEN 1 ELSE 0 END)::BIGINT
          FROM feature_rows
        """
    ).fetchone()

    year_counts = {
        int(year): int(count)
        for year, count in connection.execute(
            """
            SELECT CAST(decision_year AS INTEGER),COUNT(*)::BIGINT
              FROM feature_rows
             GROUP BY 1
             ORDER BY 1
            """
        ).fetchall()
    }
    if sum(year_counts.values()) != EXPECTED_TOTAL_ROWS:
        raise ValueError(f"Year counts do not total {EXPECTED_TOTAL_ROWS}: {year_counts}")

    print(f"[cache] key={cache_key} root={cache_root}", flush=True)
    print(
        f"[input] rows={int(source_counts[0]):,} scored={int(source_counts[2]):,}",
        flush=True,
    )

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
            f"year={decision_year} rank rows={expected_rows:,}",
            flush=True,
        )
        entry = _write_ranked_partition(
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
            f"groups={entry['symbol_date_group_count']:,} "
            f"seconds={entry['runtime_seconds']:.3f}",
            flush=True,
        )

    ranked_glob = (
        cache_root
        / "parquet"
        / "ranked"
        / "decision_year=*"
        / "*.parquet"
    ).as_posix()
    connection.execute(
        f"CREATE VIEW ranked_rows AS SELECT * FROM read_parquet("
        f"{sql_literal(ranked_glob)}, hive_partitioning=true)"
    )

    selected_path = (
        cache_root
        / "parquet"
        / "selected"
        / "signalforge_grouped_ranked_symbol_date_winners.parquet"
    )
    selected_path.parent.mkdir(parents=True, exist_ok=True)
    selected_tmp = selected_path.with_name(selected_path.name + ".tmp")
    if selected_tmp.exists():
        selected_tmp.unlink()
    connection.execute(
        f"""
        COPY (
            SELECT *
              FROM ranked_rows
             WHERE symbol_date_rank=1
             ORDER BY decision_date,symbol
        ) TO {sql_literal(selected_tmp.as_posix())}
        (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)
        """
    )
    os.replace(selected_tmp, selected_path)
    connection.execute(
        f"CREATE VIEW selected_rows AS SELECT * FROM read_parquet("
        f"{sql_literal(selected_path.as_posix())})"
    )

    print("[validate] reconciling grouped ranks and one winner per symbol/date", flush=True)
    ranked_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               COUNT(DISTINCT (decision_date,symbol))::BIGINT,
               SUM(CASE WHEN symbol_date_rank=1 THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN symbol_date_rank<1
                              OR symbol_date_rank>symbol_date_candidate_count
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN symbol_date_rank=1
                              AND expectancy_status<>'scored_walk_forward'
                              AND symbol_date_scored_count>0
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN symbol_date_rank=1
                              AND (
                                  expectancy_status IS NULL
                                  OR expectancy_status NOT IN (
                                      'scored_walk_forward',
                                      'unscored_insufficient_prior_history'
                                  )
                              )
                        THEN 1 ELSE 0 END)::BIGINT
          FROM ranked_rows
        """
    ).fetchone()

    selected_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               COUNT(DISTINCT (decision_date,symbol))::BIGINT,
               SUM(CASE WHEN symbol_date_rank<>1 THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN expectancy_status='scored_walk_forward'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN expectancy_status=
                                  'unscored_insufficient_prior_history'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN outcome_geometry_class='same_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN outcome_geometry_class='multi_expiration'
                        THEN 1 ELSE 0 END)::BIGINT
          FROM selected_rows
        """
    ).fetchone()

    duplicate_rank_group_count = int(
        connection.execute(
            """
            SELECT COUNT(*)::BIGINT
              FROM (
                    SELECT decision_date,symbol,symbol_date_rank,COUNT(*) AS n
                      FROM ranked_rows
                     GROUP BY 1,2,3
                    HAVING COUNT(*)<>1
                   )
            """
        ).fetchone()[0]
    )
    noncontiguous_group_count = int(
        connection.execute(
            """
            SELECT COUNT(*)::BIGINT
              FROM (
                    SELECT decision_date,symbol,
                           COUNT(*) AS n,
                           MIN(symbol_date_rank) AS minimum_rank,
                           MAX(symbol_date_rank) AS maximum_rank,
                           COUNT(DISTINCT symbol_date_rank) AS distinct_rank_count
                      FROM ranked_rows
                     GROUP BY 1,2
                    HAVING minimum_rank<>1
                        OR maximum_rank<>n
                        OR distinct_rank_count<>n
                   )
            """
        ).fetchone()[0]
    )

    ranked_columns = _relation_columns(connection, "ranked_rows")
    banned_columns_present = [
        column for column in BANNED_RANKING_COLUMNS if column in ranked_columns
    ]

    connection.execute(
        """
        CREATE TEMP VIEW ranked_evaluation AS
        SELECT r.*,
               o.data_state,
               o.net_pnl_per_contract_dollars,
               o.net_executable_adjusted_return,
               CASE WHEN o.data_state='complete'
                          AND o.net_pnl_per_contract_dollars>0
                    THEN 1
                    WHEN o.data_state='complete' THEN 0
                    ELSE NULL
               END AS realized_positive_outcome
          FROM ranked_rows r
          JOIN outcome_rows o USING (structure_id)
        """
    )

    group_summary_path = (
        output_dir / "signalforge_grouped_ranked_selection_group_summary.csv"
    )
    write_csv(
        group_summary_path,
        _query_dicts(
            connection,
            """
            SELECT decision_year,
                   CASE
                     WHEN symbol_date_scored_count>0 THEN 'has_scored_candidate'
                     ELSE 'insufficient_history_only'
                   END AS group_scoring_state,
                   CASE
                     WHEN symbol_date_same_expiration_count>0
                      AND symbol_date_multi_expiration_count>0
                       THEN 'mixed_geometry'
                     WHEN symbol_date_multi_expiration_count>0
                       THEN 'multi_expiration_only'
                     ELSE 'same_expiration_only'
                   END AS group_geometry_state,
                   COUNT(*)::BIGINT AS symbol_date_group_count,
                   MEDIAN(symbol_date_candidate_count)
                       AS median_candidate_count,
                   MAX(symbol_date_candidate_count)
                       AS maximum_candidate_count
              FROM selected_rows
             GROUP BY 1,2,3
             ORDER BY 1,2,3
            """,
        ),
    )

    selected_year_path = (
        output_dir / "signalforge_grouped_ranked_selected_outcomes_by_year.csv"
    )
    write_csv(
        selected_year_path,
        _query_dicts(
            connection,
            """
            SELECT decision_year,
                   outcome_geometry_class,
                   expectancy_status,
                   COUNT(*)::BIGINT AS selected_structure_count,
                   SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END)::BIGINT
                       AS selected_labeled_count,
                   AVG(CASE WHEN data_state='complete'
                            THEN realized_positive_outcome END)
                       AS realized_positive_outcome_fraction,
                   AVG(CASE WHEN data_state='complete'
                            THEN net_executable_adjusted_return END)
                       AS average_realized_adjusted_return,
                   MEDIAN(CASE WHEN data_state='complete'
                               THEN net_executable_adjusted_return END)
                       AS median_realized_adjusted_return,
                   AVG(historical_positive_outcome_probability)
                       AS average_rank_probability,
                   MEDIAN(historical_positive_outcome_probability)
                       AS median_rank_probability
              FROM ranked_evaluation
             WHERE symbol_date_rank=1
             GROUP BY 1,2,3
             ORDER BY 1,2,3
            """,
        ),
    )

    selected_strategy_path = (
        output_dir
        / "signalforge_grouped_ranked_selected_outcomes_by_strategy_horizon.csv"
    )
    write_csv(
        selected_strategy_path,
        _query_dicts(
            connection,
            """
            SELECT strategy,holding_period_days,outcome_geometry_class,
                   expectancy_status,
                   COUNT(*)::BIGINT AS selected_structure_count,
                   SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END)::BIGINT
                       AS selected_labeled_count,
                   AVG(CASE WHEN data_state='complete'
                            THEN realized_positive_outcome END)
                       AS realized_positive_outcome_fraction,
                   AVG(CASE WHEN data_state='complete'
                            THEN net_executable_adjusted_return END)
                       AS average_realized_adjusted_return,
                   MEDIAN(CASE WHEN data_state='complete'
                               THEN net_executable_adjusted_return END)
                       AS median_realized_adjusted_return,
                   AVG(historical_positive_outcome_probability)
                       AS average_rank_probability
              FROM ranked_evaluation
             WHERE symbol_date_rank=1
             GROUP BY 1,2,3,4
             ORDER BY selected_structure_count DESC,1,2,3,4
            """,
        ),
    )

    rank_band_path = (
        output_dir / "signalforge_grouped_ranked_realized_outcomes_by_rank_band.csv"
    )
    write_csv(
        rank_band_path,
        _query_dicts(
            connection,
            """
            SELECT decision_year,
                   outcome_geometry_class,
                   CASE
                     WHEN symbol_date_rank=1 THEN '01_rank_1'
                     WHEN symbol_date_rank<=5 THEN '02_ranks_2_5'
                     WHEN symbol_date_rank<=10 THEN '03_ranks_6_10'
                     WHEN symbol_date_rank<=25 THEN '04_ranks_11_25'
                     ELSE '05_rank_gt_25'
                   END AS rank_band,
                   COUNT(*)::BIGINT AS candidate_count,
                   SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END)::BIGINT
                       AS labeled_count,
                   AVG(CASE WHEN data_state='complete'
                            THEN realized_positive_outcome END)
                       AS realized_positive_outcome_fraction,
                   AVG(CASE WHEN data_state='complete'
                            THEN net_executable_adjusted_return END)
                       AS average_realized_adjusted_return,
                   AVG(historical_positive_outcome_probability)
                       AS average_historical_positive_probability
              FROM ranked_evaluation
             WHERE expectancy_status='scored_walk_forward'
             GROUP BY 1,2,3
             ORDER BY 1,2,3
            """,
        ),
    )

    probability_calibration_path = (
        output_dir
        / "signalforge_grouped_ranked_probability_calibration_by_bucket.csv"
    )
    write_csv(
        probability_calibration_path,
        _query_dicts(
            connection,
            """
            SELECT decision_year,
                   outcome_geometry_class,
                   CASE
                     WHEN historical_positive_outcome_probability<0.10
                       THEN '00_10pct'
                     WHEN historical_positive_outcome_probability<0.20
                       THEN '10_20pct'
                     WHEN historical_positive_outcome_probability<0.30
                       THEN '20_30pct'
                     WHEN historical_positive_outcome_probability<0.40
                       THEN '30_40pct'
                     WHEN historical_positive_outcome_probability<0.50
                       THEN '40_50pct'
                     WHEN historical_positive_outcome_probability<0.60
                       THEN '50_60pct'
                     WHEN historical_positive_outcome_probability<0.70
                       THEN '60_70pct'
                     WHEN historical_positive_outcome_probability<0.80
                       THEN '70_80pct'
                     WHEN historical_positive_outcome_probability<0.90
                       THEN '80_90pct'
                     ELSE '90_100pct'
                   END AS probability_bucket,
                   COUNT(*)::BIGINT AS candidate_count,
                   SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END)::BIGINT
                       AS labeled_count,
                   AVG(historical_positive_outcome_probability)
                       AS average_predicted_positive_probability,
                   AVG(CASE WHEN data_state='complete'
                            THEN realized_positive_outcome END)
                       AS realized_positive_outcome_fraction,
                   AVG(CASE WHEN data_state='complete'
                            THEN realized_positive_outcome END)
                     - AVG(historical_positive_outcome_probability)
                       AS realized_minus_predicted_probability,
                   AVG(CASE WHEN data_state='complete'
                            THEN net_executable_adjusted_return END)
                       AS average_realized_adjusted_return
              FROM ranked_evaluation
             WHERE expectancy_status='scored_walk_forward'
             GROUP BY 1,2,3
             ORDER BY 1,2,3
            """,
        ),
    )

    group_relative_path = (
        output_dir
        / "signalforge_grouped_ranked_selected_vs_group_average.csv"
    )
    write_csv(
        group_relative_path,
        _query_dicts(
            connection,
            """
            WITH group_eval AS (
                SELECT decision_year,decision_date,symbol,
                       MAX(
                           CASE WHEN symbol_date_rank=1
                                      AND data_state='complete'
                                THEN net_executable_adjusted_return END
                       ) AS selected_adjusted_return,
                       MAX(
                           CASE WHEN symbol_date_rank=1
                                      AND data_state='complete'
                                THEN realized_positive_outcome END
                       ) AS selected_positive_outcome,
                       AVG(
                           CASE WHEN data_state='complete'
                                THEN net_executable_adjusted_return END
                       ) AS group_average_adjusted_return,
                       AVG(
                           CASE WHEN data_state='complete'
                                THEN realized_positive_outcome END
                       ) AS group_positive_outcome_fraction,
                       SUM(CASE WHEN data_state='complete'
                                THEN 1 ELSE 0 END)::BIGINT
                           AS group_labeled_candidate_count
                  FROM ranked_evaluation
                 GROUP BY 1,2,3
            )
            SELECT decision_year,
                   COUNT(*)::BIGINT AS comparable_group_count,
                   AVG(selected_adjusted_return)
                       AS average_selected_adjusted_return,
                   AVG(group_average_adjusted_return)
                       AS average_group_candidate_adjusted_return,
                   AVG(selected_adjusted_return-group_average_adjusted_return)
                       AS average_selected_minus_group_adjusted_return,
                   AVG(selected_positive_outcome)
                       AS selected_positive_outcome_fraction,
                   AVG(group_positive_outcome_fraction)
                       AS average_group_positive_outcome_fraction,
                   AVG(selected_positive_outcome-group_positive_outcome_fraction)
                       AS selected_minus_group_positive_fraction,
                   MEDIAN(group_labeled_candidate_count)
                       AS median_group_labeled_candidate_count
              FROM group_eval
             WHERE selected_adjusted_return IS NOT NULL
             GROUP BY 1
             ORDER BY 1
            """,
        ),
    )

    candidate_type_audit_path = (
        output_dir / "signalforge_grouped_ranked_candidate_type_audit.csv"
    )
    write_csv(
        candidate_type_audit_path,
        _query_dicts(
            connection,
            """
            SELECT CASE WHEN o.is_current_control THEN 'current_control'
                        ELSE 'expanded_alternative' END AS candidate_type,
                   CASE WHEN r.symbol_date_rank=1 THEN 'selected_rank_1'
                        ELSE 'not_selected' END AS selection_state,
                   r.outcome_geometry_class,
                   r.expectancy_status,
                   COUNT(*)::BIGINT AS structure_count,
                   AVG(r.historical_positive_outcome_probability)
                       AS average_historical_positive_probability,
                   AVG(CASE WHEN o.data_state='complete'
                            THEN CASE WHEN o.net_pnl_per_contract_dollars>0
                                      THEN 1.0 ELSE 0.0 END END)
                       AS realized_positive_outcome_fraction
              FROM ranked_rows r
              JOIN outcome_rows o USING (structure_id)
             GROUP BY 1,2,3,4
             ORDER BY 1,2,3,4
            """,
        ),
    )

    partition_manifest_path = (
        output_dir / "signalforge_grouped_ranked_selection_partition_manifest.csv"
    )
    write_csv(partition_manifest_path, partition_rows)

    checks = {
        "source_rows_exact": int(source_counts[0]) == EXPECTED_TOTAL_ROWS,
        "source_ids_unique": int(source_counts[1]) == EXPECTED_TOTAL_ROWS,
        "source_scored_rows_exact": int(source_counts[2]) == EXPECTED_SCORED_ROWS,
        "source_insufficient_history_rows_exact": int(source_counts[3])
        == EXPECTED_INSUFFICIENT_HISTORY_ROWS,
        "source_same_expiration_rows_exact": int(source_counts[4])
        == EXPECTED_SAME_EXPIRATION_ROWS,
        "source_multi_expiration_rows_exact": int(source_counts[5])
        == EXPECTED_MULTI_EXPIRATION_ROWS,
        "source_status_vocabulary_exact": int(source_counts[6] or 0) == 0,
        "source_group_keys_nonmissing": int(source_counts[7] or 0) == 0,
        "ranked_rows_exact": int(ranked_counts[0]) == EXPECTED_TOTAL_ROWS,
        "ranked_ids_unique": int(ranked_counts[1]) == EXPECTED_TOTAL_ROWS,
        "one_selected_per_symbol_date":
            int(ranked_counts[2]) == int(ranked_counts[3]),
        "rank_bounds_exact": int(ranked_counts[4] or 0) == 0,
        "no_unscored_winner_when_scored_available":
            int(ranked_counts[5] or 0) == 0,
        "selected_status_vocabulary_exact":
            int(ranked_counts[6] or 0) == 0,
        "selected_rows_equal_group_count":
            int(selected_counts[0]) == int(ranked_counts[2]),
        "selected_ids_unique": int(selected_counts[1]) == int(selected_counts[0]),
        "selected_symbol_date_unique":
            int(selected_counts[2]) == int(selected_counts[0]),
        "selected_rank_one_exact": int(selected_counts[3] or 0) == 0,
        "selected_status_counts_balance":
            int(selected_counts[4]) + int(selected_counts[5])
            == int(selected_counts[0]),
        "selected_geometry_counts_balance":
            int(selected_counts[6]) + int(selected_counts[7])
            == int(selected_counts[0]),
        "rank_keys_unique": duplicate_rank_group_count == 0,
        "ranks_contiguous_within_group": noncontiguous_group_count == 0,
        "banned_outcome_and_candidate_type_columns_absent":
            not banned_columns_present,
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
        output_dir / "signalforge_grouped_ranked_selection_checkpoint_snapshot.json"
    )
    write_json(checkpoint_snapshot_path, checkpoint)

    success_path = cache_root / "_SUCCESS.json"
    summary_path = (
        output_dir
        / "signalforge_all_structure_grouped_ranked_selection_replay_summary.json"
    )
    summary = {
        "adapter_type": "all_structure_grouped_ranked_selection_replay_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "contract": "all_structure_grouped_ranked_selection_replay",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "feature_summary_path": str(inputs["feature_summary_path"]),
            "feature_summary_sha256": sha256(inputs["feature_summary_path"]),
            "feature_source_path": str(inputs["feature_source_path"]),
            "feature_source_sha256": sha256(inputs["feature_source_path"]),
            "feature_parquet_glob": inputs["feature_glob"],
            "outcome_parquet_glob": inputs["outcome_glob"],
        },
        "ranking_contract": {
            "group_keys": list(GROUP_KEYS),
            "one_selected_structure_per_symbol_date": True,
            "all_candidates_retained_in_ranked_warehouse": True,
            "status_priority": [
                "scored_walk_forward",
                "unscored_insufficient_prior_history",
            ],
            "ranking_order": list(RANKING_ORDER),
            "primary_rank_basis":
                "historical_positive_outcome_probability_descending",
            "positive_or_negative_expectancy_used_as_filter": False,
            "historical_expected_adjusted_return_used_as_secondary_rank": True,
            "current_outcome_values_used_for_ranking": False,
            "candidate_type_used_for_ranking": False,
            "unscored_candidates_retained": True,
            "winner_fallback_when_no_scored_candidate":
                "stable_strategy_horizon_structure_id_order_across_all_geometries",
        },
        "metrics": {
            "ranked_row_count": int(ranked_counts[0]),
            "unique_structure_id_count": int(ranked_counts[1]),
            "symbol_date_group_count": int(ranked_counts[2]),
            "selected_winner_count": int(selected_counts[0]),
            "selected_scored_count": int(selected_counts[4]),
            "selected_insufficient_history_count": int(selected_counts[5]),
            "selected_same_expiration_count": int(selected_counts[6]),
            "selected_multi_expiration_count": int(selected_counts[7]),
            "selected_scored_fraction":
                int(selected_counts[4]) / int(selected_counts[0]),
            "selected_reference_violation_count": int(ranked_counts[5] or 0),
            "selected_status_vocabulary_violation_count":
                int(ranked_counts[6] or 0),
            "duplicate_rank_group_count": duplicate_rank_group_count,
            "noncontiguous_group_count": noncontiguous_group_count,
            "built_partition_count": built,
            "resumed_partition_count": resumed,
            "banned_ranking_columns_present": banned_columns_present,
        },
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
            "ranked_parquet_glob": ranked_glob,
            "selected_winners_path": str(selected_path),
            "selected_winners_sha256": sha256(selected_path),
            "checkpoint_path": str(checkpoint_path(cache_root)),
            "success_path": str(success_path),
        },
        "paths": {
            "group_summary": str(group_summary_path),
            "selected_outcomes_by_year": str(selected_year_path),
            "selected_outcomes_by_strategy_horizon": str(selected_strategy_path),
            "realized_outcomes_by_rank_band": str(rank_band_path),
            "probability_calibration": str(probability_calibration_path),
            "selected_vs_group_average": str(group_relative_path),
            "candidate_type_audit": str(candidate_type_audit_path),
            "partition_manifest": str(partition_manifest_path),
            "checkpoint_snapshot": str(checkpoint_snapshot_path),
            "summary": str(summary_path),
        },
        "assessment": {
            "portfolio_replay_authorized": not blockers,
            "ranking_policy_promotion_authorized": False,
            "expectancy_model_training_authorized": False,
            "interpretation": (
                "Every rule-compliant same- and multi-expiration structure remains in the ranked warehouse. "
                "Exactly one winner is selected per symbol and decision date using "
                "strictly walk-forward historical probability and prespecified "
                "secondary tie-breakers. Current outcomes are joined only after "
                "ranking for replay evaluation."
            ),
        },
        "recommended_next_action": (
            "review realized rank lift, calibration, selected strategy mix and "
            "coverage. If the grouped ranking is informative and stable, pass the "
            "one-per-symbol/date winner stream into the standard portfolio "
            "construction, sizing, capital and execution replay without introducing "
            "a positive-expectancy eligibility filter."
            if not blockers
            else "resolve grouped-ranking replay blockers before portfolio replay."
        ),
        "canonical_mutation_policy": "none",
        "ranking_replay_performed": True,
        "expectancy_trained": False,
        "training_authorized": False,
        "portfolio_replay_authorized": not blockers,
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
                    "signalforge_all_structure_grouped_ranked_selection_replay_success",
                "schema_version": SCHEMA_VERSION,
                "cache_key": cache_key,
                "completed_utc": utc_stamp(),
                "ranked_row_count": int(ranked_counts[0]),
                "symbol_date_group_count": int(ranked_counts[2]),
                "selected_winner_count": int(selected_counts[0]),
                "summary_path": str(summary_path),
                "canonical_mutation_policy": "none",
                "expectancy_trained": False,
                "promotion_performed": False,
                "commit_performed": False,
            },
        )

    connection.close()

    print("", flush=True)
    print("--- grouped ranked selection replay compact ---", flush=True)
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(f"ranked_row_count: {int(ranked_counts[0]):,}", flush=True)
    print(f"symbol_date_group_count: {int(ranked_counts[2]):,}", flush=True)
    print(f"selected_winner_count: {int(selected_counts[0]):,}", flush=True)
    print(f"selected_scored_count: {int(selected_counts[4]):,}", flush=True)
    print(
        f"selected_insufficient_history_count: {int(selected_counts[5]):,}",
        flush=True,
    )
    print(
        f"selected_same_expiration_count: {int(selected_counts[6]):,}",
        flush=True,
    )
    print(
        f"selected_multi_expiration_count: {int(selected_counts[7]):,}",
        flush=True,
    )
    print(
        "portfolio_replay_authorized: "
        f"{summary['portfolio_replay_authorized']}",
        flush=True,
    )
    print("expectancy_model_training_authorized: False", flush=True)
    print(f"recommended_next_action: {summary['recommended_next_action']}", flush=True)
    return summary
