from __future__ import annotations

import csv
import hashlib
import inspect
import json
import os
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from signalforge.backtesting import (
    grouped_selected_noncomplete_locked_recovery_economic_preflight
    as economic_preflight,
)
from signalforge.backtesting import (
    grouped_selected_outcome_coverage_preflight as coverage_preflight,
)

SCHEMA_VERSION = (
    "signalforge_grouped_selected_winner_locked_recovery_shadow_merge.v1_0_2"
)
ARTIFACT_TYPE = (
    "signalforge_grouped_selected_winner_locked_recovery_shadow_merge"
)
CACHE_ARTIFACT_TYPE = (
    "signalforge_grouped_selected_winner_locked_recovery_shadow_merge_cache"
)
MERGE_POLICY_ID = "selected_winner_locked_recovery_complete_only.v1"

EXPECTED_SELECTED_WINNERS = 7_150
EXPECTED_ORIGINAL_COMPLETE = 4_952
EXPECTED_ORIGINAL_NONCOMPLETE = 2_198
EXPECTED_RECOVERED_COMPLETE = 194
EXPECTED_RECOVERY_STRUCTURE_LEGS = 430
EXPECTED_FINAL_COMPLETE = 5_146
EXPECTED_FINAL_NONCOMPLETE = 2_004
EXPECTED_FINAL_COMPLETE_FRACTION = EXPECTED_FINAL_COMPLETE / EXPECTED_SELECTED_WINNERS

EXPECTED_SELECTED_SAME_EXPIRATION = 5_906
EXPECTED_SELECTED_MULTI_EXPIRATION = 1_244
EXPECTED_ORIGINAL_COMPLETE_SAME_EXPIRATION = 3_975
EXPECTED_ORIGINAL_COMPLETE_MULTI_EXPIRATION = 977
EXPECTED_RECOVERED_SAME_EXPIRATION = 152
EXPECTED_RECOVERED_MULTI_EXPIRATION = 42
EXPECTED_FINAL_COMPLETE_SAME_EXPIRATION = 4_127
EXPECTED_FINAL_COMPLETE_MULTI_EXPIRATION = 1_019

EXPECTED_SELECTION_SUMMARY_SHA256 = (
    "075835a61b2b2239f2c779226dc057e7c4cf30376c0d5204dfe6b9b9febcb16b"
)
EXPECTED_COVERAGE_SUMMARY_SHA256 = (
    "0058110de5533d2e06701cc10df1f2daea6b2ba499055b702ab35d6a6e2eb047"
)
EXPECTED_ECONOMIC_SUMMARY_SHA256 = (
    "db8da1ae3bfc1923c8cbdc246b8949540c407a52c15ad467139ab2bab516a469"
)
EXPECTED_SELECTION_SOURCE_SHA256 = (
    "d08b58e3b0cd0a3d6f2c45a7f06c6a5ccef2cc93fa4aa9907daf45541a130dbe"
)
EXPECTED_COVERAGE_SOURCE_SHA256 = (
    "db9f682c9f7c80bc598ddb48e69af1284b9865da72647f72d6c99f4563a6fb1d"
)
EXPECTED_ECONOMIC_SOURCE_SHA256 = (
    "abdd1bdd5962c2cc4e3cc2cf92de9463f00b87057c8fd8c79310fefe0b4617b3"
)
EXPECTED_SELECTED_WINNERS_SHA256 = (
    "dbdecdea7ac443fafa57450ade271df43de3c86208dd3f090b03d46e24a74978"
)
EXPECTED_RECOVERY_OUTCOMES_SHA256 = (
    "3f607bb0713bd156487c61b29fc8f3f72e5ad8515ea2f5e73239c83a565cbdba"
)
EXPECTED_QUOTE_LINEAGE_SHA256 = (
    "8e5c05141fc071e0d7e0e91147988a76eeebc3ce797117d57dee2c4bb529f71b"
)

OUTCOME_ECONOMIC_COLUMNS = (
    "selected_exit_date",
    "entry_net_executable_debit",
    "exit_strategy_executable_value",
    "round_trip_fees_per_contract_dollars",
    "net_pnl_per_contract_dollars",
    "executable_risk_capital_per_contract_dollars",
    "net_executable_adjusted_return",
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
                fields.append(key)
                seen.add(key)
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


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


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


def _column_projection(
    columns: Sequence[str],
    alias: str,
) -> str:
    return ", ".join(
        f"{alias}.{quote_identifier(column)}"
        for column in columns
    )


def _difference_count(
    connection: Any,
    *,
    left_sql: str,
    right_sql: str,
) -> int:
    return int(
        connection.execute(
            f"SELECT COUNT(*) FROM (({left_sql}) EXCEPT ({right_sql}))"
        ).fetchone()[0]
    )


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
        f"No pinned ready {filename} satisfied the shadow-merge contract."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    coverage_summary_path, coverage_summary = _latest_ready_summary(
        repo_root,
        "signalforge_grouped_selected_outcome_coverage_preflight_summary.json",
        EXPECTED_COVERAGE_SUMMARY_SHA256,
        lambda value: (
            int((value.get("metrics") or {}).get("selected_winner_count") or 0)
            == EXPECTED_SELECTED_WINNERS
            and int((value.get("metrics") or {}).get("complete_outcome_count") or 0)
            == EXPECTED_ORIGINAL_COMPLETE
            and int((value.get("metrics") or {}).get("noncomplete_outcome_count") or 0)
            == EXPECTED_ORIGINAL_NONCOMPLETE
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
    economic_summary_path, economic_summary = _latest_ready_summary(
        repo_root,
        "signalforge_grouped_selected_noncomplete_locked_recovery_"
        "economic_preflight_summary.json",
        EXPECTED_ECONOMIC_SUMMARY_SHA256,
        lambda value: (
            int((value.get("metrics") or {}).get("locked_candidate_count") or 0)
            == EXPECTED_RECOVERED_COMPLETE
            and int(
                (value.get("metrics") or {}).get(
                    "complete_recovered_outcome_count"
                )
                or 0
            )
            == EXPECTED_RECOVERED_COMPLETE
            and int(
                (value.get("metrics") or {}).get(
                    "noncomplete_recovered_outcome_count"
                )
                or 0
            )
            == 0
            and bool(
                (value.get("assessment") or {}).get(
                    "complete_recovered_outcome_merge_authorized"
                )
            )
            and not bool(
                (value.get("assessment") or {}).get(
                    "portfolio_replay_authorized"
                )
            )
        ),
    )

    coverage_inputs = coverage_summary.get("inputs") or {}
    economic_cache = economic_summary.get("cache") or {}

    selection_summary_path = Path(
        clean(coverage_inputs.get("selection_summary_path"))
    )
    selected_winners_path = Path(
        clean(coverage_inputs.get("selected_winners_path"))
    )
    original_outcome_glob = clean(
        coverage_inputs.get("outcome_parquet_glob")
    ).replace("\\", "/")
    recovery_outcomes_path = Path(
        clean(economic_cache.get("locked_recovery_outcomes_path"))
    )
    quote_lineage_path = Path(
        clean(economic_cache.get("quote_lineage_path"))
    )

    required_files = {
        "selection summary": selection_summary_path,
        "selected winners": selected_winners_path,
        "recovery outcomes": recovery_outcomes_path,
        "recovery quote lineage": quote_lineage_path,
    }
    for label, path in required_files.items():
        if not path.is_file():
            raise FileNotFoundError(f"Missing {label}: {path}")
    if not original_outcome_glob:
        raise ValueError("Coverage summary did not provide outcome Parquet glob.")

    exact_hashes = {
        selection_summary_path: EXPECTED_SELECTION_SUMMARY_SHA256,
        selected_winners_path: EXPECTED_SELECTED_WINNERS_SHA256,
        recovery_outcomes_path: EXPECTED_RECOVERY_OUTCOMES_SHA256,
        quote_lineage_path: EXPECTED_QUOTE_LINEAGE_SHA256,
    }
    for path, expected in exact_hashes.items():
        actual = sha256(path)
        if actual != expected:
            raise ValueError(
                f"Pinned input changed: {path}\n"
                f"Expected: {expected}\nActual:   {actual}"
            )

    source_paths = {
        Path(inspect.getsourcefile(coverage_preflight) or ""):
            EXPECTED_COVERAGE_SOURCE_SHA256,
        Path(inspect.getsourcefile(economic_preflight) or ""):
            EXPECTED_ECONOMIC_SOURCE_SHA256,
        Path(clean(coverage_inputs.get("selection_source_path"))):
            EXPECTED_SELECTION_SOURCE_SHA256,
    }
    for path, expected in source_paths.items():
        if not path.is_file():
            raise FileNotFoundError(f"Missing pinned source: {path}")
        actual = sha256(path)
        if actual != expected:
            raise ValueError(
                f"Pinned source changed: {path}\n"
                f"Expected: {expected}\nActual:   {actual}"
            )

    return {
        "coverage_summary_path": coverage_summary_path,
        "coverage_summary": coverage_summary,
        "economic_summary_path": economic_summary_path,
        "economic_summary": economic_summary,
        "selection_summary_path": selection_summary_path,
        "selected_winners_path": selected_winners_path,
        "original_outcome_glob": original_outcome_glob,
        "recovery_outcomes_path": recovery_outcomes_path,
        "quote_lineage_path": quote_lineage_path,
        "coverage_source_path":
            Path(inspect.getsourcefile(coverage_preflight) or ""),
        "economic_source_path":
            Path(inspect.getsourcefile(economic_preflight) or ""),
        "selection_source_path":
            Path(clean(coverage_inputs.get("selection_source_path"))),
    }


def build_cache_key(inputs: Mapping[str, Any]) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "merge_policy_id": MERGE_POLICY_ID,
        "coverage_summary_sha256":
            sha256(inputs["coverage_summary_path"]),
        "economic_summary_sha256":
            sha256(inputs["economic_summary_path"]),
        "selection_summary_sha256":
            sha256(inputs["selection_summary_path"]),
        "selected_winners_sha256":
            sha256(inputs["selected_winners_path"]),
        "recovery_outcomes_sha256":
            sha256(inputs["recovery_outcomes_path"]),
        "quote_lineage_sha256":
            sha256(inputs["quote_lineage_path"]),
        "coverage_source_sha256":
            sha256(inputs["coverage_source_path"]),
        "economic_source_sha256":
            sha256(inputs["economic_source_path"]),
        "selection_source_sha256":
            sha256(inputs["selection_source_path"]),
    }
    return hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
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
    connection.execute(
        f"PRAGMA memory_limit={sql_literal(memory_limit)}"
    )
    connection.execute(
        f"PRAGMA temp_directory={sql_literal(temp_directory.as_posix())}"
    )
    connection.execute(
        f"""
        CREATE VIEW selected_winners AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["selected_winners_path"].as_posix())}
          )
        """
    )
    connection.execute(
        f"""
        CREATE VIEW original_outcomes AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["original_outcome_glob"])},
               hive_partitioning=true
          )
        """
    )
    connection.execute(
        f"""
        CREATE VIEW recovery_outcomes AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["recovery_outcomes_path"].as_posix())}
          )
        """
    )
    connection.execute(
        f"""
        CREATE VIEW recovery_quote_lineage AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["quote_lineage_path"].as_posix())}
          )
        """
    )
    return connection


def _create_shadow_relations(connection: Any) -> dict[str, Any]:
    selected_columns = _relation_columns(connection, "selected_winners")
    original_columns = _relation_columns(connection, "original_outcomes")
    recovery_columns = _relation_columns(connection, "recovery_outcomes")

    if "structure_id" not in selected_columns:
        raise ValueError("Selected winners do not contain structure_id.")
    for relation, columns in (
        ("original outcomes", original_columns),
        ("recovery outcomes", recovery_columns),
    ):
        if "structure_id" not in columns:
            raise ValueError(f"{relation} do not contain structure_id.")
        if "data_state" not in columns:
            raise ValueError(f"{relation} do not contain data_state.")

    connection.execute(
        """
        CREATE TEMP VIEW selected_original_outcomes AS
        SELECT o.*
          FROM original_outcomes o
          JOIN selected_winners s USING (structure_id)
        """
    )
    connection.execute(
        f"""
        CREATE TEMP VIEW shadow_merged_outcomes AS
        SELECT r.*,
               'locked_recovery_complete' AS shadow_outcome_source,
               {sql_literal(MERGE_POLICY_ID)}
                   AS shadow_merge_policy_id
          FROM recovery_outcomes r
        UNION ALL BY NAME
        SELECT o.*,
               'original_selected_outcome' AS shadow_outcome_source,
               {sql_literal(MERGE_POLICY_ID)}
                   AS shadow_merge_policy_id
          FROM selected_original_outcomes o
         WHERE NOT EXISTS (
               SELECT 1
                 FROM recovery_outcomes r
                WHERE r.structure_id=o.structure_id
         )
        """
    )

    merged_columns = _relation_columns(
        connection,
        "shadow_merged_outcomes",
    )
    selected_set = set(selected_columns)
    appended_outcome_columns = [
        column
        for column in merged_columns
        if column not in selected_set
    ]
    recovery_payload_columns = [
        "structure_id",
        *[
            column
            for column in recovery_columns
            if column not in selected_set
        ],
    ]
    recovery_overlap_columns = [
        column
        for column in recovery_columns
        if column in selected_set and column != "structure_id"
    ]
    missing_required_payload_columns = sorted(
        {
            "data_state",
            *OUTCOME_ECONOMIC_COLUMNS,
        }
        - set(recovery_payload_columns)
    )
    if missing_required_payload_columns:
        raise ValueError(
            "Recovery outcome payload omits required economic columns: "
            f"{missing_required_payload_columns}"
        )
    selected_projection = _column_projection(
        selected_columns,
        "s",
    )
    outcome_projection = _column_projection(
        appended_outcome_columns,
        "o",
    )
    projections = [selected_projection]
    if outcome_projection:
        projections.append(outcome_projection)
    existing_output_columns = (
        selected_set | set(appended_outcome_columns)
    )

    if "realized_positive_outcome" not in existing_output_columns:
        projections.append(
            """
            CASE
              WHEN o.data_state='complete'
               AND o.net_pnl_per_contract_dollars>0
                THEN 1
              WHEN o.data_state='complete'
                THEN 0
              ELSE NULL
            END::INTEGER AS realized_positive_outcome
            """.strip()
        )
    if "observed_replay_state" not in existing_output_columns:
        projections.append(
            """
            CASE
              WHEN o.data_state='complete'
                THEN 'replay_usable_complete_outcome'
              ELSE 'replay_skipped_noncomplete_'||o.data_state
            END AS observed_replay_state
            """.strip()
        )

    recovery_set = set(recovery_columns)
    optional_recovery_columns = {
        "candidate_type": "locked_recovery_candidate_type",
        "locked_recovery_geometry": "locked_recovery_geometry",
        "selected_recovery_source": "locked_recovery_source",
        "prescribed_close_date": "locked_recovery_prescribed_close_date",
        "scheduled_target_exit_date":
            "locked_recovery_scheduled_target_exit_date",
    }
    for source_column, output_column in optional_recovery_columns.items():
        if output_column in existing_output_columns:
            continue
        if source_column in recovery_set:
            projections.append(
                f"r.{quote_identifier(source_column)} "
                f"AS {quote_identifier(output_column)}"
            )
        else:
            projections.append(
                f"NULL::VARCHAR AS {quote_identifier(output_column)}"
            )
        existing_output_columns.add(output_column)

    connection.execute(
        f"""
        CREATE TEMP VIEW shadow_selected_winner_stream AS
        SELECT {", ".join(projections)}
          FROM selected_winners s
          JOIN shadow_merged_outcomes o USING (structure_id)
          LEFT JOIN recovery_outcomes r USING (structure_id)
        """
    )
    return {
        "selected_columns": selected_columns,
        "original_columns": original_columns,
        "recovery_columns": recovery_columns,
        "recovery_payload_columns": recovery_payload_columns,
        "recovery_overlap_columns": recovery_overlap_columns,
        "merged_columns": merged_columns,
        "shadow_columns": _relation_columns(
            connection,
            "shadow_selected_winner_stream",
        ),
    }


def run_shadow_merge(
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
        / "grouped_selected_winner_locked_recovery_shadow_merge_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)
    stream_path = (
        cache_root
        / "signalforge_grouped_selected_winner_locked_recovery_shadow_stream.parquet"
    )

    connection = _open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )
    schemas = _create_shadow_relations(connection)

    source_counts = connection.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM selected_winners)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id)
             FROM selected_winners)::BIGINT,
          (SELECT COUNT(DISTINCT (decision_date,symbol))
             FROM selected_winners)::BIGINT,
          (SELECT COUNT(*) FROM selected_original_outcomes)::BIGINT,
          (SELECT COUNT(*) FROM recovery_outcomes)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id)
             FROM recovery_outcomes)::BIGINT,
          (SELECT COUNT(*) FROM recovery_quote_lineage)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id)
             FROM recovery_quote_lineage)::BIGINT,
          (SELECT COUNT(*)
             FROM selected_original_outcomes
            WHERE data_state='complete')::BIGINT,
          (SELECT COUNT(*)
             FROM selected_original_outcomes
            WHERE data_state<>'complete')::BIGINT,
          (SELECT COUNT(*)
             FROM recovery_outcomes
            WHERE data_state='complete')::BIGINT,
          (SELECT COUNT(*)
             FROM recovery_outcomes
            WHERE data_state<>'complete')::BIGINT,
          (SELECT COUNT(*)
             FROM recovery_outcomes r
             JOIN selected_original_outcomes o USING (structure_id)
            WHERE o.data_state='complete')::BIGINT,
          (SELECT COUNT(*)
             FROM recovery_outcomes r
             JOIN selected_original_outcomes o USING (structure_id)
            WHERE o.data_state<>'complete')::BIGINT
        """
    ).fetchone()

    temporary = stream_path.with_name(stream_path.name + ".tmp")
    if temporary.exists():
        temporary.unlink()
    connection.execute(
        f"""
        COPY (
            SELECT *
              FROM shadow_selected_winner_stream
             ORDER BY decision_date,symbol,structure_id
        )
        TO {sql_literal(temporary.as_posix())}
        (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)
        """
    )
    os.replace(temporary, stream_path)
    connection.execute(
        f"""
        CREATE VIEW materialized_shadow_stream AS
        SELECT *
          FROM read_parquet({sql_literal(stream_path.as_posix())})
        """
    )

    final_counts = connection.execute(
        """
        SELECT
          COUNT(*)::BIGINT,
          COUNT(DISTINCT structure_id)::BIGINT,
          COUNT(DISTINCT (decision_date,symbol))::BIGINT,
          SUM(CASE WHEN data_state='complete'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state<>'complete'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN shadow_outcome_source=
                        'locked_recovery_complete'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN shadow_outcome_source=
                        'original_selected_outcome'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state='complete'
                        AND outcome_geometry_class='same_expiration'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state='complete'
                        AND outcome_geometry_class='multi_expiration'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state='complete' AND (
                        selected_exit_date IS NULL
                        OR entry_net_executable_debit IS NULL
                        OR exit_strategy_executable_value IS NULL
                        OR round_trip_fees_per_contract_dollars IS NULL
                        OR net_pnl_per_contract_dollars IS NULL
                        OR executable_risk_capital_per_contract_dollars
                           IS NULL
                        OR executable_risk_capital_per_contract_dollars<=0
                        OR net_executable_adjusted_return IS NULL
                        OR NOT isfinite(net_pnl_per_contract_dollars)
                        OR NOT isfinite(
                            executable_risk_capital_per_contract_dollars
                        )
                        OR NOT isfinite(net_executable_adjusted_return)
                   )
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state<>'complete'
                        AND net_pnl_per_contract_dollars=0
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN observed_replay_state IS NULL
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN shadow_merge_policy_id<>?
                   THEN 1 ELSE 0 END)::BIGINT
          FROM materialized_shadow_stream
        """,
        [MERGE_POLICY_ID],
    ).fetchone()

    selected_columns = schemas["selected_columns"]
    original_columns = schemas["original_columns"]
    recovery_columns = schemas["recovery_columns"]
    recovery_payload_columns = schemas["recovery_payload_columns"]
    recovery_overlap_columns = schemas["recovery_overlap_columns"]

    selected_projection_shadow = _column_projection(
        selected_columns,
        "m",
    )
    selected_projection_source = _column_projection(
        selected_columns,
        "s",
    )
    selected_source_to_shadow = _difference_count(
        connection,
        left_sql=(
            f"SELECT {selected_projection_source} "
            "FROM selected_winners s"
        ),
        right_sql=(
            f"SELECT {selected_projection_shadow} "
            "FROM materialized_shadow_stream m"
        ),
    )
    selected_shadow_to_source = _difference_count(
        connection,
        left_sql=(
            f"SELECT {selected_projection_shadow} "
            "FROM materialized_shadow_stream m"
        ),
        right_sql=(
            f"SELECT {selected_projection_source} "
            "FROM selected_winners s"
        ),
    )

    original_projection_shadow = _column_projection(
        original_columns,
        "m",
    )
    original_projection_source = _column_projection(
        original_columns,
        "o",
    )
    original_complete_source_to_shadow = _difference_count(
        connection,
        left_sql=(
            f"SELECT {original_projection_source} "
            "FROM selected_original_outcomes o "
            "WHERE o.data_state='complete'"
        ),
        right_sql=(
            f"SELECT {original_projection_shadow} "
            "FROM materialized_shadow_stream m "
            "JOIN selected_original_outcomes o USING (structure_id) "
            "WHERE o.data_state='complete'"
        ),
    )
    original_complete_shadow_to_source = _difference_count(
        connection,
        left_sql=(
            f"SELECT {original_projection_shadow} "
            "FROM materialized_shadow_stream m "
            "JOIN selected_original_outcomes o USING (structure_id) "
            "WHERE o.data_state='complete'"
        ),
        right_sql=(
            f"SELECT {original_projection_source} "
            "FROM selected_original_outcomes o "
            "WHERE o.data_state='complete'"
        ),
    )

    recovery_payload_projection_shadow = _column_projection(
        recovery_payload_columns,
        "m",
    )
    recovery_payload_projection_source = _column_projection(
        recovery_payload_columns,
        "r",
    )
    recovery_source_to_shadow = _difference_count(
        connection,
        left_sql=(
            f"SELECT {recovery_payload_projection_source} "
            "FROM recovery_outcomes r"
        ),
        right_sql=(
            f"SELECT {recovery_payload_projection_shadow} "
            "FROM materialized_shadow_stream m "
            "WHERE m.shadow_outcome_source='locked_recovery_complete'"
        ),
    )
    recovery_shadow_to_source = _difference_count(
        connection,
        left_sql=(
            f"SELECT {recovery_payload_projection_shadow} "
            "FROM materialized_shadow_stream m "
            "WHERE m.shadow_outcome_source='locked_recovery_complete'"
        ),
        right_sql=(
            f"SELECT {recovery_payload_projection_source} "
            "FROM recovery_outcomes r"
        ),
    )

    recovery_full_projection_shadow = _column_projection(
        recovery_columns,
        "m",
    )
    recovery_full_projection_source = _column_projection(
        recovery_columns,
        "r",
    )
    recovery_full_source_to_shadow = _difference_count(
        connection,
        left_sql=(
            f"SELECT {recovery_full_projection_source} "
            "FROM recovery_outcomes r"
        ),
        right_sql=(
            f"SELECT {recovery_full_projection_shadow} "
            "FROM materialized_shadow_stream m "
            "WHERE m.shadow_outcome_source='locked_recovery_complete'"
        ),
    )
    recovery_full_shadow_to_source = _difference_count(
        connection,
        left_sql=(
            f"SELECT {recovery_full_projection_shadow} "
            "FROM materialized_shadow_stream m "
            "WHERE m.shadow_outcome_source='locked_recovery_complete'"
        ),
        right_sql=(
            f"SELECT {recovery_full_projection_source} "
            "FROM recovery_outcomes r"
        ),
    )

    recovery_column_role_rows = [
        {
            "column_name": column,
            "merge_role": (
                "recovery_payload"
                if column in set(recovery_payload_columns)
                else "selected_winner_overlap_preserved"
            ),
            "required_economic_column":
                column in set(OUTCOME_ECONOMIC_COLUMNS)
                or column == "data_state",
        }
        for column in recovery_columns
    ]

    remaining_noncomplete_mismatch = int(
        connection.execute(
            """
            SELECT COUNT(*)::BIGINT
              FROM materialized_shadow_stream m
              JOIN selected_original_outcomes o USING (structure_id)
             WHERE m.shadow_outcome_source='original_selected_outcome'
               AND o.data_state<>'complete'
               AND m.data_state IS DISTINCT FROM o.data_state
            """
        ).fetchone()[0]
    )
    lower_rank_backfill_count = int(
        connection.execute(
            """
            SELECT COUNT(*)::BIGINT
              FROM materialized_shadow_stream
             WHERE rank_within_symbol_date<>1
            """
        ).fetchone()[0]
    ) if "rank_within_symbol_date" in set(schemas["shadow_columns"]) else 0

    state_rows = _query_dicts(
        connection,
        """
        SELECT outcome_geometry_class,
               data_state,
               shadow_outcome_source,
               observed_replay_state,
               COUNT(*)::BIGINT AS selected_winner_count,
               AVG(
                   CASE WHEN data_state='complete'
                        THEN realized_positive_outcome END
               ) AS realized_positive_outcome_fraction,
               AVG(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS average_realized_adjusted_return
          FROM materialized_shadow_stream
         GROUP BY 1,2,3,4
         ORDER BY 1,2,3,4
        """,
    )
    year_rows = _query_dicts(
        connection,
        """
        SELECT decision_year,
               outcome_geometry_class,
               COUNT(*)::BIGINT AS selected_winner_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN data_state<>'complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS noncomplete_outcome_count,
               SUM(CASE WHEN shadow_outcome_source=
                              'locked_recovery_complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS recovered_complete_count,
               AVG(
                   CASE WHEN data_state='complete'
                        THEN realized_positive_outcome END
               ) AS realized_positive_outcome_fraction,
               AVG(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS average_realized_adjusted_return
          FROM materialized_shadow_stream
         GROUP BY 1,2
         ORDER BY 1,2
        """,
    )
    recovery_rows = _query_dicts(
        connection,
        """
        SELECT locked_recovery_geometry,
               locked_recovery_source,
               locked_recovery_candidate_type,
               COUNT(*)::BIGINT AS recovered_winner_count,
               AVG(realized_positive_outcome)
                   AS positive_outcome_fraction,
               AVG(net_pnl_per_contract_dollars)
                   AS average_net_pnl_per_contract_dollars,
               AVG(net_executable_adjusted_return)
                   AS average_net_executable_adjusted_return
          FROM materialized_shadow_stream
         WHERE shadow_outcome_source='locked_recovery_complete'
         GROUP BY 1,2,3
         ORDER BY 1,2,3
        """,
    )
    coverage_rows = _query_dicts(
        connection,
        """
        SELECT
          'original_complete' AS cohort,
          COUNT(*)::BIGINT AS selected_winner_count,
          COUNT(*)*1.0/? AS fraction_of_selected_winners
          FROM materialized_shadow_stream
         WHERE shadow_outcome_source='original_selected_outcome'
           AND data_state='complete'
        UNION ALL
        SELECT
          'locked_recovery_complete',
          COUNT(*)::BIGINT,
          COUNT(*)*1.0/?
          FROM materialized_shadow_stream
         WHERE shadow_outcome_source='locked_recovery_complete'
        UNION ALL
        SELECT
          'remaining_noncomplete',
          COUNT(*)::BIGINT,
          COUNT(*)*1.0/?
          FROM materialized_shadow_stream
         WHERE data_state<>'complete'
        UNION ALL
        SELECT
          'all_selected_winners',
          COUNT(*)::BIGINT,
          COUNT(*)*1.0/?
          FROM materialized_shadow_stream
        """,
        [
            EXPECTED_SELECTED_WINNERS,
            EXPECTED_SELECTED_WINNERS,
            EXPECTED_SELECTED_WINNERS,
            EXPECTED_SELECTED_WINNERS,
        ],
    )

    checks = {
        "coverage_summary_exact":
            sha256(inputs["coverage_summary_path"])
            == EXPECTED_COVERAGE_SUMMARY_SHA256,
        "economic_summary_exact":
            sha256(inputs["economic_summary_path"])
            == EXPECTED_ECONOMIC_SUMMARY_SHA256,
        "selection_summary_exact":
            sha256(inputs["selection_summary_path"])
            == EXPECTED_SELECTION_SUMMARY_SHA256,
        "coverage_source_exact":
            sha256(inputs["coverage_source_path"])
            == EXPECTED_COVERAGE_SOURCE_SHA256,
        "economic_source_exact":
            sha256(inputs["economic_source_path"])
            == EXPECTED_ECONOMIC_SOURCE_SHA256,
        "selection_source_exact":
            sha256(inputs["selection_source_path"])
            == EXPECTED_SELECTION_SOURCE_SHA256,
        "selected_winner_source_exact":
            sha256(inputs["selected_winners_path"])
            == EXPECTED_SELECTED_WINNERS_SHA256,
        "recovery_outcome_source_exact":
            sha256(inputs["recovery_outcomes_path"])
            == EXPECTED_RECOVERY_OUTCOMES_SHA256,
        "quote_lineage_source_exact":
            sha256(inputs["quote_lineage_path"])
            == EXPECTED_QUOTE_LINEAGE_SHA256,
        "source_selected_rows_exact":
            int(source_counts[0] or 0) == EXPECTED_SELECTED_WINNERS,
        "source_selected_ids_unique":
            int(source_counts[1] or 0) == EXPECTED_SELECTED_WINNERS,
        "source_selected_symbol_dates_unique":
            int(source_counts[2] or 0) == EXPECTED_SELECTED_WINNERS,
        "source_original_outcomes_join_complete":
            int(source_counts[3] or 0) == EXPECTED_SELECTED_WINNERS,
        "source_recovery_rows_exact":
            int(source_counts[4] or 0) == EXPECTED_RECOVERED_COMPLETE
            and int(source_counts[5] or 0) == EXPECTED_RECOVERED_COMPLETE,
        "source_quote_lineage_complete":
            int(source_counts[6] or 0) == EXPECTED_RECOVERY_STRUCTURE_LEGS
            and int(source_counts[7] or 0) == EXPECTED_RECOVERED_COMPLETE,
        "source_original_state_counts_exact":
            int(source_counts[8] or 0) == EXPECTED_ORIGINAL_COMPLETE
            and int(source_counts[9] or 0) == EXPECTED_ORIGINAL_NONCOMPLETE,
        "source_recovery_complete_exact":
            int(source_counts[10] or 0) == EXPECTED_RECOVERED_COMPLETE
            and int(source_counts[11] or 0) == 0,
        "recovery_only_replaces_noncomplete":
            int(source_counts[12] or 0) == 0
            and int(source_counts[13] or 0) == EXPECTED_RECOVERED_COMPLETE,
        "shadow_rows_exact":
            int(final_counts[0] or 0) == EXPECTED_SELECTED_WINNERS,
        "shadow_ids_unique":
            int(final_counts[1] or 0) == EXPECTED_SELECTED_WINNERS,
        "shadow_symbol_dates_unique":
            int(final_counts[2] or 0) == EXPECTED_SELECTED_WINNERS,
        "shadow_complete_count_exact":
            int(final_counts[3] or 0) == EXPECTED_FINAL_COMPLETE,
        "shadow_noncomplete_count_exact":
            int(final_counts[4] or 0) == EXPECTED_FINAL_NONCOMPLETE,
        "shadow_recovery_count_exact":
            int(final_counts[5] or 0) == EXPECTED_RECOVERED_COMPLETE,
        "shadow_original_count_exact":
            int(final_counts[6] or 0)
            == EXPECTED_SELECTED_WINNERS - EXPECTED_RECOVERED_COMPLETE,
        "shadow_complete_geometry_counts_exact":
            int(final_counts[7] or 0)
            == EXPECTED_FINAL_COMPLETE_SAME_EXPIRATION
            and int(final_counts[8] or 0)
            == EXPECTED_FINAL_COMPLETE_MULTI_EXPIRATION,
        "shadow_complete_economics_valid":
            int(final_counts[9] or 0) == 0,
        "remaining_noncomplete_not_assigned_zero_pnl":
            int(final_counts[10] or 0) == 0,
        "observed_replay_state_complete":
            int(final_counts[11] or 0) == 0,
        "merge_policy_id_exact":
            int(final_counts[12] or 0) == 0,
        "selection_stream_preserved":
            selected_source_to_shadow == 0
            and selected_shadow_to_source == 0,
        "original_complete_outcomes_preserved_exactly":
            original_complete_source_to_shadow == 0
            and original_complete_shadow_to_source == 0,
        "recovery_payload_columns_complete":
            not (
                {
                    "data_state",
                    *OUTCOME_ECONOMIC_COLUMNS,
                }
                - set(recovery_payload_columns)
            ),
        "recovery_outcomes_merged_exactly":
            recovery_source_to_shadow == 0
            and recovery_shadow_to_source == 0,
        "remaining_noncomplete_states_preserved":
            remaining_noncomplete_mismatch == 0,
        "lower_rank_backfill_zero":
            lower_rank_backfill_count == 0,
        "outcome_merge_performed_in_shadow_only": True,
        "portfolio_replay_not_performed": True,
        "expectancy_not_trained": True,
        "canonical_mutation_not_performed": True,
        "promotion_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    output_paths = {
        "coverage_state_counts":
            output_dir
            / "signalforge_shadow_selected_winner_coverage_state_counts.csv",
        "coverage_by_year":
            output_dir
            / "signalforge_shadow_selected_winner_coverage_by_year.csv",
        "recovery_economics":
            output_dir
            / "signalforge_shadow_selected_winner_recovery_economics.csv",
        "coverage_cohorts":
            output_dir
            / "signalforge_shadow_selected_winner_coverage_cohorts.csv",
        "recovery_column_roles":
            output_dir
            / "signalforge_shadow_selected_winner_recovery_column_roles.csv",
    }
    write_csv(output_paths["coverage_state_counts"], state_rows)
    write_csv(output_paths["coverage_by_year"], year_rows)
    write_csv(output_paths["recovery_economics"], recovery_rows)
    write_csv(output_paths["coverage_cohorts"], coverage_rows)
    write_csv(
        output_paths["recovery_column_roles"],
        recovery_column_role_rows,
    )

    summary_path = (
        output_dir
        / "signalforge_grouped_selected_winner_locked_recovery_"
        "shadow_merge_summary.json"
    )
    summary = {
        "adapter_type":
            "grouped_selected_winner_locked_recovery_shadow_merge_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "coverage_summary_path":
                str(inputs["coverage_summary_path"]),
            "coverage_summary_sha256":
                sha256(inputs["coverage_summary_path"]),
            "economic_summary_path":
                str(inputs["economic_summary_path"]),
            "economic_summary_sha256":
                sha256(inputs["economic_summary_path"]),
            "selection_summary_path":
                str(inputs["selection_summary_path"]),
            "selection_summary_sha256":
                sha256(inputs["selection_summary_path"]),
            "selected_winners_path":
                str(inputs["selected_winners_path"]),
            "selected_winners_sha256":
                sha256(inputs["selected_winners_path"]),
            "original_outcome_parquet_glob":
                inputs["original_outcome_glob"],
            "recovery_outcomes_path":
                str(inputs["recovery_outcomes_path"]),
            "recovery_outcomes_sha256":
                sha256(inputs["recovery_outcomes_path"]),
            "quote_lineage_path":
                str(inputs["quote_lineage_path"]),
            "quote_lineage_sha256":
                sha256(inputs["quote_lineage_path"]),
            "coverage_source_path":
                str(inputs["coverage_source_path"]),
            "coverage_source_sha256":
                sha256(inputs["coverage_source_path"]),
            "economic_source_path":
                str(inputs["economic_source_path"]),
            "economic_source_sha256":
                sha256(inputs["economic_source_path"]),
            "selection_source_path":
                str(inputs["selection_source_path"]),
            "selection_source_sha256":
                sha256(inputs["selection_source_path"]),
        },
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
            "shadow_stream_path": str(stream_path),
            "shadow_stream_bytes": stream_path.stat().st_size,
            "shadow_stream_sha256": sha256(stream_path),
        },
        "merge_contract": {
            "merge_policy_id": MERGE_POLICY_ID,
            "selected_winner_order_changed": False,
            "selected_winner_ids_changed": False,
            "lower_rank_backfill_allowed": False,
            "original_complete_outcomes_rewritten": False,
            "selected_winner_overlap_columns_preserved": True,
            "recovery_payload_columns_merged_exactly": True,
            "only_complete_locked_recovery_outcomes_replace_rows": True,
            "remaining_noncomplete_rows_retained": True,
            "remaining_noncomplete_rows_assigned_zero_pnl": False,
            "capital_reallocated_after_missing_outcome": False,
            "canonical_mutation_policy": "none",
        },
        "metrics": {
            "selected_winner_count": int(final_counts[0] or 0),
            "original_complete_count": EXPECTED_ORIGINAL_COMPLETE,
            "recovered_complete_count": int(final_counts[5] or 0),
            "complete_selected_winner_count": int(final_counts[3] or 0),
            "complete_selected_winner_fraction":
                int(final_counts[3] or 0) / EXPECTED_SELECTED_WINNERS,
            "remaining_noncomplete_count": int(final_counts[4] or 0),
            "same_expiration_complete_count": int(final_counts[7] or 0),
            "multi_expiration_complete_count": int(final_counts[8] or 0),
            "selection_source_to_shadow_difference_count":
                selected_source_to_shadow,
            "selection_shadow_to_source_difference_count":
                selected_shadow_to_source,
            "original_complete_source_to_shadow_difference_count":
                original_complete_source_to_shadow,
            "original_complete_shadow_to_source_difference_count":
                original_complete_shadow_to_source,
            "recovery_payload_source_to_shadow_difference_count":
                recovery_source_to_shadow,
            "recovery_payload_shadow_to_source_difference_count":
                recovery_shadow_to_source,
            "recovery_full_row_source_to_shadow_difference_count":
                recovery_full_source_to_shadow,
            "recovery_full_row_shadow_to_source_difference_count":
                recovery_full_shadow_to_source,
            "recovery_payload_column_count":
                len(recovery_payload_columns),
            "recovery_selected_overlap_column_count":
                len(recovery_overlap_columns),
            "remaining_noncomplete_state_mismatch_count":
                remaining_noncomplete_mismatch,
            "lower_rank_backfill_count":
                lower_rank_backfill_count,
            "invalid_complete_economics_count":
                int(final_counts[9] or 0),
            "noncomplete_zero_pnl_count":
                int(final_counts[10] or 0),
        },
        "assessment": {
            "shadow_merge_complete": not blockers,
            "observed_outcome_portfolio_replay_authorized":
                not blockers,
            "complete_decision_stream_portfolio_claim_authorized": False,
            "probability_scaled_position_sizing_authorized": False,
            "expectancy_training_authorized": False,
            "interpretation": (
                "The selected decision stream remains exactly 7,150 rank-one "
                "winners. All 4,952 previously complete outcomes are "
                "preserved, 194 complete locked-recovery outcomes replace "
                "only their previously noncomplete rows, and 2,004 "
                "noncomplete winners remain explicit. A passing result "
                "authorizes only a bounded observed-outcome portfolio replay "
                "against the 5,146 complete winners."
            ),
        },
        "recommended_next_action": (
            "run a bounded observed-outcome portfolio replay from the shadow "
            "selected-winner stream. Keep all 2,004 noncomplete decisions as "
            "explicit skips, prohibit lower-rank backfill and capital "
            "reallocation, use fixed prespecified risk sizing, and report "
            "71.972% observed-outcome coverage."
            if not blockers
            else "resolve shadow-merge blockers before any portfolio replay."
        ),
        "paths": {
            **{
                name: str(path)
                for name, path in output_paths.items()
            },
            "summary": str(summary_path),
        },
        "warning_count": 2,
        "warnings": [
            (
                "The 194 recovered outcomes are economically valid but have "
                "negative average realized performance as a cohort. They "
                "must not be used to revise the outcome-blind policy lock."
            ),
            (
                "The selected decision stream remains incomplete. Any "
                "portfolio replay is an observed-outcome subset and cannot "
                "support a complete-stream performance claim."
            ),
        ],
        "outcome_merge_performed": True,
        "portfolio_replay_performed": False,
        "expectancy_trained": False,
        "training_authorized": False,
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
        "created_utc": utc_stamp(),
    }
    write_json(summary_path, summary)
    connection.close()

    print("", flush=True)
    print(
        "--- locked-recovery shadow selected-winner merge compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(
        "selected_winner_count: "
        f"{summary['metrics']['selected_winner_count']:,}",
        flush=True,
    )
    print(
        "original_complete_count: "
        f"{summary['metrics']['original_complete_count']:,}",
        flush=True,
    )
    print(
        "recovered_complete_count: "
        f"{summary['metrics']['recovered_complete_count']:,}",
        flush=True,
    )
    print(
        "complete_selected_winner_count: "
        f"{summary['metrics']['complete_selected_winner_count']:,}",
        flush=True,
    )
    print(
        "complete_selected_winner_fraction: "
        f"{summary['metrics']['complete_selected_winner_fraction']:.6f}",
        flush=True,
    )
    print(
        "remaining_noncomplete_count: "
        f"{summary['metrics']['remaining_noncomplete_count']:,}",
        flush=True,
    )
    print(
        "observed_outcome_portfolio_replay_authorized: "
        f"{summary['assessment']['observed_outcome_portfolio_replay_authorized']}",
        flush=True,
    )
    print(
        "complete_decision_stream_portfolio_claim_authorized: False",
        flush=True,
    )
    print("expectancy_training_authorized: False", flush=True)
    print(
        f"recommended_next_action: {summary['recommended_next_action']}",
        flush=True,
    )
    return summary
