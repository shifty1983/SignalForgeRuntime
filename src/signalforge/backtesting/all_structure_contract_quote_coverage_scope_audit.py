from __future__ import annotations

import csv
import hashlib
import json
import math
import sqlite3
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "signalforge_all_structure_contract_quote_coverage_scope_audit.v1"
EXPECTED_STRUCTURES = 6_023_199
EXPECTED_LEGS = 17_596_253
EXPECTED_CONTROLS = 77_470
EXPECTED_MISSING_COMMON_DATE = 4_118_943


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(value), indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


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


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def parquet_glob(root: Path, table: str) -> str:
    return str((root / "parquet" / table / "**" / "*.parquet").resolve()).replace("\\", "/")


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


def _latest_ready(repo_root: Path, filename: str, predicate) -> tuple[Path, dict[str, Any]]:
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
        if bool(value.get("is_ready")) and int(value.get("blocker_count") or 0) == 0 and predicate(value):
            return path, value
    raise FileNotFoundError(f"No ready {filename} satisfying the required contract was found.")


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    structure_summary_path, structure_summary = _latest_ready(
        repo_root,
        "signalforge_all_rule_compliant_structure_universe_materialization_summary.json",
        lambda value: (
            int(value.get("materialized_structure_row_count") or 0) == EXPECTED_STRUCTURES
            and int(value.get("materialized_leg_row_count") or 0) == EXPECTED_LEGS
            and int(value.get("current_control_materialized_count") or 0) == EXPECTED_CONTROLS
        ),
    )
    structure_cache_root = Path(clean((structure_summary.get("cache") or {}).get("cache_root")))
    if not (structure_cache_root / "parquet" / "structures").is_dir():
        raise FileNotFoundError(f"Structure cache is missing: {structure_cache_root}")

    continuity_summary_path, continuity_summary = _latest_ready(
        repo_root,
        "signalforge_continuity_cache_validation_summary.json",
        lambda value: Path(clean((value.get("paths") or {}).get("quotes_valid"))).is_file(),
    )
    quotes_valid_path = Path(clean((continuity_summary.get("paths") or {}).get("quotes_valid")))
    if not quotes_valid_path.is_file():
        raise FileNotFoundError(f"Validated quotes parquet is missing: {quotes_valid_path}")

    materialization_summary_path, materialization_summary = _latest_ready(
        repo_root,
        "signalforge_all_structure_bulk_outcome_materialization_summary.json",
        lambda value: (
            int((value.get("metrics") or {}).get("materialized_row_count") or 0) == EXPECTED_STRUCTURES
            and int((value.get("metrics") or {}).get("source_leg_row_count") or 0) == EXPECTED_LEGS
            and int((value.get("metrics") or {}).get("complete_outcome_count") or 0) > 0
        ),
    )
    outcome_glob = clean((materialization_summary.get("cache") or {}).get("parquet_glob"))
    if not outcome_glob:
        raise ValueError("Materialization summary did not provide cache.parquet_glob")

    forensic_summary_path, forensic_summary = _latest_ready(
        repo_root,
        "signalforge_all_structure_missing_common_date_forensic_audit_summary.json",
        lambda value: int((value.get("metrics") or {}).get("input_missing_common_date_count") or 0) == EXPECTED_MISSING_COMMON_DATE,
    )
    classification_glob = clean((forensic_summary.get("cache") or {}).get("classification_parquet_glob"))
    if not classification_glob:
        raise ValueError("Forensic summary did not provide classification_parquet_glob")

    warehouse_summary_path: Path | None = None
    warehouse_summary: dict[str, Any] | None = None
    for path in sorted(
        repo_root.joinpath("artifacts").rglob("signalforge_duckdb_parquet_continuity_warehouse_summary.json"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    ):
        try:
            value = read_json(path)
        except Exception:
            continue
        candidate_quotes = Path(clean((value.get("paths") or {}).get("quotes_valid_parquet_path")))
        if not candidate_quotes.is_file():
            continue
        try:
            aligned = candidate_quotes.resolve() == quotes_valid_path.resolve() or sha256(candidate_quotes) == sha256(quotes_valid_path)
        except OSError:
            aligned = False
        if aligned:
            warehouse_summary_path = path
            warehouse_summary = value
            break
    if warehouse_summary_path is None or warehouse_summary is None:
        raise FileNotFoundError("No continuity warehouse summary aligned to the validated quotes parquet was found.")

    raw_index_path = Path(clean((warehouse_summary.get("inputs") or {}).get("continuity_index_path")))
    if not raw_index_path.is_file():
        raise FileNotFoundError(f"Aligned raw continuity index is missing: {raw_index_path}")

    return {
        "structure_summary_path": structure_summary_path,
        "structure_summary": structure_summary,
        "structure_cache_root": structure_cache_root,
        "continuity_summary_path": continuity_summary_path,
        "continuity_summary": continuity_summary,
        "quotes_valid_path": quotes_valid_path,
        "materialization_summary_path": materialization_summary_path,
        "materialization_summary": materialization_summary,
        "outcome_glob": outcome_glob.replace("\\", "/"),
        "forensic_summary_path": forensic_summary_path,
        "forensic_summary": forensic_summary,
        "classification_glob": classification_glob.replace("\\", "/"),
        "warehouse_summary_path": warehouse_summary_path,
        "warehouse_summary": warehouse_summary,
        "raw_index_path": raw_index_path,
    }


def _describe_columns(connection: Any, relation: str) -> set[str]:
    return {clean(row[0]) for row in connection.execute(f"DESCRIBE {relation}").fetchall()}


def _right_expression(columns: set[str]) -> str:
    if "option_right" in columns:
        return "l.option_right"
    if "right" in columns:
        return "l.right"
    return "NULL"


def _mid_expression(columns: set[str]) -> str:
    if "mid_price" in columns:
        return "l.mid_price"
    if "mid" in columns:
        return "l.mid"
    return "NULL"


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    fields = [item[0] for item in cursor.description]
    return [dict(zip(fields, row)) for row in cursor.fetchall()]


def _sqlite_index_profile(path: Path) -> dict[str, Any]:
    connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    connection.execute("PRAGMA query_only=ON")
    try:
        columns = [
            {"cid": row[0], "name": row[1], "type": row[2], "notnull": row[3], "default": row[4], "pk": row[5]}
            for row in connection.execute("PRAGMA table_info(quotes)").fetchall()
        ]
        indexes = [
            {"seq": row[0], "name": row[1], "unique": row[2], "origin": row[3], "partial": row[4]}
            for row in connection.execute("PRAGMA index_list(quotes)").fetchall()
        ]
        row = connection.execute(
            """
            SELECT COUNT(*) AS quote_rows,
                   COUNT(DISTINCT option_symbol_norm) AS distinct_option_symbols,
                   COUNT(DISTINCT contract_key) AS distinct_contract_keys,
                   MIN(quote_date) AS first_quote_date,
                   MAX(quote_date) AS last_quote_date,
                   SUM(CASE WHEN quote_complete=1 AND bid IS NOT NULL AND ask IS NOT NULL
                                 AND mid IS NOT NULL AND bid>=0 AND ask>=bid
                            THEN 1 ELSE 0 END) AS valid_like_rows
              FROM quotes
            """
        ).fetchone()
        layer_rows = connection.execute(
            "SELECT layer_id, layer_type, COUNT(*) FROM quotes GROUP BY 1,2 ORDER BY 3 DESC,1,2"
        ).fetchall()
        return {
            "path": str(path.resolve()),
            "bytes": path.stat().st_size,
            "sha256": sha256(path),
            "quote_rows": int(row[0] or 0),
            "distinct_option_symbols": int(row[1] or 0),
            "distinct_contract_keys": int(row[2] or 0),
            "first_quote_date": clean(row[3]),
            "last_quote_date": clean(row[4]),
            "valid_like_rows": int(row[5] or 0),
            "columns": columns,
            "indexes": indexes,
            "layer_counts": [
                {"layer_id": clean(layer), "layer_type": clean(layer_type), "quote_rows": int(count)}
                for layer, layer_type, count in layer_rows
            ],
        }
    finally:
        connection.close()


def run_audit(
    *,
    repo_root: Path,
    output_dir: Path,
    threads: int = 4,
    memory_limit: str = "8GB",
    sample_limit: int = 500,
) -> dict[str, Any]:
    import duckdb

    started = time.monotonic()
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    inputs = discover_inputs(repo_root)
    print("[inputs] ready structure universe, materialized outcomes, forensic classifications, and continuity index", flush=True)

    db_path = output_dir / "signalforge_all_structure_contract_quote_coverage_scope_audit.duckdb"
    connection = duckdb.connect(str(db_path))
    connection.execute("PRAGMA preserve_insertion_order=false")
    connection.execute(f"PRAGMA threads={int(threads)}")
    connection.execute(f"PRAGMA memory_limit={sql_literal(memory_limit)}")

    structure_glob = parquet_glob(inputs["structure_cache_root"], "structures")
    legs_glob = parquet_glob(inputs["structure_cache_root"], "legs")
    connection.execute(
        f"CREATE OR REPLACE VIEW structures_all AS "
        f"SELECT * FROM read_parquet({sql_literal(structure_glob)}, hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE OR REPLACE VIEW legs_all AS "
        f"SELECT * FROM read_parquet({sql_literal(legs_glob)}, hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE OR REPLACE VIEW quotes_valid AS "
        f"SELECT * FROM read_parquet({sql_literal(inputs['quotes_valid_path'].as_posix())})"
    )
    connection.execute(
        f"CREATE OR REPLACE VIEW outcomes_all AS "
        f"SELECT * FROM read_parquet({sql_literal(inputs['outcome_glob'])}, hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE OR REPLACE VIEW classifications AS "
        f"SELECT * FROM read_parquet({sql_literal(inputs['classification_glob'])}, hive_partitioning=true)"
    )

    leg_columns = _describe_columns(connection, "legs_all")
    right_expr = _right_expression(leg_columns)
    mid_expr = _mid_expression(leg_columns)

    print("[quotes] building symbol and contract-key identity statistics", flush=True)
    connection.execute("DROP TABLE IF EXISTS quote_identity_stats")
    connection.execute(
        """
        CREATE TABLE quote_identity_stats AS
        SELECT option_symbol_norm,
               contract_key,
               MIN(quote_date) AS first_valid_quote_date,
               MAX(quote_date) AS last_valid_quote_date,
               COUNT(*)::BIGINT AS valid_quote_row_count,
               COUNT(DISTINCT quote_date)::BIGINT AS valid_quote_date_count,
               COUNT(DISTINCT layer_id)::BIGINT AS valid_layer_count
          FROM quotes_valid
         GROUP BY option_symbol_norm, contract_key
        """
    )
    connection.execute("DROP TABLE IF EXISTS quote_symbol_stats")
    connection.execute(
        """
        CREATE TABLE quote_symbol_stats AS
        SELECT option_symbol_norm,
               MIN(first_valid_quote_date) AS first_valid_quote_date,
               MAX(last_valid_quote_date) AS last_valid_quote_date,
               SUM(valid_quote_row_count)::BIGINT AS valid_quote_row_count,
               COUNT(DISTINCT contract_key)::BIGINT AS mapped_contract_key_count
          FROM quote_identity_stats
         WHERE COALESCE(option_symbol_norm,'')<>''
         GROUP BY option_symbol_norm
        """
    )
    connection.execute("DROP TABLE IF EXISTS quote_contract_stats")
    connection.execute(
        """
        CREATE TABLE quote_contract_stats AS
        SELECT contract_key,
               MIN(first_valid_quote_date) AS first_valid_quote_date,
               MAX(last_valid_quote_date) AS last_valid_quote_date,
               SUM(valid_quote_row_count)::BIGINT AS valid_quote_row_count,
               COUNT(DISTINCT option_symbol_norm)::BIGINT AS mapped_option_symbol_count
          FROM quote_identity_stats
         WHERE COALESCE(contract_key,'')<>''
         GROUP BY contract_key
        """
    )

    # DuckDB SQL normalization is intentionally identical to the existing Python
    # contract-key implementation: uppercase underlying, ISO expiration, compact
    # decimal strike, and normalized call/put text.
    print("[legs] normalizing all 17,596,253 structure-leg identities", flush=True)
    connection.execute("DROP TABLE IF EXISTS leg_scope")
    connection.execute(
        f"""
        CREATE TABLE leg_scope AS
        WITH normalized AS (
            SELECT l.structure_id,
                   l.leg_index,
                   upper(replace(COALESCE(l.option_symbol,''),' ','')) AS option_symbol_norm,
                   upper(COALESCE(s.symbol,'')) AS underlying_symbol,
                   CAST(l.expiration AS DATE) AS expiration,
                   CAST(l.strike AS DOUBLE) AS strike_numeric,
                   lower(COALESCE(CAST({right_expr} AS VARCHAR),'')) AS right_raw,
                   CAST({mid_expr} AS DOUBLE) AS entry_mid,
                   CAST(s.decision_date AS DATE) AS decision_date,
                   CAST(s.decision_year AS INTEGER) AS decision_year,
                   s.strategy,
                   CAST(s.holding_period_days AS INTEGER) AS holding_period_days,
                   CAST(s.is_current_control AS BOOLEAN) AS is_current_control
              FROM legs_all l
              JOIN structures_all s USING (structure_id)
        ), keyed AS (
            SELECT *,
                   CASE
                     WHEN right_raw IN ('c','call','optionright.call','0') OR right_raw LIKE '%.call' THEN 'call'
                     WHEN right_raw IN ('p','put','optionright.put','1') OR right_raw LIKE '%.put' THEN 'put'
                     ELSE right_raw
                   END AS option_right_norm,
                   regexp_replace(
                       regexp_replace(printf('%.8f', strike_numeric), '0+$', ''),
                       '\\.$', ''
                   ) AS strike_norm
              FROM normalized
        )
        SELECT *,
               concat(
                   underlying_symbol,'|',
                   strftime(expiration,'%Y-%m-%d'),'|',
                   CASE WHEN strike_norm='' THEN '0' ELSE strike_norm END,'|',
                   option_right_norm
               ) AS contract_key
          FROM keyed
        """
    )

    source_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN is_current_control THEN 1 ELSE 0 END)::BIGINT,
               COUNT(DISTINCT option_symbol_norm)::BIGINT,
               COUNT(DISTINCT contract_key)::BIGINT
          FROM leg_scope
        """
    ).fetchone()
    if int(source_counts[0]) != EXPECTED_LEGS:
        raise ValueError(f"Leg count changed: expected {EXPECTED_LEGS}, found {source_counts[0]}")
    if int(source_counts[1]) != EXPECTED_STRUCTURES:
        raise ValueError(f"Structure count changed: expected {EXPECTED_STRUCTURES}, found {source_counts[1]}")

    print("[coverage] reconciling exact symbols and normalized contract keys", flush=True)
    connection.execute("DROP TABLE IF EXISTS leg_coverage")
    connection.execute(
        """
        CREATE TABLE leg_coverage AS
        SELECT l.*,
               CASE WHEN s.option_symbol_norm IS NOT NULL THEN 1 ELSE 0 END AS exact_symbol_history_flag,
               CASE WHEN k.contract_key IS NOT NULL THEN 1 ELSE 0 END AS contract_key_history_flag,
               CASE WHEN s.option_symbol_norm IS NULL AND k.contract_key IS NOT NULL THEN 1 ELSE 0 END AS contract_key_only_history_flag,
               CASE WHEN s.option_symbol_norm IS NOT NULL OR k.contract_key IS NOT NULL THEN 1 ELSE 0 END AS either_identity_history_flag,
               s.first_valid_quote_date AS symbol_first_valid_quote_date,
               s.last_valid_quote_date AS symbol_last_valid_quote_date,
               k.first_valid_quote_date AS key_first_valid_quote_date,
               k.last_valid_quote_date AS key_last_valid_quote_date
          FROM leg_scope l
          LEFT JOIN quote_symbol_stats s USING (option_symbol_norm)
          LEFT JOIN quote_contract_stats k USING (contract_key)
        """
    )

    connection.execute("DROP TABLE IF EXISTS structure_coverage")
    connection.execute(
        """
        CREATE TABLE structure_coverage AS
        SELECT structure_id,
               any_value(is_current_control) AS is_current_control,
               any_value(underlying_symbol) AS symbol,
               any_value(decision_date) AS decision_date,
               any_value(decision_year) AS decision_year,
               any_value(strategy) AS strategy,
               any_value(holding_period_days) AS holding_period_days,
               COUNT(*)::INTEGER AS leg_count,
               SUM(exact_symbol_history_flag)::INTEGER AS legs_with_exact_symbol_history,
               SUM(contract_key_history_flag)::INTEGER AS legs_with_contract_key_history,
               SUM(contract_key_only_history_flag)::INTEGER AS legs_recoverable_by_contract_key_only,
               SUM(either_identity_history_flag)::INTEGER AS legs_with_either_identity_history,
               CASE WHEN SUM(exact_symbol_history_flag)=COUNT(*) THEN 1 ELSE 0 END AS complete_exact_symbol_history_flag,
               CASE WHEN SUM(either_identity_history_flag)=COUNT(*) THEN 1 ELSE 0 END AS complete_either_identity_history_flag,
               CASE WHEN SUM(exact_symbol_history_flag)<COUNT(*) AND SUM(either_identity_history_flag)=COUNT(*) THEN 1 ELSE 0 END AS structure_recoverable_by_contract_key_flag
          FROM leg_coverage
         GROUP BY structure_id
        """
    )

    print("[missing] joining the 4,118,943 missing-common-date classifications", flush=True)
    connection.execute("DROP TABLE IF EXISTS missing_structure_coverage")
    connection.execute(
        """
        CREATE TABLE missing_structure_coverage AS
        SELECT c.*, o.data_state, f.primary_reason, f.reason_family,
               f.no_history_leg_count, f.history_ended_before_target_leg_count,
               f.internal_window_gap_leg_count
          FROM structure_coverage c
          JOIN outcomes_all o USING (structure_id)
          LEFT JOIN classifications f USING (structure_id)
         WHERE o.data_state='partial_missing_target_through_forward_common_date'
        """
    )
    missing_count = int(connection.execute("SELECT COUNT(*) FROM missing_structure_coverage").fetchone()[0])
    if missing_count != EXPECTED_MISSING_COMMON_DATE:
        raise ValueError(
            f"Missing-common-date structure count changed: expected {EXPECTED_MISSING_COMMON_DATE}, found {missing_count}"
        )

    by_candidate_type = _query_dicts(
        connection,
        """
        WITH typed AS (
            SELECT CASE WHEN is_current_control THEN 'current_control' ELSE 'expanded_alternative' END AS candidate_type,
                   *
              FROM structure_coverage
        )
        SELECT candidate_type,
               COUNT(*)::BIGINT AS structure_count,
               SUM(leg_count)::BIGINT AS leg_row_count,
               SUM(complete_exact_symbol_history_flag)::BIGINT AS complete_exact_symbol_history_structure_count,
               SUM(complete_either_identity_history_flag)::BIGINT AS complete_either_identity_history_structure_count,
               SUM(structure_recoverable_by_contract_key_flag)::BIGINT AS contract_key_recoverable_structure_count,
               SUM(CASE WHEN complete_either_identity_history_flag=0 THEN 1 ELSE 0 END)::BIGINT AS no_complete_identity_history_structure_count,
               SUM(complete_exact_symbol_history_flag)*1.0/COUNT(*) AS complete_exact_symbol_history_fraction,
               SUM(complete_either_identity_history_flag)*1.0/COUNT(*) AS complete_either_identity_history_fraction
          FROM typed
         GROUP BY candidate_type
         ORDER BY candidate_type
        """,
    )
    by_year = _query_dicts(
        connection,
        """
        SELECT decision_year,
               CASE WHEN is_current_control THEN 'current_control' ELSE 'expanded_alternative' END AS candidate_type,
               COUNT(*)::BIGINT AS structure_count,
               SUM(complete_exact_symbol_history_flag)::BIGINT AS complete_exact_symbol_history_structure_count,
               SUM(complete_either_identity_history_flag)::BIGINT AS complete_either_identity_history_structure_count,
               SUM(structure_recoverable_by_contract_key_flag)::BIGINT AS contract_key_recoverable_structure_count,
               SUM(CASE WHEN complete_either_identity_history_flag=0 THEN 1 ELSE 0 END)::BIGINT AS no_complete_identity_history_structure_count
          FROM structure_coverage
         GROUP BY decision_year,candidate_type
         ORDER BY decision_year,candidate_type
        """,
    )
    by_strategy_horizon = _query_dicts(
        connection,
        """
        SELECT strategy, holding_period_days,
               CASE WHEN is_current_control THEN 'current_control' ELSE 'expanded_alternative' END AS candidate_type,
               COUNT(*)::BIGINT AS structure_count,
               SUM(complete_exact_symbol_history_flag)::BIGINT AS complete_exact_symbol_history_structure_count,
               SUM(complete_either_identity_history_flag)::BIGINT AS complete_either_identity_history_structure_count,
               SUM(structure_recoverable_by_contract_key_flag)::BIGINT AS contract_key_recoverable_structure_count,
               SUM(CASE WHEN complete_either_identity_history_flag=0 THEN 1 ELSE 0 END)::BIGINT AS no_complete_identity_history_structure_count
          FROM structure_coverage
         GROUP BY strategy,holding_period_days,candidate_type
         ORDER BY strategy,holding_period_days,candidate_type
        """,
    )
    missing_reason_identity = _query_dicts(
        connection,
        """
        SELECT COALESCE(primary_reason,'unclassified') AS primary_reason,
               COUNT(*)::BIGINT AS structure_count,
               SUM(complete_exact_symbol_history_flag)::BIGINT AS complete_exact_symbol_history_structure_count,
               SUM(complete_either_identity_history_flag)::BIGINT AS complete_either_identity_history_structure_count,
               SUM(structure_recoverable_by_contract_key_flag)::BIGINT AS contract_key_recoverable_structure_count,
               SUM(CASE WHEN complete_either_identity_history_flag=0 THEN 1 ELSE 0 END)::BIGINT AS no_complete_identity_history_structure_count
          FROM missing_structure_coverage
         GROUP BY 1
         ORDER BY structure_count DESC,primary_reason
        """,
    )
    quote_layer_counts = _query_dicts(
        connection,
        """
        SELECT layer_id, layer_type,
               COUNT(*)::BIGINT AS valid_quote_row_count,
               COUNT(DISTINCT option_symbol_norm)::BIGINT AS distinct_option_symbol_count,
               COUNT(DISTINCT contract_key)::BIGINT AS distinct_contract_key_count,
               MIN(quote_date) AS first_quote_date,
               MAX(quote_date) AS last_quote_date
          FROM quotes_valid
         GROUP BY layer_id,layer_type
         ORDER BY valid_quote_row_count DESC,layer_id
        """,
    )
    samples = _query_dicts(
        connection,
        f"""
        SELECT l.structure_id, l.leg_index, l.underlying_symbol AS symbol,
               l.decision_date, l.strategy, l.holding_period_days,
               l.is_current_control, l.option_symbol_norm, l.contract_key,
               l.expiration, l.strike_numeric AS strike, l.option_right_norm,
               l.exact_symbol_history_flag, l.contract_key_history_flag,
               l.contract_key_only_history_flag, l.either_identity_history_flag,
               l.symbol_first_valid_quote_date, l.symbol_last_valid_quote_date,
               l.key_first_valid_quote_date, l.key_last_valid_quote_date
          FROM leg_coverage l
         WHERE l.either_identity_history_flag=0 OR l.contract_key_only_history_flag=1
         ORDER BY md5(concat(l.structure_id,'|',CAST(l.leg_index AS VARCHAR)))
         LIMIT {int(sample_limit)}
        """,
    )

    paths = {
        "by_candidate_type": output_dir / "signalforge_contract_quote_coverage_by_candidate_type.csv",
        "by_year": output_dir / "signalforge_contract_quote_coverage_by_year.csv",
        "by_strategy_horizon": output_dir / "signalforge_contract_quote_coverage_by_strategy_horizon.csv",
        "missing_reason_identity": output_dir / "signalforge_missing_common_date_identity_recovery.csv",
        "quote_layer_counts": output_dir / "signalforge_contract_quote_coverage_by_source_layer.csv",
        "samples": output_dir / "signalforge_contract_quote_coverage_samples.csv",
    }
    write_csv(paths["by_candidate_type"], by_candidate_type)
    write_csv(paths["by_year"], by_year)
    write_csv(paths["by_strategy_horizon"], by_strategy_horizon)
    write_csv(paths["missing_reason_identity"], missing_reason_identity)
    write_csv(paths["quote_layer_counts"], quote_layer_counts)
    write_csv(paths["samples"], samples)

    print("[raw-index] profiling retained continuity-index scope", flush=True)
    raw_profile = _sqlite_index_profile(inputs["raw_index_path"])
    overall = connection.execute(
        """
        SELECT COUNT(*)::BIGINT AS structure_count,
               SUM(leg_count)::BIGINT AS leg_row_count,
               SUM(complete_exact_symbol_history_flag)::BIGINT AS exact_complete_count,
               SUM(complete_either_identity_history_flag)::BIGINT AS either_complete_count,
               SUM(structure_recoverable_by_contract_key_flag)::BIGINT AS contract_key_recoverable_count,
               SUM(CASE WHEN complete_either_identity_history_flag=0 THEN 1 ELSE 0 END)::BIGINT AS no_complete_identity_count
          FROM structure_coverage
        """
    ).fetchone()
    missing_overall = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               SUM(complete_exact_symbol_history_flag)::BIGINT,
               SUM(complete_either_identity_history_flag)::BIGINT,
               SUM(structure_recoverable_by_contract_key_flag)::BIGINT,
               SUM(CASE WHEN complete_either_identity_history_flag=0 THEN 1 ELSE 0 END)::BIGINT
          FROM missing_structure_coverage
        """
    ).fetchone()

    contract_key_material = int(overall[4] or 0)
    missing_contract_key_material = int(missing_overall[3] or 0)
    alternative_row = next((row for row in by_candidate_type if row["candidate_type"] == "expanded_alternative"), {})
    control_row = next((row for row in by_candidate_type if row["candidate_type"] == "current_control"), {})
    alternative_fraction = float(alternative_row.get("complete_either_identity_history_fraction") or 0.0)
    control_fraction = float(control_row.get("complete_either_identity_history_fraction") or 0.0)

    if missing_contract_key_material > 0:
        dominant_assessment = "identity_join_defect_is_material"
        recommended_next_action = (
            "repair bulk outcome joins to use exact option symbol OR normalized contract key, "
            "then rerun parity controls and full materialization before expectancy"
        )
    elif control_fraction - alternative_fraction >= 0.25:
        dominant_assessment = "retained_quote_scope_is_control_biased"
        recommended_next_action = (
            "expand the continuity quote index from the original historical option sources to cover "
            "all rule-compliant alternative leg identities; do not filter candidates using future coverage"
        )
    else:
        dominant_assessment = "source_contract_history_is_genuinely_sparse"
        recommended_next_action = (
            "audit original historical option source retention and decision-date liquidity predictors; "
            "do not train expectancy until missing-label representativeness is resolved"
        )

    checks = {
        "source_structure_count_exact": int(source_counts[1]) == EXPECTED_STRUCTURES,
        "source_leg_count_exact": int(source_counts[0]) == EXPECTED_LEGS,
        "missing_common_date_count_exact": missing_count == EXPECTED_MISSING_COMMON_DATE,
        "candidate_type_rows_present": len(by_candidate_type) == 2,
        "raw_index_profile_available": raw_profile["quote_rows"] > 0,
        "canonical_mutation_not_performed": True,
        "expectancy_not_trained": True,
        "promotion_not_performed": True,
    }
    blockers = [key for key, value in checks.items() if not value]

    summary = {
        "adapter_type": "all_structure_contract_quote_coverage_scope_audit_builder",
        "artifact_type": "signalforge_all_structure_contract_quote_coverage_scope_audit",
        "schema_version": SCHEMA_VERSION,
        "contract": "all_structure_contract_quote_coverage_scope_audit",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "structure_summary_path": str(inputs["structure_summary_path"]),
            "structure_summary_sha256": sha256(inputs["structure_summary_path"]),
            "structure_cache_root": str(inputs["structure_cache_root"]),
            "continuity_summary_path": str(inputs["continuity_summary_path"]),
            "continuity_summary_sha256": sha256(inputs["continuity_summary_path"]),
            "quotes_valid_path": str(inputs["quotes_valid_path"]),
            "quotes_valid_sha256": sha256(inputs["quotes_valid_path"]),
            "warehouse_summary_path": str(inputs["warehouse_summary_path"]),
            "warehouse_summary_sha256": sha256(inputs["warehouse_summary_path"]),
            "raw_index_path": str(inputs["raw_index_path"]),
            "raw_index_sha256": sha256(inputs["raw_index_path"]),
            "materialization_summary_path": str(inputs["materialization_summary_path"]),
            "materialization_summary_sha256": sha256(inputs["materialization_summary_path"]),
            "forensic_summary_path": str(inputs["forensic_summary_path"]),
            "forensic_summary_sha256": sha256(inputs["forensic_summary_path"]),
        },
        "metrics": {
            "source_structure_count": int(source_counts[1]),
            "source_leg_row_count": int(source_counts[0]),
            "source_current_control_leg_row_count": int(source_counts[2] or 0),
            "distinct_structure_option_symbol_count": int(source_counts[3] or 0),
            "distinct_structure_contract_key_count": int(source_counts[4] or 0),
            "complete_exact_symbol_history_structure_count": int(overall[2] or 0),
            "complete_either_identity_history_structure_count": int(overall[3] or 0),
            "contract_key_recoverable_structure_count": contract_key_material,
            "no_complete_identity_history_structure_count": int(overall[5] or 0),
            "missing_common_date_structure_count": int(missing_overall[0] or 0),
            "missing_complete_exact_symbol_history_structure_count": int(missing_overall[1] or 0),
            "missing_complete_either_identity_history_structure_count": int(missing_overall[2] or 0),
            "missing_contract_key_recoverable_structure_count": missing_contract_key_material,
            "missing_no_complete_identity_history_structure_count": int(missing_overall[4] or 0),
            "control_complete_identity_history_fraction": control_fraction,
            "alternative_complete_identity_history_fraction": alternative_fraction,
        },
        "assessment": {
            "dominant_assessment": dominant_assessment,
            "control_minus_alternative_complete_identity_history_fraction": control_fraction - alternative_fraction,
            "contract_key_recovery_material": missing_contract_key_material > 0,
            "retained_quote_scope_control_bias_threshold": 0.25,
            "calendar_coverage_interpretation": (
                "Complete calendar dates do not imply complete exact option-contract lifecycle coverage."
            ),
            "training_authorized": False,
        },
        "raw_continuity_index_profile": raw_profile,
        "paths": {key: str(value) for key, value in paths.items()},
        "database_path": str(db_path),
        "recommended_next_action": recommended_next_action,
        "canonical_mutation_policy": "none",
        "expectancy_trained": False,
        "training_authorized": False,
        "paper_candidate_lock_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    summary_path = output_dir / "signalforge_all_structure_contract_quote_coverage_scope_audit_summary.json"
    summary["paths"]["summary"] = str(summary_path)
    write_json(summary_path, summary)
    print(f"[complete] summary={summary_path}", flush=True)
    connection.close()
    return summary
