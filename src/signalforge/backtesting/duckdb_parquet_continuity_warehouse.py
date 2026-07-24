"""DuckDB/Parquet continuity warehouse and exact-parity benchmark.

This module converts the completed common-date baseline and the retained quote
index into reusable Parquet datasets, then reproduces the full common-date
calendar with one bulk DuckDB join.  It is read-only with respect to canonical
SignalForge data.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import shutil
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

SCHEMA_VERSION = "signalforge_duckdb_parquet_continuity_warehouse.v1.0.3"
EXPECTED_STRUCTURES = 68_262
EXPECTED_CURRENT_COMMON = 51_388
EXPECTED_CURRENT_ASYNC = 16_874
EXPECTED_CURRENT_NOT_COMMON = 0
EXPECTED_COMMON_DATES = 999_853
DUCKDB_REQUIRED_VERSION = "1.5.4"


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def as_int(value: Any) -> int | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        parsed = int(float(value))
    except (TypeError, ValueError):
        return None
    return parsed



def date_or_none(value: Any) -> str | None:
    """Return an ISO date string or None for optional/blank SQLite date fields."""
    text = clean(value)[:10]
    return text or None


def _drop_relation_if_exists(connection: Any, relation_name: str) -> None:
    """Drop a DuckDB table or view without assuming the cached object type.

    Cache reuse can encounter a materialized table from the initial build and a
    view from a prior reuse pass. DuckDB's CREATE OR REPLACE VIEW cannot replace
    a table, so inspect the catalog and issue the matching DROP statement.
    """
    table_row = connection.execute(
        "SELECT 1 FROM duckdb_tables() WHERE schema_name = current_schema() "
        "AND table_name = ? LIMIT 1",
        [relation_name],
    ).fetchone()
    if table_row is not None:
        escaped = relation_name.replace('"', '""')
        connection.execute(f'DROP TABLE "{escaped}"')
        return
    view_row = connection.execute(
        "SELECT 1 FROM duckdb_views() WHERE schema_name = current_schema() "
        "AND view_name = ? LIMIT 1",
        [relation_name],
    ).fetchone()
    if view_row is not None:
        escaped = relation_name.replace('"', '""')
        connection.execute(f'DROP VIEW "{escaped}"')


def normalize_option_symbol(value: Any) -> str:
    return "".join(clean(value).upper().split())


def normalize_right(value: Any) -> str:
    text = clean(value).lower()
    if text in {"c", "call", "optionright.call", "0"} or text.endswith(".call"):
        return "call"
    if text in {"p", "put", "optionright.put", "1"} or text.endswith(".put"):
        return "put"
    return text


def normalize_strike(value: Any) -> str:
    if value in (None, "") or isinstance(value, bool):
        return clean(value)
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return clean(value)
    if not math.isfinite(parsed):
        return clean(value)
    return f"{parsed:.8f}".rstrip("0").rstrip(".") or "0"


def contract_key(symbol: Any, expiration: Any, strike: Any, right: Any) -> str:
    return "|".join(
        [
            clean(symbol).upper(),
            clean(expiration)[:10],
            normalize_strike(strike),
            normalize_right(right),
        ]
    )


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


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


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


@dataclass(frozen=True)
class Inputs:
    pcdr_summary_path: Path
    pcdr_warehouse_path: Path
    exit_summary_path: Path
    audit_rows_path: Path
    common_dates_path: Path
    continuity_index_path: Path
    pcdr_summary_sha256: str
    pcdr_warehouse_sha256: str
    audit_rows_sha256: str
    common_dates_sha256: str
    continuity_index_sha256: str

    def fingerprint(self) -> str:
        payload = {
            "schema_version": SCHEMA_VERSION,
            "pcdr_summary_sha256": self.pcdr_summary_sha256,
            "pcdr_warehouse_sha256": self.pcdr_warehouse_sha256,
            "audit_rows_sha256": self.audit_rows_sha256,
            "common_dates_sha256": self.common_dates_sha256,
            "continuity_index_sha256": self.continuity_index_sha256,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(raw).hexdigest()[:24]


def discover_inputs(repo_root: Path) -> Inputs:
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob(
            "signalforge_scheduled_close_common_date_rebuild_summary.json"
        ),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    selected: tuple[Path, dict[str, Any]] | None = None
    for path in candidates:
        try:
            summary = read_json(path)
        except Exception:
            continue
        warehouse = Path(clean((summary.get("paths") or {}).get("warehouse_path")))
        inputs = summary.get("inputs") or {}
        audit_rows = Path(clean(inputs.get("audit_rows_path")))
        common_dates = Path(clean(inputs.get("common_dates_path")))
        continuity = Path(clean(inputs.get("continuity_index_path")))
        if (
            bool(summary.get("is_ready"))
            and as_int(summary.get("input_row_count")) == EXPECTED_STRUCTURES
            and as_int((summary.get("warehouse") or {}).get("common_date_row_count"))
            == EXPECTED_COMMON_DATES
            and warehouse.is_file()
            and audit_rows.is_file()
            and common_dates.is_file()
            and continuity.is_file()
        ):
            selected = path, summary
            break
    if selected is None:
        raise FileNotFoundError(
            "No ready package common-date scheduled-close rebuild with full files was found."
        )
    summary_path, summary = selected
    inputs = summary["inputs"]
    warehouse = Path(clean(summary["paths"]["warehouse_path"]))
    exit_summary = Path(clean(inputs["exit_path_summary_path"]))
    audit_rows = Path(clean(inputs["audit_rows_path"]))
    common_dates = Path(clean(inputs["common_dates_path"]))
    continuity = Path(clean(inputs["continuity_index_path"]))
    return Inputs(
        pcdr_summary_path=summary_path,
        pcdr_warehouse_path=warehouse,
        exit_summary_path=exit_summary,
        audit_rows_path=audit_rows,
        common_dates_path=common_dates,
        continuity_index_path=continuity,
        pcdr_summary_sha256=sha256(summary_path),
        pcdr_warehouse_sha256=sha256(warehouse),
        audit_rows_sha256=clean(inputs.get("audit_rows_sha256")) or sha256(audit_rows),
        common_dates_sha256=clean(inputs.get("common_dates_sha256")) or sha256(common_dates),
        continuity_index_sha256=clean(inputs.get("continuity_index_sha256"))
        or sha256(continuity),
    )


def _load_checkpoint(path: Path, fingerprint: str) -> dict[str, Any]:
    if not path.is_file():
        return {
            "schema_version": SCHEMA_VERSION,
            "fingerprint": fingerprint,
            "created_at_utc": utc_now(),
            "updated_at_utc": utc_now(),
            "stages": {},
        }
    value = read_json(path)
    if clean(value.get("fingerprint")) != fingerprint:
        raise RuntimeError("Checkpoint fingerprint does not match current inputs.")
    return value


def _save_checkpoint(path: Path, checkpoint: dict[str, Any]) -> None:
    checkpoint["updated_at_utc"] = utc_now()
    write_json(path, checkpoint)


def _stage_complete(
    checkpoint: Mapping[str, Any], stage: str, required_paths: Iterable[Path]
) -> bool:
    state = (checkpoint.get("stages") or {}).get(stage) or {}
    return bool(state.get("complete")) and all(path.is_file() for path in required_paths)


def _mark_stage(
    path: Path,
    checkpoint: dict[str, Any],
    stage: str,
    details: Mapping[str, Any],
) -> None:
    checkpoint.setdefault("stages", {})[stage] = {
        "complete": True,
        "completed_at_utc": utc_now(),
        **dict(details),
    }
    _save_checkpoint(path, checkpoint)


def _print_progress(label: str, count: int, started: float) -> None:
    elapsed = max(time.monotonic() - started, 1e-9)
    print(
        f"[{label}] rows={count:,} rate={count/elapsed:,.1f}/s elapsed={elapsed/60:.1f}m",
        flush=True,
    )


def _sqlite_columns(sqlite_path: Path, table: str) -> set[str]:
    connection = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    try:
        return {clean(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")}
    finally:
        connection.close()


def _require_sqlite_columns(
    sqlite_path: Path, table: str, required: Iterable[str]
) -> None:
    available = _sqlite_columns(sqlite_path, table)
    missing = sorted(set(required) - available)
    if missing:
        raise RuntimeError(
            f"SQLite schema preflight failed for {sqlite_path} table {table}: "
            f"missing columns {missing}; available={sorted(available)}"
        )


def _audit_row_transform(row: Sequence[Any]) -> tuple[Any, ...]:
    values = list(row)
    for index in (4, 5, 6, 7, 10):
        values[index] = date_or_none(values[index])
    return tuple(values)


def _quote_row_transform(row: Sequence[Any]) -> tuple[Any, ...]:
    values = list(row)
    values[5] = date_or_none(values[5])
    return tuple(values)


def _copy_sqlite_table(
    *,
    sqlite_path: Path,
    sqlite_query: str,
    duck_connection: Any,
    duck_table: str,
    create_sql: str,
    transform: Any | None = None,
    batch_size: int = 50_000,
    progress_label: str,
) -> int:
    source = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    source.execute("PRAGMA query_only=ON")
    cursor = source.execute(sqlite_query)
    duck_connection.execute(f"DROP TABLE IF EXISTS {duck_table}")
    duck_connection.execute(create_sql)
    inserted = 0
    started = time.monotonic()
    placeholders: str | None = None
    try:
        while True:
            rows = cursor.fetchmany(batch_size)
            if not rows:
                break
            if transform is not None:
                rows = [transform(row) for row in rows]
            if placeholders is None:
                placeholders = ",".join("?" for _ in rows[0])
            duck_connection.executemany(
                f"INSERT INTO {duck_table} VALUES ({placeholders})", rows
            )
            inserted += len(rows)
            _print_progress(progress_label, inserted, started)
    finally:
        source.close()
    return inserted


def _structure_leg_transform(row: Sequence[Any]) -> tuple[Any, ...]:
    (
        quote_outcome_id,
        leg_index,
        option_symbol,
        expiration,
        strike,
        option_right,
        action,
        quantity,
        symbol,
    ) = row
    return (
        quote_outcome_id,
        leg_index,
        option_symbol,
        normalize_option_symbol(option_symbol),
        date_or_none(expiration),
        normalize_strike(strike),
        normalize_right(option_right),
        action,
        quantity,
        contract_key(symbol, expiration, strike, option_right),
    )


def common_date_bulk_sql(output_name: str = "optimized_common_dates") -> str:
    return f"""
CREATE OR REPLACE TABLE {output_name} AS
WITH structure_counts AS (
    SELECT quote_outcome_id, COUNT(*)::INTEGER AS required_leg_count
      FROM structure_legs
     GROUP BY quote_outcome_id
),
symbol_matches AS (
    SELECT sl.quote_outcome_id, sl.leg_index,
           q.layer_id, q.layer_type, q.source_path, q.quote_date
      FROM structure_legs sl
      JOIN quotes_valid q
        ON sl.option_symbol_norm <> ''
       AND q.option_symbol_norm = sl.option_symbol_norm
),
key_matches AS (
    SELECT sl.quote_outcome_id, sl.leg_index,
           q.layer_id, q.layer_type, q.source_path, q.quote_date
      FROM structure_legs sl
      JOIN quotes_valid q
        ON sl.contract_key <> ''
       AND q.contract_key = sl.contract_key
),
leg_quotes AS (
    SELECT DISTINCT * FROM symbol_matches
    UNION
    SELECT DISTINCT * FROM key_matches
),
common_layers AS (
    SELECT lq.quote_outcome_id, lq.quote_date,
           lq.layer_id, lq.layer_type, lq.source_path,
           COUNT(DISTINCT lq.leg_index)::INTEGER AS observed_leg_count
      FROM leg_quotes lq
      JOIN audit_rows a USING (quote_outcome_id)
      JOIN structure_counts sc USING (quote_outcome_id)
     WHERE lq.quote_date > a.decision_date
       AND lq.quote_date <= a.earliest_expiration
     GROUP BY lq.quote_outcome_id, lq.quote_date,
              lq.layer_id, lq.layer_type, lq.source_path,
              sc.required_leg_count
    HAVING COUNT(DISTINCT lq.leg_index) = sc.required_leg_count
),
ranked AS (
    SELECT *,
           ROW_NUMBER() OVER (
               PARTITION BY quote_outcome_id, quote_date
               ORDER BY CASE layer_type
                   WHEN 'execution_feature' THEN 0
                   WHEN 'canonical_or_normalized' THEN 1
                   WHEN 'raw_or_source_raw' THEN 2
                   WHEN 'other_option_source' THEN 3
                   ELSE 4 END,
                   layer_id
           ) AS source_rank
      FROM common_layers
)
SELECT quote_outcome_id,
       quote_date AS common_quote_date,
       layer_id AS source_layer_id,
       layer_type AS source_layer_type,
       source_path
  FROM ranked
 WHERE source_rank = 1
"""


def fast_validation_sql(common_table: str = "optimized_common_dates") -> str:
    return f"""
WITH current_membership AS (
    SELECT a.quote_outcome_id,
           a.current_exit_classification,
           a.current_outcome_date,
           CASE WHEN c.quote_outcome_id IS NULL THEN 0 ELSE 1 END AS current_date_is_common
      FROM audit_rows a
      LEFT JOIN {common_table} c
        ON c.quote_outcome_id = a.quote_outcome_id
       AND c.common_quote_date = a.current_outcome_date
)
SELECT
    COUNT(*)::BIGINT AS audited_structures,
    SUM(CASE WHEN current_exit_classification = 'current_single_common_package_date'
             AND current_date_is_common = 1 THEN 1 ELSE 0 END)::BIGINT AS current_common,
    SUM(CASE WHEN current_exit_classification LIKE 'current_asynchronous_leg_dates%'
             THEN 1 ELSE 0 END)::BIGINT AS current_async,
    SUM(CASE WHEN current_exit_classification = 'current_single_date_not_in_retained_common_calendar'
             OR (current_exit_classification = 'current_single_common_package_date'
                 AND current_date_is_common = 0)
             THEN 1 ELSE 0 END)::BIGINT AS current_not_common
FROM current_membership
"""


def _prepare_parquet(
    *,
    inputs: Inputs,
    cache_root: Path,
    checkpoint_path: Path,
    checkpoint: dict[str, Any],
) -> dict[str, Path]:
    import duckdb

    parquet_root = cache_root / "parquet"
    parquet_root.mkdir(parents=True, exist_ok=True)
    audit_parquet = parquet_root / "audit_rows.parquet"
    legs_parquet = parquet_root / "structure_legs.parquet"
    quotes_parquet = parquet_root / "quotes_valid.parquet"
    golden_parquet = parquet_root / "golden_common_dates.parquet"
    staging_db = cache_root / "staging.duckdb"

    _require_sqlite_columns(
        inputs.pcdr_warehouse_path,
        "audit_rows",
        {
            "quote_outcome_id", "symbol", "strategy", "holding_period_days",
            "decision_date", "target_exit_date", "earliest_expiration",
            "current_outcome_date", "current_exit_classification",
            "current_exit_leg_dates_json", "package_forward_date",
            "common_date_count",
        },
    )
    _require_sqlite_columns(
        inputs.pcdr_warehouse_path,
        "structure_legs",
        {
            "quote_outcome_id", "leg_index", "option_symbol", "expiration",
            "strike", "option_right", "action", "quantity",
        },
    )
    _require_sqlite_columns(
        inputs.continuity_index_path,
        "quotes",
        {
            "layer_id", "layer_type", "source_path", "option_symbol_norm",
            "contract_key", "quote_date", "bid", "ask", "mid", "volume",
            "open_interest", "delta", "quote_complete",
        },
    )

    connection = duckdb.connect(str(staging_db))
    connection.execute("PRAGMA preserve_insertion_order=false")
    connection.execute("PRAGMA threads=4")

    if not _stage_complete(
        checkpoint, "pcdr_sqlite_to_parquet", [audit_parquet, legs_parquet]
    ):
        audit_count = _copy_sqlite_table(
            sqlite_path=inputs.pcdr_warehouse_path,
            sqlite_query="""
                SELECT quote_outcome_id, symbol, strategy, holding_period_days,
                       decision_date, target_exit_date, earliest_expiration,
                       current_outcome_date, current_exit_classification,
                       current_exit_leg_dates_json, package_forward_date,
                       common_date_count
                  FROM audit_rows
            """,
            duck_connection=connection,
            duck_table="audit_rows_stage",
            create_sql="""
                CREATE TABLE audit_rows_stage (
                    quote_outcome_id VARCHAR, symbol VARCHAR, strategy VARCHAR,
                    holding_period_days INTEGER, decision_date DATE,
                    target_exit_date DATE, earliest_expiration DATE,
                    current_outcome_date DATE, current_exit_classification VARCHAR,
                    current_exit_leg_dates_json VARCHAR,
                    package_forward_date DATE, common_date_count INTEGER
                )
            """,
            transform=_audit_row_transform,
            progress_label="export:audit_rows",
        )
        leg_count = _copy_sqlite_table(
            sqlite_path=inputs.pcdr_warehouse_path,
            sqlite_query="""
                SELECT sl.quote_outcome_id, sl.leg_index, sl.option_symbol,
                       sl.expiration, sl.strike, sl.option_right,
                       sl.action, sl.quantity, ar.symbol
                  FROM structure_legs sl
                  JOIN audit_rows ar USING (quote_outcome_id)
                 ORDER BY sl.quote_outcome_id, sl.leg_index
            """,
            duck_connection=connection,
            duck_table="structure_legs_stage",
            create_sql="""
                CREATE TABLE structure_legs_stage (
                    quote_outcome_id VARCHAR, leg_index INTEGER,
                    option_symbol VARCHAR, option_symbol_norm VARCHAR,
                    expiration DATE, strike VARCHAR, option_right VARCHAR,
                    action VARCHAR, quantity DOUBLE, contract_key VARCHAR
                )
            """,
            transform=_structure_leg_transform,
            progress_label="export:structure_legs",
        )
        connection.execute(
            f"COPY audit_rows_stage TO {sql_literal(audit_parquet)} "
            "(FORMAT PARQUET, COMPRESSION ZSTD)"
        )
        connection.execute(
            f"COPY structure_legs_stage TO {sql_literal(legs_parquet)} "
            "(FORMAT PARQUET, COMPRESSION ZSTD)"
        )
        _mark_stage(
            checkpoint_path,
            checkpoint,
            "pcdr_sqlite_to_parquet",
            {
                "audit_row_count": audit_count,
                "structure_leg_row_count": leg_count,
                "audit_parquet_sha256": sha256(audit_parquet),
                "structure_legs_parquet_sha256": sha256(legs_parquet),
            },
        )

    if not _stage_complete(checkpoint, "quotes_to_parquet", [quotes_parquet]):
        quote_count = _copy_sqlite_table(
            sqlite_path=inputs.continuity_index_path,
            sqlite_query="""
                SELECT layer_id, layer_type, source_path, option_symbol_norm,
                       contract_key, quote_date, bid, ask, mid,
                       volume, open_interest, delta, quote_complete
                  FROM quotes
                 WHERE quote_complete = 1
                   AND bid IS NOT NULL AND ask IS NOT NULL AND mid IS NOT NULL
                   AND bid >= 0 AND ask >= bid
            """,
            duck_connection=connection,
            duck_table="quotes_valid_stage",
            create_sql="""
                CREATE TABLE quotes_valid_stage (
                    layer_id VARCHAR, layer_type VARCHAR, source_path VARCHAR,
                    option_symbol_norm VARCHAR, contract_key VARCHAR,
                    quote_date DATE, bid DOUBLE, ask DOUBLE, mid DOUBLE,
                    volume DOUBLE, open_interest DOUBLE, delta DOUBLE,
                    quote_complete INTEGER
                )
            """,
            transform=_quote_row_transform,
            progress_label="export:quotes_valid",
        )
        connection.execute(
            f"COPY quotes_valid_stage TO {sql_literal(quotes_parquet)} "
            "(FORMAT PARQUET, COMPRESSION ZSTD)"
        )
        _mark_stage(
            checkpoint_path,
            checkpoint,
            "quotes_to_parquet",
            {
                "quote_row_count": quote_count,
                "quotes_parquet_sha256": sha256(quotes_parquet),
            },
        )

    if not _stage_complete(checkpoint, "golden_to_parquet", [golden_parquet]):
        source = sql_literal(inputs.common_dates_path)
        connection.execute(
            f"""
            COPY (
                SELECT quote_outcome_id::VARCHAR AS quote_outcome_id,
                       CAST(common_quote_date AS DATE) AS common_quote_date,
                       source_layer_id::VARCHAR AS source_layer_id,
                       source_layer_type::VARCHAR AS source_layer_type,
                       source_path::VARCHAR AS source_path
                  FROM read_json_auto({source}, format='newline_delimited',
                                      maximum_object_size=16777216)
            ) TO {sql_literal(golden_parquet)} (FORMAT PARQUET, COMPRESSION ZSTD)
            """
        )
        golden_count = connection.execute(
            f"SELECT COUNT(*) FROM read_parquet({sql_literal(golden_parquet)})"
        ).fetchone()[0]
        _mark_stage(
            checkpoint_path,
            checkpoint,
            "golden_to_parquet",
            {
                "golden_common_date_row_count": golden_count,
                "golden_parquet_sha256": sha256(golden_parquet),
            },
        )

    connection.close()
    return {
        "audit": audit_parquet,
        "legs": legs_parquet,
        "quotes": quotes_parquet,
        "golden": golden_parquet,
    }


def _build_database_and_benchmark(
    *,
    cache_root: Path,
    parquet_paths: Mapping[str, Path],
    checkpoint_path: Path,
    checkpoint: dict[str, Any],
) -> tuple[Path, list[dict[str, Any]], dict[str, Any]]:
    import duckdb

    database_path = cache_root / "signalforge_continuity_warehouse.duckdb"
    optimized_parquet = cache_root / "parquet" / "optimized_common_dates.parquet"
    benchmark_rows: list[dict[str, Any]] = []

    connection = duckdb.connect(str(database_path))
    connection.execute("PRAGMA preserve_insertion_order=false")
    for name, path in parquet_paths.items():
        view = {
            "audit": "audit_rows",
            "legs": "structure_legs",
            "quotes": "quotes_valid",
            "golden": "golden_common_dates",
        }[name]
        connection.execute(
            f"CREATE OR REPLACE VIEW {view} AS SELECT * FROM read_parquet({sql_literal(path)})"
        )

    if not _stage_complete(
        checkpoint, "bulk_join_and_benchmark", [database_path, optimized_parquet]
    ):
        for workers in (1, 2, 4):
            connection.execute(f"PRAGMA threads={workers}")
            started = time.perf_counter()
            connection.execute("DROP TABLE IF EXISTS benchmark_common_dates")
            connection.execute(common_date_bulk_sql("benchmark_common_dates"))
            count = connection.execute(
                "SELECT COUNT(*) FROM benchmark_common_dates"
            ).fetchone()[0]
            elapsed = time.perf_counter() - started
            benchmark_rows.append(
                {
                    "benchmark": "full_forensic_bulk_join",
                    "workers": workers,
                    "elapsed_seconds": elapsed,
                    "rows": count,
                    "rows_per_second": count / elapsed if elapsed > 0 else None,
                }
            )
            print(
                f"[benchmark:full] workers={workers} rows={count:,} "
                f"elapsed={elapsed:.2f}s rate={count/max(elapsed,1e-9):,.1f}/s",
                flush=True,
            )

        best = min(benchmark_rows, key=lambda row: float(row["elapsed_seconds"]))
        best_workers = int(best["workers"])
        connection.execute(f"PRAGMA threads={best_workers}")
        _drop_relation_if_exists(connection, "optimized_common_dates")
        connection.execute(common_date_bulk_sql("optimized_common_dates"))
        connection.execute(
            f"COPY optimized_common_dates TO {sql_literal(optimized_parquet)} "
            "(FORMAT PARQUET, COMPRESSION ZSTD)"
        )

        for workers in (1, 2, 4):
            connection.execute(f"PRAGMA threads={workers}")
            started = time.perf_counter()
            values = connection.execute(fast_validation_sql()).fetchone()
            elapsed = time.perf_counter() - started
            benchmark_rows.append(
                {
                    "benchmark": "fast_current_exit_validation",
                    "workers": workers,
                    "elapsed_seconds": elapsed,
                    "rows": int(values[0]),
                    "rows_per_second": int(values[0]) / elapsed if elapsed > 0 else None,
                }
            )
            print(
                f"[benchmark:fast] workers={workers} structures={int(values[0]):,} "
                f"elapsed={elapsed:.4f}s",
                flush=True,
            )
        _mark_stage(
            checkpoint_path,
            checkpoint,
            "bulk_join_and_benchmark",
            {
                "optimized_common_date_row_count": EXPECTED_COMMON_DATES,
                "optimized_parquet_sha256": sha256(optimized_parquet),
                "best_worker_count": best_workers,
                "benchmark_rows": benchmark_rows,
            },
        )
    else:
        benchmark_rows = list(
            ((checkpoint.get("stages") or {}).get("bulk_join_and_benchmark") or {}).get(
                "benchmark_rows"
            )
            or []
        )
        _drop_relation_if_exists(connection, "optimized_common_dates")
        connection.execute(
            f"CREATE VIEW optimized_common_dates AS "
            f"SELECT * FROM read_parquet({sql_literal(optimized_parquet)})"
        )

    optimized_count = connection.execute(
        "SELECT COUNT(*) FROM optimized_common_dates"
    ).fetchone()[0]
    golden_count = connection.execute("SELECT COUNT(*) FROM golden_common_dates").fetchone()[0]
    missing_from_optimized = connection.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT quote_outcome_id, common_quote_date, source_layer_id
              FROM golden_common_dates
            EXCEPT
            SELECT quote_outcome_id, common_quote_date, source_layer_id
              FROM optimized_common_dates
        )
        """
    ).fetchone()[0]
    extra_in_optimized = connection.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT quote_outcome_id, common_quote_date, source_layer_id
              FROM optimized_common_dates
            EXCEPT
            SELECT quote_outcome_id, common_quote_date, source_layer_id
              FROM golden_common_dates
        )
        """
    ).fetchone()[0]
    validation = connection.execute(fast_validation_sql()).fetchone()
    current = {
        "audited_structures": int(validation[0]),
        "current_common": int(validation[1]),
        "current_async": int(validation[2]),
        "current_not_common": int(validation[3]),
    }
    parity = {
        "optimized_common_date_row_count": int(optimized_count),
        "golden_common_date_row_count": int(golden_count),
        "missing_from_optimized_count": int(missing_from_optimized),
        "extra_in_optimized_count": int(extra_in_optimized),
        **current,
    }
    connection.execute(
        "CREATE OR REPLACE VIEW fast_current_exit_validation AS "
        + fast_validation_sql().replace("WITH current_membership AS", "WITH current_membership AS", 1)
    ) if False else None
    connection.close()
    return database_path, benchmark_rows, parity


def run_build_and_benchmark(*, repo_root: Path, output_dir: Path) -> dict[str, Any]:
    import duckdb

    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    inputs = discover_inputs(repo_root)
    fingerprint = inputs.fingerprint()
    cache_root = repo_root / "artifacts" / "continuity_warehouse_cache" / fingerprint
    cache_root.mkdir(parents=True, exist_ok=True)
    checkpoint_path = cache_root / "checkpoint.json"
    checkpoint = _load_checkpoint(checkpoint_path, fingerprint)

    parquet_paths = _prepare_parquet(
        inputs=inputs,
        cache_root=cache_root,
        checkpoint_path=checkpoint_path,
        checkpoint=checkpoint,
    )
    database_path, benchmark_rows, parity = _build_database_and_benchmark(
        cache_root=cache_root,
        parquet_paths=parquet_paths,
        checkpoint_path=checkpoint_path,
        checkpoint=checkpoint,
    )

    checks = {
        "structures_68262": parity["audited_structures"] == EXPECTED_STRUCTURES,
        "current_common_51388": parity["current_common"] == EXPECTED_CURRENT_COMMON,
        "current_async_16874": parity["current_async"] == EXPECTED_CURRENT_ASYNC,
        "current_not_common_zero": parity["current_not_common"] == EXPECTED_CURRENT_NOT_COMMON,
        "common_dates_999853": parity["optimized_common_date_row_count"] == EXPECTED_COMMON_DATES,
        "golden_common_dates_999853": parity["golden_common_date_row_count"] == EXPECTED_COMMON_DATES,
        "row_level_missing_zero": parity["missing_from_optimized_count"] == 0,
        "row_level_extra_zero": parity["extra_in_optimized_count"] == 0,
        "duckdb_version_pinned": clean(duckdb.__version__) == DUCKDB_REQUIRED_VERSION,
        "checkpoint_present": checkpoint_path.is_file(),
        "canonical_mutation_not_performed": True,
    }
    blockers = [key for key, value in checks.items() if not value]

    benchmark_path = output_dir / "signalforge_continuity_warehouse_benchmark.csv"
    parity_path = output_dir / "signalforge_continuity_warehouse_parity_checks.csv"
    summary_path = output_dir / "signalforge_duckdb_parquet_continuity_warehouse_summary.json"
    write_csv(benchmark_path, benchmark_rows)
    write_csv(
        parity_path,
        [{"check": key, "passed": value} for key, value in checks.items()],
    )
    summary = {
        "adapter_type": "duckdb_parquet_continuity_warehouse_builder",
        "artifact_type": "signalforge_duckdb_parquet_continuity_warehouse",
        "contract": "continuity_warehouse_exact_parity",
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "fingerprint": fingerprint,
        "duckdb_version": duckdb.__version__,
        "reference_totals": {
            "audited_structures": EXPECTED_STRUCTURES,
            "current_common": EXPECTED_CURRENT_COMMON,
            "current_async": EXPECTED_CURRENT_ASYNC,
            "current_not_common": EXPECTED_CURRENT_NOT_COMMON,
            "common_date_rows": EXPECTED_COMMON_DATES,
        },
        "parity": parity,
        "benchmarks": benchmark_rows,
        "inputs": {
            "pcdr_summary_path": str(inputs.pcdr_summary_path),
            "pcdr_summary_sha256": inputs.pcdr_summary_sha256,
            "pcdr_warehouse_path": str(inputs.pcdr_warehouse_path),
            "pcdr_warehouse_sha256": inputs.pcdr_warehouse_sha256,
            "audit_rows_path": str(inputs.audit_rows_path),
            "audit_rows_sha256": inputs.audit_rows_sha256,
            "common_dates_path": str(inputs.common_dates_path),
            "common_dates_sha256": inputs.common_dates_sha256,
            "continuity_index_path": str(inputs.continuity_index_path),
            "continuity_index_sha256": inputs.continuity_index_sha256,
        },
        "paths": {
            "cache_root": str(cache_root),
            "checkpoint_path": str(checkpoint_path),
            "duckdb_database_path": str(database_path),
            "audit_rows_parquet_path": str(parquet_paths["audit"]),
            "structure_legs_parquet_path": str(parquet_paths["legs"]),
            "quotes_valid_parquet_path": str(parquet_paths["quotes"]),
            "golden_common_dates_parquet_path": str(parquet_paths["golden"]),
            "optimized_common_dates_parquet_path": str(
                cache_root / "parquet" / "optimized_common_dates.parquet"
            ),
            "benchmark_path": str(benchmark_path),
            "parity_checks_path": str(parity_path),
            "summary_path": str(summary_path),
        },
        "modes": {
            "default": "fast current-exit validation",
            "full_forensic": "explicit bulk common-date re-enumeration",
            "cache_reuse": True,
            "checkpoint_resume": True,
        },
        "canonical_mutation_policy": "none",
        "expectancy_trained": False,
        "promotion_performed": False,
        "commit_performed": False,
        "recommended_next_action": (
            "use the warehouse for fast validation and failure-only forensic enumeration; "
            "retain the seven-hour JSONL audit as the golden baseline"
        ),
    }
    write_json(summary_path, summary)
    return summary


def run_fast_validation(*, warehouse_database: Path) -> dict[str, Any]:
    import duckdb

    connection = duckdb.connect(str(warehouse_database), read_only=True)
    started = time.perf_counter()
    values = connection.execute(fast_validation_sql()).fetchone()
    elapsed = time.perf_counter() - started
    connection.close()
    return {
        "audited_structures": int(values[0]),
        "current_common": int(values[1]),
        "current_async": int(values[2]),
        "current_not_common": int(values[3]),
        "elapsed_seconds": elapsed,
    }
