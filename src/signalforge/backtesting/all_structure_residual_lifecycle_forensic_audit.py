from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import sqlite3
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from signalforge.backtesting import all_structure_bulk_outcome_parity_preflight as preflight

SCHEMA_VERSION = "signalforge_all_structure_residual_lifecycle_forensic_audit.v1"
ARTIFACT_TYPE = "signalforge_all_structure_residual_lifecycle_forensic_audit"
CACHE_ARTIFACT_TYPE = "signalforge_all_structure_residual_lifecycle_forensic_cache"
EXPECTED_SOURCE_STRUCTURES = 6_023_199
EXPECTED_SOURCE_LEGS = 17_596_253
EXPECTED_MATERIALIZED_ROWS = 6_023_199
EXPECTED_MISSING_COMMON_DATE = 2_346_562
EXPECTED_COMPLETE = 2_588_664
EXPECTED_MULTI_EXPIRATION = 1_087_756
EXPECTED_RISK_MISSING = 215
EXPECTED_CONTROLS = 77_470
EXPECTED_EXECUTION_PRICE_KIND_FLIP = 2
EXPECTED_MATERIALIZATION_SOURCE_SHA256 = "7a2ae5ddd22fadf1fb1517ca37c7e5d65e1e0274fd35d98eb4b89ae7fd17a5bb"
EXPECTED_PREFLIGHT_SOURCE_SHA256 = "c7c17e1f9640f979bdf904b0cbc474f21cc2948c2c8f62631351258522d07dea"
DEFAULT_EXTENSION_DAYS = 5
DEFAULT_SAMPLE_PER_REASON = 30

REASON_MATERIALIZATION_INCONSISTENCY = "materialization_consistency_failure_common_layer_date_exists"
REASON_RECOVERABLE_EXTENSION = "recoverable_common_layer_date_days_11_15"
REASON_INVALID_HORIZON = "invalid_target_after_expiration"
REASON_MISSING_HISTORY = "missing_option_quote_history"
REASON_HISTORY_ENDED = "held_contract_quote_history_ended_before_target"
REASON_HISTORY_STARTS_LATE = "quote_history_starts_after_forward_window"
REASON_INTERNAL_GAP = "valid_quote_discontinuity_inside_forward_window"
REASON_MIXED_MISSING = "mixed_leg_quote_absence_causes"
REASON_OTHER_MISSING = "one_or_more_legs_without_valid_quote_in_forward_window"
REASON_CROSS_LAYER = "common_date_exists_only_across_source_layers"
REASON_ASYNCHRONOUS = "asynchronous_leg_quotes_without_common_date"

ALL_REASONS = (
    REASON_MATERIALIZATION_INCONSISTENCY,
    REASON_RECOVERABLE_EXTENSION,
    REASON_INVALID_HORIZON,
    REASON_MISSING_HISTORY,
    REASON_HISTORY_ENDED,
    REASON_HISTORY_STARTS_LATE,
    REASON_INTERNAL_GAP,
    REASON_MIXED_MISSING,
    REASON_OTHER_MISSING,
    REASON_CROSS_LAYER,
    REASON_ASYNCHRONOUS,
)


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def canonical_json(value: Mapping[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def write_json_atomic(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def write_csv(path: Path, rows: Sequence[Mapping[str, Any]], fieldnames: Sequence[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(fieldnames or [])
    if not fields:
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


def normalized_option_symbol(value: Any) -> str:
    return clean(value).replace(" ", "").upper()


def raw_quote_is_valid(*, quote_complete: Any, bid: Any, ask: Any, mid: Any) -> bool:
    try:
        bid_value = float(bid)
        ask_value = float(ask)
        mid_value = float(mid)
    except (TypeError, ValueError):
        return False
    return (
        int(quote_complete or 0) == 1
        and math.isfinite(bid_value)
        and math.isfinite(ask_value)
        and math.isfinite(mid_value)
        and bid_value >= 0
        and ask_value >= bid_value
    )


def choose_primary_reason(
    *,
    target_after_expiration: bool,
    original_common_layer_exists: bool,
    extension_common_layer_exists: bool,
    no_history_leg_count: int,
    history_ended_before_target_leg_count: int,
    history_starts_after_window_leg_count: int,
    internal_window_gap_leg_count: int,
    legs_with_original_quote_count: int,
    selected_leg_count: int,
    original_common_any_layer_exists: bool,
) -> str:
    if target_after_expiration:
        return REASON_INVALID_HORIZON
    if original_common_layer_exists:
        return REASON_MATERIALIZATION_INCONSISTENCY
    if extension_common_layer_exists:
        return REASON_RECOVERABLE_EXTENSION
    cause_count = sum(
        int(value > 0)
        for value in (
            no_history_leg_count,
            history_ended_before_target_leg_count,
            history_starts_after_window_leg_count,
            internal_window_gap_leg_count,
        )
    )
    if legs_with_original_quote_count < selected_leg_count:
        if cause_count > 1:
            return REASON_MIXED_MISSING
        if no_history_leg_count > 0:
            return REASON_MISSING_HISTORY
        if history_ended_before_target_leg_count > 0:
            return REASON_HISTORY_ENDED
        if history_starts_after_window_leg_count > 0:
            return REASON_HISTORY_STARTS_LATE
        if internal_window_gap_leg_count > 0:
            return REASON_INTERNAL_GAP
        return REASON_OTHER_MISSING
    if original_common_any_layer_exists:
        return REASON_CROSS_LAYER
    return REASON_ASYNCHRONOUS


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
        states = summary.get("state_counts") or {}
        cache = summary.get("cache") or {}
        glob = clean(cache.get("parquet_glob"))
        if (
            summary.get("is_ready") is True
            and int(summary.get("blocker_count") or 0) == 0
            and int(metrics.get("materialized_row_count") or 0) == EXPECTED_MATERIALIZED_ROWS
            and int(metrics.get("source_leg_row_count") or 0) == EXPECTED_SOURCE_LEGS
            and int(metrics.get("materialized_current_control_count") or 0) == EXPECTED_CONTROLS
            and int(states.get("complete") or 0) == EXPECTED_COMPLETE
            and int(states.get("partial_missing_target_through_forward_common_date") or 0) == EXPECTED_MISSING_COMMON_DATE
            and int(states.get("multi_expiration_contract_only") or 0) == EXPECTED_MULTI_EXPIRATION
            and int(states.get("partial_executable_risk_capital_missing") or 0) == EXPECTED_RISK_MISSING
            and int(states.get("partial_execution_price_kind_flip") or 0) == EXPECTED_EXECUTION_PRICE_KIND_FLIP
            and glob
        ):
            return path, summary
    raise FileNotFoundError("No ready exact all-structure bulk outcome materialization was found.")


def _installed_source_path(repo_root: Path, filename: str) -> Path:
    return repo_root / "src" / "signalforge" / "backtesting" / filename


def validate_input_contract(repo_root: Path) -> dict[str, Any]:
    materialization_path, materialization = discover_ready_materialization_summary(repo_root)
    inputs = materialization.get("inputs") or {}
    cache = materialization.get("cache") or {}

    structure_cache = Path(clean(inputs.get("structure_cache_root")))
    quotes_path = Path(clean(inputs.get("quotes_valid_path")))
    continuity_summary_path = Path(clean(inputs.get("continuity_summary_path")))
    outcome_glob = clean(cache.get("parquet_glob"))
    if not structure_cache.is_dir():
        raise FileNotFoundError(f"Structure cache is missing: {structure_cache}")
    if not quotes_path.is_file():
        raise FileNotFoundError(f"Validated quotes Parquet is missing: {quotes_path}")
    if not continuity_summary_path.is_file():
        raise FileNotFoundError(f"Continuity validation summary is missing: {continuity_summary_path}")
    if not outcome_glob:
        raise ValueError("Materialization summary is missing its outcome Parquet glob.")

    materialization_source = _installed_source_path(repo_root, "all_structure_bulk_outcome_materialization.py")
    preflight_source = _installed_source_path(repo_root, "all_structure_bulk_outcome_parity_preflight.py")
    for path in (materialization_source, preflight_source):
        if not path.is_file():
            raise FileNotFoundError(f"Required installed source is missing: {path}")
    materialization_source_hash = sha256(materialization_source)
    preflight_source_hash = sha256(preflight_source)
    if materialization_source_hash != EXPECTED_MATERIALIZATION_SOURCE_SHA256:
        raise ValueError(
            "Installed materialization engine differs from the engine that produced the audited cache. "
            f"Expected {EXPECTED_MATERIALIZATION_SOURCE_SHA256}, found {materialization_source_hash}."
        )
    if preflight_source_hash != EXPECTED_PREFLIGHT_SOURCE_SHA256:
        raise ValueError(
            "Installed parity engine differs from the exact v1.0.2a source. "
            f"Expected {EXPECTED_PREFLIGHT_SOURCE_SHA256}, found {preflight_source_hash}."
        )

    actual_quotes_hash = sha256(quotes_path)
    expected_quotes_hash = clean(inputs.get("quotes_valid_sha256"))
    if expected_quotes_hash and actual_quotes_hash != expected_quotes_hash:
        raise ValueError(
            f"Validated quote cache hash changed. Expected {expected_quotes_hash}, found {actual_quotes_hash}."
        )

    audit_source = Path(__file__).resolve()

    return {
        "audit_source_path": str(audit_source),
        "audit_source_sha256": sha256(audit_source),
        "materialization_summary_path": str(materialization_path.resolve()),
        "materialization_summary_sha256": sha256(materialization_path),
        "materialization_source_path": str(materialization_source.resolve()),
        "materialization_source_sha256": materialization_source_hash,
        "preflight_source_path": str(preflight_source.resolve()),
        "preflight_source_sha256": preflight_source_hash,
        "structure_cache_root": str(structure_cache.resolve()),
        "structure_summary_path": clean(inputs.get("structure_summary_path")),
        "structure_summary_sha256": clean(inputs.get("structure_summary_sha256")),
        "quotes_valid_path": str(quotes_path.resolve()),
        "quotes_valid_sha256": actual_quotes_hash,
        "continuity_summary_path": str(continuity_summary_path.resolve()),
        "continuity_summary_sha256": sha256(continuity_summary_path),
        "outcome_parquet_glob": outcome_glob,
        "outcome_cache_root": clean(cache.get("cache_root")),
        "outcome_cache_key": clean(cache.get("cache_key")),
    }


def _cache_key(input_contract: Mapping[str, Any], extension_days: int) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "audit_source_sha256": input_contract["audit_source_sha256"],
        "materialization_summary_sha256": input_contract["materialization_summary_sha256"],
        "materialization_source_sha256": input_contract["materialization_source_sha256"],
        "preflight_source_sha256": input_contract["preflight_source_sha256"],
        "structure_summary_sha256": input_contract["structure_summary_sha256"],
        "quotes_valid_sha256": input_contract["quotes_valid_sha256"],
        "extension_days": extension_days,
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()[:24]


def _checkpoint_path(cache_root: Path) -> Path:
    return cache_root / "signalforge_residual_lifecycle_forensic_checkpoint.json"


def _classification_partition_path(cache_root: Path, decision_year: int) -> Path:
    return cache_root / "parquet" / "classifications" / f"decision_year={decision_year}" / "part-00000.parquet"


def _load_or_initialize_checkpoint(
    *, cache_root: Path, cache_key: str, input_contract: Mapping[str, Any], extension_days: int
) -> dict[str, Any]:
    path = _checkpoint_path(cache_root)
    if path.is_file():
        value = read_json(path)
        if value.get("cache_key") != cache_key or value.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(f"Existing forensic checkpoint does not match cache key {cache_key}: {path}")
        return value
    value = {
        "artifact_type": CACHE_ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "cache_key": cache_key,
        "created_utc": utc_stamp(),
        "updated_utc": utc_stamp(),
        "input_contract": dict(input_contract),
        "extension_days": extension_days,
        "partitions": {},
        "canonical_mutation_policy": "none",
        "expectancy_trained": False,
        "promotion_performed": False,
        "commit_performed": False,
    }
    write_json_atomic(path, value)
    return value


def _partition_entry_valid(cache_root: Path, entry: Mapping[str, Any], expected_count: int) -> bool:
    if clean(entry.get("state")) != "complete":
        return False
    relative = clean(entry.get("relative_path"))
    if not relative:
        return False
    path = cache_root / Path(relative)
    if not path.is_file():
        return False
    return (
        int(entry.get("row_count") or -1) == expected_count
        and int(entry.get("bytes") or -1) == path.stat().st_size
        and clean(entry.get("sha256")) == sha256(path)
    )


def _parquet_glob(root: Path, table: str) -> str:
    return (root / "parquet" / table / "**" / "*.parquet").as_posix()


def _open_connection(
    *,
    structure_cache: Path,
    quotes_path: Path,
    outcome_glob: str,
    temp_directory: Path,
    threads: int,
    memory_limit: str,
) -> Any:
    import duckdb

    temp_directory.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect()
    connection.execute(f"PRAGMA threads={int(threads)}")
    connection.execute("PRAGMA preserve_insertion_order=false")
    connection.execute(f"PRAGMA temp_directory={preflight.sql_literal(temp_directory.as_posix())}")
    connection.execute(f"PRAGMA memory_limit={preflight.sql_literal(memory_limit)}")
    connection.execute(
        f"CREATE VIEW outcomes_all AS SELECT * FROM read_parquet({preflight.sql_literal(outcome_glob)}, hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE VIEW structures_all AS SELECT * FROM read_parquet({preflight.sql_literal(_parquet_glob(structure_cache, 'structures'))}, hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE VIEW legs_all AS SELECT * FROM read_parquet({preflight.sql_literal(_parquet_glob(structure_cache, 'legs'))}, hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE VIEW quotes_valid AS SELECT * FROM read_parquet({preflight.sql_literal(quotes_path.as_posix())})"
    )
    return connection


def _describe_columns(connection: Any, relation: str) -> set[str]:
    return {clean(row[0]) for row in connection.execute(f"DESCRIBE {relation}").fetchall()}


def _entry_expression(columns: set[str], name: str, fallback: str = "NULL") -> str:
    return f"l.{name}" if name in columns else fallback


def _source_year_counts(connection: Any) -> dict[int, int]:
    rows = connection.execute(
        "SELECT CAST(decision_year AS INTEGER), COUNT(*)::BIGINT "
        "FROM outcomes_all WHERE data_state='partial_missing_target_through_forward_common_date' "
        "GROUP BY 1 ORDER BY 1"
    ).fetchall()
    return {int(year): int(count) for year, count in rows}


def _quote_symbol_stats_path(cache_root: Path) -> Path:
    return cache_root / "parquet" / "quote_symbol_stats.parquet"


def _ensure_quote_symbol_stats(connection: Any, cache_root: Path) -> dict[str, Any]:
    path = _quote_symbol_stats_path(cache_root)
    if path.is_file():
        count = int(connection.execute(f"SELECT COUNT(*) FROM read_parquet({preflight.sql_literal(path.as_posix())})").fetchone()[0])
        return {"state": "resumed", "path": str(path), "row_count": count, "bytes": path.stat().st_size, "sha256": sha256(path)}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp.parquet")
    if temporary.exists():
        temporary.unlink()
    connection.execute(
        f"""
        COPY (
            SELECT option_symbol_norm,
                   MIN(quote_date) AS first_valid_quote_date,
                   MAX(quote_date) AS last_valid_quote_date,
                   COUNT(*)::BIGINT AS valid_quote_row_count,
                   COUNT(DISTINCT quote_date)::BIGINT AS valid_quote_date_count,
                   COUNT(DISTINCT layer_id)::BIGINT AS valid_layer_count
              FROM quotes_valid
             GROUP BY option_symbol_norm
        ) TO {preflight.sql_literal(temporary.as_posix())} (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    os.replace(temporary, path)
    count = int(connection.execute(f"SELECT COUNT(*) FROM read_parquet({preflight.sql_literal(path.as_posix())})").fetchone()[0])
    return {"state": "built", "path": str(path), "row_count": count, "bytes": path.stat().st_size, "sha256": sha256(path)}


def _build_year_partition(
    *,
    connection: Any,
    cache_root: Path,
    quote_symbol_stats_path: Path,
    decision_year: int,
    expected_row_count: int,
    extension_days: int,
) -> dict[str, Any]:
    started = time.monotonic()
    legs_columns = _describe_columns(connection, "legs_all")
    entry_bid = _entry_expression(legs_columns, "bid")
    entry_ask = _entry_expression(legs_columns, "ask")
    entry_mid = _entry_expression(legs_columns, "mid_price")
    entry_volume = _entry_expression(legs_columns, "volume")
    entry_open_interest = _entry_expression(legs_columns, "open_interest")
    entry_dte = _entry_expression(legs_columns, "dte")

    for table in (
        "audit_base",
        "audit_legs",
        "audit_quote_dates",
        "audit_leg_facts",
        "audit_structure_leg_facts",
        "audit_common_any",
        "audit_common_layer",
        "audit_common_facts",
        "audit_classifications",
    ):
        connection.execute(f"DROP TABLE IF EXISTS {table}")

    connection.execute(
        f"""
        CREATE TEMP TABLE audit_base AS
        SELECT structure_id, source_strategy_candidate_id, symbol,
               decision_date, CAST(decision_year AS INTEGER) AS decision_year,
               strategy, holding_period_days, lifecycle_policy_id,
               is_current_control, target_exit_date, earliest_expiration,
               selected_leg_count,
               target_exit_date + INTERVAL 10 DAY AS original_end_unbounded,
               LEAST(target_exit_date + INTERVAL 10 DAY, earliest_expiration) AS original_end_date,
               LEAST(target_exit_date + INTERVAL {10 + extension_days} DAY, earliest_expiration) AS extension_end_date,
               DATE_DIFF('day', decision_date, earliest_expiration) AS entry_calendar_dte,
               DATE_DIFF('day', target_exit_date, earliest_expiration) AS target_to_expiration_days
          FROM outcomes_all
         WHERE data_state='partial_missing_target_through_forward_common_date'
           AND CAST(decision_year AS INTEGER)={int(decision_year)}
        """
    )
    base_count = int(connection.execute("SELECT COUNT(*) FROM audit_base").fetchone()[0])
    if base_count != expected_row_count:
        raise ValueError(f"Year {decision_year} missing-row count changed: expected {expected_row_count}, found {base_count}")

    connection.execute(
        f"""
        CREATE TEMP TABLE audit_legs AS
        SELECT l.structure_id, l.leg_index,
               upper(replace(COALESCE(l.option_symbol,''),' ','')) AS option_symbol_norm,
               CAST({entry_bid} AS DOUBLE) AS entry_bid,
               CAST({entry_ask} AS DOUBLE) AS entry_ask,
               CAST({entry_mid} AS DOUBLE) AS entry_mid,
               CAST({entry_volume} AS DOUBLE) AS entry_volume,
               CAST({entry_open_interest} AS DOUBLE) AS entry_open_interest,
               CAST({entry_dte} AS DOUBLE) AS entry_dte
          FROM legs_all l
          JOIN audit_base b USING (structure_id)
        """
    )
    leg_count = int(connection.execute("SELECT COUNT(*) FROM audit_legs").fetchone()[0])
    duplicate_leg_keys = int(
        connection.execute(
            "SELECT COALESCE(SUM(n-1),0)::BIGINT FROM (SELECT structure_id, leg_index, COUNT(*) n FROM audit_legs GROUP BY 1,2 HAVING COUNT(*)>1)"
        ).fetchone()[0]
    )
    if duplicate_leg_keys:
        raise ValueError(f"Year {decision_year} contains {duplicate_leg_keys} duplicate structure-leg keys")

    connection.execute(
        f"""
        CREATE TEMP TABLE audit_quote_dates AS
        SELECT l.structure_id, l.leg_index, q.quote_date, q.layer_id, q.layer_type
          FROM audit_legs l
          JOIN audit_base b USING (structure_id)
          JOIN quotes_valid q
            ON q.option_symbol_norm=l.option_symbol_norm
         WHERE b.target_exit_date<=b.earliest_expiration
           AND q.quote_date>=b.target_exit_date
           AND q.quote_date<=b.extension_end_date
         GROUP BY l.structure_id, l.leg_index, q.quote_date, q.layer_id, q.layer_type
        """
    )

    connection.execute(
        f"""
        CREATE TEMP TABLE audit_leg_facts AS
        WITH q AS (
            SELECT d.structure_id, d.leg_index,
                   COUNT(DISTINCT CASE WHEN d.quote_date<=b.original_end_date THEN d.quote_date END)::INTEGER AS original_valid_quote_date_count,
                   COUNT(DISTINCT CASE WHEN d.quote_date>b.original_end_date AND d.quote_date<=b.extension_end_date THEN d.quote_date END)::INTEGER AS extension_valid_quote_date_count,
                   COUNT(DISTINCT CASE WHEN d.quote_date<=b.original_end_date THEN d.layer_id END)::INTEGER AS original_valid_layer_count,
                   MIN(CASE WHEN d.quote_date<=b.original_end_date THEN d.quote_date END) AS first_original_valid_quote_date,
                   MAX(CASE WHEN d.quote_date<=b.original_end_date THEN d.quote_date END) AS last_original_valid_quote_date
              FROM audit_quote_dates d
              JOIN audit_base b USING (structure_id)
             GROUP BY d.structure_id, d.leg_index
        )
        SELECT l.structure_id, l.leg_index, l.option_symbol_norm,
               l.entry_bid, l.entry_ask, l.entry_mid, l.entry_volume, l.entry_open_interest, l.entry_dte,
               s.first_valid_quote_date, s.last_valid_quote_date,
               COALESCE(s.valid_quote_row_count,0)::BIGINT AS all_history_valid_quote_row_count,
               COALESCE(s.valid_quote_date_count,0)::BIGINT AS all_history_valid_quote_date_count,
               COALESCE(s.valid_layer_count,0)::BIGINT AS all_history_valid_layer_count,
               COALESCE(q.original_valid_quote_date_count,0)::INTEGER AS original_valid_quote_date_count,
               COALESCE(q.extension_valid_quote_date_count,0)::INTEGER AS extension_valid_quote_date_count,
               COALESCE(q.original_valid_layer_count,0)::INTEGER AS original_valid_layer_count,
               q.first_original_valid_quote_date, q.last_original_valid_quote_date,
               CASE WHEN s.option_symbol_norm IS NULL THEN 1 ELSE 0 END AS no_valid_history_flag,
               CASE WHEN s.option_symbol_norm IS NOT NULL AND s.last_valid_quote_date<b.target_exit_date THEN 1 ELSE 0 END AS history_ended_before_target_flag,
               CASE WHEN s.option_symbol_norm IS NOT NULL AND s.first_valid_quote_date>b.original_end_date THEN 1 ELSE 0 END AS history_starts_after_window_flag,
               CASE WHEN s.option_symbol_norm IS NOT NULL
                          AND s.first_valid_quote_date<=b.original_end_date
                          AND s.last_valid_quote_date>=b.target_exit_date
                          AND COALESCE(q.original_valid_quote_date_count,0)=0
                    THEN 1 ELSE 0 END AS internal_window_gap_flag,
               CASE WHEN COALESCE(q.original_valid_quote_date_count,0)>0 THEN 1 ELSE 0 END AS has_original_valid_quote_flag,
               CASE WHEN COALESCE(q.extension_valid_quote_date_count,0)>0 THEN 1 ELSE 0 END AS has_extension_valid_quote_flag
          FROM audit_legs l
          JOIN audit_base b USING (structure_id)
          LEFT JOIN read_parquet({preflight.sql_literal(quote_symbol_stats_path.as_posix())}) s
            ON s.option_symbol_norm=l.option_symbol_norm
          LEFT JOIN q USING (structure_id,leg_index)
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE audit_structure_leg_facts AS
        SELECT b.structure_id,
               COUNT(l.leg_index)::INTEGER AS observed_leg_count,
               SUM(l.no_valid_history_flag)::INTEGER AS no_history_leg_count,
               SUM(l.history_ended_before_target_flag)::INTEGER AS history_ended_before_target_leg_count,
               SUM(l.history_starts_after_window_flag)::INTEGER AS history_starts_after_window_leg_count,
               SUM(l.internal_window_gap_flag)::INTEGER AS internal_window_gap_leg_count,
               SUM(l.has_original_valid_quote_flag)::INTEGER AS legs_with_original_quote_count,
               SUM(l.has_extension_valid_quote_flag)::INTEGER AS legs_with_extension_quote_count,
               MIN(l.first_valid_quote_date) AS earliest_leg_history_date,
               MAX(l.last_valid_quote_date) AS latest_leg_history_date,
               MAX(CASE WHEN l.entry_mid>0 AND l.entry_ask>=l.entry_bid THEN (l.entry_ask-l.entry_bid)/l.entry_mid ELSE NULL END) AS entry_max_relative_spread,
               SUM(CASE WHEN l.entry_bid=0 THEN 1 ELSE 0 END)::INTEGER AS entry_zero_bid_leg_count,
               MIN(l.entry_open_interest) AS entry_min_open_interest,
               MIN(l.entry_volume) AS entry_min_volume,
               MIN(l.entry_dte) AS entry_min_leg_dte
          FROM audit_base b
          LEFT JOIN audit_leg_facts l USING (structure_id)
         GROUP BY b.structure_id
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE audit_common_any AS
        SELECT d.structure_id, d.quote_date,
               COUNT(DISTINCT d.leg_index)::INTEGER AS leg_count
          FROM audit_quote_dates d
         GROUP BY d.structure_id,d.quote_date
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE audit_common_layer AS
        SELECT d.structure_id, d.quote_date, d.layer_id,
               MIN(d.layer_type) AS layer_type,
               COUNT(DISTINCT d.leg_index)::INTEGER AS leg_count
          FROM audit_quote_dates d
         GROUP BY d.structure_id,d.quote_date,d.layer_id
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE audit_common_facts AS
        WITH any_dates AS (
            SELECT a.structure_id,
                   MIN(CASE WHEN a.leg_count=b.selected_leg_count AND a.quote_date<=b.original_end_date THEN a.quote_date END) AS first_original_common_any_layer_date,
                   MIN(CASE WHEN a.leg_count=b.selected_leg_count AND a.quote_date>b.original_end_date AND a.quote_date<=b.extension_end_date THEN a.quote_date END) AS first_extension_common_any_layer_date
              FROM audit_common_any a
              JOIN audit_base b USING (structure_id)
             GROUP BY a.structure_id
        ), layer_dates AS (
            SELECT a.structure_id,
                   MIN(CASE WHEN a.leg_count=b.selected_leg_count AND a.quote_date<=b.original_end_date THEN a.quote_date END) AS first_original_common_layer_date,
                   MIN(CASE WHEN a.leg_count=b.selected_leg_count AND a.quote_date>b.original_end_date AND a.quote_date<=b.extension_end_date THEN a.quote_date END) AS first_extension_common_layer_date,
                   arg_min(CASE WHEN a.quote_date>b.original_end_date AND a.quote_date<=b.extension_end_date AND a.leg_count=b.selected_leg_count THEN a.layer_id ELSE NULL END,
                           CASE WHEN a.quote_date>b.original_end_date AND a.quote_date<=b.extension_end_date AND a.leg_count=b.selected_leg_count THEN a.quote_date ELSE NULL END) AS first_extension_common_layer_id
              FROM audit_common_layer a
              JOIN audit_base b USING (structure_id)
             GROUP BY a.structure_id
        )
        SELECT b.structure_id,
               a.first_original_common_any_layer_date,
               a.first_extension_common_any_layer_date,
               l.first_original_common_layer_date,
               l.first_extension_common_layer_date,
               l.first_extension_common_layer_id
          FROM audit_base b
          LEFT JOIN any_dates a USING (structure_id)
          LEFT JOIN layer_dates l USING (structure_id)
        """
    )

    connection.execute(
        f"""
        CREATE TEMP TABLE audit_classifications AS
        SELECT b.structure_id, b.source_strategy_candidate_id, b.symbol,
               b.decision_date, b.decision_year, b.strategy, b.holding_period_days,
               b.lifecycle_policy_id, b.is_current_control,
               b.target_exit_date, b.original_end_date, b.extension_end_date,
               b.earliest_expiration, b.selected_leg_count,
               b.entry_calendar_dte, b.target_to_expiration_days,
               f.observed_leg_count,
               f.no_history_leg_count,
               f.history_ended_before_target_leg_count,
               f.history_starts_after_window_leg_count,
               f.internal_window_gap_leg_count,
               f.legs_with_original_quote_count,
               f.legs_with_extension_quote_count,
               f.earliest_leg_history_date, f.latest_leg_history_date,
               f.entry_max_relative_spread, f.entry_zero_bid_leg_count,
               f.entry_min_open_interest, f.entry_min_volume, f.entry_min_leg_dte,
               c.first_original_common_any_layer_date,
               c.first_extension_common_any_layer_date,
               c.first_original_common_layer_date,
               c.first_extension_common_layer_date,
               c.first_extension_common_layer_id,
               CASE WHEN c.first_extension_common_layer_date IS NOT NULL
                    THEN DATE_DIFF('day', b.target_exit_date, c.first_extension_common_layer_date)
                    ELSE NULL END AS first_extension_common_layer_forward_days,
               concat(
                   'no_history=',COALESCE(f.no_history_leg_count,0),
                   '|ended_before=',COALESCE(f.history_ended_before_target_leg_count,0),
                   '|starts_after=',COALESCE(f.history_starts_after_window_leg_count,0),
                   '|internal_gap=',COALESCE(f.internal_window_gap_leg_count,0),
                   '|quoted=',COALESCE(f.legs_with_original_quote_count,0),
                   '/',b.selected_leg_count
               ) AS leg_cause_signature,
               CASE
                 WHEN b.target_exit_date>b.earliest_expiration THEN '{REASON_INVALID_HORIZON}'
                 WHEN c.first_original_common_layer_date IS NOT NULL THEN '{REASON_MATERIALIZATION_INCONSISTENCY}'
                 WHEN c.first_extension_common_layer_date IS NOT NULL THEN '{REASON_RECOVERABLE_EXTENSION}'
                 WHEN COALESCE(f.legs_with_original_quote_count,0)<b.selected_leg_count
                      AND ((CASE WHEN COALESCE(f.no_history_leg_count,0)>0 THEN 1 ELSE 0 END)
                         +(CASE WHEN COALESCE(f.history_ended_before_target_leg_count,0)>0 THEN 1 ELSE 0 END)
                         +(CASE WHEN COALESCE(f.history_starts_after_window_leg_count,0)>0 THEN 1 ELSE 0 END)
                         +(CASE WHEN COALESCE(f.internal_window_gap_leg_count,0)>0 THEN 1 ELSE 0 END))>1
                   THEN '{REASON_MIXED_MISSING}'
                 WHEN COALESCE(f.legs_with_original_quote_count,0)<b.selected_leg_count AND COALESCE(f.no_history_leg_count,0)>0
                   THEN '{REASON_MISSING_HISTORY}'
                 WHEN COALESCE(f.legs_with_original_quote_count,0)<b.selected_leg_count AND COALESCE(f.history_ended_before_target_leg_count,0)>0
                   THEN '{REASON_HISTORY_ENDED}'
                 WHEN COALESCE(f.legs_with_original_quote_count,0)<b.selected_leg_count AND COALESCE(f.history_starts_after_window_leg_count,0)>0
                   THEN '{REASON_HISTORY_STARTS_LATE}'
                 WHEN COALESCE(f.legs_with_original_quote_count,0)<b.selected_leg_count AND COALESCE(f.internal_window_gap_leg_count,0)>0
                   THEN '{REASON_INTERNAL_GAP}'
                 WHEN COALESCE(f.legs_with_original_quote_count,0)<b.selected_leg_count
                   THEN '{REASON_OTHER_MISSING}'
                 WHEN c.first_original_common_any_layer_date IS NOT NULL
                   THEN '{REASON_CROSS_LAYER}'
                 ELSE '{REASON_ASYNCHRONOUS}'
               END AS primary_reason,
               CASE
                 WHEN b.target_exit_date>b.earliest_expiration THEN 'construction_horizon'
                 WHEN c.first_original_common_layer_date IS NOT NULL THEN 'engine_consistency'
                 WHEN c.first_extension_common_layer_date IS NOT NULL THEN 'forward_window_length'
                 WHEN COALESCE(f.legs_with_original_quote_count,0)<b.selected_leg_count THEN 'contract_level_valid_quote_coverage'
                 WHEN c.first_original_common_any_layer_date IS NOT NULL THEN 'source_layer_alignment'
                 ELSE 'package_date_alignment'
               END AS reason_family
          FROM audit_base b
          JOIN audit_structure_leg_facts f USING (structure_id)
          JOIN audit_common_facts c USING (structure_id)
        """
    )

    partition = _classification_partition_path(cache_root, decision_year)
    partition.parent.mkdir(parents=True, exist_ok=True)
    temporary = partition.with_name(partition.name + ".tmp.parquet")
    if temporary.exists():
        temporary.unlink()
    connection.execute(
        f"COPY (SELECT * FROM audit_classifications ORDER BY structure_id) TO {preflight.sql_literal(temporary.as_posix())} "
        "(FORMAT PARQUET, COMPRESSION ZSTD)"
    )
    os.replace(temporary, partition)

    row = connection.execute(
        "SELECT COUNT(*)::BIGINT, COUNT(DISTINCT structure_id)::BIGINT, "
        f"SUM(CASE WHEN primary_reason='{REASON_MATERIALIZATION_INCONSISTENCY}' THEN 1 ELSE 0 END)::BIGINT, "
        f"SUM(CASE WHEN primary_reason='{REASON_RECOVERABLE_EXTENSION}' THEN 1 ELSE 0 END)::BIGINT "
        "FROM audit_classifications"
    ).fetchone()
    reason_rows = connection.execute(
        "SELECT primary_reason, COUNT(*)::BIGINT FROM audit_classifications GROUP BY 1 ORDER BY 2 DESC,1"
    ).fetchall()
    return {
        "decision_year": decision_year,
        "state": "complete",
        "row_count": int(row[0]),
        "unique_structure_id_count": int(row[1]),
        "source_leg_row_count": leg_count,
        "materialization_consistency_failure_count": int(row[2]),
        "extension_recoverable_count": int(row[3]),
        "reason_counts": {clean(reason): int(count) for reason, count in reason_rows},
        "bytes": partition.stat().st_size,
        "sha256": sha256(partition),
        "runtime_seconds": time.monotonic() - started,
        "relative_path": str(partition.relative_to(cache_root)),
    }


def _classification_glob(cache_root: Path) -> str:
    return (cache_root / "parquet" / "classifications" / "decision_year=*" / "*.parquet").as_posix()


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _write_breakdowns(connection: Any, output_dir: Path) -> dict[str, Path]:
    paths: dict[str, Path] = {}
    specifications = {
        "reason_counts": (
            "signalforge_residual_lifecycle_reason_counts.csv",
            """
            SELECT primary_reason, reason_family, COUNT(*)::BIGINT AS structure_count,
                   SUM(CASE WHEN is_current_control THEN 1 ELSE 0 END)::BIGINT AS current_control_count,
                   COUNT(*)-SUM(CASE WHEN is_current_control THEN 1 ELSE 0 END)::BIGINT AS alternative_count,
                   COUNT(*)*1.0/SUM(COUNT(*)) OVER () AS fraction_of_missing
              FROM classifications
             GROUP BY 1,2 ORDER BY structure_count DESC, primary_reason
            """,
        ),
        "by_year": (
            "signalforge_residual_lifecycle_by_year.csv",
            """
            SELECT decision_year, primary_reason, COUNT(*)::BIGINT AS structure_count,
                   COUNT(*)*1.0/SUM(COUNT(*)) OVER (PARTITION BY decision_year) AS year_fraction
              FROM classifications GROUP BY 1,2 ORDER BY 1,3 DESC,2
            """,
        ),
        "by_strategy_horizon": (
            "signalforge_residual_lifecycle_by_strategy_horizon.csv",
            """
            SELECT strategy, holding_period_days, primary_reason,
                   COUNT(*)::BIGINT AS structure_count,
                   COUNT(*)*1.0/SUM(COUNT(*)) OVER (PARTITION BY strategy,holding_period_days) AS group_fraction
              FROM classifications GROUP BY 1,2,3 ORDER BY 1,2,4 DESC,3
            """,
        ),
        "by_symbol": (
            "signalforge_residual_lifecycle_by_symbol.csv",
            """
            SELECT symbol, primary_reason, COUNT(*)::BIGINT AS structure_count,
                   COUNT(*)*1.0/SUM(COUNT(*)) OVER (PARTITION BY symbol) AS symbol_fraction
              FROM classifications GROUP BY 1,2 ORDER BY 1,3 DESC,2
            """,
        ),
        "by_leg_count": (
            "signalforge_residual_lifecycle_by_leg_count.csv",
            """
            SELECT selected_leg_count, primary_reason, COUNT(*)::BIGINT AS structure_count,
                   COUNT(*)*1.0/SUM(COUNT(*)) OVER (PARTITION BY selected_leg_count) AS leg_count_fraction
              FROM classifications GROUP BY 1,2 ORDER BY 1,3 DESC,2
            """,
        ),
        "control_vs_alternative": (
            "signalforge_residual_lifecycle_control_vs_alternative.csv",
            """
            SELECT CASE WHEN is_current_control THEN 'current_control' ELSE 'expanded_alternative' END AS candidate_type,
                   primary_reason, COUNT(*)::BIGINT AS structure_count,
                   COUNT(*)*1.0/SUM(COUNT(*)) OVER (PARTITION BY is_current_control) AS candidate_type_fraction
              FROM classifications GROUP BY 1,2,is_current_control ORDER BY 1,3 DESC,2
            """,
        ),
        "by_entry_spread": (
            "signalforge_residual_lifecycle_by_entry_spread_bucket.csv",
            """
            WITH bucketed AS (
                SELECT primary_reason,
                       CASE
                         WHEN entry_max_relative_spread IS NULL THEN 'missing'
                         WHEN entry_max_relative_spread<=0.10 THEN '00_0_to_10pct'
                         WHEN entry_max_relative_spread<=0.25 THEN '01_10_to_25pct'
                         WHEN entry_max_relative_spread<=0.50 THEN '02_25_to_50pct'
                         WHEN entry_max_relative_spread<=1.00 THEN '03_50_to_100pct'
                         ELSE '04_over_100pct'
                       END AS entry_spread_bucket
                  FROM classifications
            )
            SELECT entry_spread_bucket, primary_reason, COUNT(*)::BIGINT AS structure_count,
                   COUNT(*)*1.0/SUM(COUNT(*)) OVER (PARTITION BY entry_spread_bucket) AS bucket_fraction
              FROM bucketed GROUP BY 1,2 ORDER BY 1,3 DESC,2
            """,
        ),
        "by_entry_dte": (
            "signalforge_residual_lifecycle_by_entry_dte_bucket.csv",
            """
            WITH bucketed AS (
                SELECT primary_reason,
                       CASE
                         WHEN entry_calendar_dte IS NULL THEN 'missing'
                         WHEN entry_calendar_dte<=14 THEN '00_le_14'
                         WHEN entry_calendar_dte<=30 THEN '01_15_30'
                         WHEN entry_calendar_dte<=45 THEN '02_31_45'
                         WHEN entry_calendar_dte<=60 THEN '03_46_60'
                         WHEN entry_calendar_dte<=90 THEN '04_61_90'
                         ELSE '05_gt_90'
                       END AS entry_dte_bucket
                  FROM classifications
            )
            SELECT entry_dte_bucket, primary_reason, COUNT(*)::BIGINT AS structure_count,
                   COUNT(*)*1.0/SUM(COUNT(*)) OVER (PARTITION BY entry_dte_bucket) AS bucket_fraction
              FROM bucketed GROUP BY 1,2 ORDER BY 1,3 DESC,2
            """,
        ),
        "leg_cause_signatures": (
            "signalforge_residual_lifecycle_leg_cause_signatures.csv",
            """
            SELECT leg_cause_signature, primary_reason, COUNT(*)::BIGINT AS structure_count
              FROM classifications GROUP BY 1,2 ORDER BY 3 DESC,1,2
            """,
        ),
        "extension_recovery": (
            "signalforge_residual_lifecycle_extension_recovery.csv",
            f"""
            SELECT first_extension_common_layer_forward_days AS forward_days,
                   first_extension_common_layer_id AS layer_id,
                   COUNT(*)::BIGINT AS structure_count
              FROM classifications
             WHERE primary_reason='{REASON_RECOVERABLE_EXTENSION}'
             GROUP BY 1,2 ORDER BY 1,3 DESC,2
            """,
        ),
    }
    for key, (filename, sql) in specifications.items():
        path = output_dir / filename
        write_csv(path, _query_dicts(connection, sql))
        paths[key] = path
    return paths


def _sample_rows(connection: Any, sample_per_reason: int) -> list[dict[str, Any]]:
    return _query_dicts(
        connection,
        f"""
        SELECT * EXCLUDE(sample_rank)
          FROM (
            SELECT structure_id, source_strategy_candidate_id, symbol, decision_date, decision_year,
                   strategy, holding_period_days, is_current_control, target_exit_date,
                   original_end_date, extension_end_date, earliest_expiration,
                   selected_leg_count, primary_reason, reason_family, leg_cause_signature,
                   no_history_leg_count, history_ended_before_target_leg_count,
                   history_starts_after_window_leg_count, internal_window_gap_leg_count,
                   legs_with_original_quote_count, legs_with_extension_quote_count,
                   first_original_common_any_layer_date, first_extension_common_layer_date,
                   first_extension_common_layer_forward_days, entry_max_relative_spread,
                   entry_min_open_interest, entry_min_volume,
                   ROW_NUMBER() OVER (PARTITION BY primary_reason ORDER BY md5(structure_id)) AS sample_rank
              FROM classifications
          )
         WHERE sample_rank<={int(sample_per_reason)}
         ORDER BY primary_reason,structure_id
        """,
    )


def _discover_aligned_raw_quote_index(repo_root: Path, quotes_path: Path, quotes_hash: str) -> tuple[Path | None, dict[str, Any]]:
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob("signalforge_duckdb_parquet_continuity_warehouse_summary.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            summary = read_json(path)
        except Exception:
            continue
        parquet_path = Path(clean((summary.get("paths") or {}).get("quotes_valid_parquet_path")))
        index_path = Path(clean((summary.get("inputs") or {}).get("continuity_index_path")))
        if not parquet_path.is_file() or not index_path.is_file():
            continue
        aligned = False
        try:
            aligned = parquet_path.resolve() == quotes_path.resolve() or sha256(parquet_path) == quotes_hash
        except OSError:
            aligned = False
        if aligned:
            return index_path, {
                "state": "aligned",
                "warehouse_summary_path": str(path.resolve()),
                "warehouse_summary_sha256": sha256(path),
                "raw_quote_index_path": str(index_path.resolve()),
                "raw_quote_index_sha256": clean((summary.get("inputs") or {}).get("continuity_index_sha256")) or sha256(index_path),
            }
    return None, {"state": "unavailable", "reason": "no_continuity_warehouse_summary_aligned_to_quotes_valid"}


def _load_sample_legs(connection: Any, structure_ids: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
    if not structure_ids:
        return {}
    connection.execute("DROP TABLE IF EXISTS audit_sample_ids")
    connection.execute("CREATE TEMP TABLE audit_sample_ids(structure_id VARCHAR)")
    connection.executemany("INSERT INTO audit_sample_ids VALUES (?)", [(value,) for value in structure_ids])
    cursor = connection.execute(
        """
        SELECT l.structure_id, l.leg_index,
               upper(replace(COALESCE(l.option_symbol,''),' ','')) AS option_symbol_norm
          FROM legs_all l JOIN audit_sample_ids s USING (structure_id)
         ORDER BY l.structure_id,l.leg_index
        """
    )
    result: dict[str, list[dict[str, Any]]] = {}
    for structure_id, leg_index, symbol in cursor.fetchall():
        result.setdefault(clean(structure_id), []).append(
            {"leg_index": int(leg_index), "option_symbol_norm": clean(symbol)}
        )
    return result


def _raw_quote_probe(
    *,
    repo_root: Path,
    quotes_path: Path,
    quotes_hash: str,
    connection: Any,
    sample_rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    index_path, alignment = _discover_aligned_raw_quote_index(repo_root, quotes_path, quotes_hash)
    if index_path is None:
        return sample_rows, {**alignment, "sample_structure_count": 0, "sample_leg_count": 0}

    sample_legs = _load_sample_legs(connection, [clean(row.get("structure_id")) for row in sample_rows])
    raw = sqlite3.connect(f"file:{index_path.as_posix()}?mode=ro", uri=True)
    raw.execute("PRAGMA query_only=ON")
    aggregate = Counter()
    try:
        for row in sample_rows:
            structure_id = clean(row.get("structure_id"))
            start_date = clean(row.get("target_exit_date"))[:10]
            end_date = clean(row.get("original_end_date"))[:10]
            structure_raw_rows = 0
            structure_valid_rows = 0
            structure_invalid_rows = 0
            legs_with_raw_rows = 0
            legs_with_only_invalid_rows = 0
            for leg in sample_legs.get(structure_id, []):
                symbol = clean(leg.get("option_symbol_norm"))
                values = raw.execute(
                    """
                    SELECT COUNT(*) AS raw_rows,
                           SUM(CASE WHEN quote_complete=1 AND bid IS NOT NULL AND ask IS NOT NULL AND mid IS NOT NULL AND bid>=0 AND ask>=bid THEN 1 ELSE 0 END) AS valid_like_rows,
                           SUM(CASE WHEN quote_complete=1 AND bid IS NOT NULL AND ask IS NOT NULL AND mid IS NOT NULL AND bid>=0 AND ask>=bid THEN 0 ELSE 1 END) AS invalid_rows
                      FROM quotes
                     WHERE option_symbol_norm=? AND quote_date>=? AND quote_date<=?
                    """,
                    (symbol, start_date, end_date),
                ).fetchone()
                raw_rows = int(values[0] or 0)
                valid_rows = int(values[1] or 0)
                invalid_rows = int(values[2] or 0)
                structure_raw_rows += raw_rows
                structure_valid_rows += valid_rows
                structure_invalid_rows += invalid_rows
                legs_with_raw_rows += int(raw_rows > 0)
                legs_with_only_invalid_rows += int(raw_rows > 0 and valid_rows == 0)
            row["raw_probe_leg_count"] = len(sample_legs.get(structure_id, []))
            row["raw_probe_rows_in_original_window"] = structure_raw_rows
            row["raw_probe_valid_like_rows_in_original_window"] = structure_valid_rows
            row["raw_probe_invalid_rows_in_original_window"] = structure_invalid_rows
            row["raw_probe_legs_with_any_raw_row"] = legs_with_raw_rows
            row["raw_probe_legs_with_only_invalid_raw_rows"] = legs_with_only_invalid_rows
            row["raw_probe_interpretation"] = (
                "raw_rows_absent"
                if structure_raw_rows == 0
                else "raw_rows_present_only_invalid"
                if structure_valid_rows == 0
                else "at_least_one_raw_valid_like_row"
            )
            aggregate["sample_structure_count"] += 1
            aggregate["sample_leg_count"] += len(sample_legs.get(structure_id, []))
            aggregate["raw_rows"] += structure_raw_rows
            aggregate["valid_like_rows"] += structure_valid_rows
            aggregate["invalid_rows"] += structure_invalid_rows
            aggregate["structures_raw_absent"] += int(structure_raw_rows == 0)
            aggregate["structures_only_invalid"] += int(structure_raw_rows > 0 and structure_valid_rows == 0)
            aggregate["structures_with_valid_like"] += int(structure_valid_rows > 0)
    finally:
        raw.close()
    return sample_rows, {**alignment, **dict(aggregate)}


def _assessment(reason_counts: Mapping[str, int], total: int) -> dict[str, Any]:
    quote_coverage_reasons = {
        REASON_MISSING_HISTORY,
        REASON_HISTORY_ENDED,
        REASON_HISTORY_STARTS_LATE,
        REASON_INTERNAL_GAP,
        REASON_MIXED_MISSING,
        REASON_OTHER_MISSING,
    }
    quote_coverage_count = sum(int(reason_counts.get(reason) or 0) for reason in quote_coverage_reasons)
    alignment_count = int(reason_counts.get(REASON_CROSS_LAYER) or 0) + int(reason_counts.get(REASON_ASYNCHRONOUS) or 0)
    extension_count = int(reason_counts.get(REASON_RECOVERABLE_EXTENSION) or 0)
    consistency_count = int(reason_counts.get(REASON_MATERIALIZATION_INCONSISTENCY) or 0)
    dominant_reason = max(reason_counts.items(), key=lambda item: (item[1], item[0]))[0] if reason_counts else None
    return {
        "dominant_reason": dominant_reason,
        "contract_level_valid_quote_coverage_count": quote_coverage_count,
        "contract_level_valid_quote_coverage_fraction": quote_coverage_count / total if total else None,
        "package_or_layer_alignment_count": alignment_count,
        "package_or_layer_alignment_fraction": alignment_count / total if total else None,
        "recoverable_with_five_day_extension_count": extension_count,
        "recoverable_with_five_day_extension_fraction": extension_count / total if total else None,
        "materialization_consistency_failure_count": consistency_count,
        "calendar_date_coverage_interpretation": (
            "The expanded cache contains every required contract identity, but identity presence does not guarantee a valid same-layer common package quote inside the scheduled lifecycle window."
        ),
        "training_authorized": False,
    }


def run_audit(
    *,
    repo_root: Path,
    output_dir: Path,
    threads: int = 4,
    memory_limit: str = "8GB",
    extension_days: int = DEFAULT_EXTENSION_DAYS,
    sample_per_reason: int = DEFAULT_SAMPLE_PER_REASON,
) -> dict[str, Any]:
    if extension_days <= 0 or extension_days > 30:
        raise ValueError("extension_days must be between 1 and 30")
    if sample_per_reason < 1 or sample_per_reason > 500:
        raise ValueError("sample_per_reason must be between 1 and 500")

    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    input_contract = validate_input_contract(repo_root)
    cache_key = _cache_key(input_contract, extension_days)
    cache_root = repo_root / "artifacts" / "residual_lifecycle_forensic_cache" / cache_key
    cache_root.mkdir(parents=True, exist_ok=True)
    checkpoint = _load_or_initialize_checkpoint(
        cache_root=cache_root,
        cache_key=cache_key,
        input_contract=input_contract,
        extension_days=extension_days,
    )

    connection = _open_connection(
        structure_cache=Path(str(input_contract["structure_cache_root"])),
        quotes_path=Path(str(input_contract["quotes_valid_path"])),
        outcome_glob=str(input_contract["outcome_parquet_glob"]),
        temp_directory=cache_root / "duckdb_temp",
        threads=threads,
        memory_limit=memory_limit,
    )
    try:
        year_counts = _source_year_counts(connection)
        if sum(year_counts.values()) != EXPECTED_MISSING_COMMON_DATE:
            raise ValueError(
                f"Missing-common-date total changed: expected {EXPECTED_MISSING_COMMON_DATE}, found {sum(year_counts.values())}"
            )
        quote_stats = _ensure_quote_symbol_stats(connection, cache_root)
        quote_stats_path = Path(str(quote_stats["path"]))
        print(
            f"[audit] cache={cache_key} missing={sum(year_counts.values()):,} years={len(year_counts)} quote_symbols={quote_stats['row_count']:,}",
            flush=True,
        )
        built_partitions = 0
        resumed_partitions = 0
        partition_rows: list[dict[str, Any]] = []
        for index, (year, expected) in enumerate(year_counts.items(), start=1):
            key = str(year)
            existing = (checkpoint.get("partitions") or {}).get(key)
            if isinstance(existing, Mapping) and _partition_entry_valid(cache_root, existing, expected):
                entry = dict(existing)
                resumed_partitions += 1
                print(f"[partition {index}/{len(year_counts)}] decision_year={year} resume rows={expected:,}", flush=True)
            else:
                print(f"[partition {index}/{len(year_counts)}] decision_year={year} build rows={expected:,}", flush=True)
                entry = _build_year_partition(
                    connection=connection,
                    cache_root=cache_root,
                    quote_symbol_stats_path=quote_stats_path,
                    decision_year=year,
                    expected_row_count=expected,
                    extension_days=extension_days,
                )
                built_partitions += 1
                checkpoint.setdefault("partitions", {})[key] = entry
                checkpoint["updated_utc"] = utc_stamp()
                write_json_atomic(_checkpoint_path(cache_root), checkpoint)
                print(
                    f"[partition {index}/{len(year_counts)}] decision_year={year} complete rows={entry['row_count']:,} "
                    f"extension={entry['extension_recoverable_count']:,} consistency={entry['materialization_consistency_failure_count']:,} "
                    f"seconds={entry['runtime_seconds']:.3f}",
                    flush=True,
                )
            partition_rows.append(entry)

        classification_glob = _classification_glob(cache_root)
        connection.execute(
            f"CREATE OR REPLACE VIEW classifications AS SELECT * FROM read_parquet({preflight.sql_literal(classification_glob)}, hive_partitioning=true)"
        )
        totals = connection.execute(
            "SELECT COUNT(*)::BIGINT, COUNT(DISTINCT structure_id)::BIGINT, "
            "SUM(CASE WHEN is_current_control THEN 1 ELSE 0 END)::BIGINT, "
            f"SUM(CASE WHEN primary_reason='{REASON_MATERIALIZATION_INCONSISTENCY}' THEN 1 ELSE 0 END)::BIGINT, "
            f"SUM(CASE WHEN primary_reason='{REASON_RECOVERABLE_EXTENSION}' THEN 1 ELSE 0 END)::BIGINT, "
            "SUM(CASE WHEN observed_leg_count<>selected_leg_count THEN 1 ELSE 0 END)::BIGINT "
            "FROM classifications"
        ).fetchone()
        reason_counts = {
            clean(reason): int(count)
            for reason, count in connection.execute(
                "SELECT primary_reason, COUNT(*)::BIGINT FROM classifications GROUP BY 1 ORDER BY 2 DESC,1"
            ).fetchall()
        }
        unknown_reason_count = sum(count for reason, count in reason_counts.items() if reason not in ALL_REASONS)
        breakdown_paths = _write_breakdowns(connection, output_dir)
        sample_rows = _sample_rows(connection, sample_per_reason)
        sample_rows, raw_probe = _raw_quote_probe(
            repo_root=repo_root,
            quotes_path=Path(str(input_contract["quotes_valid_path"])),
            quotes_hash=str(input_contract["quotes_valid_sha256"]),
            connection=connection,
            sample_rows=sample_rows,
        )
        sample_path = output_dir / "signalforge_residual_lifecycle_forensic_samples.csv"
        write_csv(sample_path, sample_rows)

        partition_manifest_path = output_dir / "signalforge_residual_lifecycle_forensic_partition_manifest.csv"
        write_csv(
            partition_manifest_path,
            [
                {
                    "decision_year": row.get("decision_year"),
                    "state": row.get("state"),
                    "row_count": row.get("row_count"),
                    "unique_structure_id_count": row.get("unique_structure_id_count"),
                    "source_leg_row_count": row.get("source_leg_row_count"),
                    "materialization_consistency_failure_count": row.get("materialization_consistency_failure_count"),
                    "extension_recoverable_count": row.get("extension_recoverable_count"),
                    "bytes": row.get("bytes"),
                    "sha256": row.get("sha256"),
                    "runtime_seconds": row.get("runtime_seconds"),
                    "relative_path": row.get("relative_path"),
                }
                for row in sorted(partition_rows, key=lambda item: int(item["decision_year"]))
            ],
        )
        checkpoint_snapshot_path = output_dir / "signalforge_residual_lifecycle_forensic_checkpoint_snapshot.json"
        write_json_atomic(checkpoint_snapshot_path, checkpoint)

        materialization_states = (read_json(Path(str(input_contract["materialization_summary_path"]))).get("state_counts") or {})
        metrics = {
            "input_missing_common_date_count": int(totals[0]),
            "input_complete_outcome_count": int(materialization_states.get("complete") or 0),
            "input_multi_expiration_contract_only_count": int(materialization_states.get("multi_expiration_contract_only") or 0),
            "input_executable_risk_capital_missing_count": int(materialization_states.get("partial_executable_risk_capital_missing") or 0),
            "input_execution_price_kind_flip_count": int(materialization_states.get("partial_execution_price_kind_flip") or 0),
            "unique_classified_structure_id_count": int(totals[1]),
            "classified_current_control_count": int(totals[2]),
            "classified_alternative_count": int(totals[0]) - int(totals[2]),
            "materialization_consistency_failure_count": int(totals[3]),
            "extension_recoverable_count": int(totals[4]),
            "observed_leg_count_mismatch_count": int(totals[5]),
            "unknown_reason_count": unknown_reason_count,
            "reason_counts": reason_counts,
            "year_counts": year_counts,
        }
        checks = {
            "input_missing_count_exact": metrics["input_missing_common_date_count"] == EXPECTED_MISSING_COMMON_DATE,
            "input_complete_count_exact": metrics["input_complete_outcome_count"] == EXPECTED_COMPLETE,
            "input_multi_expiration_count_exact": metrics["input_multi_expiration_contract_only_count"] == EXPECTED_MULTI_EXPIRATION,
            "input_risk_missing_count_exact": metrics["input_executable_risk_capital_missing_count"] == EXPECTED_RISK_MISSING,
            "input_price_kind_flip_count_exact": metrics["input_execution_price_kind_flip_count"] == EXPECTED_EXECUTION_PRICE_KIND_FLIP,
            "unique_classified_ids_exact": metrics["unique_classified_structure_id_count"] == EXPECTED_MISSING_COMMON_DATE,
            "reason_counts_sum_exact": sum(reason_counts.values()) == EXPECTED_MISSING_COMMON_DATE,
            "unknown_reasons_zero": unknown_reason_count == 0,
            "observed_leg_counts_exact": metrics["observed_leg_count_mismatch_count"] == 0,
            "materialization_consistency_failures_zero": metrics["materialization_consistency_failure_count"] == 0,
            "all_year_partitions_complete": len(partition_rows) == len(year_counts)
            and all(int(row.get("row_count") or -1) == year_counts[int(row["decision_year"])] for row in partition_rows),
            "canonical_mutation_not_performed": True,
            "expectancy_not_trained": True,
            "promotion_not_performed": True,
        }
        blockers = [name for name, passed in checks.items() if not passed]
        assessment = _assessment(reason_counts, EXPECTED_MISSING_COMMON_DATE)
        summary_path = output_dir / "signalforge_all_structure_residual_lifecycle_forensic_audit_summary.json"
        summary = {
            "adapter_type": "all_structure_residual_lifecycle_forensic_audit_builder",
            "artifact_type": ARTIFACT_TYPE,
            "schema_version": SCHEMA_VERSION,
            "contract": "all_structure_residual_lifecycle_forensic_audit",
            "is_ready": not blockers,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "checks": checks,
            "metrics": metrics,
            "assessment": assessment,
            "raw_quote_sample_probe": raw_probe,
            "policy_contract": {
                "original_maximum_forward_days": 10,
                "extension_probe_days": extension_days,
                "one_common_date_for_all_legs": True,
                "same_source_layer_required": True,
                "valid_quote_definition": "quote_complete=1 and bid/ask/mid non-null and bid>=0 and ask>=bid",
                "future_data_filtering_authorized": False,
            },
            "cache": {
                "cache_key": cache_key,
                "cache_root": str(cache_root),
                "classification_parquet_glob": classification_glob,
                "checkpoint_path": str(_checkpoint_path(cache_root)),
                "quote_symbol_stats": quote_stats,
            },
            "partitioning": {
                "partition_key": "decision_year",
                "partition_count": len(year_counts),
                "built_partition_count": built_partitions,
                "resumed_partition_count": resumed_partitions,
                "checkpoint_resume_supported": True,
            },
            "inputs": input_contract,
            "paths": {
                "summary_path": str(summary_path),
                "samples_path": str(sample_path),
                "partition_manifest_path": str(partition_manifest_path),
                "checkpoint_snapshot_path": str(checkpoint_snapshot_path),
                **{f"{key}_path": str(value) for key, value in breakdown_paths.items()},
            },
            "runtime_seconds": time.monotonic() - started,
            "canonical_mutation_policy": "none",
            "expectancy_trained": False,
            "positive_or_negative_expectancy_filter_applied": False,
            "training_authorized": False,
            "paper_candidate_lock_authorized": False,
            "promotion_performed": False,
            "commit_performed": False,
            "recommended_next_action": (
                "review the residual reason counts before expectancy; quantify bounded pre-target common-date recovery and expiration-settlement eligibility, "
                "retain irrecoverable rows as explicit censored outcomes, and never filter current candidates using future quote availability"
            ),
        }
        write_json_atomic(summary_path, summary)
        return summary
    finally:
        connection.close()
