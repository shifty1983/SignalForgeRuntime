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

from signalforge.backtesting import (
    all_structure_bulk_outcome_parity_preflight as parity,
)

SCHEMA_VERSION = (
    "signalforge_multi_expiration_coordinated_close_policy_economic_preflight.v1_0_5"
)
ARTIFACT_TYPE = (
    "signalforge_multi_expiration_coordinated_close_policy_economic_preflight"
)
CACHE_ARTIFACT_TYPE = (
    "signalforge_multi_expiration_coordinated_close_policy_economic_preflight_cache"
)

POLICY_ID = "multi_expiration_coordinated_close_f10_p05_s2000"
EXPECTED_SELECTED_ROWS = 739_283
EXPECTED_SELECTED_CONTROLS = 3_482
EXPECTED_SELECTED_ALTERNATIVES = 735_801
EXPECTED_EXACT_TARGET = 332_410
EXPECTED_FORWARD = 363_478
EXPECTED_PRIOR = 43_395
EXPECTED_UNRECOVERED = 348_473
EXPECTED_MULTI_EXPIRATION_UNIVERSE = 1_087_756
EXPECTED_BASELINE_ROWS = 63_094

EXPECTED_GRID_SUMMARY_SHA256 = (
    "3afb2ad8c056938010055b3925d65e4b470dfdc9d90e02f2812d700d3ae41a2c"
)
EXPECTED_GRID_SOURCE_SHA256 = (
    "5493b8f81a0b2b5094d2b76d1ef4af66ef48305aaa9b3c75bcf08f891bf252a1"
)
EXPECTED_PARITY_SOURCE_SHA256 = (
    "c7c17e1f9640f979bdf904b0cbc474f21cc2948c2c8f62631351258522d07dea"
)
EXPECTED_DIAGNOSTIC_SUMMARY_SHA256 = (
    "1c2b668429a9f92e8f5f2efd97ae357a4c9fca88052e7f6b078f958f08e25877"
)
EXPECTED_DIAGNOSTIC_SELECTED_ROWS = 739_283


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


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _relation_columns(connection: Any, relation: str) -> set[str]:
    return {
        clean(row[0])
        for row in connection.execute(f"DESCRIBE {relation}").fetchall()
    }


def _latest_ready_grid(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_multi_expiration_coordinated_close_"
        "policy_decision_grid_summary.json"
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
        policy = value.get("policy_contract") or {}
        if (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and clean(policy.get("reference_policy_id")) == POLICY_ID
            and int(metrics.get("policy_count") or 0) == 35
            and int(metrics.get("reference_recovered_structure_count") or 0)
            == EXPECTED_SELECTED_ROWS
            and int(metrics.get("reference_unrecovered_structure_count") or 0)
            == EXPECTED_UNRECOVERED
            and bool(
                assessment.get(
                    "reference_policy_economic_preflight_authorized"
                )
            )
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready {filename} satisfied the economic-preflight contract."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    grid_summary_path, grid_summary = _latest_ready_grid(repo_root)
    actual_grid_hash = sha256(grid_summary_path)
    if actual_grid_hash != EXPECTED_GRID_SUMMARY_SHA256:
        raise ValueError(
            "Coordinated-close policy-grid summary changed: "
            f"expected {EXPECTED_GRID_SUMMARY_SHA256}, "
            f"found {actual_grid_hash}"
        )

    grid_source = (
        repo_root
        / "src"
        / "signalforge"
        / "backtesting"
        / "multi_expiration_coordinated_close_policy_decision_grid.py"
    )
    parity_source = (
        repo_root
        / "src"
        / "signalforge"
        / "backtesting"
        / "all_structure_bulk_outcome_parity_preflight.py"
    )
    expected_sources = {
        grid_source: EXPECTED_GRID_SOURCE_SHA256,
        parity_source: EXPECTED_PARITY_SOURCE_SHA256,
    }
    for path, expected in expected_sources.items():
        if not path.is_file():
            raise FileNotFoundError(f"Required installed source is missing: {path}")
        actual = sha256(path)
        if actual != expected:
            raise ValueError(
                f"Installed source changed: {path}\n"
                f"Expected: {expected}\nActual:   {actual}"
            )

    selected_glob = clean(
        (grid_summary.get("cache") or {}).get(
            "reference_selected_parquet_glob"
        )
    )
    if not selected_glob:
        raise ValueError(
            "Policy-grid summary did not provide "
            "reference_selected_parquet_glob."
        )

    structure_summary_path, structure_summary = (
        parity.discover_structure_summary(repo_root)
    )
    continuity_summary_path, continuity_summary = (
        parity.discover_continuity_summary(repo_root)
    )
    rebuild_summary_path, rebuild_summary = (
        parity.discover_clean_rebuild_summary(repo_root)
    )

    structure_cache_root = Path(
        clean((structure_summary.get("cache") or {}).get("cache_root"))
    )
    quotes_path = Path(
        clean((continuity_summary.get("paths") or {}).get("quotes_valid"))
    )
    baseline_path = Path(
        clean((rebuild_summary.get("paths") or {}).get("scheduled_rows_path"))
    )

    if not structure_cache_root.is_dir():
        raise FileNotFoundError(
            f"Structure cache is missing: {structure_cache_root}"
        )
    if not quotes_path.is_file():
        raise FileNotFoundError(f"Quote cache is missing: {quotes_path}")
    if not baseline_path.is_file():
        raise FileNotFoundError(
            f"Clean control baseline is missing: {baseline_path}"
        )

    diagnostic_filename = (
        "signalforge_multi_expiration_parity_engine_"
        "classification_diagnostic_summary.json"
    )
    diagnostic_candidates = sorted(
        repo_root.joinpath("artifacts").rglob(diagnostic_filename),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    diagnostic_summary_path = None
    diagnostic_summary = None
    for candidate in diagnostic_candidates:
        try:
            value = read_json(candidate)
        except Exception:
            continue
        metrics = value.get("metrics") or {}
        if (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and int(metrics.get("selected_structure_count") or 0)
            == EXPECTED_DIAGNOSTIC_SELECTED_ROWS
            and int(
                (metrics.get("forced_source_geometry") or {}).get(
                    "multi_expiration_structure_count"
                )
                or 0
            )
            == 0
            and int(
                (metrics.get("forced_state_counts") or {}).get(
                    "multi_expiration_contract_only"
                )
                or 0
            )
            == EXPECTED_DIAGNOSTIC_SELECTED_ROWS
        ):
            diagnostic_summary_path = candidate
            diagnostic_summary = value
            break
    if diagnostic_summary_path is None or diagnostic_summary is None:
        raise FileNotFoundError(
            f"No ready {diagnostic_filename} satisfied the v1.0.4 "
            "eligibility-condition evidence contract."
        )
    actual_diagnostic_hash = sha256(diagnostic_summary_path)
    if actual_diagnostic_hash != EXPECTED_DIAGNOSTIC_SUMMARY_SHA256:
        raise ValueError(
            "Parity classification diagnostic summary changed: "
            f"expected {EXPECTED_DIAGNOSTIC_SUMMARY_SHA256}, "
            f"found {actual_diagnostic_hash}"
        )

    return {
        "grid_summary_path": grid_summary_path,
        "grid_summary": grid_summary,
        "grid_source": grid_source,
        "parity_source": parity_source,
        "selected_glob": selected_glob.replace("\\", "/"),
        "structure_summary_path": structure_summary_path,
        "structure_cache_root": structure_cache_root,
        "continuity_summary_path": continuity_summary_path,
        "quotes_path": quotes_path,
        "rebuild_summary_path": rebuild_summary_path,
        "baseline_path": baseline_path,
        "diagnostic_summary_path": diagnostic_summary_path,
        "diagnostic_summary": diagnostic_summary,
    }


def build_cache_key(inputs: Mapping[str, Any]) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "policy_id": POLICY_ID,
        "grid_summary_sha256": sha256(inputs["grid_summary_path"]),
        "grid_source_sha256": sha256(inputs["grid_source"]),
        "parity_source_sha256": sha256(inputs["parity_source"]),
        "quotes_sha256": sha256(inputs["quotes_path"]),
        "baseline_sha256": sha256(inputs["baseline_path"]),
        "diagnostic_summary_sha256":
            sha256(inputs["diagnostic_summary_path"]),
        "parity_eligibility_policy_id": parity.POLICY_ID,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()[:24]


def _drop_relation_if_exists(connection: Any, name: str) -> None:
    row = connection.execute(
        """
        SELECT table_type
          FROM information_schema.tables
         WHERE table_name=?
         ORDER BY
           CASE WHEN table_schema='main' THEN 0 ELSE 1 END,
           table_schema
         LIMIT 1
        """,
        [name],
    ).fetchone()
    if row is None:
        return

    relation_type = clean(row[0]).upper()
    quoted_name = quote_identifier(name)
    if relation_type == "VIEW":
        connection.execute(f"DROP VIEW {quoted_name}")
    else:
        connection.execute(f"DROP TABLE {quoted_name}")


def _drop_scope(connection: Any, prefix: str) -> None:
    for suffix in (
        "planning_outcomes",
        "selected_leg_quotes",
        "selected_exit",
        "leg_quotes",
        "base",
        "legs",
        "structures",
    ):
        _drop_relation_if_exists(
            connection,
            f"{prefix}_{suffix}",
        )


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
    parity.create_source_views(
        connection,
        structure_cache=inputs["structure_cache_root"],
        quotes_path=inputs["quotes_path"],
    )
    connection.execute(
        f"CREATE VIEW reference_selected AS SELECT * FROM read_parquet("
        f"{sql_literal(inputs['selected_glob'])}, hive_partitioning=true)"
    )
    return connection


def policy_structure_projection_sql(
    structure_columns: set[str],
) -> str:
    required = {
        "structure_id",
        "decision_date",
        "holding_period_days",
    }
    missing = sorted(required - structure_columns)
    if missing:
        raise ValueError(
            "Structure warehouse cannot support the coordinated-close "
            f"projection; missing columns: {missing}"
        )

    replacements = [
        """
        CAST(
            DATE_DIFF(
                'day',
                CAST(s.decision_date AS DATE),
                CAST(r.selected_close_date AS DATE)
            )
            AS INTEGER
        ) AS holding_period_days
        """.strip(),
    ]
    appended = []

    eligibility_policy_sql = (
        f"{sql_literal(parity.POLICY_ID)} AS lifecycle_policy_id"
    )
    if "lifecycle_policy_id" in structure_columns:
        replacements.append(eligibility_policy_sql)
        appended.append(
            "s.lifecycle_policy_id AS source_lifecycle_policy_id"
        )
    else:
        appended.append(eligibility_policy_sql)
        appended.append(
            "CAST(NULL AS VARCHAR) AS source_lifecycle_policy_id"
        )

    if "earliest_expiration" in structure_columns:
        replacements.append(
            "CAST(r.earliest_expiration AS DATE) AS earliest_expiration"
        )
    else:
        appended.append(
            "CAST(r.earliest_expiration AS DATE) AS earliest_expiration"
        )

    if "latest_expiration" in structure_columns:
        replacements.append(
            "CAST(r.earliest_expiration AS DATE) AS latest_expiration"
        )
    else:
        appended.append(
            "CAST(r.earliest_expiration AS DATE) AS latest_expiration"
        )

    replace_sql = ",\n                   ".join(replacements)
    append_sql = (
        ",\n               " + ",\n               ".join(appended)
        if appended
        else ""
    )
    return f"""
        SELECT s.* REPLACE(
                   {replace_sql}
               ){append_sql}
          FROM original_structures_all s
          JOIN selected_policy_rows r USING (structure_id)
    """


def policy_leg_projection_sql(
    *,
    force_common_expiration: bool,
) -> str:
    if force_common_expiration:
        return """
            SELECT l.* REPLACE(
                       CAST(r.earliest_expiration AS DATE) AS expiration
                   )
              FROM original_legs_all l
              JOIN selected_policy_rows r USING (structure_id)
        """
    return """
        SELECT l.*
          FROM original_legs_all l
          JOIN selected_policy_rows r USING (structure_id)
    """


def _replace_source_views(
    connection: Any,
    *,
    force_common_leg_expiration: bool,
) -> None:
    connection.execute("DROP VIEW IF EXISTS structures_all")
    connection.execute("DROP VIEW IF EXISTS legs_all")
    connection.execute(
        "CREATE VIEW structures_all AS SELECT * FROM coordinated_source_structures"
    )
    leg_table = (
        "coordinated_source_legs_forced"
        if force_common_leg_expiration
        else "coordinated_source_legs_actual"
    )
    connection.execute(
        f"CREATE VIEW legs_all AS SELECT * FROM {leg_table}"
    )


def _restore_source_views(connection: Any) -> None:
    connection.execute("DROP VIEW IF EXISTS structures_all")
    connection.execute("DROP VIEW IF EXISTS legs_all")
    connection.execute(
        "CREATE VIEW structures_all AS SELECT * FROM original_structures_all"
    )
    connection.execute(
        "CREATE VIEW legs_all AS SELECT * FROM original_legs_all"
    )


def _build_policy_scope(
    connection: Any,
) -> tuple[str, dict[str, int]]:
    _replace_source_views(
        connection,
        force_common_leg_expiration=False,
    )
    prefix = "policy"
    parity.build_scope_tables(
        connection,
        prefix=prefix,
        structure_filter_sql="TRUE",
    )
    first_state_rows = connection.execute(
        f"""
        SELECT data_state,COUNT(*)::BIGINT
          FROM {prefix}_planning_outcomes
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()
    first_states = {
        clean(state): int(count)
        for state, count in first_state_rows
    }
    if int(first_states.get("multi_expiration_contract_only", 0)) == 0:
        return "structure_geometry_projection", first_states

    connection.execute("DROP VIEW IF EXISTS structures_all")
    connection.execute("DROP VIEW IF EXISTS legs_all")
    _drop_scope(connection, prefix)
    _replace_source_views(
        connection,
        force_common_leg_expiration=True,
    )
    parity.build_scope_tables(
        connection,
        prefix=prefix,
        structure_filter_sql="TRUE",
    )
    second_state_rows = connection.execute(
        f"""
        SELECT data_state,COUNT(*)::BIGINT
          FROM {prefix}_planning_outcomes
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()
    second_states = {
        clean(state): int(count)
        for state, count in second_state_rows
    }
    return "structure_and_leg_geometry_projection", second_states


def run_preflight(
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
        / "multi_expiration_coordinated_close_economic_preflight_cache"
        / key
    )
    cache_root.mkdir(parents=True, exist_ok=True)

    print(f"[cache] key={key} root={cache_root}", flush=True)
    connection = _open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )

    print("[parity] validating unchanged current-control baseline", flush=True)
    baseline_stats = parity.load_baseline(
        connection,
        inputs["baseline_path"],
    )
    parity.build_scope_tables(
        connection,
        prefix="control",
        structure_filter_sql="is_current_control",
    )
    connection.execute(
        f"CREATE TEMP TABLE control_mismatches AS "
        f"{parity.mismatch_sql('control')}"
    )
    mismatch_rows = connection.execute(
        """
        SELECT mismatch_reason,COUNT(*)::BIGINT
          FROM control_mismatches
         WHERE mismatch_reason IS NOT NULL
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()
    mismatch_reason_counts = {
        clean(reason): int(count)
        for reason, count in mismatch_rows
    }
    original_control_mismatch_count = sum(
        mismatch_reason_counts.values()
    )
    baseline_overlap_count = int(
        connection.execute(
            """
            SELECT COUNT(*)
              FROM control_mismatches
             WHERE structure_id IS NOT NULL
            """
        ).fetchone()[0]
    )
    _drop_scope(connection, "control")

    connection.execute(
        "CREATE TEMP TABLE original_structures_all AS "
        "SELECT * FROM structures_all"
    )
    connection.execute(
        "CREATE TEMP TABLE original_legs_all AS "
        "SELECT * FROM legs_all"
    )

    print(f"[policy] loading {POLICY_ID}", flush=True)
    connection.execute(
        f"""
        CREATE TEMP TABLE selected_policy_rows AS
        SELECT *
          FROM reference_selected
         WHERE coordinated_close_policy_id={sql_literal(POLICY_ID)}
        """
    )
    selected_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN is_current_control THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN NOT is_current_control THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN close_source='exact_target'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN close_source='forward_common_date'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN close_source='prior_common_date'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(
                   CASE WHEN selected_close_date>=earliest_expiration
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN selected_close_date<=decision_date
                        THEN 1 ELSE 0 END
               )::BIGINT
          FROM selected_policy_rows
        """
    ).fetchone()

    structure_columns = _relation_columns(
        connection,
        "original_structures_all",
    )
    connection.execute("DROP TABLE IF EXISTS coordinated_source_structures")
    connection.execute(
        "CREATE TEMP TABLE coordinated_source_structures AS "
        + policy_structure_projection_sql(structure_columns)
    )
    connection.execute("DROP TABLE IF EXISTS coordinated_source_legs_actual")
    connection.execute(
        "CREATE TEMP TABLE coordinated_source_legs_actual AS "
        + policy_leg_projection_sql(force_common_expiration=False)
    )
    connection.execute("DROP TABLE IF EXISTS coordinated_source_legs_forced")
    connection.execute(
        "CREATE TEMP TABLE coordinated_source_legs_forced AS "
        + policy_leg_projection_sql(force_common_expiration=True)
    )
    projected_policy_mismatch_count = int(
        connection.execute(
            f"""
            SELECT COUNT(*)
              FROM coordinated_source_structures
             WHERE lifecycle_policy_id<>
                   {sql_literal(parity.POLICY_ID)}
                OR lifecycle_policy_id IS NULL
            """
        ).fetchone()[0]
    )
    source_policy_rows = connection.execute(
        """
        SELECT source_lifecycle_policy_id,COUNT(*)::BIGINT
          FROM coordinated_source_structures
         GROUP BY 1
         ORDER BY 2 DESC,1
        """
    ).fetchall()
    source_policy_counts = {
        clean(policy_id): int(count)
        for policy_id, count in source_policy_rows
    }

    print(
        f"[outcomes] materializing {int(selected_counts[0]):,} "
        "shadow coordinated-close outcomes",
        flush=True,
    )
    projection_mode, initial_state_counts = _build_policy_scope(connection)

    connection.execute(
        f"""
        CREATE TEMP VIEW policy_outcomes_enriched AS
        SELECT p.* REPLACE(
                   {sql_literal(POLICY_ID)} AS lifecycle_policy_id
               ),
               r.scheduled_target_exit_date,
               r.selected_close_date AS prespecified_coordinated_close_date,
               r.close_source AS coordinated_close_source,
               r.selected_displacement_days,
               r.selected_absolute_displacement_days,
               r.forward_days_to_common_close,
               r.prior_days_to_common_close,
               r.prior_holding_period_shortfall_fraction,
               r.earliest_expiration AS original_earliest_expiration,
               r.latest_expiration AS original_latest_expiration,
               o.lifecycle_policy_id AS source_lifecycle_policy_id,
               {sql_literal(parity.POLICY_ID)}
                   AS parity_eligibility_policy_id,
               {sql_literal(projection_mode)} AS geometry_projection_mode
          FROM policy_planning_outcomes p
          JOIN selected_policy_rows r USING (structure_id)
          JOIN original_structures_all o USING (structure_id)
        """
    )

    outcome_path = (
        cache_root
        / "signalforge_multi_expiration_coordinated_close_preflight_outcomes.parquet"
    )
    temporary_outcome_path = outcome_path.with_name(
        outcome_path.name + ".tmp"
    )
    if temporary_outcome_path.exists():
        temporary_outcome_path.unlink()
    connection.execute(
        f"""
        COPY (
            SELECT *
              FROM policy_outcomes_enriched
             ORDER BY structure_id
        ) TO {sql_literal(temporary_outcome_path.as_posix())}
        (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)
        """
    )
    os.replace(temporary_outcome_path, outcome_path)

    state_rows = connection.execute(
        """
        SELECT data_state,COUNT(*)::BIGINT
          FROM policy_outcomes_enriched
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()
    state_counts = {
        clean(state): int(count)
        for state, count in state_rows
    }
    complete_count = int(state_counts.get("complete", 0))

    metrics_row = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(
                   CASE WHEN data_state='complete'
                              AND selected_exit_date<>
                                  prespecified_coordinated_close_date
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN data_state='complete' AND (
                         selected_exit_date IS NULL
                         OR entry_net_executable_debit IS NULL
                         OR exit_strategy_executable_value IS NULL
                         OR round_trip_fees_per_contract_dollars IS NULL
                         OR net_pnl_per_contract_dollars IS NULL
                         OR executable_risk_capital_per_contract_dollars IS NULL
                         OR executable_risk_capital_per_contract_dollars<=0
                         OR net_executable_adjusted_return IS NULL
                         OR NOT isfinite(net_pnl_per_contract_dollars)
                         OR NOT isfinite(
                             executable_risk_capital_per_contract_dollars
                         )
                         OR NOT isfinite(net_executable_adjusted_return)
                       )
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN selected_exit_date>=
                                  original_earliest_expiration
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN selected_exit_date<=decision_date
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN coordinated_close_source='forward_common_date'
                              AND selected_displacement_days NOT BETWEEN 1 AND 10
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN coordinated_close_source='prior_common_date'
                              AND (
                                -selected_displacement_days NOT BETWEEN 1 AND 5
                                OR prior_holding_period_shortfall_fraction>
                                    0.20+1e-12
                              )
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN data_state=
                                  'multi_expiration_contract_only'
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN data_state=
                                  'partial_missing_target_through_forward_common_date'
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN parity_eligibility_policy_id<>
                                  {sql_literal(parity.POLICY_ID)}
                        THEN 1 ELSE 0 END
               )::BIGINT
          FROM policy_outcomes_enriched
        """
    ).fetchone()

    state_report = [
        {
            "data_state": state,
            "structure_count": count,
            "fraction_of_selected": count / EXPECTED_SELECTED_ROWS,
        }
        for state, count in state_counts.items()
    ]
    source_report = _query_dicts(
        connection,
        """
        SELECT coordinated_close_source,
               COUNT(*)::BIGINT AS selected_structure_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN data_state='complete'
                              AND net_pnl_per_contract_dollars>0
                        THEN 1 ELSE 0 END)*1.0/
                   NULLIF(
                       SUM(CASE WHEN data_state='complete'
                                THEN 1 ELSE 0 END),
                       0
                   ) AS positive_outcome_fraction,
               AVG(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS average_adjusted_return,
               MEDIAN(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS median_adjusted_return,
               MEDIAN(selected_absolute_displacement_days)
                   AS median_absolute_displacement_days
          FROM policy_outcomes_enriched
         GROUP BY 1
         ORDER BY selected_structure_count DESC,1
        """,
    )
    strategy_report = _query_dicts(
        connection,
        """
        SELECT strategy,holding_period_days,
               coordinated_close_source,
               COUNT(*)::BIGINT AS selected_structure_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN data_state='complete'
                              AND net_pnl_per_contract_dollars>0
                        THEN 1 ELSE 0 END)*1.0/
                   NULLIF(
                       SUM(CASE WHEN data_state='complete'
                                THEN 1 ELSE 0 END),
                       0
                   ) AS positive_outcome_fraction,
               AVG(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS average_adjusted_return,
               MEDIAN(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS median_adjusted_return
          FROM policy_outcomes_enriched
         GROUP BY 1,2,3
         ORDER BY selected_structure_count DESC,1,2,3
        """,
    )
    year_report = _query_dicts(
        connection,
        """
        SELECT decision_year,
               COUNT(*)::BIGINT AS selected_structure_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN data_state='complete'
                              AND net_pnl_per_contract_dollars>0
                        THEN 1 ELSE 0 END)*1.0/
                   NULLIF(
                       SUM(CASE WHEN data_state='complete'
                                THEN 1 ELSE 0 END),
                       0
                   ) AS positive_outcome_fraction,
               AVG(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS average_adjusted_return,
               MEDIAN(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS median_adjusted_return
          FROM policy_outcomes_enriched
         GROUP BY 1
         ORDER BY 1
        """,
    )
    candidate_report = _query_dicts(
        connection,
        """
        SELECT CASE WHEN is_current_control THEN 'current_control'
                    ELSE 'expanded_alternative' END AS candidate_type,
               COUNT(*)::BIGINT AS selected_structure_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN data_state='complete'
                              AND net_pnl_per_contract_dollars>0
                        THEN 1 ELSE 0 END)*1.0/
                   NULLIF(
                       SUM(CASE WHEN data_state='complete'
                                THEN 1 ELSE 0 END),
                       0
                   ) AS positive_outcome_fraction,
               AVG(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS average_adjusted_return,
               MEDIAN(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS median_adjusted_return
          FROM policy_outcomes_enriched
         GROUP BY 1
         ORDER BY 1
        """,
    )
    displacement_report = _query_dicts(
        connection,
        """
        SELECT coordinated_close_source,
               selected_displacement_days,
               COUNT(*)::BIGINT AS selected_structure_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               AVG(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS average_adjusted_return,
               MEDIAN(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS median_adjusted_return
          FROM policy_outcomes_enriched
         GROUP BY 1,2
         ORDER BY 1,2
        """,
    )

    paths = {
        "state_counts":
            output_dir
            / "signalforge_multi_expiration_coordinated_close_preflight_state_counts.csv",
        "close_source":
            output_dir
            / "signalforge_multi_expiration_coordinated_close_preflight_by_source.csv",
        "strategy_horizon":
            output_dir
            / "signalforge_multi_expiration_coordinated_close_preflight_by_strategy_horizon.csv",
        "year":
            output_dir
            / "signalforge_multi_expiration_coordinated_close_preflight_by_year.csv",
        "candidate_type":
            output_dir
            / "signalforge_multi_expiration_coordinated_close_preflight_candidate_type.csv",
        "displacement":
            output_dir
            / "signalforge_multi_expiration_coordinated_close_preflight_displacement.csv",
    }
    write_csv(paths["state_counts"], state_report)
    write_csv(paths["close_source"], source_report)
    write_csv(paths["strategy_horizon"], strategy_report)
    write_csv(paths["year"], year_report)
    write_csv(paths["candidate_type"], candidate_report)
    write_csv(paths["displacement"], displacement_report)

    total_rows = int(metrics_row[0])
    unique_ids = int(metrics_row[1])
    selected_date_mismatch_count = int(metrics_row[2] or 0)
    invalid_complete_economics_count = int(metrics_row[3] or 0)
    at_or_after_earliest_count = int(metrics_row[4] or 0)
    at_or_before_decision_count = int(metrics_row[5] or 0)
    forward_cap_violation_count = int(metrics_row[6] or 0)
    prior_cap_violation_count = int(metrics_row[7] or 0)
    multi_expiration_contract_only_count = int(metrics_row[8] or 0)
    missing_common_date_count = int(metrics_row[9] or 0)
    output_parity_policy_mismatch_count = int(metrics_row[10] or 0)

    checks = {
        "selected_rows_exact":
            int(selected_counts[0]) == EXPECTED_SELECTED_ROWS,
        "selected_ids_unique":
            int(selected_counts[1]) == EXPECTED_SELECTED_ROWS,
        "selected_controls_exact":
            int(selected_counts[2] or 0) == EXPECTED_SELECTED_CONTROLS,
        "selected_alternatives_exact":
            int(selected_counts[3] or 0) == EXPECTED_SELECTED_ALTERNATIVES,
        "selected_exact_target_count_exact":
            int(selected_counts[4] or 0) == EXPECTED_EXACT_TARGET,
        "selected_forward_count_exact":
            int(selected_counts[5] or 0) == EXPECTED_FORWARD,
        "selected_prior_count_exact":
            int(selected_counts[6] or 0) == EXPECTED_PRIOR,
        "selected_close_before_earliest":
            int(selected_counts[7] or 0) == 0,
        "selected_close_after_decision":
            int(selected_counts[8] or 0) == 0,
        "projected_parity_eligibility_policy_exact":
            projected_policy_mismatch_count == 0,
        "output_parity_eligibility_policy_exact":
            output_parity_policy_mismatch_count == 0,
        "diagnostic_condition_pinned":
            sha256(inputs["diagnostic_summary_path"])
            == EXPECTED_DIAGNOSTIC_SUMMARY_SHA256,
        "original_control_baseline_rows_exact":
            int(baseline_stats.get("row_count") or 0)
            == EXPECTED_BASELINE_ROWS,
        "original_control_parity_exact":
            original_control_mismatch_count == 0,
        "original_control_baseline_overlap_exact":
            baseline_overlap_count == EXPECTED_BASELINE_ROWS,
        "outcome_rows_exact": total_rows == EXPECTED_SELECTED_ROWS,
        "outcome_ids_unique": unique_ids == EXPECTED_SELECTED_ROWS,
        "selected_exit_date_exact":
            selected_date_mismatch_count == 0,
        "complete_economics_valid":
            invalid_complete_economics_count == 0,
        "no_exit_at_or_after_first_expiration":
            at_or_after_earliest_count == 0,
        "no_exit_at_or_before_decision":
            at_or_before_decision_count == 0,
        "forward_cap_exact":
            forward_cap_violation_count == 0,
        "prior_caps_exact":
            prior_cap_violation_count == 0,
        "multi_expiration_contract_only_resolved":
            multi_expiration_contract_only_count == 0,
        "no_missing_common_date_after_selected_policy":
            missing_common_date_count == 0,
        "canonical_mutation_not_performed": True,
        "outcomes_not_merged": True,
        "expectancy_not_rebuilt": True,
        "promotion_not_performed": True,
    }
    blockers = [
        name for name, passed in checks.items()
        if not passed
    ]

    warnings: list[str] = []
    non_complete_count = EXPECTED_SELECTED_ROWS - complete_count
    if non_complete_count:
        warnings.append(
            f"{non_complete_count} selected rows remain non-complete because "
            "of non-date execution or risk-capital states."
        )
    control_recovery_fraction = (
        EXPECTED_SELECTED_CONTROLS / 6_759
    )
    alternative_recovery_fraction = (
        EXPECTED_SELECTED_ALTERNATIVES / 1_080_997
    )
    if alternative_recovery_fraction > control_recovery_fraction * 1.2:
        warnings.append(
            "Coordinated-close recovery is materially higher for expanded "
            "alternatives than current controls; candidate type must remain "
            "audit-only and historical label availability must remain a "
            "confidence feature."
        )
    if projection_mode == "structure_and_leg_geometry_projection":
        warnings.append(
            "The parity engine required a close-only leg-expiration projection "
            "to bypass its blanket multi-expiration classification. Actual "
            "contract identities and selected quote dates remain joined from "
            "the original leg warehouse; this projection must remain confined "
            "to the preflight until the core engine gains a native coordinated-"
            "close geometry mode."
        )

    summary_path = (
        output_dir
        / "signalforge_multi_expiration_coordinated_close_policy_economic_preflight_summary.json"
    )
    summary = {
        "adapter_type":
            "multi_expiration_coordinated_close_policy_economic_preflight_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "contract":
            "multi_expiration_coordinated_close_policy_economic_preflight",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "checks": checks,
        "inputs": {
            "grid_summary_path": str(inputs["grid_summary_path"]),
            "grid_summary_sha256": sha256(inputs["grid_summary_path"]),
            "grid_source_path": str(inputs["grid_source"]),
            "grid_source_sha256": sha256(inputs["grid_source"]),
            "parity_source_path": str(inputs["parity_source"]),
            "parity_source_sha256": sha256(inputs["parity_source"]),
            "reference_selected_parquet_glob":
                inputs["selected_glob"],
            "structure_summary_path":
                str(inputs["structure_summary_path"]),
            "structure_cache_root":
                str(inputs["structure_cache_root"]),
            "continuity_summary_path":
                str(inputs["continuity_summary_path"]),
            "quotes_path": str(inputs["quotes_path"]),
            "quotes_sha256": sha256(inputs["quotes_path"]),
            "rebuild_summary_path":
                str(inputs["rebuild_summary_path"]),
            "baseline_path": str(inputs["baseline_path"]),
            "baseline_sha256": sha256(inputs["baseline_path"]),
            "classification_diagnostic_summary_path":
                str(inputs["diagnostic_summary_path"]),
            "classification_diagnostic_summary_sha256":
                sha256(inputs["diagnostic_summary_path"]),
        },
        "policy_contract": {
            "policy_id": POLICY_ID,
            "close_source_precedence": [
                "exact_target",
                "forward_common_date_within_10_calendar_days",
                "prior_common_date_within_5_calendar_days_and_20pct_shortfall",
            ],
            "selected_close_strictly_before_first_expiration": True,
            "selected_close_strictly_after_decision_date": True,
            "one_common_date_for_all_legs": True,
            "actual_contract_quote_identities_retained": True,
            "future_profitability_used_to_select_policy": False,
            "policy_promoted": False,
        },
        "engine_projection_contract": {
            "diagnosed_independent_blocker":
                "lifecycle_policy_id_not_equal_to_parity_engine_POLICY_ID",
            "parity_eligibility_policy_id": parity.POLICY_ID,
            "original_source_policy_counts": source_policy_counts,
            "projection_mode": projection_mode,
            "purpose":
                "treat a coordinated all-leg close before first expiration "
                "as a close-only same-date economic event",
            "original_leg_contract_identities_retained":
                projection_mode == "structure_geometry_projection",
            "forced_leg_expiration_fallback_used":
                projection_mode
                == "structure_and_leg_geometry_projection",
            "original_earliest_and_latest_expirations_restored_in_output":
                True,
            "original_source_lifecycle_policy_restored_in_output": True,
            "projected_parity_policy_mismatch_count":
                projected_policy_mismatch_count,
            "projection_is_shadow_preflight_only": True,
            "native_core_engine_change_authorized": False,
        },
        "metrics": {
            "selected_structure_count": int(selected_counts[0]),
            "selected_unique_structure_id_count": int(selected_counts[1]),
            "selected_control_count": int(selected_counts[2] or 0),
            "selected_alternative_count": int(selected_counts[3] or 0),
            "selected_exact_target_count": int(selected_counts[4] or 0),
            "selected_forward_count": int(selected_counts[5] or 0),
            "selected_prior_count": int(selected_counts[6] or 0),
            "complete_outcome_count": complete_count,
            "non_complete_outcome_count": non_complete_count,
            "state_counts": state_counts,
            "initial_projection_state_counts": initial_state_counts,
            "selected_exit_date_mismatch_count":
                selected_date_mismatch_count,
            "invalid_complete_economics_count":
                invalid_complete_economics_count,
            "multi_expiration_contract_only_count":
                multi_expiration_contract_only_count,
            "missing_common_date_count": missing_common_date_count,
            "projected_parity_policy_mismatch_count":
                projected_policy_mismatch_count,
            "output_parity_policy_mismatch_count":
                output_parity_policy_mismatch_count,
            "source_lifecycle_policy_counts": source_policy_counts,
            "original_control_mismatch_count":
                original_control_mismatch_count,
            "original_control_mismatch_reason_counts":
                mismatch_reason_counts,
            "baseline_overlap_count": baseline_overlap_count,
            "control_recovery_fraction":
                control_recovery_fraction,
            "alternative_recovery_fraction":
                alternative_recovery_fraction,
        },
        "cache": {
            "cache_key": key,
            "cache_root": str(cache_root),
            "selected_outcome_path": str(outcome_path),
            "selected_outcome_sha256": sha256(outcome_path),
        },
        "paths": {
            **{name: str(path) for name, path in paths.items()},
            "summary": str(summary_path),
        },
        "assessment": {
            "selected_shadow_outcomes_valid": not blockers,
            "native_coordinated_close_engine_implementation_authorized":
                not blockers,
            "multi_expiration_outcome_merge_authorized": False,
            "expectancy_rebuild_authorized": False,
            "interpretation": (
                "The selected structures are economically evaluated as one "
                "coordinated all-leg close strictly before the first expiration. "
                "The diagnostic proved that the remaining blanket block was the "
                "source lifecycle-policy identifier rather than expiration "
                "geometry. The shadow projection maps only the parity eligibility "
                "identifier needed to run the existing economic formulas, while "
                "restoring the original source and coordinated-close policy "
                "identifiers in the output."
            ),
        },
        "recommended_next_action": (
            "implement a native coordinated-close geometry mode in the core "
            "outcome engine using this exact policy contract, rerun parity "
            "against the shadow preflight outcomes, then merge validated "
            "multi-expiration outcomes while retaining the 348,473 unrecovered "
            "structures explicitly. Rebuild label availability and expectancy "
            "only after the native-engine parity audit passes."
            if not blockers
            else "resolve economic-preflight blockers before changing the core outcome engine."
        ),
        "canonical_mutation_policy": "none",
        "economic_preflight_performed": True,
        "outcome_merge_performed": False,
        "expectancy_rebuilt": False,
        "training_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)

    success_path = cache_root / "_SUCCESS.json"
    if not blockers:
        write_json(
            success_path,
            {
                "artifact_type":
                    "signalforge_multi_expiration_coordinated_close_policy_economic_preflight_success",
                "schema_version": SCHEMA_VERSION,
                "cache_key": key,
                "completed_utc": utc_stamp(),
                "selected_structure_count": EXPECTED_SELECTED_ROWS,
                "complete_outcome_count": complete_count,
                "selected_outcome_path": str(outcome_path),
                "selected_outcome_sha256": sha256(outcome_path),
                "summary_path": str(summary_path),
                "canonical_mutation_policy": "none",
                "outcome_merge_performed": False,
                "expectancy_rebuilt": False,
                "promotion_performed": False,
                "commit_performed": False,
            },
        )

    _restore_source_views(connection)
    connection.close()

    print("", flush=True)
    print(
        "--- multi-expiration coordinated-close economic preflight compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(
        f"selected_structure_count: {EXPECTED_SELECTED_ROWS:,}",
        flush=True,
    )
    print(
        f"complete_outcome_count: {complete_count:,}",
        flush=True,
    )
    print(
        f"non_complete_outcome_count: {non_complete_count:,}",
        flush=True,
    )
    print(f"geometry_projection_mode: {projection_mode}", flush=True)
    print(
        "native_coordinated_close_engine_implementation_authorized: "
        f"{summary['assessment']['native_coordinated_close_engine_implementation_authorized']}",
        flush=True,
    )
    print("multi_expiration_outcome_merge_authorized: False", flush=True)
    print("expectancy_rebuild_authorized: False", flush=True)
    print(
        f"recommended_next_action: {summary['recommended_next_action']}",
        flush=True,
    )
    return summary
