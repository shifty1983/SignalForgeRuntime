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

SCHEMA_VERSION = "signalforge_multi_expiration_lifecycle_recoverability_audit.v1"
ARTIFACT_TYPE = "signalforge_multi_expiration_lifecycle_recoverability_audit"
CACHE_ARTIFACT_TYPE = "signalforge_multi_expiration_lifecycle_recoverability_cache"

EXPECTED_TOTAL_STRUCTURES = 6_023_199
EXPECTED_TOTAL_LEGS = 17_596_253
EXPECTED_MULTI_EXPIRATION_STRUCTURES = 1_087_756
EXPECTED_ORIGINAL_SUMMARY_SHA256 = "37594efd1b29c0aaf458d86c25e39d8f1d35a038ee4691c25cd16885df35778f"
EXPECTED_REVISED_SUMMARY_SHA256 = "c0828f3a390d8280d81b5ea7edebd08e8e200668c05ea19245f6ec8cef004b50"
EXPECTED_ORIGINAL_SOURCE_SHA256 = "7a2ae5ddd22fadf1fb1517ca37c7e5d65e1e0274fd35d98eb4b89ae7fd17a5bb"
EXPECTED_REVISED_SOURCE_SHA256 = "dd8fae28804a1efe20822a54a775dde10bd8a7208884eff24d70cb2283a2e64f"
EXPECTED_PARITY_SOURCE_SHA256 = "c7c17e1f9640f979bdf904b0cbc474f21cc2948c2c8f62631351258522d07dea"
EXPECTED_QUOTES_SHA256 = "8ba896bd4556d713dfdf8e68d070efb416d4c2912b5941b6278b1dce4b141321"
EXPECTED_STRUCTURE_SUMMARY_SHA256 = "2bfc7356020a0f0e2415bdf8de2fd6d008261de583ae334748ef3dd7c62ba8e3"

STANDARD_FORWARD_DAYS = 10
BOUNDED_PRIOR_DAYS = 5
BOUNDED_PRIOR_SHORTFALL_FRACTION = 0.20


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


def normalize_right_expression(columns: set[str], alias: str = "l") -> str:
    for name in ("option_right", "right", "put_call", "option_type"):
        if name in columns:
            raw = f"lower(COALESCE(CAST({alias}.{quote_identifier(name)} AS VARCHAR),''))"
            return f"""
                CASE
                  WHEN {raw} IN ('c','call','optionright.call','0')
                    OR {raw} LIKE '%.call' THEN 'call'
                  WHEN {raw} IN ('p','put','optionright.put','1')
                    OR {raw} LIKE '%.put' THEN 'put'
                  ELSE {raw}
                END
            """
    raise ValueError("The leg warehouse has no supported option-right column.")


def side_class_expression(columns: set[str], alias: str = "l") -> tuple[str, str]:
    text_columns = [
        name for name in (
            "position_side",
            "side",
            "action",
            "transaction_side",
            "direction",
        )
        if name in columns
    ]
    numeric_columns = [
        name for name in ("quantity", "signed_quantity", "ratio", "leg_ratio")
        if name in columns
    ]

    text_parts = [
        f"lower(COALESCE(CAST({alias}.{quote_identifier(name)} AS VARCHAR),''))"
        for name in text_columns
    ]
    text_expression = (
        "concat_ws('|'," + ",".join(text_parts) + ")"
        if text_parts
        else "''"
    )
    numeric_expression = (
        f"TRY_CAST({alias}.{quote_identifier(numeric_columns[0])} AS DOUBLE)"
        if numeric_columns
        else "NULL"
    )
    source_description = ",".join(text_columns + numeric_columns) or "none"

    expression = f"""
        CASE
          WHEN {text_expression} LIKE '%short%'
            OR {text_expression} LIKE '%sell%'
            OR {text_expression} LIKE '%write%'
            OR {numeric_expression}<0
            THEN 'short'
          WHEN {text_expression} LIKE '%long%'
            OR {text_expression} LIKE '%buy%'
            OR {numeric_expression}>0
            THEN 'long'
          ELSE 'unknown'
        END
    """
    return expression, source_description


def classify_target_relation(
    target_date: str,
    earliest_expiration: str,
    latest_expiration: str,
) -> str:
    from datetime import date

    target = date.fromisoformat(target_date)
    earliest = date.fromisoformat(earliest_expiration)
    latest = date.fromisoformat(latest_expiration)
    if target < earliest:
        return "scheduled_before_earliest_expiration"
    if target == earliest:
        return "scheduled_on_earliest_expiration"
    if target < latest:
        return "scheduled_between_expirations"
    if target == latest:
        return "scheduled_on_latest_expiration"
    return "scheduled_after_latest_expiration"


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
    raise FileNotFoundError(f"No ready {filename} satisfied the audit contract.")


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    original_path, original = _latest_ready_summary(
        repo_root,
        "signalforge_all_structure_bulk_outcome_materialization_summary.json",
        lambda value: (
            int((value.get("metrics") or {}).get("materialized_row_count") or 0)
            == EXPECTED_TOTAL_STRUCTURES
            and int((value.get("metrics") or {}).get("source_leg_row_count") or 0)
            == EXPECTED_TOTAL_LEGS
            and int((value.get("metrics") or {}).get(
                "multi_expiration_contract_only_count"
            ) or 0)
            == EXPECTED_MULTI_EXPIRATION_STRUCTURES
            and int((value.get("metrics") or {}).get("control_mismatch_count") or 0)
            == 0
        ),
    )
    revised_path, revised = _latest_ready_summary(
        repo_root,
        "signalforge_all_structure_lifecycle_revised_outcome_materialization_summary.json",
        lambda value: (
            int((value.get("metrics") or {}).get("materialized_row_count") or 0)
            == EXPECTED_TOTAL_STRUCTURES
            and int((value.get("metrics") or {}).get(
                "multi_expiration_contract_only_count"
            ) or 0)
            == EXPECTED_MULTI_EXPIRATION_STRUCTURES
            and int((value.get("state_counts") or {}).get(
                "multi_expiration_contract_only"
            ) or 0)
            == EXPECTED_MULTI_EXPIRATION_STRUCTURES
        ),
    )

    expected_hashes = {
        original_path: EXPECTED_ORIGINAL_SUMMARY_SHA256,
        revised_path: EXPECTED_REVISED_SUMMARY_SHA256,
    }
    for path, expected in expected_hashes.items():
        actual = sha256(path)
        if actual != expected:
            raise ValueError(
                f"Ready input summary changed: {path}\n"
                f"Expected: {expected}\nActual:   {actual}"
            )

    original_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "all_structure_bulk_outcome_materialization.py"
    )
    revised_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "all_structure_lifecycle_revised_outcome_materialization.py"
    )
    parity_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "all_structure_bulk_outcome_parity_preflight.py"
    )
    source_contracts = {
        original_source: EXPECTED_ORIGINAL_SOURCE_SHA256,
        revised_source: EXPECTED_REVISED_SOURCE_SHA256,
        parity_source: EXPECTED_PARITY_SOURCE_SHA256,
    }
    for path, expected in source_contracts.items():
        if not path.is_file():
            raise FileNotFoundError(f"Required installed source is missing: {path}")
        actual = sha256(path)
        if actual != expected:
            raise ValueError(
                f"Installed source changed: {path}\n"
                f"Expected: {expected}\nActual:   {actual}"
            )

    inputs = original.get("inputs") or {}
    structure_cache_root = Path(clean(inputs.get("structure_cache_root")))
    quotes_path = Path(clean(inputs.get("quotes_valid_path")))
    structure_summary_path = Path(clean(inputs.get("structure_summary_path")))

    if not structure_cache_root.is_dir():
        raise FileNotFoundError(f"Structure cache is missing: {structure_cache_root}")
    if not quotes_path.is_file():
        raise FileNotFoundError(f"Validated quote warehouse is missing: {quotes_path}")
    if not structure_summary_path.is_file():
        raise FileNotFoundError(
            f"Structure materialization summary is missing: {structure_summary_path}"
        )
    if clean(inputs.get("quotes_valid_sha256")) != EXPECTED_QUOTES_SHA256:
        raise ValueError("Original summary does not point to the expected quote warehouse.")
    if sha256(quotes_path) != EXPECTED_QUOTES_SHA256:
        raise ValueError("Validated quote warehouse hash changed.")
    if sha256(structure_summary_path) != EXPECTED_STRUCTURE_SUMMARY_SHA256:
        raise ValueError("Structure materialization summary hash changed.")

    return {
        "original_summary_path": original_path,
        "original_summary": original,
        "revised_summary_path": revised_path,
        "revised_summary": revised,
        "original_source_path": original_source,
        "revised_source_path": revised_source,
        "parity_source_path": parity_source,
        "structure_cache_root": structure_cache_root,
        "structure_summary_path": structure_summary_path,
        "quotes_path": quotes_path,
    }


def build_cache_key(inputs: Mapping[str, Any]) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "original_summary_sha256": sha256(inputs["original_summary_path"]),
        "revised_summary_sha256": sha256(inputs["revised_summary_path"]),
        "structure_summary_sha256": sha256(inputs["structure_summary_path"]),
        "quotes_sha256": sha256(inputs["quotes_path"]),
        "standard_forward_days": STANDARD_FORWARD_DAYS,
        "bounded_prior_days": BOUNDED_PRIOR_DAYS,
        "bounded_prior_shortfall_fraction":
            BOUNDED_PRIOR_SHORTFALL_FRACTION,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:24]


def _parquet_glob(root: Path, table: str) -> str:
    return (root / "parquet" / table / "**" / "*.parquet").as_posix()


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
        f"CREATE VIEW structures_all AS SELECT * FROM read_parquet("
        f"{sql_literal(_parquet_glob(inputs['structure_cache_root'], 'structures'))}, "
        "hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE VIEW legs_all AS SELECT * FROM read_parquet("
        f"{sql_literal(_parquet_glob(inputs['structure_cache_root'], 'legs'))}, "
        "hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE VIEW quotes_all AS SELECT * FROM read_parquet("
        f"{sql_literal(inputs['quotes_path'].as_posix())})"
    )
    return connection


def _columns(connection: Any, relation: str) -> set[str]:
    return {clean(row[0]) for row in connection.execute(f"DESCRIBE {relation}").fetchall()}


def _structure_date_expressions(
    structure_columns: set[str],
) -> tuple[str, str, str]:
    target = (
        "CAST(s.target_exit_date AS DATE)"
        if "target_exit_date" in structure_columns
        else (
            "CAST(s.decision_date AS DATE) "
            "+ CAST(s.holding_period_days AS INTEGER)"
        )
    )
    earliest = (
        "CAST(s.earliest_expiration AS DATE)"
        if "earliest_expiration" in structure_columns
        else "g.earliest_expiration"
    )
    latest = (
        "CAST(s.latest_expiration AS DATE)"
        if "latest_expiration" in structure_columns
        else "g.latest_expiration"
    )
    return target, earliest, latest


def _build_scope(connection: Any) -> dict[str, Any]:
    structure_columns = _columns(connection, "structures_all")
    leg_columns = _columns(connection, "legs_all")
    quote_columns = _columns(connection, "quotes_all")

    required_structure_columns = {
        "structure_id",
        "decision_date",
        "symbol",
        "strategy",
        "holding_period_days",
        "selected_leg_count",
        "is_current_control",
    }
    missing_structure_columns = sorted(required_structure_columns - structure_columns)
    required_leg_columns = {"structure_id", "expiration", "strike", "option_symbol"}
    missing_leg_columns = sorted(required_leg_columns - leg_columns)
    required_quote_columns = {
        "option_symbol_norm",
        "contract_key",
        "quote_date",
    }
    missing_quote_columns = sorted(required_quote_columns - quote_columns)
    if missing_structure_columns or missing_leg_columns or missing_quote_columns:
        raise ValueError(
            "Input schema is missing required columns: "
            f"structures={missing_structure_columns}, "
            f"legs={missing_leg_columns}, quotes={missing_quote_columns}"
        )

    right_expression = normalize_right_expression(leg_columns)
    side_expression, side_sources = side_class_expression(leg_columns)

    connection.execute("DROP TABLE IF EXISTS leg_geometry")
    connection.execute(
        """
        CREATE TEMP TABLE leg_geometry AS
        SELECT structure_id,
               MIN(CAST(expiration AS DATE)) AS earliest_expiration,
               MAX(CAST(expiration AS DATE)) AS latest_expiration,
               COUNT(DISTINCT CAST(expiration AS DATE))::INTEGER
                   AS distinct_expiration_count,
               COUNT(*)::INTEGER AS observed_leg_count
          FROM legs_all
         GROUP BY structure_id
        """
    )

    target_expression, earliest_expression, latest_expression = (
        _structure_date_expressions(structure_columns)
    )
    decision_year_expression = (
        "CAST(s.decision_year AS INTEGER)"
        if "decision_year" in structure_columns
        else "YEAR(CAST(s.decision_date AS DATE))"
    )

    connection.execute("DROP TABLE IF EXISTS multi_structures")
    connection.execute(
        f"""
        CREATE TEMP TABLE multi_structures AS
        SELECT s.structure_id,
               COALESCE(CAST(s.source_strategy_candidate_id AS VARCHAR),'')
                   AS source_strategy_candidate_id,
               upper(COALESCE(CAST(s.symbol AS VARCHAR),'')) AS symbol,
               CAST(s.decision_date AS DATE) AS decision_date,
               {decision_year_expression} AS decision_year,
               COALESCE(CAST(s.strategy AS VARCHAR),'') AS strategy,
               CAST(s.holding_period_days AS INTEGER) AS holding_period_days,
               CAST(s.selected_leg_count AS INTEGER) AS selected_leg_count,
               CAST(s.is_current_control AS BOOLEAN) AS is_current_control,
               {target_expression} AS scheduled_target_exit_date,
               {earliest_expression} AS earliest_expiration,
               {latest_expression} AS latest_expiration,
               g.distinct_expiration_count,
               g.observed_leg_count,
               DATE_DIFF(
                   'day',
                   {earliest_expression},
                   {latest_expression}
               )::INTEGER AS expiration_span_days,
               DATE_DIFF(
                   'day',
                   CAST(s.decision_date AS DATE),
                   {earliest_expression}
               )::INTEGER AS decision_to_earliest_expiration_days,
               CASE
                 WHEN {target_expression}<{earliest_expression}
                   THEN 'scheduled_before_earliest_expiration'
                 WHEN {target_expression}={earliest_expression}
                   THEN 'scheduled_on_earliest_expiration'
                 WHEN {target_expression}<{latest_expression}
                   THEN 'scheduled_between_expirations'
                 WHEN {target_expression}={latest_expression}
                   THEN 'scheduled_on_latest_expiration'
                 ELSE 'scheduled_after_latest_expiration'
               END AS scheduled_target_relation
          FROM structures_all s
          JOIN leg_geometry g USING (structure_id)
         WHERE g.distinct_expiration_count>=2
        """
    )

    connection.execute("DROP TABLE IF EXISTS multi_legs")
    connection.execute(
        f"""
        CREATE TEMP TABLE multi_legs AS
        WITH normalized AS (
            SELECT l.structure_id,
                   ROW_NUMBER() OVER (
                       PARTITION BY l.structure_id
                       ORDER BY
                         CAST(l.expiration AS DATE),
                         CAST(l.strike AS DOUBLE),
                         upper(COALESCE(CAST(l.option_symbol AS VARCHAR),'')),
                         {right_expression}
                   )::INTEGER AS leg_ordinal,
                   upper(
                       regexp_replace(
                           COALESCE(CAST(l.option_symbol AS VARCHAR),''),
                           '\\s+','','g'
                       )
                   ) AS option_symbol_norm,
                   CAST(l.expiration AS DATE) AS expiration,
                   CAST(l.strike AS DOUBLE) AS strike_numeric,
                   {right_expression} AS option_right_norm,
                   {side_expression} AS position_side_class
              FROM legs_all l
              JOIN multi_structures s USING (structure_id)
        ), keyed AS (
            SELECT *,
                   regexp_replace(
                       regexp_replace(printf('%.8f',strike_numeric),'0+$',''),
                       '\\.$',''
                   ) AS strike_norm
              FROM normalized
        )
        SELECT l.*,
               concat(
                   s.symbol,'|',
                   strftime(l.expiration,'%Y-%m-%d'),'|',
                   CASE WHEN l.strike_norm='' THEN '0' ELSE l.strike_norm END,'|',
                   l.option_right_norm
               ) AS contract_key,
               CASE WHEN l.expiration=s.earliest_expiration THEN 1 ELSE 0 END
                   AS is_earliest_expiration_leg
          FROM keyed l
          JOIN multi_structures s USING (structure_id)
        """
    )

    return {
        "structure_columns": sorted(structure_columns),
        "leg_columns": sorted(leg_columns),
        "quote_columns": sorted(quote_columns),
        "position_side_source_columns": side_sources,
    }


def _build_quote_recoverability(connection: Any) -> None:
    connection.execute("DROP TABLE IF EXISTS quote_symbol_identities")
    connection.execute(
        """
        CREATE TEMP TABLE quote_symbol_identities AS
        SELECT option_symbol_norm,
               MIN(quote_date) AS first_quote_date,
               MAX(quote_date) AS last_quote_date,
               COUNT(*)::BIGINT AS quote_row_count
          FROM quotes_all
         WHERE COALESCE(option_symbol_norm,'')<>''
         GROUP BY 1
        """
    )
    connection.execute("DROP TABLE IF EXISTS quote_contract_identities")
    connection.execute(
        """
        CREATE TEMP TABLE quote_contract_identities AS
        SELECT contract_key,
               MIN(quote_date) AS first_quote_date,
               MAX(quote_date) AS last_quote_date,
               COUNT(*)::BIGINT AS quote_row_count
          FROM quotes_all
         WHERE COALESCE(contract_key,'')<>''
         GROUP BY 1
        """
    )

    connection.execute("DROP TABLE IF EXISTS resolved_multi_legs")
    connection.execute(
        """
        CREATE TEMP TABLE resolved_multi_legs AS
        SELECT l.*,
               CASE
                 WHEN qs.option_symbol_norm IS NOT NULL THEN 'option_symbol'
                 WHEN qc.contract_key IS NOT NULL THEN 'contract_key'
                 ELSE 'unresolved'
               END AS quote_identity_mode
          FROM multi_legs l
          LEFT JOIN quote_symbol_identities qs
            ON l.option_symbol_norm<>'' AND
               l.option_symbol_norm=qs.option_symbol_norm
          LEFT JOIN quote_contract_identities qc
            ON l.contract_key<>'' AND l.contract_key=qc.contract_key
        """
    )

    connection.execute("DROP TABLE IF EXISTS leg_quote_dates_pre_earliest")
    connection.execute(
        """
        CREATE TEMP TABLE leg_quote_dates_pre_earliest AS
        SELECT l.structure_id,l.leg_ordinal,CAST(q.quote_date AS DATE) AS quote_date
          FROM resolved_multi_legs l
          JOIN multi_structures s USING (structure_id)
          JOIN quotes_all q
            ON l.quote_identity_mode='option_symbol'
           AND q.option_symbol_norm=l.option_symbol_norm
         WHERE CAST(q.quote_date AS DATE)>=s.decision_date
           AND CAST(q.quote_date AS DATE)<s.earliest_expiration
        UNION ALL
        SELECT l.structure_id,l.leg_ordinal,CAST(q.quote_date AS DATE) AS quote_date
          FROM resolved_multi_legs l
          JOIN multi_structures s USING (structure_id)
          JOIN quotes_all q
            ON l.quote_identity_mode='contract_key'
           AND q.contract_key=l.contract_key
         WHERE CAST(q.quote_date AS DATE)>=s.decision_date
           AND CAST(q.quote_date AS DATE)<s.earliest_expiration
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE leg_quote_dates_pre_earliest_dedup AS
        SELECT DISTINCT structure_id,leg_ordinal,quote_date
          FROM leg_quote_dates_pre_earliest
        """
    )
    connection.execute("DROP TABLE leg_quote_dates_pre_earliest")
    connection.execute(
        """
        ALTER TABLE leg_quote_dates_pre_earliest_dedup
        RENAME TO leg_quote_dates_pre_earliest
        """
    )

    connection.execute("DROP TABLE IF EXISTS leg_pre_expiration_coverage")
    connection.execute(
        """
        CREATE TEMP TABLE leg_pre_expiration_coverage AS
        SELECT l.structure_id,
               COUNT(*)::INTEGER AS selected_leg_count,
               SUM(CASE WHEN l.quote_identity_mode='unresolved'
                        THEN 1 ELSE 0 END)::INTEGER AS unresolved_identity_leg_count,
               SUM(CASE WHEN q.leg_ordinal IS NOT NULL
                        THEN 1 ELSE 0 END)::INTEGER
                   AS legs_with_pre_expiration_quote,
               SUM(CASE WHEN l.quote_identity_mode='option_symbol'
                        THEN 1 ELSE 0 END)::INTEGER AS option_symbol_identity_leg_count,
               SUM(CASE WHEN l.quote_identity_mode='contract_key'
                        THEN 1 ELSE 0 END)::INTEGER AS contract_key_identity_leg_count
          FROM resolved_multi_legs l
          LEFT JOIN (
              SELECT DISTINCT structure_id,leg_ordinal
                FROM leg_quote_dates_pre_earliest
          ) q USING (structure_id,leg_ordinal)
         GROUP BY l.structure_id
        """
    )

    connection.execute("DROP TABLE IF EXISTS common_pre_expiration_dates")
    connection.execute(
        """
        CREATE TEMP TABLE common_pre_expiration_dates AS
        SELECT q.structure_id,q.quote_date
          FROM leg_quote_dates_pre_earliest q
          JOIN multi_structures s USING (structure_id)
         GROUP BY q.structure_id,q.quote_date,s.selected_leg_count
        HAVING COUNT(DISTINCT q.leg_ordinal)=s.selected_leg_count
        """
    )

    connection.execute("DROP TABLE IF EXISTS common_date_summary")
    connection.execute(
        """
        CREATE TEMP TABLE common_date_summary AS
        SELECT s.structure_id,
               COUNT(c.quote_date)::BIGINT AS common_pre_expiration_date_count,
               MIN(c.quote_date) AS first_common_pre_expiration_date,
               MAX(c.quote_date) AS last_common_pre_expiration_date,
               MIN(c.quote_date) FILTER (
                   WHERE c.quote_date>=s.scheduled_target_exit_date
               ) AS first_common_on_or_after_target,
               MAX(c.quote_date) FILTER (
                   WHERE c.quote_date<s.scheduled_target_exit_date
               ) AS last_common_before_target,
               MAX(
                   CASE WHEN c.quote_date=s.scheduled_target_exit_date
                        THEN 1 ELSE 0 END
               )::INTEGER AS exact_target_common_date_flag
          FROM multi_structures s
          LEFT JOIN common_pre_expiration_dates c USING (structure_id)
         GROUP BY s.structure_id
        """
    )

    connection.execute("DROP TABLE IF EXISTS near_expiration_side_summary")
    connection.execute(
        """
        CREATE TEMP TABLE near_expiration_side_summary AS
        SELECT structure_id,
               SUM(CASE WHEN is_earliest_expiration_leg=1
                              AND position_side_class='short'
                        THEN 1 ELSE 0 END)::INTEGER
                   AS earliest_expiration_short_leg_count,
               SUM(CASE WHEN is_earliest_expiration_leg=1
                              AND position_side_class='long'
                        THEN 1 ELSE 0 END)::INTEGER
                   AS earliest_expiration_long_leg_count,
               SUM(CASE WHEN is_earliest_expiration_leg=1
                              AND position_side_class='unknown'
                        THEN 1 ELSE 0 END)::INTEGER
                   AS earliest_expiration_unknown_side_leg_count,
               SUM(CASE WHEN is_earliest_expiration_leg=1
                        THEN 1 ELSE 0 END)::INTEGER
                   AS earliest_expiration_leg_count,
               SUM(CASE WHEN is_earliest_expiration_leg=0
                        THEN 1 ELSE 0 END)::INTEGER
                   AS residual_later_expiration_leg_count
          FROM resolved_multi_legs
         GROUP BY structure_id
        """
    )


def _build_audit_rows(connection: Any) -> None:
    connection.execute("DROP TABLE IF EXISTS multi_expiration_audit_rows")
    connection.execute(
        f"""
        CREATE TEMP TABLE multi_expiration_audit_rows AS
        WITH enriched AS (
            SELECT s.*,
                   p.unresolved_identity_leg_count,
                   p.legs_with_pre_expiration_quote,
                   p.option_symbol_identity_leg_count,
                   p.contract_key_identity_leg_count,
                   c.common_pre_expiration_date_count,
                   c.first_common_pre_expiration_date,
                   c.last_common_pre_expiration_date,
                   c.first_common_on_or_after_target,
                   c.last_common_before_target,
                   c.exact_target_common_date_flag,
                   n.earliest_expiration_short_leg_count,
                   n.earliest_expiration_long_leg_count,
                   n.earliest_expiration_unknown_side_leg_count,
                   n.earliest_expiration_leg_count,
                   n.residual_later_expiration_leg_count,
                   CASE
                     WHEN c.first_common_on_or_after_target IS NOT NULL
                       THEN DATE_DIFF(
                           'day',
                           s.scheduled_target_exit_date,
                           c.first_common_on_or_after_target
                       )
                     ELSE NULL
                   END::INTEGER AS forward_days_to_common_close,
                   CASE
                     WHEN c.last_common_before_target IS NOT NULL
                       THEN DATE_DIFF(
                           'day',
                           c.last_common_before_target,
                           s.scheduled_target_exit_date
                       )
                     ELSE NULL
                   END::INTEGER AS prior_days_to_common_close,
                   CASE
                     WHEN c.last_common_before_target IS NOT NULL
                      AND s.holding_period_days>0
                       THEN DATE_DIFF(
                           'day',
                           c.last_common_before_target,
                           s.scheduled_target_exit_date
                       )*1.0/s.holding_period_days
                     ELSE NULL
                   END AS prior_holding_period_shortfall_fraction
              FROM multi_structures s
              JOIN leg_pre_expiration_coverage p USING (structure_id)
              JOIN common_date_summary c USING (structure_id)
              JOIN near_expiration_side_summary n USING (structure_id)
        )
        SELECT *,
               CASE
                 WHEN scheduled_target_relation<>
                        'scheduled_before_earliest_expiration'
                   THEN 'requires_expiration_event_lifecycle'
                 WHEN exact_target_common_date_flag=1
                   THEN 'coordinated_close_exact_target'
                 WHEN forward_days_to_common_close BETWEEN 1 AND 5
                   THEN 'coordinated_close_forward_1_5_days'
                 WHEN forward_days_to_common_close BETWEEN 6 AND {STANDARD_FORWARD_DAYS}
                   THEN 'coordinated_close_forward_6_10_days'
                 WHEN prior_days_to_common_close BETWEEN 1 AND {BOUNDED_PRIOR_DAYS}
                  AND prior_holding_period_shortfall_fraction
                        <= {BOUNDED_PRIOR_SHORTFALL_FRACTION}
                   THEN 'coordinated_close_prior_c05_s2000_candidate'
                 WHEN forward_days_to_common_close>{STANDARD_FORWARD_DAYS}
                   THEN 'common_close_after_standard_forward_window'
                 WHEN last_common_before_target IS NOT NULL
                   THEN 'other_prior_common_close_available'
                 WHEN legs_with_pre_expiration_quote=selected_leg_count
                   THEN 'asynchronous_pre_expiration_quotes_no_common_date'
                 ELSE 'one_or_more_legs_missing_pre_expiration_quote'
               END AS recoverability_class,
               CASE
                 WHEN scheduled_target_relation=
                        'scheduled_before_earliest_expiration'
                  AND (
                       exact_target_common_date_flag=1
                       OR forward_days_to_common_close
                            BETWEEN 1 AND {STANDARD_FORWARD_DAYS}
                  )
                   THEN 1 ELSE 0
               END::INTEGER AS standard_coordinated_close_recoverable_flag,
               CASE
                 WHEN scheduled_target_relation=
                        'scheduled_before_earliest_expiration'
                  AND prior_days_to_common_close BETWEEN 1 AND {BOUNDED_PRIOR_DAYS}
                  AND prior_holding_period_shortfall_fraction
                        <= {BOUNDED_PRIOR_SHORTFALL_FRACTION}
                   THEN 1 ELSE 0
               END::INTEGER AS bounded_prior_close_candidate_flag,
               CASE
                 WHEN scheduled_target_relation<>
                        'scheduled_before_earliest_expiration'
                  AND earliest_expiration_short_leg_count>0
                   THEN 'short_leg_assignment_settlement_and_residual_leg_policy'
                 WHEN scheduled_target_relation<>
                        'scheduled_before_earliest_expiration'
                  AND earliest_expiration_long_leg_count>0
                   THEN 'long_leg_expiration_exercise_and_residual_leg_policy'
                 WHEN scheduled_target_relation<>
                        'scheduled_before_earliest_expiration'
                   THEN 'expiration_side_unknown_and_residual_leg_policy'
                 WHEN exact_target_common_date_flag=1
                   OR forward_days_to_common_close
                        BETWEEN 1 AND {STANDARD_FORWARD_DAYS}
                   THEN 'coordinated_close_before_first_expiration_candidate'
                 WHEN prior_days_to_common_close BETWEEN 1 AND {BOUNDED_PRIOR_DAYS}
                  AND prior_holding_period_shortfall_fraction
                        <= {BOUNDED_PRIOR_SHORTFALL_FRACTION}
                   THEN 'bounded_prior_close_policy_candidate'
                 ELSE 'pre_expiration_quote_recovery_or_policy_required'
               END AS lifecycle_requirement_class
          FROM enriched
        """
    )


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _write_audit_partitions(
    *,
    connection: Any,
    cache_root: Path,
) -> tuple[str, list[dict[str, Any]]]:
    rows: list[dict[str, Any]] = []
    years = connection.execute(
        """
        SELECT decision_year,COUNT(*)::BIGINT
          FROM multi_expiration_audit_rows
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()

    for year, expected_count in years:
        destination = (
            cache_root
            / "parquet"
            / "audit_rows"
            / f"decision_year={int(year)}"
            / "part-00000.parquet"
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name("part-00000.tmp.parquet")
        if temporary.exists():
            temporary.unlink()
        started = time.monotonic()
        connection.execute(
            f"""
            COPY (
                SELECT * EXCLUDE(decision_year)
                  FROM multi_expiration_audit_rows
                 WHERE decision_year={int(year)}
                 ORDER BY structure_id
            ) TO {sql_literal(temporary.as_posix())}
            (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)
            """
        )
        os.replace(temporary, destination)
        rows.append(
            {
                "decision_year": int(year),
                "row_count": int(expected_count),
                "bytes": destination.stat().st_size,
                "sha256": sha256(destination),
                "runtime_seconds": time.monotonic() - started,
                "relative_path": str(destination.relative_to(cache_root)),
            }
        )
    glob = (
        cache_root
        / "parquet"
        / "audit_rows"
        / "decision_year=*"
        / "*.parquet"
    ).as_posix()
    return glob, rows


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
    cache_key = build_cache_key(inputs)
    cache_root = (
        repo_root
        / "artifacts"
        / "multi_expiration_lifecycle_recoverability_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)

    connection = _open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )

    print(f"[cache] key={cache_key} root={cache_root}", flush=True)
    print("[scope] materializing multi-expiration structure and leg geometry", flush=True)
    schema_contract = _build_scope(connection)

    scope_counts = connection.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM structures_all)::BIGINT,
          (SELECT COUNT(*) FROM legs_all)::BIGINT,
          (SELECT COUNT(*) FROM multi_structures)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id) FROM multi_structures)::BIGINT,
          (SELECT COUNT(*) FROM multi_legs)::BIGINT,
          (SELECT SUM(selected_leg_count) FROM multi_structures)::BIGINT,
          (SELECT COUNT(*) FROM multi_structures
            WHERE distinct_expiration_count<2
               OR earliest_expiration>=latest_expiration)::BIGINT,
          (SELECT COUNT(*) FROM multi_structures
            WHERE observed_leg_count<>selected_leg_count)::BIGINT
        """
    ).fetchone()

    print("[quotes] resolving identities and pre-first-expiration common dates", flush=True)
    _build_quote_recoverability(connection)
    print("[classify] assigning recoverability and lifecycle requirement classes", flush=True)
    _build_audit_rows(connection)

    audit_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(standard_coordinated_close_recoverable_flag)::BIGINT,
               SUM(
                   CASE WHEN standard_coordinated_close_recoverable_flag=0
                              AND bounded_prior_close_candidate_flag=1
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN scheduled_target_relation<>
                                  'scheduled_before_earliest_expiration'
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN unresolved_identity_leg_count>0
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN distinct_expiration_count<2
                              OR earliest_expiration>=latest_expiration
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN observed_leg_count<>selected_leg_count
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN standard_coordinated_close_recoverable_flag=1
                              AND scheduled_target_relation<>
                                  'scheduled_before_earliest_expiration'
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN bounded_prior_close_candidate_flag=1
                              AND scheduled_target_relation<>
                                  'scheduled_before_earliest_expiration'
                        THEN 1 ELSE 0 END
               )::BIGINT
          FROM multi_expiration_audit_rows
        """
    ).fetchone()

    target_relation_rows = _query_dicts(
        connection,
        """
        SELECT scheduled_target_relation,
               COUNT(*)::BIGINT AS structure_count,
               COUNT(*)*1.0/
                   (SELECT COUNT(*) FROM multi_expiration_audit_rows)
                   AS fraction_of_multi_expiration,
               AVG(decision_to_earliest_expiration_days)
                   AS average_days_to_earliest_expiration,
               MEDIAN(decision_to_earliest_expiration_days)
                   AS median_days_to_earliest_expiration,
               AVG(expiration_span_days) AS average_expiration_span_days,
               MEDIAN(expiration_span_days) AS median_expiration_span_days
          FROM multi_expiration_audit_rows
         GROUP BY 1
         ORDER BY 1
        """,
    )
    recoverability_rows = _query_dicts(
        connection,
        """
        SELECT recoverability_class,
               COUNT(*)::BIGINT AS structure_count,
               COUNT(*)*1.0/
                   (SELECT COUNT(*) FROM multi_expiration_audit_rows)
                   AS fraction_of_multi_expiration,
               SUM(CASE WHEN is_current_control THEN 1 ELSE 0 END)::BIGINT
                   AS current_control_count,
               SUM(CASE WHEN NOT is_current_control THEN 1 ELSE 0 END)::BIGINT
                   AS expanded_alternative_count,
               MEDIAN(forward_days_to_common_close)
                   AS median_forward_days_to_common_close,
               MEDIAN(prior_days_to_common_close)
                   AS median_prior_days_to_common_close
          FROM multi_expiration_audit_rows
         GROUP BY 1
         ORDER BY structure_count DESC,1
        """,
    )
    lifecycle_rows = _query_dicts(
        connection,
        """
        SELECT lifecycle_requirement_class,
               COUNT(*)::BIGINT AS structure_count,
               COUNT(*)*1.0/
                   (SELECT COUNT(*) FROM multi_expiration_audit_rows)
                   AS fraction_of_multi_expiration,
               SUM(earliest_expiration_short_leg_count)::BIGINT
                   AS earliest_expiration_short_leg_count,
               SUM(earliest_expiration_long_leg_count)::BIGINT
                   AS earliest_expiration_long_leg_count,
               SUM(earliest_expiration_unknown_side_leg_count)::BIGINT
                   AS earliest_expiration_unknown_side_leg_count
          FROM multi_expiration_audit_rows
         GROUP BY 1
         ORDER BY structure_count DESC,1
        """,
    )
    strategy_rows = _query_dicts(
        connection,
        """
        SELECT strategy,holding_period_days,
               COUNT(*)::BIGINT AS structure_count,
               SUM(
                   CASE WHEN scheduled_target_relation=
                                  'scheduled_before_earliest_expiration'
                        THEN 1 ELSE 0 END
               )::BIGINT AS scheduled_before_earliest_count,
               SUM(standard_coordinated_close_recoverable_flag)::BIGINT
                   AS standard_coordinated_close_recoverable_count,
               SUM(
                   CASE WHEN standard_coordinated_close_recoverable_flag=0
                              AND bounded_prior_close_candidate_flag=1
                        THEN 1 ELSE 0 END
               )::BIGINT AS bounded_prior_incremental_candidate_count,
               SUM(
                   CASE WHEN scheduled_target_relation<>
                                  'scheduled_before_earliest_expiration'
                        THEN 1 ELSE 0 END
               )::BIGINT AS expiration_event_lifecycle_required_count,
               SUM(
                   CASE WHEN earliest_expiration_short_leg_count>0
                        THEN 1 ELSE 0 END
               )::BIGINT AS structures_with_short_near_leg_count,
               SUM(
                   CASE WHEN earliest_expiration_long_leg_count>0
                        THEN 1 ELSE 0 END
               )::BIGINT AS structures_with_long_near_leg_count,
               MEDIAN(expiration_span_days) AS median_expiration_span_days
          FROM multi_expiration_audit_rows
         GROUP BY 1,2
         ORDER BY structure_count DESC,1,2
        """,
    )
    geometry_rows = _query_dicts(
        connection,
        """
        SELECT selected_leg_count,distinct_expiration_count,
               CASE
                 WHEN expiration_span_days<=7 THEN '00_le_7_days'
                 WHEN expiration_span_days<=14 THEN '01_8_14_days'
                 WHEN expiration_span_days<=30 THEN '02_15_30_days'
                 WHEN expiration_span_days<=60 THEN '03_31_60_days'
                 WHEN expiration_span_days<=90 THEN '04_61_90_days'
                 ELSE '05_gt_90_days'
               END AS expiration_span_bucket,
               COUNT(*)::BIGINT AS structure_count,
               SUM(standard_coordinated_close_recoverable_flag)::BIGINT
                   AS standard_coordinated_close_recoverable_count,
               SUM(
                   CASE WHEN scheduled_target_relation<>
                                  'scheduled_before_earliest_expiration'
                        THEN 1 ELSE 0 END
               )::BIGINT AS expiration_event_lifecycle_required_count
          FROM multi_expiration_audit_rows
         GROUP BY 1,2,3
         ORDER BY 1,2,3
        """,
    )
    year_rows = _query_dicts(
        connection,
        """
        SELECT decision_year,
               COUNT(*)::BIGINT AS structure_count,
               SUM(standard_coordinated_close_recoverable_flag)::BIGINT
                   AS standard_coordinated_close_recoverable_count,
               SUM(
                   CASE WHEN standard_coordinated_close_recoverable_flag=0
                              AND bounded_prior_close_candidate_flag=1
                        THEN 1 ELSE 0 END
               )::BIGINT AS bounded_prior_incremental_candidate_count,
               SUM(
                   CASE WHEN scheduled_target_relation<>
                                  'scheduled_before_earliest_expiration'
                        THEN 1 ELSE 0 END
               )::BIGINT AS expiration_event_lifecycle_required_count,
               SUM(
                   CASE WHEN legs_with_pre_expiration_quote=selected_leg_count
                        THEN 1 ELSE 0 END
               )::BIGINT AS all_legs_individually_covered_count,
               SUM(
                   CASE WHEN common_pre_expiration_date_count>0
                        THEN 1 ELSE 0 END
               )::BIGINT AS any_common_pre_expiration_date_count
          FROM multi_expiration_audit_rows
         GROUP BY 1
         ORDER BY 1
        """,
    )
    candidate_type_rows = _query_dicts(
        connection,
        """
        SELECT CASE WHEN is_current_control THEN 'current_control'
                    ELSE 'expanded_alternative' END AS candidate_type,
               COUNT(*)::BIGINT AS structure_count,
               SUM(standard_coordinated_close_recoverable_flag)::BIGINT
                   AS standard_coordinated_close_recoverable_count,
               SUM(
                   CASE WHEN standard_coordinated_close_recoverable_flag=0
                              AND bounded_prior_close_candidate_flag=1
                        THEN 1 ELSE 0 END
               )::BIGINT AS bounded_prior_incremental_candidate_count,
               SUM(
                   CASE WHEN scheduled_target_relation<>
                                  'scheduled_before_earliest_expiration'
                        THEN 1 ELSE 0 END
               )::BIGINT AS expiration_event_lifecycle_required_count,
               SUM(
                   CASE WHEN common_pre_expiration_date_count=0
                              AND legs_with_pre_expiration_quote=selected_leg_count
                        THEN 1 ELSE 0 END
               )::BIGINT AS asynchronous_no_common_date_count
          FROM multi_expiration_audit_rows
         GROUP BY 1
         ORDER BY 1
        """,
    )
    side_rows = _query_dicts(
        connection,
        """
        SELECT
          CASE
            WHEN earliest_expiration_short_leg_count>0
             AND earliest_expiration_long_leg_count>0
              THEN 'mixed_long_and_short_near_expiration'
            WHEN earliest_expiration_short_leg_count>0
              THEN 'short_near_expiration'
            WHEN earliest_expiration_long_leg_count>0
              THEN 'long_near_expiration'
            ELSE 'unknown_near_expiration_side'
          END AS earliest_expiration_position_profile,
          COUNT(*)::BIGINT AS structure_count,
          SUM(
              CASE WHEN scheduled_target_relation<>
                             'scheduled_before_earliest_expiration'
                   THEN 1 ELSE 0 END
          )::BIGINT AS expiration_event_lifecycle_required_count,
          SUM(earliest_expiration_leg_count)::BIGINT
              AS earliest_expiration_leg_count,
          SUM(residual_later_expiration_leg_count)::BIGINT
              AS residual_later_expiration_leg_count
          FROM multi_expiration_audit_rows
         GROUP BY 1
         ORDER BY structure_count DESC,1
        """,
    )

    report_paths = {
        "target_relation":
            output_dir / "signalforge_multi_expiration_target_relation.csv",
        "recoverability":
            output_dir / "signalforge_multi_expiration_recoverability_class.csv",
        "lifecycle_requirement":
            output_dir / "signalforge_multi_expiration_lifecycle_requirement.csv",
        "strategy_horizon":
            output_dir / "signalforge_multi_expiration_by_strategy_horizon.csv",
        "geometry":
            output_dir / "signalforge_multi_expiration_geometry.csv",
        "year":
            output_dir / "signalforge_multi_expiration_by_year.csv",
        "candidate_type":
            output_dir / "signalforge_multi_expiration_candidate_type_audit.csv",
        "near_expiration_side":
            output_dir / "signalforge_multi_expiration_near_expiration_side.csv",
    }
    write_csv(report_paths["target_relation"], target_relation_rows)
    write_csv(report_paths["recoverability"], recoverability_rows)
    write_csv(report_paths["lifecycle_requirement"], lifecycle_rows)
    write_csv(report_paths["strategy_horizon"], strategy_rows)
    write_csv(report_paths["geometry"], geometry_rows)
    write_csv(report_paths["year"], year_rows)
    write_csv(report_paths["candidate_type"], candidate_type_rows)
    write_csv(report_paths["near_expiration_side"], side_rows)

    audit_glob, partition_rows = _write_audit_partitions(
        connection=connection,
        cache_root=cache_root,
    )
    partition_manifest_path = (
        output_dir / "signalforge_multi_expiration_audit_partition_manifest.csv"
    )
    write_csv(partition_manifest_path, partition_rows)

    relation_total = sum(int(row["structure_count"]) for row in target_relation_rows)
    recoverability_total = sum(
        int(row["structure_count"]) for row in recoverability_rows
    )
    lifecycle_total = sum(int(row["structure_count"]) for row in lifecycle_rows)

    checks = {
        "source_structure_rows_exact": int(scope_counts[0])
        == EXPECTED_TOTAL_STRUCTURES,
        "source_leg_rows_exact": int(scope_counts[1]) == EXPECTED_TOTAL_LEGS,
        "multi_expiration_rows_exact": int(scope_counts[2])
        == EXPECTED_MULTI_EXPIRATION_STRUCTURES,
        "multi_expiration_ids_unique": int(scope_counts[3])
        == EXPECTED_MULTI_EXPIRATION_STRUCTURES,
        "multi_expiration_leg_rows_match_selected_counts":
            int(scope_counts[4]) == int(scope_counts[5]),
        "expiration_geometry_valid": int(scope_counts[6] or 0) == 0,
        "source_structure_leg_counts_exact": int(scope_counts[7] or 0) == 0,
        "audit_rows_exact": int(audit_counts[0])
        == EXPECTED_MULTI_EXPIRATION_STRUCTURES,
        "audit_ids_unique": int(audit_counts[1])
        == EXPECTED_MULTI_EXPIRATION_STRUCTURES,
        "quote_identities_resolved": int(audit_counts[5] or 0) == 0,
        "audit_expiration_geometry_valid": int(audit_counts[6] or 0) == 0,
        "audit_structure_leg_counts_exact": int(audit_counts[7] or 0) == 0,
        "standard_close_only_before_first_expiration":
            int(audit_counts[8] or 0) == 0,
        "bounded_prior_only_before_first_expiration":
            int(audit_counts[9] or 0) == 0,
        "target_relation_classes_reconcile":
            relation_total == EXPECTED_MULTI_EXPIRATION_STRUCTURES,
        "recoverability_classes_reconcile":
            recoverability_total == EXPECTED_MULTI_EXPIRATION_STRUCTURES,
        "lifecycle_requirement_classes_reconcile":
            lifecycle_total == EXPECTED_MULTI_EXPIRATION_STRUCTURES,
        "partition_rows_exact": sum(
            int(row["row_count"]) for row in partition_rows
        )
        == EXPECTED_MULTI_EXPIRATION_STRUCTURES,
        "canonical_mutation_not_performed": True,
        "outcome_materialization_not_performed": True,
        "expectancy_not_trained": True,
        "promotion_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    standard_recoverable = int(audit_counts[2] or 0)
    bounded_prior_incremental = int(audit_counts[3] or 0)
    expiration_event_required = int(audit_counts[4] or 0)
    simple_candidate_total = standard_recoverable + bounded_prior_incremental

    success_path = cache_root / "_SUCCESS.json"
    summary_path = (
        output_dir
        / "signalforge_multi_expiration_lifecycle_recoverability_audit_summary.json"
    )
    summary = {
        "adapter_type":
            "multi_expiration_lifecycle_recoverability_audit_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "contract": "multi_expiration_lifecycle_recoverability_audit",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "original_summary_path": str(inputs["original_summary_path"]),
            "original_summary_sha256": sha256(inputs["original_summary_path"]),
            "revised_summary_path": str(inputs["revised_summary_path"]),
            "revised_summary_sha256": sha256(inputs["revised_summary_path"]),
            "structure_summary_path": str(inputs["structure_summary_path"]),
            "structure_summary_sha256": sha256(inputs["structure_summary_path"]),
            "structure_cache_root": str(inputs["structure_cache_root"]),
            "quotes_path": str(inputs["quotes_path"]),
            "quotes_sha256": sha256(inputs["quotes_path"]),
            "original_source_sha256": sha256(inputs["original_source_path"]),
            "revised_source_sha256": sha256(inputs["revised_source_path"]),
            "parity_source_sha256": sha256(inputs["parity_source_path"]),
        },
        "audit_contract": {
            "multi_expiration_definition":
                "at_least_two_distinct_leg_expiration_dates",
            "scheduled_target_definition":
                "decision_date_plus_holding_period_days",
            "simple_coordinated_close_requires_target_before_earliest_expiration":
                True,
            "common_quote_date_requires_all_legs_on_one_date": True,
            "pre_expiration_quote_window_is_strict":
                "decision_date_through_day_before_earliest_expiration",
            "standard_forward_window_days": STANDARD_FORWARD_DAYS,
            "bounded_prior_candidate_days": BOUNDED_PRIOR_DAYS,
            "bounded_prior_candidate_maximum_shortfall_fraction":
                BOUNDED_PRIOR_SHORTFALL_FRACTION,
            "bounded_prior_policy_promoted": False,
            "expiration_event_policy_assumed": False,
            "assignment_or_exercise_policy_assumed": False,
            "roll_policy_assumed": False,
            "residual_leg_policy_assumed": False,
        },
        "schema_contract": schema_contract,
        "metrics": {
            "multi_expiration_structure_count": int(audit_counts[0]),
            "multi_expiration_unique_structure_id_count": int(audit_counts[1]),
            "multi_expiration_leg_row_count": int(scope_counts[4]),
            "standard_coordinated_close_recoverable_count":
                standard_recoverable,
            "bounded_prior_incremental_candidate_count":
                bounded_prior_incremental,
            "simple_coordinated_close_candidate_count":
                simple_candidate_total,
            "simple_coordinated_close_candidate_fraction":
                simple_candidate_total / EXPECTED_MULTI_EXPIRATION_STRUCTURES,
            "expiration_event_lifecycle_required_count":
                expiration_event_required,
            "expiration_event_lifecycle_required_fraction":
                expiration_event_required / EXPECTED_MULTI_EXPIRATION_STRUCTURES,
            "structures_with_unresolved_quote_identity_count":
                int(audit_counts[5] or 0),
            "partition_count": len(partition_rows),
        },
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
            "audit_parquet_glob": audit_glob,
            "success_path": str(success_path),
        },
        "paths": {
            **{name: str(path) for name, path in report_paths.items()},
            "partition_manifest": str(partition_manifest_path),
            "summary": str(summary_path),
        },
        "assessment": {
            "audit_complete": not blockers,
            "simple_coordinated_close_economic_preflight_authorized":
                not blockers and simple_candidate_total > 0,
            "expiration_event_engine_implementation_authorized": False,
            "multi_expiration_outcome_materialization_authorized": False,
            "expectancy_rebuild_authorized": False,
            "interpretation": (
                "The audit separates multi-expiration candidates that can be "
                "evaluated by a coordinated all-leg close before the first "
                "expiration from candidates that cross an expiration event and "
                "therefore require strategy-native assignment, exercise, residual-"
                "leg, roll, risk-capital and transaction-cost rules."
            ),
        },
        "recommended_next_action": (
            "use the audit cache to build an economic parity preflight for the "
            "simple coordinated-close subset, while separately locking strategy-"
            "native first-expiration lifecycle requirements for the remaining "
            "structures. Do not rematerialize multi-expiration outcomes or rebuild "
            "expectancy until both branches are validated."
            if not blockers
            else "resolve audit blockers before implementing a multi-expiration lifecycle engine."
        ),
        "canonical_mutation_policy": "none",
        "audit_performed": True,
        "outcome_materialization_performed": False,
        "expectancy_trained": False,
        "training_authorized": False,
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
                    "signalforge_multi_expiration_lifecycle_recoverability_audit_success",
                "schema_version": SCHEMA_VERSION,
                "cache_key": cache_key,
                "completed_utc": utc_stamp(),
                "multi_expiration_structure_count": int(audit_counts[0]),
                "simple_coordinated_close_candidate_count":
                    simple_candidate_total,
                "expiration_event_lifecycle_required_count":
                    expiration_event_required,
                "summary_path": str(summary_path),
                "canonical_mutation_policy": "none",
                "outcome_materialization_performed": False,
                "expectancy_trained": False,
                "promotion_performed": False,
                "commit_performed": False,
            },
        )

    connection.close()

    print("", flush=True)
    print("--- multi-expiration lifecycle recoverability audit compact ---", flush=True)
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(
        f"multi_expiration_structure_count: {int(audit_counts[0]):,}",
        flush=True,
    )
    print(
        "standard_coordinated_close_recoverable_count: "
        f"{standard_recoverable:,}",
        flush=True,
    )
    print(
        "bounded_prior_incremental_candidate_count: "
        f"{bounded_prior_incremental:,}",
        flush=True,
    )
    print(
        "expiration_event_lifecycle_required_count: "
        f"{expiration_event_required:,}",
        flush=True,
    )
    print(
        "multi_expiration_outcome_materialization_authorized: False",
        flush=True,
    )
    print("expectancy_rebuild_authorized: False", flush=True)
    print(f"recommended_next_action: {summary['recommended_next_action']}", flush=True)
    return summary
