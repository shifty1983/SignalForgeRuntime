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

from signalforge.backtesting import all_structure_bulk_outcome_parity_preflight as preflight

SCHEMA_VERSION = "signalforge_all_structure_prior_common_date_recovery_audit.v1"
ARTIFACT_TYPE = "signalforge_all_structure_prior_common_date_recovery_audit"
CACHE_ARTIFACT_TYPE = "signalforge_all_structure_prior_common_date_recovery_cache"

EXPECTED_SOURCE_STRUCTURES = 6_023_199
EXPECTED_SOURCE_LEGS = 17_596_253
EXPECTED_RESIDUAL_ROWS = 2_346_562
EXPECTED_COMPLETE_ROWS = 2_588_664
EXPECTED_MULTI_EXPIRATION_ROWS = 1_087_756
EXPECTED_RISK_MISSING_ROWS = 215
EXPECTED_PRICE_KIND_FLIP_ROWS = 2
EXPECTED_RESIDUAL_AUDIT_SOURCE_SHA256 = "3af1cac9e5f82a9f7a5b84414728f400795040d523fd87c9ce52f7629f197860"

DEFAULT_MAX_PRIOR_DAYS = 15
PRIOR_WINDOWS = (1, 3, 5, 10, 15)
DEFAULT_SAMPLE_PER_BUCKET = 30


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


def prior_window_bucket(prior_days: int | None) -> str:
    if prior_days is None:
        return "99_not_recovered_within_15_days"
    for window in PRIOR_WINDOWS:
        if prior_days <= window:
            return f"{window:02d}_within_{window}_calendar_days"
    return "99_not_recovered_within_15_days"


def _latest_ready(
    repo_root: Path,
    filename: str,
    predicate,
) -> tuple[Path, dict[str, Any]]:
    paths = sorted(
        repo_root.joinpath("artifacts").rglob(filename),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in paths:
        try:
            value = read_json(path)
        except Exception:
            continue
        if bool(value.get("is_ready")) and int(value.get("blocker_count") or 0) == 0 and predicate(value):
            return path, value
    raise FileNotFoundError(f"No ready {filename} satisfying the required contract was found.")


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    residual_path, residual = _latest_ready(
        repo_root,
        "signalforge_all_structure_residual_lifecycle_forensic_audit_summary.json",
        lambda value: (
            int((value.get("metrics") or {}).get("input_missing_common_date_count") or 0)
            == EXPECTED_RESIDUAL_ROWS
            and int((value.get("metrics") or {}).get("input_complete_outcome_count") or 0)
            == EXPECTED_COMPLETE_ROWS
            and int((value.get("metrics") or {}).get("input_multi_expiration_contract_only_count") or 0)
            == EXPECTED_MULTI_EXPIRATION_ROWS
            and int((value.get("metrics") or {}).get("input_executable_risk_capital_missing_count") or 0)
            == EXPECTED_RISK_MISSING_ROWS
            and int((value.get("metrics") or {}).get("input_execution_price_kind_flip_count") or 0)
            == EXPECTED_PRICE_KIND_FLIP_ROWS
        ),
    )

    classification_glob = clean((residual.get("cache") or {}).get("classification_parquet_glob"))
    structure_cache_root = Path(clean((residual.get("inputs") or {}).get("structure_cache_root")))
    quotes_valid_path = Path(clean((residual.get("inputs") or {}).get("quotes_valid_path")))
    outcome_glob = clean((residual.get("inputs") or {}).get("outcome_parquet_glob"))
    residual_source_path = Path(clean((residual.get("inputs") or {}).get("audit_source_path")))
    residual_source_sha256 = clean((residual.get("inputs") or {}).get("audit_source_sha256"))

    if not classification_glob:
        raise ValueError("Residual audit summary did not provide classification_parquet_glob")
    if not (structure_cache_root / "parquet" / "structures").is_dir():
        raise FileNotFoundError(f"Structure cache is missing: {structure_cache_root}")
    if not quotes_valid_path.is_file():
        raise FileNotFoundError(f"Validated quote cache is missing: {quotes_valid_path}")
    if not outcome_glob:
        raise ValueError("Residual audit summary did not provide outcome_parquet_glob")
    if not residual_source_path.is_file():
        raise FileNotFoundError(f"Residual audit source is missing: {residual_source_path}")
    if residual_source_sha256 != EXPECTED_RESIDUAL_AUDIT_SOURCE_SHA256:
        raise ValueError(
            "Residual audit source contract changed: "
            f"expected {EXPECTED_RESIDUAL_AUDIT_SOURCE_SHA256}, found {residual_source_sha256}"
        )
    if sha256(residual_source_path) != EXPECTED_RESIDUAL_AUDIT_SOURCE_SHA256:
        raise ValueError("Installed residual audit source hash does not match its recorded contract.")

    return {
        "residual_summary_path": residual_path,
        "residual_summary": residual,
        "classification_glob": classification_glob.replace("\\", "/"),
        "structure_cache_root": structure_cache_root,
        "quotes_valid_path": quotes_valid_path,
        "outcome_glob": outcome_glob.replace("\\", "/"),
        "residual_source_path": residual_source_path,
    }


def cache_key(inputs: Mapping[str, Any], max_prior_days: int) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "residual_summary_sha256": sha256(inputs["residual_summary_path"]),
        "quotes_valid_sha256": sha256(inputs["quotes_valid_path"]),
        "residual_source_sha256": sha256(inputs["residual_source_path"]),
        "max_prior_days": int(max_prior_days),
        "prior_windows": list(PRIOR_WINDOWS),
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
    connection.execute(f"PRAGMA threads={int(threads)}")
    connection.execute("PRAGMA preserve_insertion_order=false")
    connection.execute(
        f"PRAGMA temp_directory={preflight.sql_literal(temp_directory.as_posix())}"
    )
    connection.execute(f"PRAGMA memory_limit={preflight.sql_literal(memory_limit)}")
    connection.execute(
        f"CREATE VIEW classifications AS SELECT * FROM read_parquet("
        f"{preflight.sql_literal(inputs['classification_glob'])}, hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE VIEW structures_all AS SELECT * FROM read_parquet("
        f"{preflight.sql_literal(_parquet_glob(inputs['structure_cache_root'], 'structures'))}, "
        "hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE VIEW legs_all AS SELECT * FROM read_parquet("
        f"{preflight.sql_literal(_parquet_glob(inputs['structure_cache_root'], 'legs'))}, "
        "hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE VIEW quotes_valid AS SELECT * FROM read_parquet("
        f"{preflight.sql_literal(inputs['quotes_valid_path'].as_posix())})"
    )
    connection.execute(
        f"CREATE VIEW outcomes_all AS SELECT * FROM read_parquet("
        f"{preflight.sql_literal(inputs['outcome_glob'])}, hive_partitioning=true)"
    )
    return connection


def _checkpoint_path(cache_root: Path) -> Path:
    return cache_root / "signalforge_prior_common_date_recovery_checkpoint.json"


def load_checkpoint(cache_root: Path, key: str) -> dict[str, Any]:
    path = _checkpoint_path(cache_root)
    if path.is_file():
        value = read_json(path)
        if clean(value.get("cache_key")) != key:
            raise RuntimeError(f"Checkpoint cache key mismatch: {path}")
        if not isinstance(value.get("partitions"), dict):
            raise RuntimeError(f"Checkpoint partitions payload is invalid: {path}")
        return value
    value = {
        "artifact_type": CACHE_ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "cache_key": key,
        "created_utc": utc_stamp(),
        "updated_utc": utc_stamp(),
        "partitions": {},
    }
    write_json(path, value)
    return value


def save_checkpoint(cache_root: Path, checkpoint: Mapping[str, Any]) -> None:
    value = dict(checkpoint)
    value["updated_utc"] = utc_stamp()
    write_json(_checkpoint_path(cache_root), value)


def _partition_path(cache_root: Path, decision_year: int) -> Path:
    return (
        cache_root
        / "parquet"
        / "prior_recovery"
        / f"decision_year={decision_year}"
        / "part-00000.parquet"
    )


def _partition_valid(
    cache_root: Path,
    entry: Mapping[str, Any],
    expected_count: int,
) -> bool:
    if clean(entry.get("state")) != "complete":
        return False
    path = cache_root / clean(entry.get("relative_path"))
    if not path.is_file():
        return False
    return (
        int(entry.get("row_count") or -1) == int(expected_count)
        and int(entry.get("bytes") or -1) == path.stat().st_size
        and clean(entry.get("sha256")) == sha256(path)
    )


def _describe_columns(connection: Any, relation: str) -> set[str]:
    return {clean(row[0]) for row in connection.execute(f"DESCRIBE {relation}").fetchall()}


def _build_year(
    *,
    connection: Any,
    cache_root: Path,
    decision_year: int,
    expected_count: int,
    max_prior_days: int,
) -> dict[str, Any]:
    started = time.monotonic()

    for table in (
        "prior_base",
        "prior_legs",
        "prior_quote_dates",
        "prior_common_layer",
        "prior_common_any",
        "prior_facts",
        "prior_recovery",
    ):
        connection.execute(f"DROP TABLE IF EXISTS {table}")

    connection.execute(
        f"""
        CREATE TEMP TABLE prior_base AS
        SELECT structure_id, source_strategy_candidate_id, symbol,
               decision_date, CAST(decision_year AS INTEGER) AS decision_year,
               strategy, holding_period_days, lifecycle_policy_id,
               is_current_control, target_exit_date, earliest_expiration,
               selected_leg_count, primary_reason, reason_family,
               entry_calendar_dte, target_to_expiration_days,
               entry_max_relative_spread, entry_zero_bid_leg_count,
               entry_min_open_interest, entry_min_volume, entry_min_leg_dte
          FROM classifications
         WHERE CAST(decision_year AS INTEGER)={int(decision_year)}
        """
    )
    base_count = int(connection.execute("SELECT COUNT(*) FROM prior_base").fetchone()[0])
    if base_count != expected_count:
        raise ValueError(
            f"Year {decision_year} residual count changed: "
            f"expected {expected_count}, found {base_count}"
        )

    connection.execute(
        """
        CREATE TEMP TABLE prior_legs AS
        SELECT l.structure_id, l.leg_index,
               upper(replace(COALESCE(l.option_symbol,''),' ','')) AS option_symbol_norm
          FROM legs_all l
          JOIN prior_base b USING (structure_id)
        """
    )
    duplicate_leg_keys = int(
        connection.execute(
            """
            SELECT COALESCE(SUM(n-1),0)::BIGINT
              FROM (
                    SELECT structure_id,leg_index,COUNT(*) n
                      FROM prior_legs
                     GROUP BY 1,2
                    HAVING COUNT(*)>1
                   )
            """
        ).fetchone()[0]
    )
    if duplicate_leg_keys:
        raise ValueError(
            f"Year {decision_year} contains {duplicate_leg_keys} duplicate structure-leg keys"
        )

    connection.execute(
        f"""
        CREATE TEMP TABLE prior_quote_dates AS
        SELECT l.structure_id, l.leg_index, q.quote_date, q.layer_id, q.layer_type
          FROM prior_legs l
          JOIN prior_base b USING (structure_id)
          JOIN quotes_valid q
            ON q.option_symbol_norm=l.option_symbol_norm
         WHERE q.quote_date<b.target_exit_date
           AND q.quote_date>b.decision_date
           AND q.quote_date>=b.target_exit_date - INTERVAL {int(max_prior_days)} DAY
           AND q.quote_date<=b.earliest_expiration
         GROUP BY l.structure_id,l.leg_index,q.quote_date,q.layer_id,q.layer_type
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE prior_common_layer AS
        SELECT q.structure_id,q.quote_date,q.layer_id,
               MIN(q.layer_type) AS layer_type,
               COUNT(DISTINCT q.leg_index)::INTEGER AS quoted_leg_count
          FROM prior_quote_dates q
         GROUP BY q.structure_id,q.quote_date,q.layer_id
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE prior_common_any AS
        SELECT q.structure_id,q.quote_date,
               COUNT(DISTINCT q.leg_index)::INTEGER AS quoted_leg_count
          FROM prior_quote_dates q
         GROUP BY q.structure_id,q.quote_date
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE prior_facts AS
        WITH same_layer AS (
            SELECT p.structure_id,
                   MAX(
                       CASE WHEN p.quoted_leg_count=b.selected_leg_count
                            THEN p.quote_date ELSE NULL END
                   ) AS latest_prior_common_layer_date,
                   arg_max(
                       CASE WHEN p.quoted_leg_count=b.selected_leg_count
                            THEN p.layer_id ELSE NULL END,
                       CASE WHEN p.quoted_leg_count=b.selected_leg_count
                            THEN p.quote_date ELSE NULL END
                   ) AS latest_prior_common_layer_id,
                   arg_max(
                       CASE WHEN p.quoted_leg_count=b.selected_leg_count
                            THEN p.layer_type ELSE NULL END,
                       CASE WHEN p.quoted_leg_count=b.selected_leg_count
                            THEN p.quote_date ELSE NULL END
                   ) AS latest_prior_common_layer_type
              FROM prior_common_layer p
              JOIN prior_base b USING (structure_id)
             GROUP BY p.structure_id
        ), any_layer AS (
            SELECT p.structure_id,
                   MAX(
                       CASE WHEN p.quoted_leg_count=b.selected_leg_count
                            THEN p.quote_date ELSE NULL END
                   ) AS latest_prior_common_any_layer_date
              FROM prior_common_any p
              JOIN prior_base b USING (structure_id)
             GROUP BY p.structure_id
        )
        SELECT b.structure_id,
               s.latest_prior_common_layer_date,
               s.latest_prior_common_layer_id,
               s.latest_prior_common_layer_type,
               a.latest_prior_common_any_layer_date
          FROM prior_base b
          LEFT JOIN same_layer s USING (structure_id)
          LEFT JOIN any_layer a USING (structure_id)
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE prior_recovery AS
        SELECT b.*,
               f.latest_prior_common_layer_date,
               f.latest_prior_common_layer_id,
               f.latest_prior_common_layer_type,
               f.latest_prior_common_any_layer_date,
               CASE WHEN f.latest_prior_common_layer_date IS NOT NULL
                    THEN DATE_DIFF('day', f.latest_prior_common_layer_date, b.target_exit_date)
                    ELSE NULL END AS prior_calendar_days,
               CASE WHEN f.latest_prior_common_layer_date IS NOT NULL
                    THEN DATE_DIFF('day', b.decision_date, f.latest_prior_common_layer_date)
                    ELSE NULL END AS realized_holding_calendar_days,
               CASE WHEN f.latest_prior_common_layer_date IS NOT NULL
                    THEN DATE_DIFF('day', f.latest_prior_common_layer_date, b.earliest_expiration)
                    ELSE NULL END AS prior_date_to_expiration_days,
               CASE WHEN f.latest_prior_common_layer_date IS NOT NULL
                    THEN DATE_DIFF('day', f.latest_prior_common_layer_date, b.target_exit_date)
                         * 1.0 / NULLIF(b.holding_period_days,0)
                    ELSE NULL END AS holding_period_shortfall_fraction,
               CASE
                 WHEN f.latest_prior_common_layer_date IS NULL
                      AND f.latest_prior_common_any_layer_date IS NOT NULL
                   THEN 'cross_layer_only_prior_common_date'
                 WHEN f.latest_prior_common_layer_date IS NULL
                   THEN 'no_same_layer_prior_common_date_within_15_days'
                 WHEN DATE_DIFF('day', f.latest_prior_common_layer_date, b.target_exit_date)<=1
                   THEN '01_within_1_calendar_day'
                 WHEN DATE_DIFF('day', f.latest_prior_common_layer_date, b.target_exit_date)<=3
                   THEN '03_within_3_calendar_days'
                 WHEN DATE_DIFF('day', f.latest_prior_common_layer_date, b.target_exit_date)<=5
                   THEN '05_within_5_calendar_days'
                 WHEN DATE_DIFF('day', f.latest_prior_common_layer_date, b.target_exit_date)<=10
                   THEN '10_within_10_calendar_days'
                 WHEN DATE_DIFF('day', f.latest_prior_common_layer_date, b.target_exit_date)<=15
                   THEN '15_within_15_calendar_days'
                 ELSE '99_not_recovered_within_15_days'
               END AS recovery_bucket,
               CASE WHEN f.latest_prior_common_layer_date IS NOT NULL THEN 1 ELSE 0 END
                   AS recovered_within_15_days_flag,
               CASE WHEN f.latest_prior_common_layer_date IS NOT NULL
                           AND DATE_DIFF('day', f.latest_prior_common_layer_date, b.target_exit_date)<=1
                    THEN 1 ELSE 0 END AS recovered_within_1_day_flag,
               CASE WHEN f.latest_prior_common_layer_date IS NOT NULL
                           AND DATE_DIFF('day', f.latest_prior_common_layer_date, b.target_exit_date)<=3
                    THEN 1 ELSE 0 END AS recovered_within_3_days_flag,
               CASE WHEN f.latest_prior_common_layer_date IS NOT NULL
                           AND DATE_DIFF('day', f.latest_prior_common_layer_date, b.target_exit_date)<=5
                    THEN 1 ELSE 0 END AS recovered_within_5_days_flag,
               CASE WHEN f.latest_prior_common_layer_date IS NOT NULL
                           AND DATE_DIFF('day', f.latest_prior_common_layer_date, b.target_exit_date)<=10
                    THEN 1 ELSE 0 END AS recovered_within_10_days_flag
          FROM prior_base b
          JOIN prior_facts f USING (structure_id)
        """
    )

    partition = _partition_path(cache_root, decision_year)
    partition.parent.mkdir(parents=True, exist_ok=True)
    temporary = partition.with_name(partition.name + ".tmp.parquet")
    if temporary.is_file():
        temporary.unlink()
    connection.execute(
        f"""
        COPY (
            SELECT * FROM prior_recovery ORDER BY structure_id
        ) TO {preflight.sql_literal(temporary.as_posix())}
        (FORMAT PARQUET, COMPRESSION ZSTD)
        """
    )
    os.replace(temporary, partition)

    row = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(recovered_within_1_day_flag)::BIGINT,
               SUM(recovered_within_3_days_flag)::BIGINT,
               SUM(recovered_within_5_days_flag)::BIGINT,
               SUM(recovered_within_10_days_flag)::BIGINT,
               SUM(recovered_within_15_days_flag)::BIGINT,
               SUM(CASE WHEN recovery_bucket='cross_layer_only_prior_common_date'
                        THEN 1 ELSE 0 END)::BIGINT
          FROM prior_recovery
        """
    ).fetchone()

    return {
        "decision_year": int(decision_year),
        "state": "complete",
        "row_count": int(row[0]),
        "unique_structure_id_count": int(row[1]),
        "recovered_within_1_day_count": int(row[2] or 0),
        "recovered_within_3_days_count": int(row[3] or 0),
        "recovered_within_5_days_count": int(row[4] or 0),
        "recovered_within_10_days_count": int(row[5] or 0),
        "recovered_within_15_days_count": int(row[6] or 0),
        "cross_layer_only_prior_common_date_count": int(row[7] or 0),
        "bytes": partition.stat().st_size,
        "sha256": sha256(partition),
        "runtime_seconds": time.monotonic() - started,
        "relative_path": str(partition.relative_to(cache_root)),
    }


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _write_reports(connection: Any, output_dir: Path, sample_per_bucket: int) -> dict[str, Path]:
    reports: dict[str, tuple[str, Path]] = {
        "cumulative_recovery": (
            """
            SELECT threshold_days,
                   recovered_structure_count,
                   recovered_structure_count*1.0/total_structure_count AS residual_fraction,
                   recovered_structure_count*1.0/4935443 AS same_expiration_universe_fraction
              FROM (
                    SELECT 1 AS threshold_days,
                           SUM(recovered_within_1_day_flag)::BIGINT AS recovered_structure_count,
                           COUNT(*)::BIGINT AS total_structure_count
                      FROM prior_recovery_all
                    UNION ALL
                    SELECT 3,
                           SUM(recovered_within_3_days_flag)::BIGINT,
                           COUNT(*)::BIGINT
                      FROM prior_recovery_all
                    UNION ALL
                    SELECT 5,
                           SUM(recovered_within_5_days_flag)::BIGINT,
                           COUNT(*)::BIGINT
                      FROM prior_recovery_all
                    UNION ALL
                    SELECT 10,
                           SUM(recovered_within_10_days_flag)::BIGINT,
                           COUNT(*)::BIGINT
                      FROM prior_recovery_all
                    UNION ALL
                    SELECT 15,
                           SUM(recovered_within_15_days_flag)::BIGINT,
                           COUNT(*)::BIGINT
                      FROM prior_recovery_all
                   )
             ORDER BY threshold_days
            """,
            output_dir / "signalforge_prior_common_date_cumulative_recovery.csv",
        ),
        "bucket_counts": (
            """
            SELECT recovery_bucket,
                   COUNT(*)::BIGINT AS structure_count,
                   SUM(CASE WHEN is_current_control THEN 1 ELSE 0 END)::BIGINT
                       AS current_control_count,
                   SUM(CASE WHEN NOT is_current_control THEN 1 ELSE 0 END)::BIGINT
                       AS alternative_count,
                   COUNT(*)*1.0/SUM(COUNT(*)) OVER () AS fraction_of_residual
              FROM prior_recovery_all
             GROUP BY recovery_bucket
             ORDER BY recovery_bucket
            """,
            output_dir / "signalforge_prior_common_date_recovery_bucket_counts.csv",
        ),
        "control_vs_alternative": (
            """
            SELECT CASE WHEN is_current_control THEN 'current_control'
                        ELSE 'expanded_alternative' END AS candidate_type,
                   recovery_bucket,
                   COUNT(*)::BIGINT AS structure_count,
                   COUNT(*)*1.0/SUM(COUNT(*)) OVER (
                       PARTITION BY CASE WHEN is_current_control
                                         THEN 'current_control'
                                         ELSE 'expanded_alternative' END
                   ) AS candidate_type_fraction
              FROM prior_recovery_all
             GROUP BY candidate_type,recovery_bucket
             ORDER BY candidate_type,recovery_bucket
            """,
            output_dir / "signalforge_prior_common_date_control_vs_alternative.csv",
        ),
        "by_reason": (
            """
            SELECT primary_reason,recovery_bucket,
                   COUNT(*)::BIGINT AS structure_count,
                   COUNT(*)*1.0/SUM(COUNT(*)) OVER (PARTITION BY primary_reason)
                       AS reason_fraction
              FROM prior_recovery_all
             GROUP BY primary_reason,recovery_bucket
             ORDER BY primary_reason,recovery_bucket
            """,
            output_dir / "signalforge_prior_common_date_by_residual_reason.csv",
        ),
        "by_year": (
            """
            SELECT decision_year,recovery_bucket,
                   COUNT(*)::BIGINT AS structure_count
              FROM prior_recovery_all
             GROUP BY decision_year,recovery_bucket
             ORDER BY decision_year,recovery_bucket
            """,
            output_dir / "signalforge_prior_common_date_by_year.csv",
        ),
        "by_strategy_horizon": (
            """
            SELECT strategy,holding_period_days,recovery_bucket,
                   COUNT(*)::BIGINT AS structure_count
              FROM prior_recovery_all
             GROUP BY strategy,holding_period_days,recovery_bucket
             ORDER BY strategy,holding_period_days,recovery_bucket
            """,
            output_dir / "signalforge_prior_common_date_by_strategy_horizon.csv",
        ),
        "by_leg_count": (
            """
            SELECT selected_leg_count,recovery_bucket,
                   COUNT(*)::BIGINT AS structure_count
              FROM prior_recovery_all
             GROUP BY selected_leg_count,recovery_bucket
             ORDER BY selected_leg_count,recovery_bucket
            """,
            output_dir / "signalforge_prior_common_date_by_leg_count.csv",
        ),
        "shortfall_distribution": (
            """
            SELECT prior_calendar_days,
                   COUNT(*)::BIGINT AS structure_count,
                   MEDIAN(realized_holding_calendar_days) AS median_realized_holding_days,
                   MEDIAN(holding_period_shortfall_fraction) AS median_shortfall_fraction
              FROM prior_recovery_all
             WHERE latest_prior_common_layer_date IS NOT NULL
             GROUP BY prior_calendar_days
             ORDER BY prior_calendar_days
            """,
            output_dir / "signalforge_prior_common_date_shortfall_distribution.csv",
        ),
        "layer_counts": (
            """
            SELECT latest_prior_common_layer_id,
                   latest_prior_common_layer_type,
                   COUNT(*)::BIGINT AS structure_count
              FROM prior_recovery_all
             WHERE latest_prior_common_layer_date IS NOT NULL
             GROUP BY 1,2
             ORDER BY structure_count DESC,1,2
            """,
            output_dir / "signalforge_prior_common_date_recovery_by_layer.csv",
        ),
    }

    paths: dict[str, Path] = {}
    for name, (sql, path) in reports.items():
        write_csv(path, _query_dicts(connection, sql))
        paths[name] = path

    sample_path = output_dir / "signalforge_prior_common_date_recovery_samples.csv"
    sample_sql = f"""
        WITH ranked AS (
            SELECT *,
                   ROW_NUMBER() OVER (
                       PARTITION BY recovery_bucket
                       ORDER BY md5(structure_id)
                   ) AS sample_rank
              FROM prior_recovery_all
        )
        SELECT structure_id,source_strategy_candidate_id,symbol,decision_date,
               strategy,holding_period_days,is_current_control,primary_reason,
               target_exit_date,earliest_expiration,selected_leg_count,
               latest_prior_common_layer_date,latest_prior_common_layer_id,
               latest_prior_common_layer_type,latest_prior_common_any_layer_date,
               prior_calendar_days,realized_holding_calendar_days,
               holding_period_shortfall_fraction,recovery_bucket,
               entry_calendar_dte,entry_max_relative_spread,
               entry_min_open_interest,entry_min_volume
          FROM ranked
         WHERE sample_rank<={int(sample_per_bucket)}
         ORDER BY recovery_bucket,structure_id
    """
    write_csv(sample_path, _query_dicts(connection, sample_sql))
    paths["samples"] = sample_path
    return paths


def run_audit(
    *,
    repo_root: Path,
    output_dir: Path,
    threads: int = 4,
    memory_limit: str = "8GB",
    max_prior_days: int = DEFAULT_MAX_PRIOR_DAYS,
    sample_per_bucket: int = DEFAULT_SAMPLE_PER_BUCKET,
) -> dict[str, Any]:
    started = time.monotonic()
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    if int(max_prior_days) != DEFAULT_MAX_PRIOR_DAYS:
        raise ValueError(
            f"This prespecified audit requires max_prior_days={DEFAULT_MAX_PRIOR_DAYS}"
        )

    inputs = discover_inputs(repo_root)
    key = cache_key(inputs, max_prior_days)
    cache_root = (
        repo_root
        / "artifacts"
        / "prior_common_date_recovery_cache"
        / key
    )
    cache_root.mkdir(parents=True, exist_ok=True)
    checkpoint = load_checkpoint(cache_root, key)

    print(f"[cache] key={key} root={cache_root}", flush=True)
    connection = _open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )

    year_rows = connection.execute(
        """
        SELECT CAST(decision_year AS INTEGER),COUNT(*)::BIGINT
          FROM classifications
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()
    year_counts = {int(year): int(count) for year, count in year_rows}
    if sum(year_counts.values()) != EXPECTED_RESIDUAL_ROWS:
        raise ValueError(
            f"Residual row count changed: expected {EXPECTED_RESIDUAL_ROWS}, "
            f"found {sum(year_counts.values())}"
        )

    built = 0
    resumed = 0
    partitions: list[dict[str, Any]] = []
    for decision_year, expected_count in year_counts.items():
        prior = checkpoint["partitions"].get(str(decision_year)) or {}
        if _partition_valid(cache_root, prior, expected_count):
            partitions.append(dict(prior))
            resumed += 1
            print(
                f"[year:{decision_year}] checkpoint rows={expected_count:,}",
                flush=True,
            )
            continue

        print(
            f"[year:{decision_year}] building residual_rows={expected_count:,}",
            flush=True,
        )
        result = _build_year(
            connection=connection,
            cache_root=cache_root,
            decision_year=decision_year,
            expected_count=expected_count,
            max_prior_days=max_prior_days,
        )
        checkpoint["partitions"][str(decision_year)] = result
        save_checkpoint(cache_root, checkpoint)
        partitions.append(result)
        built += 1
        print(
            f"[year:{decision_year}] complete "
            f"recovered_5d={result['recovered_within_5_days_count']:,} "
            f"recovered_15d={result['recovered_within_15_days_count']:,}",
            flush=True,
        )

    recovery_glob = (
        cache_root
        / "parquet"
        / "prior_recovery"
        / "decision_year=*"
        / "*.parquet"
    ).as_posix()
    connection.execute(
        f"CREATE OR REPLACE VIEW prior_recovery_all AS "
        f"SELECT * FROM read_parquet({preflight.sql_literal(recovery_glob)}, "
        "hive_partitioning=true)"
    )

    totals = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(recovered_within_1_day_flag)::BIGINT,
               SUM(recovered_within_3_days_flag)::BIGINT,
               SUM(recovered_within_5_days_flag)::BIGINT,
               SUM(recovered_within_10_days_flag)::BIGINT,
               SUM(recovered_within_15_days_flag)::BIGINT,
               SUM(CASE WHEN recovery_bucket='cross_layer_only_prior_common_date'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN recovery_bucket='no_same_layer_prior_common_date_within_15_days'
                        THEN 1 ELSE 0 END)::BIGINT
          FROM prior_recovery_all
        """
    ).fetchone()

    source_counts = connection.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM structures_all)::BIGINT,
          (SELECT COUNT(*) FROM legs_all)::BIGINT,
          (SELECT COUNT(*) FROM outcomes_all)::BIGINT
        """
    ).fetchone()

    paths = _write_reports(connection, output_dir, sample_per_bucket)
    partition_manifest_path = (
        output_dir / "signalforge_prior_common_date_recovery_partition_manifest.csv"
    )
    write_csv(partition_manifest_path, partitions)
    paths["partition_manifest"] = partition_manifest_path

    checkpoint_snapshot_path = (
        output_dir / "signalforge_prior_common_date_recovery_checkpoint_snapshot.json"
    )
    write_json(checkpoint_snapshot_path, checkpoint)
    paths["checkpoint_snapshot"] = checkpoint_snapshot_path

    recovered_counts = {
        "1": int(totals[2] or 0),
        "3": int(totals[3] or 0),
        "5": int(totals[4] or 0),
        "10": int(totals[5] or 0),
        "15": int(totals[6] or 0),
    }

    checks = {
        "source_structure_count_exact": int(source_counts[0]) == EXPECTED_SOURCE_STRUCTURES,
        "source_leg_count_exact": int(source_counts[1]) == EXPECTED_SOURCE_LEGS,
        "source_outcome_count_exact": int(source_counts[2]) == EXPECTED_SOURCE_STRUCTURES,
        "residual_row_count_exact": int(totals[0]) == EXPECTED_RESIDUAL_ROWS,
        "unique_structure_id_count_exact": int(totals[1]) == EXPECTED_RESIDUAL_ROWS,
        "partition_count_exact": len(partitions) == len(year_counts),
        "prior_recovery_monotonic": (
            recovered_counts["1"]
            <= recovered_counts["3"]
            <= recovered_counts["5"]
            <= recovered_counts["10"]
            <= recovered_counts["15"]
        ),
        "canonical_mutation_not_performed": True,
        "expectancy_not_trained": True,
        "promotion_not_performed": True,
    }
    blockers = [key for key, value in checks.items() if not value]

    summary_path = (
        output_dir
        / "signalforge_all_structure_prior_common_date_recovery_audit_summary.json"
    )
    summary = {
        "adapter_type": "all_structure_prior_common_date_recovery_audit_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "contract": "all_structure_prior_common_date_recovery_audit",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "residual_summary_path": str(inputs["residual_summary_path"]),
            "residual_summary_sha256": sha256(inputs["residual_summary_path"]),
            "classification_parquet_glob": inputs["classification_glob"],
            "structure_cache_root": str(inputs["structure_cache_root"]),
            "quotes_valid_path": str(inputs["quotes_valid_path"]),
            "quotes_valid_sha256": sha256(inputs["quotes_valid_path"]),
            "outcome_parquet_glob": inputs["outcome_glob"],
            "residual_source_path": str(inputs["residual_source_path"]),
            "residual_source_sha256": sha256(inputs["residual_source_path"]),
        },
        "policy_contract": {
            "decision_date_excluded": True,
            "target_date_excluded": True,
            "maximum_prior_days_audited": int(max_prior_days),
            "prior_window_grid_calendar_days": list(PRIOR_WINDOWS),
            "one_common_date_for_all_legs": True,
            "same_source_layer_required": True,
            "future_quote_availability_filter_authorized": False,
            "policy_promotion_authorized": False,
        },
        "metrics": {
            "residual_structure_count": int(totals[0]),
            "unique_structure_id_count": int(totals[1]),
            "recovered_within_1_day_count": recovered_counts["1"],
            "recovered_within_3_days_count": recovered_counts["3"],
            "recovered_within_5_days_count": recovered_counts["5"],
            "recovered_within_10_days_count": recovered_counts["10"],
            "recovered_within_15_days_count": recovered_counts["15"],
            "recovered_within_1_day_fraction": recovered_counts["1"] / EXPECTED_RESIDUAL_ROWS,
            "recovered_within_3_days_fraction": recovered_counts["3"] / EXPECTED_RESIDUAL_ROWS,
            "recovered_within_5_days_fraction": recovered_counts["5"] / EXPECTED_RESIDUAL_ROWS,
            "recovered_within_10_days_fraction": recovered_counts["10"] / EXPECTED_RESIDUAL_ROWS,
            "recovered_within_15_days_fraction": recovered_counts["15"] / EXPECTED_RESIDUAL_ROWS,
            "cross_layer_only_prior_common_date_count": int(totals[7] or 0),
            "no_same_layer_prior_common_date_within_15_days_count": int(totals[8] or 0),
            "built_partition_count": built,
            "resumed_partition_count": resumed,
        },
        "assessment": {
            "training_authorized": False,
            "expiration_settlement_not_yet_authorized": True,
            "interpretation": (
                "This audit measures how many residual structures can be assigned a "
                "prespecified earlier executable package date without using future "
                "profitability. It does not select or promote a maximum-prior-days policy."
            ),
        },
        "cache": {
            "cache_key": key,
            "cache_root": str(cache_root),
            "checkpoint_path": str(_checkpoint_path(cache_root)),
            "prior_recovery_parquet_glob": recovery_glob,
        },
        "paths": {
            **{key: str(value) for key, value in paths.items()},
            "summary": str(summary_path),
        },
        "recommended_next_action": (
            "review cumulative recovery and holding-period shortfall distributions; "
            "if a bounded prior-close rule is prespecified, run control-parity and "
            "economic-outcome preflight before rematerialization. Only audit expiration "
            "settlement for rows not recovered by the chosen prior window."
        ),
        "canonical_mutation_policy": "none",
        "expectancy_trained": False,
        "training_authorized": False,
        "paper_candidate_lock_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)
    connection.close()

    print("", flush=True)
    print("--- all-structure prior common-date recovery audit compact ---", flush=True)
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(f"residual_structure_count: {EXPECTED_RESIDUAL_ROWS:,}", flush=True)
    for window in PRIOR_WINDOWS:
        print(
            f"recovered_within_{window}_days: "
            f"{recovered_counts[str(window)]:,} "
            f"({recovered_counts[str(window)]/EXPECTED_RESIDUAL_ROWS:.6f})",
            flush=True,
        )
    print(
        f"cross_layer_only_prior_common_date_count: {int(totals[7] or 0):,}",
        flush=True,
    )
    print(
        f"no_same_layer_prior_common_date_within_15_days_count: {int(totals[8] or 0):,}",
        flush=True,
    )
    print("training_authorized: False", flush=True)
    print(f"recommended_next_action: {summary['recommended_next_action']}", flush=True)
    return summary
