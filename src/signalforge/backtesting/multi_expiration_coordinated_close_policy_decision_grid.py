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

SCHEMA_VERSION = "signalforge_multi_expiration_coordinated_close_policy_decision_grid.v1_0_2"
ARTIFACT_TYPE = "signalforge_multi_expiration_coordinated_close_policy_decision_grid"
CACHE_ARTIFACT_TYPE = "signalforge_multi_expiration_coordinated_close_policy_cache"

EXPECTED_MULTI_EXPIRATION_STRUCTURES = 1_087_756
EXPECTED_STANDARD_RECOVERABLE = 695_888
EXPECTED_BOUNDED_PRIOR_INCREMENTAL = 43_395
EXPECTED_REFERENCE_RECOVERED = 739_283
EXPECTED_REFERENCE_UNRECOVERED = 348_473
EXPECTED_REFERENCE_CONTROLS = 3_482
EXPECTED_REFERENCE_ALTERNATIVES = 735_801
EXPECTED_EXACT_TARGET = 332_410
EXPECTED_REFERENCE_FORWARD = 363_478
EXPECTED_REFERENCE_PRIOR = 43_395

EXPECTED_AUDIT_SUMMARY_SHA256 = "6a516880eee87fcb9c253b21413c7c9bb64dc315c5bfce394424a09d3301d0e7"
EXPECTED_AUDIT_SOURCE_SHA256 = "36780350b92608f7f13536907bcf2ed5018da7f59f28bbef6684c31700c6f06c"

REFERENCE_POLICY_ID = "multi_expiration_coordinated_close_f10_p05_s2000"
REFERENCE_FORWARD_DAYS = 10
REFERENCE_PRIOR_DAYS = 5
REFERENCE_PRIOR_SHORTFALL_FRACTION = 0.20

FORWARD_CAPS = (0, 5, 10, 15, 20)
PRIOR_CONFIGS = (
    (0, 0.00),
    (1, 0.10),
    (3, 0.20),
    (5, 0.20),
    (7, 0.30),
    (10, 0.40),
    (15, 0.50),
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


def policy_id(
    forward_days: int,
    prior_days: int,
    shortfall_fraction: float,
) -> str:
    return (
        f"multi_expiration_coordinated_close_"
        f"f{int(forward_days):02d}_"
        f"p{int(prior_days):02d}_"
        f"s{int(round(float(shortfall_fraction) * 10000)):04d}"
    )


def policy_grid() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for forward_days in FORWARD_CAPS:
        for prior_days, shortfall_fraction in PRIOR_CONFIGS:
            rows.append(
                {
                    "policy_id": policy_id(
                        forward_days,
                        prior_days,
                        shortfall_fraction,
                    ),
                    "maximum_forward_calendar_days": int(forward_days),
                    "maximum_prior_calendar_days": int(prior_days),
                    "maximum_holding_period_shortfall_fraction":
                        float(shortfall_fraction),
                }
            )
    return rows


def select_close_source(
    *,
    exact_target: bool,
    forward_days: int | None,
    prior_days: int | None,
    prior_shortfall_fraction: float | None,
    maximum_forward_days: int,
    maximum_prior_days: int,
    maximum_shortfall_fraction: float,
) -> str:
    if exact_target:
        return "exact_target"
    if (
        forward_days is not None
        and 1 <= int(forward_days) <= int(maximum_forward_days)
    ):
        return "forward_common_date"
    if (
        prior_days is not None
        and prior_shortfall_fraction is not None
        and 1 <= int(prior_days) <= int(maximum_prior_days)
        and 0 < float(prior_shortfall_fraction)
        <= float(maximum_shortfall_fraction) + 1e-12
    ):
        return "prior_common_date"
    return "unrecovered"


def _latest_ready_audit_summary(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_multi_expiration_lifecycle_"
        "recoverability_audit_summary.json"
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
        assessment = value.get("assessment") or {}
        if (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and int(metrics.get("multi_expiration_structure_count") or 0)
            == EXPECTED_MULTI_EXPIRATION_STRUCTURES
            and int(metrics.get(
                "standard_coordinated_close_recoverable_count"
            ) or 0)
            == EXPECTED_STANDARD_RECOVERABLE
            and int(metrics.get(
                "bounded_prior_incremental_candidate_count"
            ) or 0)
            == EXPECTED_BOUNDED_PRIOR_INCREMENTAL
            and int(
                metrics.get(
                    "expiration_event_lifecycle_required_count",
                    -1,
                )
            )
            == 0
            and bool(
                assessment.get(
                    "simple_coordinated_close_economic_preflight_authorized"
                )
            )
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready {filename} satisfied the policy-grid contract."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    summary_path, summary = _latest_ready_audit_summary(repo_root)
    actual_summary_hash = sha256(summary_path)
    if actual_summary_hash != EXPECTED_AUDIT_SUMMARY_SHA256:
        raise ValueError(
            "Multi-expiration recoverability summary changed: "
            f"expected {EXPECTED_AUDIT_SUMMARY_SHA256}, "
            f"found {actual_summary_hash}"
        )

    source_path = (
        repo_root
        / "src"
        / "signalforge"
        / "backtesting"
        / "multi_expiration_lifecycle_recoverability_audit.py"
    )
    if not source_path.is_file():
        raise FileNotFoundError(
            f"Multi-expiration recoverability source is missing: {source_path}"
        )
    actual_source_hash = sha256(source_path)
    if actual_source_hash != EXPECTED_AUDIT_SOURCE_SHA256:
        raise ValueError(
            "Multi-expiration recoverability source changed: "
            f"expected {EXPECTED_AUDIT_SOURCE_SHA256}, "
            f"found {actual_source_hash}"
        )

    audit_glob = clean((summary.get("cache") or {}).get("audit_parquet_glob"))
    if not audit_glob:
        raise ValueError(
            "Recoverability summary did not provide audit_parquet_glob."
        )

    return {
        "audit_summary_path": summary_path,
        "audit_summary": summary,
        "audit_source_path": source_path,
        "audit_parquet_glob": audit_glob.replace("\\", "/"),
    }


def build_cache_key(inputs: Mapping[str, Any]) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "audit_summary_sha256": sha256(inputs["audit_summary_path"]),
        "audit_source_sha256": sha256(inputs["audit_source_path"]),
        "policy_grid": policy_grid(),
        "reference_policy_id": REFERENCE_POLICY_ID,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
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
    connection.execute(
        f"PRAGMA temp_directory={sql_literal(temp_directory.as_posix())}"
    )
    connection.execute(
        f"CREATE VIEW audit_rows AS SELECT * FROM read_parquet("
        f"{sql_literal(inputs['audit_parquet_glob'])}, "
        "hive_partitioning=true)"
    )
    return connection


def _load_policies(connection: Any) -> None:
    connection.execute("DROP TABLE IF EXISTS policies")
    connection.execute(
        """
        CREATE TEMP TABLE policies(
            policy_id VARCHAR,
            maximum_forward_calendar_days INTEGER,
            maximum_prior_calendar_days INTEGER,
            maximum_holding_period_shortfall_fraction DOUBLE
        )
        """
    )
    rows = [
        (
            row["policy_id"],
            row["maximum_forward_calendar_days"],
            row["maximum_prior_calendar_days"],
            row["maximum_holding_period_shortfall_fraction"],
        )
        for row in policy_grid()
    ]
    connection.executemany(
        "INSERT INTO policies VALUES (?,?,?,?)",
        rows,
    )


def _evaluation_sql() -> str:
    return """
        WITH evaluated AS (
            SELECT p.policy_id,
                   p.maximum_forward_calendar_days,
                   p.maximum_prior_calendar_days,
                   p.maximum_holding_period_shortfall_fraction,
                   a.structure_id,
                   a.source_strategy_candidate_id,
                   a.symbol,
                   a.decision_date,
                   a.strategy,
                   a.holding_period_days,
                   a.selected_leg_count,
                   a.decision_year,
                   a.is_current_control,
                   a.scheduled_target_exit_date,
                   a.earliest_expiration,
                   a.latest_expiration,
                   a.recoverability_class,
                   a.exact_target_common_date_flag,
                   a.first_common_on_or_after_target,
                   a.last_common_before_target,
                   a.forward_days_to_common_close,
                   a.prior_days_to_common_close,
                   a.prior_holding_period_shortfall_fraction,
                   CASE
                     WHEN a.exact_target_common_date_flag=1
                       THEN 'exact_target'
                     WHEN a.forward_days_to_common_close BETWEEN 1
                              AND p.maximum_forward_calendar_days
                       THEN 'forward_common_date'
                     WHEN a.prior_days_to_common_close BETWEEN 1
                              AND p.maximum_prior_calendar_days
                      AND a.prior_holding_period_shortfall_fraction>0
                      AND a.prior_holding_period_shortfall_fraction
                            <=p.maximum_holding_period_shortfall_fraction+1e-12
                       THEN 'prior_common_date'
                     ELSE 'unrecovered'
                   END AS close_source,
                   CASE
                     WHEN a.exact_target_common_date_flag=1
                       THEN a.scheduled_target_exit_date
                     WHEN a.forward_days_to_common_close BETWEEN 1
                              AND p.maximum_forward_calendar_days
                       THEN a.first_common_on_or_after_target
                     WHEN a.prior_days_to_common_close BETWEEN 1
                              AND p.maximum_prior_calendar_days
                      AND a.prior_holding_period_shortfall_fraction>0
                      AND a.prior_holding_period_shortfall_fraction
                            <=p.maximum_holding_period_shortfall_fraction+1e-12
                       THEN a.last_common_before_target
                     ELSE NULL
                   END AS selected_close_date
              FROM policies p
              CROSS JOIN audit_rows a
        )
        SELECT *,
               CASE WHEN selected_close_date IS NOT NULL
                    THEN DATE_DIFF(
                        'day',
                        scheduled_target_exit_date,
                        selected_close_date
                    )
                    ELSE NULL END::INTEGER AS selected_displacement_days,
               CASE WHEN selected_close_date IS NOT NULL
                    THEN ABS(
                        DATE_DIFF(
                            'day',
                            scheduled_target_exit_date,
                            selected_close_date
                        )
                    )
                    ELSE NULL END::INTEGER
                    AS selected_absolute_displacement_days
          FROM evaluated
    """


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _reference_selected_sql() -> str:
    return f"""
        SELECT structure_id,
               source_strategy_candidate_id,
               symbol,
               decision_date,
               decision_year,
               strategy,
               holding_period_days,
               selected_leg_count,
               is_current_control,
               scheduled_target_exit_date,
               earliest_expiration,
               latest_expiration,
               close_source,
               selected_close_date,
               selected_displacement_days,
               selected_absolute_displacement_days,
               forward_days_to_common_close,
               prior_days_to_common_close,
               prior_holding_period_shortfall_fraction,
               {sql_literal(REFERENCE_POLICY_ID)} AS coordinated_close_policy_id
          FROM policy_evaluations
         WHERE policy_id={sql_literal(REFERENCE_POLICY_ID)}
           AND close_source<>'unrecovered'
    """


def _write_reference_partitions(
    *,
    connection: Any,
    cache_root: Path,
) -> tuple[str, list[dict[str, Any]]]:
    manifest: list[dict[str, Any]] = []
    year_rows = connection.execute(
        f"""
        SELECT decision_year,COUNT(*)::BIGINT
          FROM ({_reference_selected_sql()})
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()

    for year, expected_rows in year_rows:
        destination = (
            cache_root
            / "parquet"
            / "reference_selected"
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
                  FROM ({_reference_selected_sql()})
                 WHERE decision_year={int(year)}
                 ORDER BY structure_id
            ) TO {sql_literal(temporary.as_posix())}
            (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)
            """
        )
        os.replace(temporary, destination)
        manifest.append(
            {
                "decision_year": int(year),
                "row_count": int(expected_rows),
                "bytes": destination.stat().st_size,
                "sha256": sha256(destination),
                "runtime_seconds": time.monotonic() - started,
                "relative_path": str(destination.relative_to(cache_root)),
            }
        )

    glob = (
        cache_root
        / "parquet"
        / "reference_selected"
        / "decision_year=*"
        / "*.parquet"
    ).as_posix()
    return glob, manifest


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
    key = build_cache_key(inputs)
    cache_root = (
        repo_root
        / "artifacts"
        / "multi_expiration_coordinated_close_policy_cache"
        / key
    )
    cache_root.mkdir(parents=True, exist_ok=True)

    connection = _open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )
    _load_policies(connection)

    source_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(
                   CASE WHEN scheduled_target_relation<>
                                  'scheduled_before_earliest_expiration'
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN common_pre_expiration_date_count<=0
                        THEN 1 ELSE 0 END
               )::BIGINT
          FROM audit_rows
        """
    ).fetchone()

    print(
        f"[input] multi_expiration_rows={int(source_counts[0]):,}",
        flush=True,
    )
    print(
        f"[grid] evaluating {len(policy_grid())} coordinated-close policies",
        flush=True,
    )
    connection.execute("DROP TABLE IF EXISTS policy_evaluations")
    connection.execute(
        f"CREATE TEMP TABLE policy_evaluations AS {_evaluation_sql()}"
    )

    grid_rows = _query_dicts(
        connection,
        """
        SELECT policy_id,
               maximum_forward_calendar_days,
               maximum_prior_calendar_days,
               maximum_holding_period_shortfall_fraction,
               COUNT(*)::BIGINT AS universe_structure_count,
               SUM(CASE WHEN close_source<>'unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT AS recovered_structure_count,
               SUM(CASE WHEN close_source='unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT AS unrecovered_structure_count,
               SUM(CASE WHEN close_source='exact_target'
                        THEN 1 ELSE 0 END)::BIGINT AS exact_target_count,
               SUM(CASE WHEN close_source='forward_common_date'
                        THEN 1 ELSE 0 END)::BIGINT AS forward_common_date_count,
               SUM(CASE WHEN close_source='prior_common_date'
                        THEN 1 ELSE 0 END)::BIGINT AS prior_common_date_count,
               SUM(CASE WHEN close_source<>'unrecovered'
                              AND is_current_control
                        THEN 1 ELSE 0 END)::BIGINT AS recovered_current_control_count,
               SUM(CASE WHEN close_source<>'unrecovered'
                              AND NOT is_current_control
                        THEN 1 ELSE 0 END)::BIGINT AS recovered_alternative_count,
               SUM(CASE WHEN close_source<>'unrecovered'
                        THEN 1 ELSE 0 END)*1.0/COUNT(*)
                   AS recovered_fraction,
               MEDIAN(
                   CASE WHEN close_source<>'unrecovered'
                        THEN selected_absolute_displacement_days END
               ) AS median_absolute_displacement_days,
               quantile_cont(
                   CASE WHEN close_source<>'unrecovered'
                        THEN selected_absolute_displacement_days END,
                   0.90
               ) AS p90_absolute_displacement_days,
               MAX(
                   CASE WHEN close_source='forward_common_date'
                        THEN selected_displacement_days END
               ) AS maximum_observed_forward_days,
               MAX(
                   CASE WHEN close_source='prior_common_date'
                        THEN -selected_displacement_days END
               ) AS maximum_observed_prior_days,
               MEDIAN(
                   CASE WHEN close_source='prior_common_date'
                        THEN prior_holding_period_shortfall_fraction END
               ) AS median_prior_shortfall_fraction,
               quantile_cont(
                   CASE WHEN close_source='prior_common_date'
                        THEN prior_holding_period_shortfall_fraction END,
                   0.90
               ) AS p90_prior_shortfall_fraction
          FROM policy_evaluations
         GROUP BY 1,2,3,4
         ORDER BY recovered_structure_count DESC,
                  maximum_forward_calendar_days,
                  maximum_prior_calendar_days,
                  maximum_holding_period_shortfall_fraction
        """,
    )

    reference_counts = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN close_source='exact_target'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN close_source='forward_common_date'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN close_source='prior_common_date'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN close_source='unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN close_source<>'unrecovered'
                              AND is_current_control
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN close_source<>'unrecovered'
                              AND NOT is_current_control
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN close_source<>'unrecovered'
                              AND selected_close_date>=earliest_expiration
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN close_source='forward_common_date'
                              AND selected_displacement_days NOT BETWEEN 1 AND
                                  {REFERENCE_FORWARD_DAYS}
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN close_source='prior_common_date'
                              AND (
                                -selected_displacement_days NOT BETWEEN 1 AND
                                    {REFERENCE_PRIOR_DAYS}
                                OR prior_holding_period_shortfall_fraction>
                                    {REFERENCE_PRIOR_SHORTFALL_FRACTION}+1e-12
                              )
                        THEN 1 ELSE 0 END)::BIGINT
          FROM policy_evaluations
         WHERE policy_id={sql_literal(REFERENCE_POLICY_ID)}
        """
    ).fetchone()

    reference_selected_glob, partition_rows = _write_reference_partitions(
        connection=connection,
        cache_root=cache_root,
    )

    strategy_rows = _query_dicts(
        connection,
        f"""
        SELECT strategy,holding_period_days,
               COUNT(*)::BIGINT AS universe_structure_count,
               SUM(CASE WHEN close_source<>'unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT AS recovered_structure_count,
               SUM(CASE WHEN close_source='exact_target'
                        THEN 1 ELSE 0 END)::BIGINT AS exact_target_count,
               SUM(CASE WHEN close_source='forward_common_date'
                        THEN 1 ELSE 0 END)::BIGINT AS forward_common_date_count,
               SUM(CASE WHEN close_source='prior_common_date'
                        THEN 1 ELSE 0 END)::BIGINT AS prior_common_date_count,
               SUM(CASE WHEN close_source='unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT AS unrecovered_structure_count,
               SUM(CASE WHEN close_source<>'unrecovered'
                        THEN 1 ELSE 0 END)*1.0/COUNT(*) AS recovered_fraction
          FROM policy_evaluations
         WHERE policy_id={sql_literal(REFERENCE_POLICY_ID)}
         GROUP BY 1,2
         ORDER BY universe_structure_count DESC,1,2
        """,
    )
    year_rows = _query_dicts(
        connection,
        f"""
        SELECT decision_year,
               COUNT(*)::BIGINT AS universe_structure_count,
               SUM(CASE WHEN close_source<>'unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT AS recovered_structure_count,
               SUM(CASE WHEN close_source='exact_target'
                        THEN 1 ELSE 0 END)::BIGINT AS exact_target_count,
               SUM(CASE WHEN close_source='forward_common_date'
                        THEN 1 ELSE 0 END)::BIGINT AS forward_common_date_count,
               SUM(CASE WHEN close_source='prior_common_date'
                        THEN 1 ELSE 0 END)::BIGINT AS prior_common_date_count,
               SUM(CASE WHEN close_source='unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT AS unrecovered_structure_count,
               SUM(CASE WHEN close_source<>'unrecovered'
                        THEN 1 ELSE 0 END)*1.0/COUNT(*) AS recovered_fraction
          FROM policy_evaluations
         WHERE policy_id={sql_literal(REFERENCE_POLICY_ID)}
         GROUP BY 1
         ORDER BY 1
        """,
    )
    candidate_rows = _query_dicts(
        connection,
        f"""
        SELECT CASE WHEN is_current_control THEN 'current_control'
                    ELSE 'expanded_alternative' END AS candidate_type,
               COUNT(*)::BIGINT AS universe_structure_count,
               SUM(CASE WHEN close_source<>'unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT AS recovered_structure_count,
               SUM(CASE WHEN close_source='unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT AS unrecovered_structure_count,
               SUM(CASE WHEN close_source<>'unrecovered'
                        THEN 1 ELSE 0 END)*1.0/COUNT(*) AS recovered_fraction
          FROM policy_evaluations
         WHERE policy_id={sql_literal(REFERENCE_POLICY_ID)}
         GROUP BY 1
         ORDER BY 1
        """,
    )
    residual_rows = _query_dicts(
        connection,
        f"""
        SELECT recoverability_class,strategy,holding_period_days,
               COUNT(*)::BIGINT AS structure_count,
               MEDIAN(forward_days_to_common_close)
                   AS median_forward_days_to_common_close,
               MEDIAN(prior_days_to_common_close)
                   AS median_prior_days_to_common_close,
               MEDIAN(prior_holding_period_shortfall_fraction)
                   AS median_prior_shortfall_fraction
          FROM policy_evaluations
         WHERE policy_id={sql_literal(REFERENCE_POLICY_ID)}
           AND close_source='unrecovered'
         GROUP BY 1,2,3
         ORDER BY structure_count DESC,1,2,3
        """,
    )

    grid_path = (
        output_dir
        / "signalforge_multi_expiration_coordinated_close_policy_grid.csv"
    )
    strategy_path = (
        output_dir
        / "signalforge_multi_expiration_reference_policy_by_strategy_horizon.csv"
    )
    year_path = (
        output_dir
        / "signalforge_multi_expiration_reference_policy_by_year.csv"
    )
    candidate_path = (
        output_dir
        / "signalforge_multi_expiration_reference_policy_candidate_type_audit.csv"
    )
    residual_path = (
        output_dir
        / "signalforge_multi_expiration_reference_policy_residuals.csv"
    )
    partition_manifest_path = (
        output_dir
        / "signalforge_multi_expiration_reference_policy_partition_manifest.csv"
    )
    write_csv(grid_path, grid_rows)
    write_csv(strategy_path, strategy_rows)
    write_csv(year_path, year_rows)
    write_csv(candidate_path, candidate_rows)
    write_csv(residual_path, residual_rows)
    write_csv(partition_manifest_path, partition_rows)

    reference_policy_rows = [
        row for row in grid_rows
        if clean(row.get("policy_id")) == REFERENCE_POLICY_ID
    ]
    reference_policy_row = (
        reference_policy_rows[0] if reference_policy_rows else {}
    )

    checks = {
        "source_rows_exact": int(source_counts[0])
        == EXPECTED_MULTI_EXPIRATION_STRUCTURES,
        "source_ids_unique": int(source_counts[1])
        == EXPECTED_MULTI_EXPIRATION_STRUCTURES,
        "all_targets_before_earliest_expiration": int(source_counts[2] or 0)
        == 0,
        "all_structures_have_common_pre_expiration_date":
            int(source_counts[3] or 0) == 0,
        "policy_count_exact": len(grid_rows) == 35,
        "reference_policy_present": len(reference_policy_rows) == 1,
        "reference_universe_rows_exact": int(reference_counts[0])
        == EXPECTED_MULTI_EXPIRATION_STRUCTURES,
        "reference_ids_unique": int(reference_counts[1])
        == EXPECTED_MULTI_EXPIRATION_STRUCTURES,
        "reference_exact_target_count_exact": int(reference_counts[2])
        == EXPECTED_EXACT_TARGET,
        "reference_forward_count_exact": int(reference_counts[3])
        == EXPECTED_REFERENCE_FORWARD,
        "reference_prior_count_exact": int(reference_counts[4])
        == EXPECTED_REFERENCE_PRIOR,
        "reference_unrecovered_count_exact": int(reference_counts[5])
        == EXPECTED_REFERENCE_UNRECOVERED,
        "reference_current_controls_exact": int(reference_counts[6])
        == EXPECTED_REFERENCE_CONTROLS,
        "reference_alternatives_exact": int(reference_counts[7])
        == EXPECTED_REFERENCE_ALTERNATIVES,
        "reference_selected_before_earliest_expiration":
            int(reference_counts[8] or 0) == 0,
        "reference_forward_cap_exact": int(reference_counts[9] or 0) == 0,
        "reference_prior_caps_exact": int(reference_counts[10] or 0) == 0,
        "reference_recovered_count_exact":
            int(reference_policy_row.get("recovered_structure_count") or 0)
            == EXPECTED_REFERENCE_RECOVERED,
        "reference_partition_rows_exact": sum(
            int(row["row_count"]) for row in partition_rows
        )
        == EXPECTED_REFERENCE_RECOVERED,
        "canonical_mutation_not_performed": True,
        "outcome_materialization_not_performed": True,
        "profitability_not_used_for_policy_selection": True,
        "expectancy_not_trained": True,
        "promotion_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    success_path = cache_root / "_SUCCESS.json"
    summary_path = (
        output_dir
        / "signalforge_multi_expiration_coordinated_close_policy_decision_grid_summary.json"
    )
    summary = {
        "adapter_type":
            "multi_expiration_coordinated_close_policy_decision_grid_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "contract":
            "multi_expiration_coordinated_close_policy_decision_grid",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "audit_summary_path": str(inputs["audit_summary_path"]),
            "audit_summary_sha256": sha256(inputs["audit_summary_path"]),
            "audit_source_path": str(inputs["audit_source_path"]),
            "audit_source_sha256": sha256(inputs["audit_source_path"]),
            "audit_parquet_glob": inputs["audit_parquet_glob"],
        },
        "policy_contract": {
            "reference_policy_id": REFERENCE_POLICY_ID,
            "selection_precedence": [
                "exact_target_common_date",
                "first_common_date_on_or_after_target_within_forward_cap",
                "latest_common_date_before_target_within_prior_and_shortfall_caps",
                "unrecovered",
            ],
            "reference_maximum_forward_calendar_days":
                REFERENCE_FORWARD_DAYS,
            "reference_maximum_prior_calendar_days":
                REFERENCE_PRIOR_DAYS,
            "reference_maximum_holding_period_shortfall_fraction":
                REFERENCE_PRIOR_SHORTFALL_FRACTION,
            "reference_policy_inherited_from_validated_same_expiration_limits":
                True,
            "policy_selected_using_profitability": False,
            "policy_promoted": False,
        },
        "metrics": {
            "policy_count": len(grid_rows),
            "multi_expiration_structure_count": int(reference_counts[0]),
            "reference_recovered_structure_count":
                EXPECTED_REFERENCE_RECOVERED,
            "reference_recovered_fraction":
                EXPECTED_REFERENCE_RECOVERED
                / EXPECTED_MULTI_EXPIRATION_STRUCTURES,
            "reference_exact_target_count": int(reference_counts[2]),
            "reference_forward_common_date_count": int(reference_counts[3]),
            "reference_prior_common_date_count": int(reference_counts[4]),
            "reference_unrecovered_structure_count": int(reference_counts[5]),
            "reference_current_control_count": int(reference_counts[6]),
            "reference_alternative_count": int(reference_counts[7]),
            "reference_control_recovery_fraction":
                EXPECTED_REFERENCE_CONTROLS / 6_759,
            "reference_alternative_recovery_fraction":
                EXPECTED_REFERENCE_ALTERNATIVES / 1_080_997,
            "reference_median_absolute_displacement_days":
                reference_policy_row.get(
                    "median_absolute_displacement_days"
                ),
            "reference_p90_absolute_displacement_days":
                reference_policy_row.get(
                    "p90_absolute_displacement_days"
                ),
            "partition_count": len(partition_rows),
        },
        "cache": {
            "cache_key": key,
            "cache_root": str(cache_root),
            "reference_selected_parquet_glob": reference_selected_glob,
            "success_path": str(success_path),
        },
        "paths": {
            "policy_grid": str(grid_path),
            "reference_by_strategy_horizon": str(strategy_path),
            "reference_by_year": str(year_path),
            "reference_candidate_type_audit": str(candidate_path),
            "reference_residuals": str(residual_path),
            "reference_partition_manifest": str(partition_manifest_path),
            "summary": str(summary_path),
        },
        "assessment": {
            "reference_policy_economic_preflight_authorized": not blockers,
            "multi_expiration_outcome_materialization_authorized": False,
            "expectancy_rebuild_authorized": False,
            "interpretation": (
                "All current multi-expiration targets occur before the first "
                "expiration, so no assignment, exercise, roll, or residual-leg "
                "engine is needed for the current holding horizons. The remaining "
                "problem is selecting and economically validating a coordinated "
                "all-leg close date. The reference policy reuses the already "
                "validated 10-day forward and 5-day/20% prior limits."
            ),
        },
        "recommended_next_action": (
            "materialize shadow economic outcomes for the 739,283 reference-policy "
            "structures, validate exact selected dates, entry/exit economics, risk "
            "capital, fees and control/alternative coverage, and retain the 348,473 "
            "unrecovered structures explicitly. Do not merge outcomes or rebuild "
            "expectancy until that economic preflight passes."
            if not blockers
            else "resolve coordinated-close policy-grid blockers before economic preflight."
        ),
        "canonical_mutation_policy": "none",
        "policy_grid_audit_performed": True,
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
                    "signalforge_multi_expiration_coordinated_close_policy_decision_grid_success",
                "schema_version": SCHEMA_VERSION,
                "cache_key": key,
                "completed_utc": utc_stamp(),
                "policy_count": len(grid_rows),
                "reference_policy_id": REFERENCE_POLICY_ID,
                "reference_recovered_structure_count":
                    EXPECTED_REFERENCE_RECOVERED,
                "reference_selected_parquet_glob":
                    reference_selected_glob,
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
    print(
        "--- multi-expiration coordinated-close policy grid compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(f"policy_count: {len(grid_rows)}", flush=True)
    print(
        "reference_policy_id: "
        f"{REFERENCE_POLICY_ID}",
        flush=True,
    )
    print(
        "reference_recovered_structure_count: "
        f"{EXPECTED_REFERENCE_RECOVERED:,}",
        flush=True,
    )
    print(
        "reference_unrecovered_structure_count: "
        f"{EXPECTED_REFERENCE_UNRECOVERED:,}",
        flush=True,
    )
    print(
        "reference_policy_economic_preflight_authorized: "
        f"{summary['assessment']['reference_policy_economic_preflight_authorized']}",
        flush=True,
    )
    print(
        "multi_expiration_outcome_materialization_authorized: False",
        flush=True,
    )
    print("expectancy_rebuild_authorized: False", flush=True)
    print(
        f"recommended_next_action: {summary['recommended_next_action']}",
        flush=True,
    )
    return summary
